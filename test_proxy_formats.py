from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

import httpx
import requests
from PySide6.QtWidgets import QApplication, QHeaderView

from app.core.exceptions import ParseError
from app.core.models import ProxyConfig, Result, ResultStatus
from app.integrations import http_pool, onchain
from app.integrations.hyperliquid_client import _post
from app.modules.proxy_checker import ProxyCheckerModule
from app.storage.parsers import _parse_proxy_line, parse_proxies
from app.ui.results_table import ResultsTable


class ProxyFormatTest(unittest.TestCase):
    def test_auth_layouts_and_protocols(self):
        host, port = "proxy.example", 8080
        user = "sample_account-country-any.ipv4=true-sid-012345-filter-medium"
        password = "p@ss:word"
        for scheme in ("", "http", "https", "socks5", "socks5h"):
            prefix = f"{scheme}://" if scheme else ""
            protocol = scheme or "http"
            with self.subTest(scheme=scheme):
                self.assertEqual(_parse_proxy_line(prefix + f"{host}:{port}"),
                                 ProxyConfig(host, port, protocol=protocol))
            for line in (f"{host}:{port}:{user}:{password}", f"{user}:{password}:{host}:{port}",
                         f"{user}:{password}@{host}:{port}", f"{host}:{port}@{user}:{password}"):
                with self.subTest(scheme=scheme, line=line):
                    self.assertEqual(_parse_proxy_line(prefix + line),
                                     ProxyConfig(host, port, user, password, protocol))

    def test_ipv6_port_bounds_and_url_escaping(self):
        for line in ("HTTPS://user:p%40ss%3Aword@[2001:db8::1]:65535",
                     "https://[2001:db8::1]:65535:user:p@ss:word",
                     "https://user:p@ss:word:[2001:db8::1]:65535"):
            with self.subTest(line=line):
                proxy = _parse_proxy_line(line)
                self.assertEqual(proxy.host, "2001:db8::1")
                self.assertEqual(proxy.password, "p@ss:word")
                self.assertEqual(proxy.to_url(), "https://user:p%40ss%3Aword@[2001:db8::1]:65535")
                self.assertEqual(httpx.Proxy(proxy.to_url()).auth, ("user", "p@ss:word"))
        self.assertEqual(_parse_proxy_line("127.0.0.1 : 1").port, 1)

    def test_rejects_invalid_or_ambiguous_lines(self):
        for value in ("proxy.example:0", "proxy.example:65536", "1234.0.0.1:80",
                      "first.example:123:second.example:456", "[not-ipv6]:80",
                      "ftp://proxy.example:8080", "proxy.example:8080/path"):
            with self.subTest(value=value), self.assertRaises(ParseError):
                _parse_proxy_line(value)
        with self.assertRaisesRegex(ParseError, "SOCKS4 is not supported"):
            _parse_proxy_line("socks4://proxy.example:1080")

    def test_import_skips_comments_and_reports_bad_rows_without_credentials(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "proxies.txt"
            path.write_text("  # comment\n\n proxy.example:8080 \n"
                            "socks4://username:private-password@proxy.example:1080\n"
                            "https://proxy.example:443\n", encoding="utf-8-sig")
            with self.assertLogs("app.storage.parsers", level="WARNING") as log:
                proxies, rejected = parse_proxies(str(path))
        self.assertEqual([p.protocol for p in proxies], ["http", "https"])
        self.assertEqual(rejected, 1)
        self.assertIn("line 4: SOCKS4 is not supported", log.output[0])
        self.assertNotIn("private-password", log.output[0])


class ProxyTransportTest(unittest.TestCase):
    def test_http_pool_reuses_a_connection_across_threads(self):
        connections = []

        class KeepAlive(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def setup(self):
                super().setup()
                connections.append(self.client_address)

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), KeepAlive) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            url = f"http://127.0.0.1:{server.server_port}/"
            statuses = []
            try:
                with patch.dict("os.environ", {"NO_PROXY": "*"}), patch.object(http_pool, "_POOL", {}):
                    for _ in range(2):
                        request = threading.Thread(
                            target=lambda: statuses.append(http_pool.get(url, None, timeout=3).status_code))
                        request.start()
                        request.join()
                    for session in http_pool._POOL.get("", []):
                        session.close()
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual(statuses, [200, 200])
        self.assertEqual(len(connections), 1)

    def test_socks_proxy_auth_over_httpx_requests_and_curl(self):
        from socketserver import StreamRequestHandler, TCPServer

        handshakes = []

        class SocksProxy(StreamRequestHandler):
            def handle(self):
                _, count = self.rfile.read(2)
                self.rfile.read(count)
                self.wfile.write(b"\x05\x02")
                _, size = self.rfile.read(2)
                username = self.rfile.read(size)
                size = self.rfile.read(1)[0]
                password = self.rfile.read(size)
                handshakes.append((username, password))
                self.wfile.write(b"\x01\x00")
                _, _, _, address_type = self.rfile.read(4)
                size = 4 if address_type == 1 else 16 if address_type == 4 else self.rfile.read(1)[0]
                self.rfile.read(size + 2)
                self.wfile.write(b"\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x50")
                while self.rfile.readline() not in (b"", b"\r\n"):
                    pass
                self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")

        with TCPServer(("127.0.0.1", 0), SocksProxy) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                port = server.server_address[1]
                with patch.dict("os.environ", {"NO_PROXY": "", "no_proxy": ""}):
                    for scheme in ("socks5", "socks5h"):
                        proxy = _parse_proxy_line(f"{scheme}://127.0.0.1:{port}:test-user:p@ss:word").to_url()
                        target = "http://127.0.0.1:1234/"
                        with httpx.Client(proxy=proxy, trust_env=False, timeout=3) as client:
                            self.assertEqual(client.get(target).status_code, 200)
                        with requests.Session() as client:
                            client.trust_env = False
                            self.assertEqual(client.get(target, proxies={"http": proxy}, timeout=3).status_code, 200)
                        self.assertEqual(http_pool.get(target, proxy, timeout=3).status_code, 200)
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual(handshakes, [(b"test-user", b"p@ss:word")] * 6)

    def test_hyperliquid_does_not_retry_a_single_connect_407(self):
        connects = []

        class Reject(BaseHTTPRequestHandler):
            def do_CONNECT(self):
                connects.append(self.path)
                self.send_error(407)

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Reject) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                proxy = ProxyConfig("127.0.0.1", server.server_port).to_url()
                with patch.dict("os.environ", {"NO_PROXY": "", "no_proxy": ""}):
                    with self.assertRaises(http_pool.ProxyDead):
                        _post({"type": "spotMetaAndAssetCtxs"}, proxy)
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual(connects, ["api.hyperliquid.xyz:443"])

    def test_payment_required_tunnel_is_permanently_rejected(self):
        with patch.object(http_pool, "session", side_effect=OSError("CONNECT tunnel failed, response 402")):
            with self.assertRaisesRegex(http_pool.ProxyPaymentRequired, "CONNECT 402"):
                http_pool.get("https://upstream.example", "http://proxy.example")

    def test_rpc_connect_403_falls_back_without_discarding_proxy(self):
        connects = []

        class Reject(BaseHTTPRequestHandler):
            def do_CONNECT(self):
                connects.append(self.path)
                self.send_error(403)

            def log_message(self, *args):
                pass

        blocked = "https://blocked.example/rpc"
        backup = "https://backup.example/rpc"
        rpc_post = onchain._post

        def post(url, payload, proxy):
            if url == backup:
                return "0x123"
            return rpc_post(url, payload, proxy)

        with ThreadingHTTPServer(("127.0.0.1", 0), Reject) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                proxy = ProxyConfig("127.0.0.1", server.server_port).to_url()
                with patch.dict("os.environ", {"NO_PROXY": "", "no_proxy": ""}), \
                        patch.object(onchain, "rpc_urls", return_value=[blocked, backup]), \
                        patch.object(onchain, "_post", side_effect=post) as rpc, \
                        patch.object(onchain, "_BAD_RPC", {}):
                    result = onchain.native_balance(1, "0x" + "a" * 40, proxy)
                self.assertEqual(result, 0x123)
                self.assertEqual([c.args[2] for c in rpc.call_args_list], [proxy, proxy])
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual(connects, ["blocked.example:443"])

    def test_blocked_destination_cache_is_per_host_and_proxy(self):
        from contextlib import contextmanager

        send = Mock(side_effect=[
            OSError("CONNECT tunnel failed, response 403"), "other host", "other proxy",
        ])

        @contextmanager
        def session(_proxy):
            yield Mock(request=send)

        with patch.object(http_pool, "session", side_effect=session), patch.object(http_pool, "_BLOCKED", {}):
            with self.assertRaisesRegex(http_pool.DestinationUnavailable, "CONNECT 403"):
                http_pool.get("https://one.example/a", "proxy1")
            with self.assertRaisesRegex(http_pool.DestinationUnavailable, "CONNECT 403"):
                http_pool.get("https://one.example/b", "proxy1")
            self.assertEqual(http_pool.get("https://two.example", "proxy1"), "other host")
            self.assertEqual(http_pool.get("https://one.example", "proxy2"), "other proxy")
        self.assertEqual(send.call_count, 3)


class ProxyDetailsTest(unittest.TestCase):
    def test_full_detail_is_in_a_resizable_cells_tooltip(self):
        app = QApplication.instance() or QApplication([])
        module = ProxyCheckerModule()
        table = ResultsTable()
        table.resize(1360, 400)
        table.set_schema(module.column_schema())
        detail = "Proxy authentication required (HTTP 407)"
        table.add_row(Result("proxy.example", ResultStatus.ERROR, data={"detail": detail}))
        column = table._columns.index("detail")
        self.assertEqual(table._table.item(0, column).toolTip(), detail)
        self.assertEqual(table._table.horizontalHeader().sectionResizeMode(column), QHeaderView.Interactive)
