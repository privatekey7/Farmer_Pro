"""SVM, Twitter, Discord, прокси: что уходит в сеть, что в таблицу, что остаётся после Stop."""
import asyncio
import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import httpx
from PySide6.QtWidgets import QApplication

from app.core.models import ProxyConfig, Result, ResultStatus, RunContext
from app.i18n import i18n
from app.integrations import solana_rpc, twitter_client
from app.integrations.discord_client import DiscordClient, DiscordTokenCheckResult, DiscordTokenStatus
from app.integrations.proxy_utils import ProxyRotator
from app.modules import discord_token_checker as discord
from app.modules import proxy_checker, svm_balance_checker, twitter_checker
from app.resources.translations.en import TRANSLATIONS as EN
from app.storage.parsers import parse_lines, parse_wallets
from app.ui.module_views.svm_balance_view import SvmBalanceConfigWidget

SOL_ADDRESS = "So11111111111111111111111111111111111111112"
SYSTEM_PROGRAM = "1" * 32
SOL_PRIVATE_KEY = "2" * 87                      # base58 на 64 байта, не настоящий
EVM_KEY = "ab" * 32
JUNK, OTHER = "JunkMint1111111111111111111111111111111111", "GoodMint1111111111111111111111111111111111"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"


class TwitterSessionTest(unittest.TestCase):
    def test_every_token_is_checked_with_its_own_cookie(self):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.headers.get("Cookie"))
                self.send_response(200)
                self.send_header("Set-Cookie", "auth_token=stale")
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *_args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        # Сервер играет роль прокси: клиент держит одну сессию на прокси
        client = twitter_client.TwitterClient(f"http://127.0.0.1:{server.server_port}")
        with patch.object(twitter_client, "_VERIFY_URL", "http://x.example/verify"):
            for token in ("A", "B", "C"):
                client.check_token(token)
        sent = [[c.partition("=")[2] for c in cookies.split("; ") if c.startswith("auth_token=")] for cookies in seen]
        self.assertEqual(sent, [["A"], ["B"], ["C"]])


class WalletFileTest(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        i18n.load("en", EN)
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "input.txt"

    def write(self, *lines, encoding="utf-8"):
        self.path.write_text("\n".join(lines), encoding=encoding)
        return str(self.path)

    def test_svm_file_keeps_only_addresses(self):
        view = SvmBalanceConfigWidget()
        view._on_wallet_file(self.write(
            SOL_ADDRESS, SOL_PRIVATE_KEY, EVM_KEY, "0x" + EVM_KEY, "abandon " * 11 + "about", SYSTEM_PROGRAM, "1" * 33))
        self.assertEqual(view.get_wallets(), [SOL_ADDRESS, SYSTEM_PROGRAM])
        status = view._wallet_drop._status.text()
        self.assertIn("5", status)
        self.assertNotIn("abandon", status)

    def test_file_without_addresses_is_not_reported_as_loaded(self):
        view = SvmBalanceConfigWidget()
        view._on_wallet_file(self.write(SOL_PRIVATE_KEY))
        self.assertNotIn("✓", view._wallet_drop._status.text())

    def test_key_never_reaches_the_rpc(self):
        client = Mock()
        with patch.object(solana_rpc, "_client_for", return_value=client):
            with self.assertRaises(ValueError) as caught:
                solana_rpc.SolanaClient("https://rpc.example").get_wallet_data(SOL_PRIVATE_KEY)
        client.post.assert_not_called()
        self.assertNotIn(SOL_PRIVATE_KEY, str(caught.exception))

    def test_first_line_survives_notepad_bom(self):
        self.assertEqual(parse_lines(self.write("first", "second", encoding="utf-8-sig")), ["first", "second"])

    def test_key_without_0x_is_accepted(self):
        self.assertEqual(parse_wallets(self.write(EVM_KEY)), [{"raw": "0x" + EVM_KEY, "type": "private_key"}])


class SvmPriceTest(unittest.TestCase):
    def wallet(self, pairs, accounts):
        """accounts — {id программы: [(mint, количество)]}."""
        def post(_url, json):
            if json["method"] == "getBalance":
                return httpx.Response(200, json={"result": {"value": 10**9}})
            held = accounts.get(json["params"][1]["programId"], [])
            return httpx.Response(200, json={"result": {"value": [
                {"account": {"data": {"parsed": {"info": {"mint": m, "tokenAmount": {"uiAmount": n}}}}}}
                for m, n in held]}})

        client = Mock(post=post, get=lambda _url: httpx.Response(200, json=[
            {"baseToken": {"address": mint}, "priceUsd": price, "liquidity": {"usd": liquidity}}
            for mint, price, liquidity in [(SOL_ADDRESS, "100", 1e7), *pairs]]))
        with patch.object(solana_rpc, "_client_for", return_value=client):
            return solana_rpc.SolanaClient("https://rpc.example").get_wallet_data(SYSTEM_PROGRAM)

    TOKEN, TOKEN_2022 = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"

    def test_pool_without_liquidity_gives_no_price(self):
        data = self.wallet([(JUNK, "0.5", 20)], {self.TOKEN: [(JUNK, 1_000_000)]})
        self.assertEqual(data.total_usd, 100)

    def test_unknown_token_cannot_cost_more_than_its_pool(self):
        data = self.wallet([(JUNK, "0.5", 2000)], {self.TOKEN: [(JUNK, 1_000_000)]})
        self.assertEqual(data.total_usd, 100)

    def test_large_stablecoin_balance_is_kept(self):
        data = self.wallet([(USDC, "1", 450_000)], {self.TOKEN: [(USDC, 1_000_000)]})
        self.assertEqual(data.total_usd, 1_000_100)

    def test_most_liquid_pair_wins(self):
        data = self.wallet([(OTHER, "9", 1500), (OTHER, "2", 90_000)], {self.TOKEN: [(OTHER, 10)]})
        self.assertEqual(data.total_usd, 120)

    def test_token_2022_is_counted(self):
        data = self.wallet([(OTHER, "2", 90_000)], {self.TOKEN_2022: [(OTHER, 10)]})
        self.assertEqual(data.total_usd, 120)


class DiscordForbiddenTest(unittest.TestCase):
    def status(self, body):
        content = body if isinstance(body, bytes) else json.dumps(body).encode()
        return DiscordClient._map_error(httpx.Response(403, content=content)).status

    def test_only_a_discord_error_code_means_disabled(self):
        self.assertEqual(self.status({"message": "You need to verify your account", "code": 40002}),
                         DiscordTokenStatus.DISABLED)
        for blocked in (b"<html>Access denied</html>", {"message": "internal network error", "code": 40333},
                        {"message": "403: Forbidden", "code": 0}, []):
            with self.subTest(body=blocked):
                self.assertEqual(self.status(blocked), DiscordTokenStatus.ERROR)

    def test_blocked_proxy_is_replaced(self):
        answers = [DiscordTokenCheckResult(DiscordTokenStatus.ERROR, detail="blocked"),
                   DiscordTokenCheckResult(DiscordTokenStatus.OK, username="u")]
        proxies = [ProxyConfig("one.example", 1), ProxyConfig("two.example", 2)]
        with patch.object(discord, "DiscordClient") as client:
            client.return_value.check_token.side_effect = answers
            result = discord._check_token_sync("token", ProxyRotator(proxies), threading.Event())
        self.assertEqual(result.status, ResultStatus.OK)
        self.assertEqual([c.args[0] for c in client.call_args_list], [p.to_url() for p in proxies])


class StopTest(unittest.TestCase):
    """Первый элемент самый медленный: остальные не ждут его и не пропадают при Stop."""

    ITEMS = ["slow", "b", "c", "d"]

    def run_module(self, module, stop):
        self.app = QApplication.instance() or QApplication([])
        widget = module.get_config_widget()
        proxy = ProxyConfig("proxy.example", 8080)
        proxies = [ProxyConfig(name, 1) for name in self.ITEMS] if module.name == "Proxy Check" else [proxy]

        def check(item, *_args):
            if item == "d" and stop:
                module._stop_event.wait(5)      # закончился сразу после Stop
            if item == "slow":
                time.sleep(0.6)
            return Result(item, ResultStatus.OK)

        async def check_proxy(item, _stop):
            await asyncio.sleep(0.6 if item.host == "slow" else 0)
            return Result(item.host, ResultStatus.OK)

        async def run():
            if stop:
                asyncio.get_running_loop().call_later(0.2, module._stop_event.set)
            return [row async for row in module.run(RunContext(items=[], proxies=[], rpc_urls=[], concurrency=4))]

        for name in ("get_wallets", "get_tokens"):
            if hasattr(widget, name):
                setattr(widget, name, lambda: self.ITEMS)
        widget.get_proxies = lambda: proxies
        with patch.object(svm_balance_checker, "_check_wallet_sync", check), \
                patch.object(twitter_checker, "_check_token_sync", check), \
                patch.object(discord, "_check_token_sync", check), \
                patch.object(proxy_checker, "_check_proxy_async", check_proxy):
            return asyncio.run(run())

    MODULES = (svm_balance_checker.SvmBalanceCheckerModule, twitter_checker.TwitterCheckerModule,
               discord.DiscordTokenCheckerModule, proxy_checker.ProxyCheckerModule)

    def test_checked_rows_survive_stop(self):
        for module in self.MODULES:
            with self.subTest(module=module.name):
                rows = self.run_module(module(), stop=True)
                self.assertLessEqual({"b", "c", "d"}, {row.item for row in rows})

    def test_rows_know_their_place_in_the_file(self):
        for module_class in self.MODULES:
            with self.subTest(module=module_class.name):
                module = module_class()
                rows = self.run_module(module, stop=False)
                self.assertEqual(rows[-1].item, "slow")
                self.assertEqual([r.item for r in sorted(rows, key=lambda r: r.order)], self.ITEMS)
                if hasattr(module, "_results"):
                    self.assertEqual([r.item for r in module._results], self.ITEMS)


class ErrorReasonTest(unittest.TestCase):
    def test_reason_is_in_the_row(self):
        rotator, stop = ProxyRotator([]), threading.Event()
        for result in (svm_balance_checker._check_wallet_sync(SOL_ADDRESS, rotator, "", stop),
                       twitter_checker._check_token_sync("t", rotator, stop),
                       discord._check_token_sync("t", rotator, stop)):
            self.assertEqual(result.status, ResultStatus.ERROR)
            self.assertEqual(result.data["detail"], result.error)


if __name__ == "__main__":
    unittest.main()
