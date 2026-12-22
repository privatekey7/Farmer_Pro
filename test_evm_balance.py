import asyncio
import threading
import unittest
# mock.call не импортируем по имени: pytest разворачивает его при сборе тестов, а py_ecc
# (через web3) поднимает лимит рекурсии, и сбор зависает.
from unittest import mock
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

from app.core.models import ProxyConfig, Result, ResultStatus, RunContext
from app.integrations import balance_verifier as verifier, http_pool, polymarket_client as polymarket, rabby_client
from app.integrations.proxy_utils import ProxyRotator
from app.modules import evm_balance_checker as evm
from app.ui.results_table import ResultsTable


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
            mock.call(base + path, PROXY.to_url(), params={"user": wallet, **params}, timeout=polymarket.APPCHAIN_TIMEOUT)
            for path, params in [("/value", {}), ("/positions", {}), ("/positions", {"cursor": "second"})]
        ])

    def test_bad_value_is_not_silently_counted_as_zero(self):
        with patch.object(polymarket, "proxy_wallet", return_value=ADDRESS), \
                patch.object(polymarket, "_cash", return_value=0), \
                patch.object(polymarket, "_get_json", return_value={"data": {}}):
            with self.assertRaises(polymarket.PolymarketError):
                polymarket.get_positions(ADDRESS, PROXY.to_url())


def _tok(symbol, chain, amount, price, token_id=None):
    return {"symbol": symbol, "chain": chain, "id": token_id or chain, "amount": amount, "price": price}


def _proto(pid, chain, value, name=None):
    """Протокол из complex_protocol_list с одной EVM-позицией на value USD."""
    return {"id": pid, "name": name or pid, "chain": chain, "portfolio_item_list": [{
        "stats": {"net_usd_value": value},
        "asset_token_list": [{"chain": chain, "amount": 1, "price": value}],
    }]}


class FakeRabby:
    """Подставной Rabby: ответы по очереди вызовов каждого эндпоинта."""

    def __init__(self, tokens, protocols=None, protocol=None):
        self.tokens = list(tokens)
        self.protocols = list(protocols or [[]])
        self.protocol_answers = protocol or {}
        self.calls = {"tokens": 0, "protocols": 0, "protocol": 0}
        self.lock = threading.Lock()

    def _next(self, kind, seq):
        with self.lock:
            i = self.calls[kind]
            self.calls[kind] += 1
        value = seq[min(i, len(seq) - 1)]
        if isinstance(value, Exception):
            raise value
        return value

    def __call__(self, proxy):
        fake = self

        class Client:
            def get_cache_token_list(self, address):
                return fake._next("tokens", fake.tokens)

            def get_complex_protocol_list(self, address):
                return fake._next("protocols", fake.protocols)

            def get_protocol(self, address, pid):
                with fake.lock:
                    fake.calls["protocol"] += 1
                return fake.protocol_answers.get(pid, {})

            def get_chain_list(self):
                return []

        return Client()


PROXIES = [ProxyConfig(f"p{i}.example", 8080) for i in range(8)]
CHAINS = {"eth": {"evm": 1, "native": "eth"}, "base": {"evm": 8453, "native": "base"},
          "arb": {"evm": 42161, "native": "arb"}}


def check(rabby, onchain=None, active=None, apps=None, with_positions=True):
    onchain = onchain or {}
    active = active if active is not None else {}
    apps = apps if apps is not None else {}
    with patch.object(verifier, "RabbyClient", side_effect=rabby), \
            patch.object(verifier, "_chain_map", return_value=CHAINS), \
            patch.object(verifier, "_onchain_verify_token",
                         side_effect=lambda t, *_: onchain.get(t["chain"] + ":" + t["symbol"], t["amount"])), \
            patch.object(verifier, "_chain_active", side_effect=lambda _a, ch, *_: active.get(ch, True)), \
            patch.object(verifier, "_appchain_sources", return_value=apps), \
            patch.object(verifier.time, "sleep"):
        return verifier.check_wallet(ADDRESS, ProxyRotator(PROXIES), with_positions=with_positions)


class TokenVerificationTest(unittest.TestCase):
    def test_two_matching_token_samples_give_ok_with_onchain_amounts(self):
        rabby = FakeRabby(tokens=[[_tok("ETH", "eth", 1, 2000), _tok("USDC", "base", 10, 1, "0xusdc")]])
        result = check(rabby, onchain={"eth:ETH": 0.5})
        self.assertEqual(result["status"], "OK")
        self.assertEqual(result["tokens_usd"], 1010)          # 0.5 ETH из сети, а не 1 из Rabby
        self.assertEqual(rabby.calls["tokens"], 2)

    def test_phantom_token_with_zero_onchain_balance_is_dropped(self):
        rabby = FakeRabby(tokens=[[_tok("ETH", "eth", 1, 2000), _tok("PEPE", "eth", 1000, 1, "0xpepe")]])
        result = check(rabby, onchain={"eth:PEPE": 0})
        self.assertEqual(result["tokens_usd"], 2000)
        self.assertTrue(any("фантомный" in n for n in result["notes"]))

    def test_foreign_token_sample_is_replaced_and_missing_token_recovered(self):
        own = [_tok("ETH", "eth", 1, 2000), _tok("USDC", "base", 10, 1, "0xusdc")]
        foreign = [_tok("WBTC", "eth", 1, 90000, "0xwbtc")]
        rabby = FakeRabby(tokens=[own, foreign, own])
        result = check(rabby, onchain={"eth:WBTC": 0})
        self.assertEqual(result["status"], "OK")
        self.assertEqual(result["tokens_usd"], 2010)
        self.assertEqual(rabby.calls["tokens"], 3)

    def test_token_unverifiable_onchain_is_accepted_only_from_two_samples(self):
        def failing(t, *_):
            raise verifier.OnchainCheckFailed("RPC down")
        rabby = FakeRabby(tokens=[[_tok("ETH", "eth", 1, 2000)], [_tok("ETH", "eth", 1, 2000)]])
        with patch.object(verifier, "RabbyClient", side_effect=rabby), \
                patch.object(verifier, "_chain_map", return_value=CHAINS), \
                patch.object(verifier, "_onchain_verify_token", side_effect=failing), \
                patch.object(verifier, "_appchain_sources", return_value={}):
            result = verifier.check_wallet(ADDRESS, ProxyRotator(PROXIES), with_positions=False)
        self.assertEqual(result["status"], "OK")
        self.assertEqual(result["tokens_usd"], 2000)

    def test_no_token_list_at_all_is_an_error(self):
        rabby = FakeRabby(tokens=[RuntimeError("HTTP 500")])
        result = check(rabby)
        self.assertEqual(result["status"], "ERROR")


class DefiVerificationTest(unittest.TestCase):
    def test_position_present_in_two_lists_is_counted(self):
        lists = [[_proto("aave", "eth", 50)]]
        rabby = FakeRabby(tokens=[[]], protocols=lists,
                          protocol={"aave": _proto("aave", "eth", 50)})
        result = check(rabby)
        self.assertEqual(result["status"], "OK")
        self.assertEqual(result["protocols_usd"], 50)

    def test_one_off_phantom_position_is_dropped(self):
        rabby = FakeRabby(tokens=[[]], protocols=[[_proto("kinetiq", "eth", 33000)], [], []])
        result = check(rabby)
        self.assertEqual(result["protocols_usd"], 0)
        self.assertEqual(result["status"], "OK")

    def test_sticky_foreign_list_is_rejected_as_a_whole(self):
        # Два одинаковых чужих списка подряд (Rabby «залип»): крупная позиция
        # в сети, где кошелёк не делал транзакций, и мелочь рядом.
        foreign = [_proto("nasdex", "arb", 2.0), _proto("deq", "base", 0.4)]
        honest = [_proto("uma", "eth", 0.3)]
        rabby = FakeRabby(tokens=[[]], protocols=[foreign, foreign, honest, honest])
        result = check(rabby, active={"arb": False})
        self.assertEqual([p["name"] for p in result["protocols_data"]], ["uma"])
        self.assertEqual(result["status"], "OK")

    def test_large_position_refuted_by_protocol_request(self):
        rabby = FakeRabby(tokens=[[]], protocols=[[_proto("aave", "eth", 900)]],
                          protocol={"aave": _proto("aave", "eth", 3)})
        result = check(rabby)
        self.assertEqual(result["protocols_usd"], 0)

    def test_native_app_source_failure_makes_balance_unverified(self):
        def broken(*_):
            raise RuntimeError("HTTP 502")
        apps = {"hyperliquid": lambda *_: {"total_usd": 7.0}, "polymarket": broken}
        rabby = FakeRabby(tokens=[[_tok("ETH", "eth", 1, 2000)]])
        result = check(rabby, apps=apps)
        self.assertEqual(result["status"], "UNVERIFIED")
        self.assertEqual(result["total_usd"], 2007)
        self.assertIn("Polymarket", result["error"])
        self.assertIn("Polymarket", evm._to_result(result).data["detail"])

    def test_collector_mode_skips_defi_and_apps(self):
        rabby = FakeRabby(tokens=[[_tok("ETH", "eth", 1, 2000)]])
        result = check(rabby, with_positions=False)
        self.assertEqual(rabby.calls["protocols"], 0)
        self.assertEqual(result["total_usd"], 2000)


class RabbyClientRetryTest(unittest.TestCase):
    def _resp(self, status, body=b"[]"):
        return Mock(status_code=status, content=body, headers={},
                    **{"json.return_value": {"data": []},
                       "raise_for_status.side_effect": None if status == 200 else RuntimeError(f"HTTP {status}")})

    def test_path_rate_limit_is_retried_on_same_proxy(self):
        limited = self._resp(429, b'{"message": "Path rate limit exceeded"}')
        with patch.object(rabby_client.http_pool, "get", side_effect=[limited, limited, self._resp(200)]) as get, \
                patch.object(rabby_client.time, "sleep"):
            self.assertEqual(rabby_client.RabbyClient("http://p:1").get_cache_token_list(ADDRESS), [])
        self.assertEqual(get.call_count, 3)

    def test_antibot_429_with_empty_body_is_not_retried(self):
        with patch.object(rabby_client.http_pool, "get", return_value=self._resp(429, b"")) as get:
            with self.assertRaisesRegex(RuntimeError, "429"):
                rabby_client.RabbyClient("http://p:1").get_cache_token_list(ADDRESS)
        self.assertEqual(get.call_count, 1)


class HttpPoolTest(unittest.TestCase):
    def test_tls_failure_does_not_block_destination(self):
        from curl_cffi.requests.exceptions import SSLError
        session = Mock(**{"request.side_effect": SSLError("TLS")})
        with patch.object(http_pool, "_new_session", return_value=session):
            with self.assertRaises(SSLError):
                http_pool.get("https://api.rabby.io/x", "http://p:1")
        self.assertIsNone(http_pool.blocked_destination("https://api.rabby.io/x", "http://p:1"))


class EvmProgressTest(unittest.IsolatedAsyncioTestCase):
    async def test_245_wallets_report_progress_before_first_wallet_finishes(self):
        _app = QApplication.instance() or QApplication([])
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
                    mock.call("Checking 245 EVM wallets with 6 distinct proxies (2 wallets at a time)…"),
                    mock.call("EVM wallets checked: 1/245"),
                ])
                release.set()
                rest = [result async for result in results]
            finally:
                release.set()
                await results.aclose()
        self.assertCountEqual([result.item for result in [first, *rest]], wallets)
        logger.info.assert_called_with("EVM wallets checked: 245/245")
        # Готовы вразнобой, но таблица и экспорт — в порядке файла кошельков.
        self.assertNotEqual([result.item for result in [first, *rest]], wallets)
        self.assertEqual([result.item for result in module.get_results()], wallets)
        table = ResultsTable()
        table.set_schema(module.column_schema())
        for result in [first, *rest]:
            table.add_row(result)
        self.assertEqual([table._table.item(row, 0).text() for row in range(245)], wallets)
        self.assertEqual([result.item for result in table.snapshot()], wallets)
