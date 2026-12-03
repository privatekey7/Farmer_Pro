import asyncio
import threading
import unittest
from unittest.mock import Mock, call, patch

from curl_cffi.requests import Response
from curl_cffi.requests.exceptions import Timeout
from PySide6.QtWidgets import QApplication

from app.core.models import ProxyConfig, Result, ResultStatus, RunContext
from app.integrations import balance_verifier as verifier, polymarket_client as polymarket
from app.integrations.http_pool import DestinationUnavailable, ProxyPaymentRequired
from app.integrations.proxy_utils import ProxyRotator
from app.integrations.rabby_client import RabbyThrottle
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
            call(base + path, PROXY.to_url(), params={"user": wallet, **params}, timeout=polymarket.APPCHAIN_TIMEOUT)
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

    def test_no_http_response_reports_transport_reason_and_tries_another_proxy(self):
        response = Response()
        response.status_code = 0
        failure = Timeout("secret proxy URL", 28, response)
        client = Mock()
        client.get_cache_token_list.side_effect = failure
        client.get_total_balance.return_value = {}
        proxies = [PROXY, ProxyConfig("second.example", 8080), ProxyConfig("third.example", 8080)]
        with patch.object(verifier, "RabbyClient", return_value=client) as factory, \
                patch.object(verifier, "_chain_map", return_value={}):
            result = verifier.check_wallet(ADDRESS, ProxyRotator(proxies),
                                           with_positions=False, allow_partial=True)
        row = evm._to_result(result)
        self.assertEqual(row.status, ResultStatus.ERROR)
        self.assertEqual(row.data["detail"], "Rabby token list: Timeout (curl 28; no HTTP response)")
        self.assertEqual({c.kwargs["proxy"] for c in factory.call_args_list}, {p.to_url() for p in proxies})

    def test_proxy_payment_required_is_not_retried_by_other_wallets(self):
        proxy_url = PROXY.to_url()
        rotator = ProxyRotator([PROXY])
        client = Mock()
        client.get_cache_token_list.side_effect = ProxyPaymentRequired(proxy_url)
        with patch.object(verifier, "RabbyClient", return_value=client), \
                patch.object(verifier, "_chain_map", return_value={}):
            first = verifier.check_wallet(ADDRESS, rotator, with_positions=False, allow_partial=True)
            next_wallet = verifier.check_wallet("0x" + "b" * 40, rotator, allow_partial=True)
        client.get_cache_token_list.assert_called_once()
        for result in (first, next_wallet):
            self.assertIn("Proxy payment required (CONNECT 402)", evm._to_result(result).data["detail"])

    def test_rabby_429_backs_off_and_recovers_request_slots(self):
        throttle = RabbyThrottle(slots=4)
        with patch("app.integrations.rabby_client.time.monotonic", return_value=10):
            throttle.observe(Mock(status_code=429, headers={"retry-after": "3"}))
            self.assertEqual(throttle._resume_at, 13)
            self.assertEqual(throttle._slots, 2)
            throttle.observe(Mock(status_code=429, headers={}))
            self.assertEqual(throttle._slots, 2)
        with patch("app.integrations.rabby_client.time.monotonic", return_value=14):
            for _ in range(4):
                throttle.observe(Mock(status_code=200, ok=True))
            self.assertEqual(throttle._slots, 3)

    def test_partial_balance_excludes_unavailable_rpc_and_appchain_and_rabby_aggregate(self):
        client = Mock()
        client.get_total_balance.return_value = {"total_usd_value": 9999, "chain_list": []}
        client.get_cache_token_list.return_value = [
            {"symbol": "ETH", "chain": "dbk", "id": "dbk", "amount": 1, "price": 2000},
            {"symbol": "USDC", "chain": "base", "id": "0x1", "amount": 3, "price": 1},
        ]
        client.get_complex_app_list.return_value = []
        client.get_complex_protocol_list.return_value = []
        client.get_simple_protocol_list.return_value = []

        def verify(token, *_args, **_kwargs):
            if token["chain"] == "dbk":
                raise verifier.OnchainCheckFailed("RPC chain_id=20240603: proxy CONNECT 403")
            return 3

        proxies = [PROXY, ProxyConfig("second.example", 8080)]
        with patch.object(verifier, "RabbyClient", return_value=client), \
                patch.object(verifier, "_chain_map", return_value={}), \
                patch.object(verifier, "_onchain_verify_token", side_effect=verify), \
                patch.object(verifier, "_appchain_positions", return_value={
                    "polymarket": DestinationUnavailable("data-api.polymarket.com: TLS failure"),
                    "hyperliquid": {"total_usd": 4},
                }):
            result = verifier.check_wallet(ADDRESS, ProxyRotator(proxies), allow_partial=True)
        self.assertEqual(result["total_usd"], 7)
        self.assertFalse(result["aggregate_agrees"])
        self.assertEqual(result["status"], "UNVERIFIED")
        self.assertTrue(result["corroborated"])
        self.assertEqual(set(result["skipped_sources"]), {"dbk token RPC", "polymarket"})
        self.assertEqual([t["chain"] for t in result["tokens_data"]], ["base"])
        self.assertIn("polymarket", evm._to_result(result).data["detail"])

    def test_failed_token_refresh_does_not_lose_snapshot(self):
        client = Mock()
        client.get_total_balance.return_value = {
            "total_usd_value": 10, "chain_list": [{"id": "eth", "usd_value": 10}],
        }
        client.get_cache_token_list.return_value = []
        response = Response()
        response.status_code = 0
        client.get_token_list.side_effect = Timeout("timed out", 28, response)
        with patch.object(verifier, "RabbyClient", return_value=client), \
                patch.object(verifier, "_chain_map", return_value={}):
            snapshot = verifier._fetch_snapshot(ADDRESS, PROXY.to_url(), with_positions=False, allow_partial=True)
        self.assertEqual(snapshot["total_usd"], 0)
        self.assertIn("curl 28", snapshot["skipped_sources"]["eth Rabby token refresh"])

    def test_refresh_waits_for_onchain_amount_before_fetching_token_list(self):
        client = Mock()
        client.get_total_balance.return_value = {
            "total_usd_value": 10, "chain_list": [{"id": "eth", "usd_value": 10}],
        }
        client.get_cache_token_list.return_value = [
            {"symbol": "ETH", "chain": "eth", "id": "eth", "amount": 1, "price": 1},
        ]
        with patch.object(verifier, "RabbyClient", return_value=client), \
                patch.object(verifier, "_chain_map", return_value={}), \
                patch.object(verifier, "_onchain_verify_token", return_value=10) as verify:
            snapshot = verifier._fetch_snapshot(ADDRESS, PROXY.to_url(), with_positions=False, allow_partial=True)
        verify.assert_called_once()
        client.get_token_list.assert_not_called()
        self.assertEqual(snapshot["total_usd"], 10)

    def test_refresh_reuses_a_successful_per_chain_token_list_fallback(self):
        client = Mock()
        client.get_total_balance.return_value = {
            "total_usd_value": 10, "chain_list": [{"id": "eth", "usd_value": 10}],
        }
        client.get_cache_token_list.side_effect = RuntimeError("unavailable")
        client.get_token_list.return_value = [
            {"symbol": "ETH", "chain": "eth", "id": "eth", "amount": 10, "price": 1},
        ]
        with patch.object(verifier, "RabbyClient", return_value=client), \
                patch.object(verifier, "_chain_map", return_value={}), \
                patch.object(verifier, "_onchain_verify_token", return_value=0) as verify:
            snapshot = verifier._fetch_snapshot(ADDRESS, PROXY.to_url(), with_positions=False, allow_partial=True)
        client.get_token_list.assert_called_once_with(ADDRESS, chain_id="eth")
        verify.assert_called_once()
        self.assertEqual(snapshot["total_usd"], 0)

    def test_partial_snapshot_cannot_corroborate_full_balance(self):
        proxies = [PROXY, ProxyConfig("second.example", 8080)]

        def fetch(address, url, *_args, **_kwargs):
            return {"address": address, "total_usd": 3,
                    "skipped_sources": {} if url == PROXY.to_url() else {"polymarket": "TLS failure"}}

        with patch.object(verifier, "_fetch_snapshot", side_effect=fetch):
            result = verifier.check_wallet(ADDRESS, ProxyRotator(proxies), allow_partial=True)
        self.assertEqual(result["status"], "UNVERIFIED")

    def test_incomplete_snapshot_never_sets_total_when_more_complete_evidence_exists(self):
        proxies = [PROXY, ProxyConfig("second.example", 8080), ProxyConfig("third.example", 8080)]
        low = {"address": ADDRESS, "total_usd": 0.01,
               "skipped_sources": {"Rabby protocols": "Timeout"}}
        high = {"address": ADDRESS, "total_usd": 9.16, "_confirmed": {("soneium", "eth")},
                "_protocols_foreign": True}
        with patch.object(verifier, "_fetch_snapshot", side_effect=lambda _address, url, *_args, **_kwargs:
                          low if url != PROXY.to_url() else high):
            result = verifier.check_wallet(ADDRESS, ProxyRotator(proxies), allow_partial=True)
        self.assertEqual(result["status"], "UNVERIFIED")
        self.assertEqual(result["total_usd"], 9.16)

    def test_partial_agreement_cannot_outvote_more_complete_eligible_snapshot(self):
        low = {"total_usd": 0.01, "skipped_sources": {"dbk token RPC": "Timeout"}}
        high = {"total_usd": 0.50}
        self.assertEqual(verifier._partial_agreement([low, low.copy(), high]), [high])

    def test_shared_optional_failure_is_retried_via_other_snapshot_proxy(self):
        shared = Mock()
        key = ("native", "polymarket")
        failed = verifier._MemoSourceError("http://first.example")
        shared.get.side_effect = [failed, {"total_usd": 4}]
        fetch = Mock()
        proxy = "http://second.example"
        result = verifier._shared_source(shared, key, proxy, fetch)
        self.assertEqual(result, {"total_usd": 4})
        self.assertEqual(shared.get.call_args, call((*key, proxy), fetch))


class EvmProgressTest(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate_addresses_emit_rows_but_only_check_once(self):
        app = QApplication.instance() or QApplication([])
        module = evm.EvmBalanceCheckerModule()
        widget = module.get_config_widget()
        aliases = [ADDRESS, "0x" + "A" * 40, ADDRESS]
        checked = Result(item=ADDRESS, status=ResultStatus.OK, data={"total_usd": 3})
        with patch.object(widget, "get_wallets", return_value=aliases), \
                patch.object(widget, "get_proxies", return_value=[PROXY]), \
                patch.object(evm, "_check_wallet_sync", return_value=checked) as check:
            ctx = RunContext(items=[], proxies=[PROXY], rpc_urls=[], concurrency=10)
            results = [result async for result in module.run(ctx)]
        check.assert_called_once()
        self.assertEqual([result.item for result in results], aliases)
        self.assertEqual([result.data["total_usd"] for result in results], [3, 3, 3])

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
                    call("Checking 245 EVM wallets with 6 distinct proxies (3 wallets at a time)…"),
                    call("EVM wallets checked: 1/245"),
                ])
                release.set()
                rest = [result async for result in results]
            finally:
                release.set()
                await results.aclose()
        self.assertCountEqual([result.item for result in [first, *rest]], wallets)
        logger.info.assert_called_with("EVM wallets checked: 245/245")
