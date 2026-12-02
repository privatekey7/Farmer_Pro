import asyncio
import threading
import unittest
from unittest.mock import Mock, call, patch

from PySide6.QtWidgets import QApplication

from app.core.models import ProxyConfig, Result, ResultStatus, RunContext
from app.integrations import balance_verifier as verifier, polymarket_client as polymarket
from app.integrations.proxy_utils import ProxyRotator
from app.modules import evm_balance_checker as evm


ADDRESS = "0x" + "a" * 40
PROXY = ProxyConfig("proxy.example", 8080)


class PolymarketTest(unittest.TestCase):
    def test_reads_v2_value_and_all_position_pages(self):
        wallet = "0x" + "b" * 40
        payloads = [
            {"data": {"value": "3.5"}},
            {"data": [{"title": "Market one", "current_size": "2", "current_value": "1.5"}],
             "pagination": {"next_cursor": "second"}},
            {"data": [{"token_id": "Market two", "current_size": "3", "current_value": "2"}],
             "pagination": {"next_cursor": None}},
        ]
        responses = [Mock(status_code=200, **{"json.return_value": payload}) for payload in payloads]
        with patch.object(polymarket, "proxy_wallet", return_value=wallet), \
                patch.object(polymarket, "_cash", return_value=1.25), \
                patch.object(polymarket._LIMITER, "wait"), \
                patch.object(polymarket.http_pool, "get", side_effect=responses) as get:
            result = polymarket.get_positions(ADDRESS, PROXY.to_url())

        self.assertEqual(result["total_usd"], 4.75)
        self.assertEqual([(d["symbol"], d["amount"], d["value"]) for d in result["details"]], [
            ("Market one", 2.0, 1.5), ("Market two", 3.0, 2.0), ("USDC.e", 1.25, 1.25),
        ])
        base = "https://data-api.polymarket.com/v2"
        self.assertEqual(get.call_args_list, [
            call(base + path, PROXY.to_url(), params={"user": wallet, **params}, timeout=8)
            for path, params in [("/value", {}), ("/positions", {}), ("/positions", {"cursor": "second"})]
        ])

    def test_bad_value_is_not_silently_counted_as_zero(self):
        with patch.object(polymarket, "proxy_wallet", return_value=ADDRESS), \
                patch.object(polymarket, "_cash", return_value=0), \
                patch.object(polymarket, "_get_json", return_value={"data": {}}):
            with self.assertRaises(polymarket.PolymarketError):
                polymarket.get_positions(ADDRESS, PROXY.to_url())


class VerificationTest(unittest.TestCase):
    def test_sticky_proxy_copies_cannot_corroborate_one_another(self):
        snapshot = {"address": ADDRESS, "total_usd": 3.0}
        with patch.object(verifier, "_fetch_snapshot", return_value=snapshot) as fetch:
            result = verifier.check_wallet(ADDRESS, ProxyRotator([PROXY] * 5))
        fetch.assert_called_once()
        self.assertEqual(result["status"], "UNVERIFIED")
        self.assertEqual(result["snapshots"], 1)

    def test_two_proxies_can_still_corroborate_a_balance(self):
        proxies = [PROXY, ProxyConfig("second.example", 8080)]
        snapshot = {"address": ADDRESS, "total_usd": 3.0}
        with patch.object(verifier, "_fetch_snapshot", side_effect=lambda *_: snapshot.copy()) as fetch:
            result = verifier.check_wallet(ADDRESS, ProxyRotator(proxies))
        self.assertEqual({c.args[1] for c in fetch.call_args_list}, {p.to_url() for p in proxies})
        self.assertEqual(result["status"], "OK")
        self.assertEqual(result["snapshots"], 2)

    def test_rate_limit_does_not_trigger_fallback_through_same_proxy(self):
        client = Mock()
        limited = RuntimeError("HTTP 429")
        client.get_cache_token_list.side_effect = limited
        client.get_total_balance.return_value = {"chain_list": [{"id": "eth", "usd_value": 10}]}
        with patch.object(verifier, "RabbyClient", return_value=client), \
                patch.object(verifier, "_chain_map", return_value={}):
            with self.assertRaisesRegex(RuntimeError, "429"):
                verifier._fetch_snapshot(ADDRESS, PROXY.to_url(), with_positions=False)
        client.get_token_list.assert_not_called()

    def test_snapshot_deadline_returns_without_waiting_for_network_worker(self):
        release = threading.Event()
        with patch.object(verifier, "_fetch_snapshot", side_effect=lambda *_: release.wait(3)):
            try:
                result = verifier.check_wallet(ADDRESS, ProxyRotator([PROXY]), timeout=0.05)
                self.assertFalse(release.is_set())
                self.assertEqual(result["status"], "ERROR")
                self.assertIn("timed out", result["error"])
            finally:
                release.set()


class EvmProgressTest(unittest.IsolatedAsyncioTestCase):
    async def test_245_wallets_report_progress_before_first_wallet_finishes(self):
        app = QApplication.instance() or QApplication([])
        module = evm.EvmBalanceCheckerModule()
        widget = module.get_config_widget()
        wallets = [f"0x{i:040x}" for i in range(245)]
        proxies = [ProxyConfig(f"proxy{i}.example", 8080) for i in range(6)]
        release = threading.Event()
        logger = Mock()

        def check(address, *_):
            if address == wallets[0]:
                release.wait(10)
            return Result(item=address, status=ResultStatus.OK)

        with patch.object(widget, "get_wallets", return_value=wallets), \
                patch.object(widget, "get_proxies", return_value=proxies), \
                patch.object(evm, "_check_wallet_sync", side_effect=check):
            ctx = RunContext(items=[], proxies=proxies, rpc_urls=[], concurrency=20, extra={"logger": logger})
            results = module.run(ctx)
            try:
                first = await asyncio.wait_for(results.__anext__(), timeout=3)
                self.assertNotEqual(first.item, wallets[0])
                self.assertEqual(logger.info.call_args_list[:2], [
                    call("Checking 245 EVM wallets with 6 distinct proxies (2 wallets at a time)…"),
                    call("EVM wallets checked: 1/245"),
                ])
                release.set()
                rest = [result async for result in results]
            finally:
                release.set()
                await results.aclose()
        self.assertCountEqual([result.item for result in [first, *rest]], wallets)
        logger.info.assert_called_with("EVM wallets checked: 245/245")
