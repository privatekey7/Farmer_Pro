import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx
from PySide6.QtWidgets import QApplication

from app.core.models import ProxyConfig, ResultStatus, RunContext
from app.integrations.http_pool import ProxyDead
from app.integrations.pixelscan_client import PIXELSCAN_URL
from app.integrations.proxy_utils import ProxyRotator
from app.modules.evm_balance_checker import EvmBalanceCheckerModule
from app.modules.proxy_checker import ProxyCheckerModule, _check_proxy_async


class ProxyRotatorTest(unittest.TestCase):
    def test_permanent_exclusion_preserves_temporary_fallback(self):
        dead = ProxyConfig("dead.example", 8080)
        slow = ProxyConfig("slow.example", 8080)
        fast = ProxyConfig("fast.example", 8080)
        rotator = ProxyRotator([dead, slow, fast])
        rotator.cooldown(dead.to_url(), float("inf"))
        rotator.cooldown(slow.to_url(), 120)
        rotator.cooldown(fast.to_url(), 60)

        self.assertFalse(rotator.is_empty())
        self.assertIs(rotator.next(), fast)

        rotator.cooldown(slow.to_url(), float("inf"))
        rotator.cooldown(fast.to_url(), float("inf"))

        self.assertTrue(rotator.is_empty())
        self.assertIsNone(rotator.next())


class EvmWalletProxyTest(unittest.TestCase):
    def test_rejected_proxy_returns_error_without_waiting_for_wallet_recheck(self):
        _app = QApplication.instance() or QApplication([])
        module = EvmBalanceCheckerModule()
        view = module.get_config_widget()
        address = "0x" + "a" * 40
        with TemporaryDirectory() as directory:
            wallets = Path(directory) / "wallets.txt"
            wallets.write_text(address + "\n", encoding="utf-8")
            view._wallet_drop.file_dropped.emit(str(wallets))
            proxies = Path(directory) / "proxies.txt"
            proxies.write_text(
                "proxy.example:8080:sample_account-country-any:sample-password\n",
                encoding="utf-8",
            )
            view._proxy_drop.file_dropped.emit(str(proxies))
        (proxy,) = view.get_proxies()
        self.assertEqual(view.get_wallets(), [address])

        async def run():
            context = RunContext(items=[], proxies=[proxy], rpc_urls=[], concurrency=1)
            return [result async for result in module.run(context)]

        dead = ProxyDead(proxy.to_url(), "Proxy authentication rejected (407)")
        client = Mock(**{"get_cache_token_list.side_effect": dead,
                         "get_complex_protocol_list.side_effect": dead})
        with patch("app.integrations.balance_verifier.RabbyClient", return_value=client), \
                patch("app.integrations.balance_verifier._appchain_sources", return_value={}):
            (result,) = asyncio.run(asyncio.wait_for(run(), timeout=5))

        self.assertEqual(result.item, address)
        self.assertEqual(result.status, ResultStatus.ERROR)
        self.assertIn("407", result.error)
        self.assertLessEqual(client.get_cache_token_list.call_count, 2)


class ProxyCheckerTest(unittest.IsolatedAsyncioTestCase):
    async def test_pixelscan_404_is_reachable_with_unknown_quality(self):
        proxy = ProxyConfig("proxy.example", 8080)
        response = httpx.Response(404, request=httpx.Request("GET", PIXELSCAN_URL))
        client = AsyncMock()
        client.get.return_value = response
        with patch("app.integrations.pixelscan_client.build_client") as build:
            build.return_value.__aenter__.return_value = client
            result = await _check_proxy_async(proxy, threading.Event())

        client.get.assert_awaited_once()
        self.assertEqual(result.status, ResultStatus.OK)
        self.assertEqual(result.data["quality"], "unknown")
        self.assertEqual(result.data["detail"], "Pixelscan HTTP 404")
        self.assertIn("detail", [column.key for column in ProxyCheckerModule.column_schema(None)])

    async def test_connect_407_is_a_proxy_authentication_error(self):
        async def reject(reader, writer):
            await reader.readuntil(b"\r\n\r\n")
            writer.write(b"HTTP/1.1 407 Proxy Authentication Required\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        async with await asyncio.start_server(reject, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            proxy = ProxyConfig("127.0.0.1", port, "example-user", "example-password")
            result = await _check_proxy_async(proxy, threading.Event())

        self.assertEqual(result.status, ResultStatus.ERROR)
        self.assertEqual(result.data["detail"], "Proxy authentication required (HTTP 407)")
