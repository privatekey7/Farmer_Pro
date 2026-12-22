"""Сборщик: повторная отправка, выбор сетей для бриджа, статус после Stop."""
import asyncio
import dataclasses
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, patch

from PySide6.QtWidgets import QApplication

from app.core.models import ProxyConfig, ResultStatus, RunContext
from app.integrations import onchain
from app.integrations.lifi_client import LiFiClient
from app.integrations.relay_client import RelayClient
from app.modules import token_collector as collector
from app.modules.token_collector import _bridge_logic as bridge_logic
from app.modules.token_collector import _signer as signer

KEY = "0x" + "11" * 32          # тестовый ключ, не настоящий
ADDRESS = signer.derive_address(KEY, "private_key")[0]
EXCHANGE = "0x" + "b" * 40
BASE, OP, ARB = 8453, 10, 42161


class ResendTest(unittest.TestCase):
    def send(self, errors, found_here=None, found_elsewhere=None):
        """errors — ответы ноды на отправку по порядку (None = принято)."""
        w3 = MagicMock()
        w3.eth.get_transaction_count.return_value = 7
        w3.eth.get_block.return_value = {}
        w3.eth.account = signer.Account
        w3.eth.send_raw_transaction.side_effect = [
            RuntimeError(e) if e else bytes([1]) * 32 for e in errors]
        w3.eth.get_transaction.side_effect = found_here or RuntimeError("not found")
        tx = {"to": EXCHANGE, "value": 1, "gas": 21000, "gasPrice": 1, "chainId": BASE}
        with patch.object(onchain, "call", side_effect=found_elsewhere or [None] * 9), \
                patch.object(signer.time, "sleep"), \
                patch.object(signer, "_wait_receipt", return_value=SimpleNamespace(status=1)):
            signer.sign_and_send(w3, tx, KEY, ADDRESS, keep_fees=True)
        return w3.eth.send_raw_transaction.call_count

    def test_accepted_tx_is_not_sent_twice(self):
        self.assertEqual(self.send(["nonce too low", None], found_here=[{"hash": "x"}]), 1)

    def test_lagging_node_is_asked_again_before_resending(self):
        self.assertEqual(self.send(["nonce too low", None], found_elsewhere=[None, None, {"hash": "x"}]), 1)

    def test_already_known_means_accepted(self):
        self.assertEqual(self.send(["already known", None]), 1)

    def test_really_stale_nonce_is_retried(self):
        self.assertEqual(self.send(["nonce too low", None]), 2)


class CollectorRunTest(unittest.TestCase):
    def run_wallet(self, *, chains, to_exchange, stop_on=None, bridge_status="COMPLETED", exchange_tx="0xexchange"):
        """Прогон одного кошелька с целевыми сетями Base и OP, кошельку выпала Base.

        bridge_status — один на все сети или {id сети: статус либо исключение}."""
        _app = QApplication.instance() or QApplication([])
        module = collector.CollectorModule()
        widget = module.get_config_widget()
        settings = dataclasses.replace(
            widget.get_settings(), target_chains=["base", "op"], send_to_exchange=to_exchange,
            delay_min=0, delay_max=0)

        async def swap(**_):
            if stop_on == "swap":
                module._stop_event.set()
            return {"address": ADDRESS, "private_key": KEY, "chains_processed": chains, "tokens_swapped": 1,
                    "swaps_attempted": 1, "ops": [{"type": "swap", "usd": 5.0, "tx": "0xswap", "status": "CONFIRMED"}]}

        async def bridge(**kwargs):
            if stop_on == "bridge":
                module._stop_event.set()
            status = bridge_status
            if isinstance(status, dict):
                status = status.get(kwargs["src_chain_id"], "COMPLETED")
            if isinstance(status, Exception):
                raise status
            return ("0xbridge", status, BASE, 1.0) if status == "COMPLETED" else (None, status, BASE, 0.0)

        lifi = Mock()
        lifi.get_chains.return_value = [{"id": i, "name": str(i)} for i in (BASE, OP, ARB)]
        lifi.get_tools.return_value = {}
        lifi.get_gas_prices.return_value = {}
        bridge_mock, exchange_mock = AsyncMock(side_effect=bridge), AsyncMock(return_value=exchange_tx)
        if isinstance(exchange_tx, Exception):
            exchange_mock.side_effect = exchange_tx

        async def collect():
            ctx = RunContext(items=[], proxies=[], rpc_urls=[], concurrency=1)
            return [r async for r in module.run(ctx)]

        with patch.multiple(widget, get_wallets=lambda: [{"raw": KEY, "type": "private_key"}],
                            get_proxies=lambda: [ProxyConfig("proxy.example", 8080)],
                            get_subaccounts=lambda: [EXCHANGE], get_settings=lambda: settings), \
                patch.multiple(collector, LiFiClient=Mock(return_value=lifi), RelayClient=Mock(),
                               RpcResolver=Mock(), is_proxy_alive=lambda _url: True,
                               fetch_chainlist_rpcs=lambda: {}, fetch_and_swap=swap,
                               bridge_native=bridge_mock, send_to_exchange=exchange_mock), \
                patch.object(collector.random, "choice", return_value=BASE):
            result, = asyncio.run(collect())
        return result, [c.kwargs["src_chain_id"] for c in bridge_mock.call_args_list], exchange_mock.call_count

    def test_other_target_chains_are_bridged_when_sending_to_exchange(self):
        result, bridged, sent = self.run_wallet(chains="base, op, arb", to_exchange=True)
        self.assertEqual((bridged, sent, result.status), ([OP, ARB], 1, ResultStatus.OK))

    def test_target_chains_are_left_alone_without_exchange(self):
        result, bridged, sent = self.run_wallet(chains="base, op, arb", to_exchange=False)
        self.assertEqual((bridged, sent, result.status), ([ARB], 0, ResultStatus.OK))

    def test_stop_before_exchange_is_an_error(self):
        result, _bridged, sent = self.run_wallet(chains="base, arb", to_exchange=True, stop_on="bridge")
        self.assertEqual((sent, result.status), (0, ResultStatus.ERROR))
        self.assertIn("rerun", result.error)

    def test_stop_with_nothing_to_bridge_is_an_error(self):
        result, _bridged, sent = self.run_wallet(chains="base", to_exchange=True, stop_on="swap")
        self.assertEqual((sent, result.status), (0, ResultStatus.ERROR))

    def test_stop_keeps_the_original_failure_reason(self):
        self.assertEqual(
            collector._stopped_status(ResultStatus.ERROR, "bridge failed")[1],
            "bridge failed; stopped before exchange transfer — rerun")

    def test_stop_without_exchange_is_not_an_error(self):
        result, _bridged, _sent = self.run_wallet(chains="base, arb", to_exchange=False, stop_on="bridge")
        self.assertEqual(result.status, ResultStatus.OK)

    def test_failed_bridge_does_not_stop_other_chains_and_exchange(self):
        result, bridged, sent = self.run_wallet(
            chains="base, op, arb", to_exchange=True, bridge_status={OP: ConnectionError("403 Client Error")})
        self.assertEqual((bridged, sent, result.status), ([OP, ARB], 1, ResultStatus.OK))
        self.assertIn("op: bridge error", result.data["detail"])
        self.assertEqual([op["type"] for op in result.data["_detail_ops"]], ["swap", "bridge"])

    def test_unknown_send_outcome_holds_the_exchange_transfer(self):
        result, bridged, sent = self.run_wallet(
            chains="base, op, arb", to_exchange=True, bridge_status={OP: "UNKNOWN"})
        self.assertEqual((bridged, sent, result.status), ([OP, ARB], 0, ResultStatus.ERROR))

    def test_crash_keeps_sent_transactions_and_hides_the_key(self):
        result, _bridged, _sent = self.run_wallet(
            chains="base, arb", to_exchange=True, exchange_tx=RuntimeError("boom"))
        self.assertEqual((result.status, result.error), (ResultStatus.ERROR, "boom"))
        self.assertEqual([op["type"] for op in result.data["_detail_ops"]], ["swap", "bridge"])
        self.assertEqual((result.data["swaps_summary"], result.data["bridge_summary"]), ("1/1", "1/1"))
        self.assertNotIn(KEY, repr(result.data))

    def test_bridge_in_flight_is_an_error_when_sending_to_exchange(self):
        for status in ("TIMEOUT", "SENT"):
            with self.subTest(status=status):
                result, _bridged, sent = self.run_wallet(
                    chains="base, arb", to_exchange=True, bridge_status=status)
                self.assertEqual((sent, result.status), (0, ResultStatus.ERROR))
                self.assertIn("in flight from arb, rerun later", result.data["detail"])
                self.assertEqual(result.data["exchange_usd"], 0)

    def test_nothing_sent_to_exchange_is_not_ok(self):
        result, _bridged, _sent = self.run_wallet(chains="base", to_exchange=True, exchange_tx=None)
        self.assertEqual(result.status, ResultStatus.ERROR)
        self.assertIn("nothing sent to the exchange", result.data["detail"])

    def test_late_bridge_is_explained_without_exchange(self):
        result, _bridged, _sent = self.run_wallet(chains="base, arb", to_exchange=False, bridge_status="TIMEOUT")
        self.assertEqual((result.status, result.data["detail"]), (ResultStatus.OK, "arb: bridge has not arrived yet"))
        self.assertNotIn("exchange_usd", result.data)

    def test_skipped_chain_has_a_reason(self):
        for status, reason in (("NO_QUOTE", "arb: no bridge quote"), ("NO_RPC", "arb: network node unavailable"),
                               ("BELOW_MIN", "")):
            with self.subTest(status=status):
                result, _bridged, _sent = self.run_wallet(chains="base, arb", to_exchange=True, bridge_status=status)
                self.assertEqual((result.status, result.data["detail"]), (ResultStatus.OK, reason))


class BridgeSendTest(unittest.TestCase):
    """bridge_native / refuel_chain на подставных провайдерах и нодах."""

    TX = {"to": EXCHANGE, "value": "1", "gasLimit": "21000", "maxFeePerGas": "1", "maxPriorityFeePerGas": "1",
          "chainId": BASE}

    def setUp(self):
        self.src, self.tgt, self.tgt2 = MagicMock(), MagicMock(), MagicMock()
        self.src.eth.get_balance.return_value = 10**18
        self.src.eth.get_block.return_value = {"baseFeePerGas": 1}
        self.src.eth.max_priority_fee = 1
        self.src.eth.gas_price = 1
        self.resolver = Mock()
        self.resolver.get_web3.side_effect = lambda chain: self.src if chain == ARB else self.tgt
        self.resolver.rotate.return_value = self.tgt2
        self.relay = Mock()
        self.relay.get_quote.return_value = {
            "steps": [{"items": [{"data": self.TX}]}], "fees": {"gas": {"amount": "1"}},
            "details": {"currencyOut": {"amount": str(10**17), "minimumAmount": str(10**17)}}}

    def call(self, coro_fn, send, ops=None, **extra):
        async def run():
            with patch.object(signer, "sign_and_send", send), patch.object(bridge_logic.asyncio, "sleep", AsyncMock()):
                return await coro_fn(
                    address=ADDRESS, private_key=KEY, relay_client=self.relay, relay_native_by_id={},
                    rpc_resolver=self.resolver, tgt_chain_id=BASE, stop_event=threading.Event(), ops=ops, **extra)
        return asyncio.run(run())

    def bridge(self, send):
        return self.call(
            bridge_logic.bridge_native, send, lifi_client=Mock(), settings=SimpleNamespace(min_bridge_usd=0, slippage=0.03),
            lifi_chain_ids=set(), relay_chain_ids={ARB, BASE}, native_token_by_id={}, src_chain_id=ARB, gas_prices={})

    def refuel(self, send, ops=None):
        return self.call(bridge_logic.refuel_chain, send, ops, donor_chain_id=ARB, refuel_amount_wei=10**16,
                         min_required_out_wei=1, max_refuel_amount_wei=10**16)

    def test_bridge_is_not_sent_when_target_balance_is_unknown(self):
        self.tgt.eth.get_balance.side_effect = self.tgt2.eth.get_balance.side_effect = ConnectionError("down")
        send = Mock(return_value=("0xtx", SimpleNamespace(status=1)))
        self.assertEqual(self.bridge(send)[:2], (None, "NO_RPC"))
        self.assertFalse(self.refuel(send))
        send.assert_not_called()

    def test_target_balance_is_read_from_another_node(self):
        self.tgt.eth.get_balance.side_effect = ConnectionError("down")
        old_money = 5 * 10**18
        # до бриджа, старые деньги без бриджа (ещё не пришёл), пришёл
        self.tgt2.eth.get_balance.side_effect = [old_money, old_money, old_money + 10**17]
        self.resolver.get_web3.side_effect = lambda chain: (
            self.src if chain == ARB else self.tgt2 if self.resolver.rotate.called else self.tgt)
        result = self.bridge(Mock(return_value=("0xtx", SimpleNamespace(status=1))))
        self.assertEqual(result[:2], ("0xtx", "COMPLETED"))
        self.assertEqual(self.tgt2.eth.get_balance.call_count, 3)

    def test_error_while_sending_is_an_unknown_outcome(self):
        self.tgt.eth.get_balance.return_value = 0
        self.assertEqual(self.bridge(Mock(side_effect=RuntimeError("403 Client Error")))[:2], (None, "UNKNOWN"))

    def test_node_refusal_is_not_an_unknown_outcome(self):
        self.tgt.eth.get_balance.return_value = 0
        self.assertEqual(self.bridge(Mock(side_effect=signer.InsufficientFundsError("no gas")))[1], "NODE_REJECTED")

    def test_unknown_or_late_refuel_blocks_the_second_donor(self):
        self.tgt.eth.get_balance.return_value = 0
        for send in (Mock(side_effect=RuntimeError("403")), Mock(return_value=("0xtx", None))):
            ops = []
            self.assertFalse(self.refuel(send, ops))
            self.assertTrue(collector._refuel_in_flight(ops))


class AppFeeTest(unittest.TestCase):
    def test_readme_states_the_fee_that_is_charged(self):
        relay = RelayClient()
        with patch.object(relay, "_post") as post:
            relay.get_quote(BASE, OP, "0x0", "0x0", "1", ADDRESS)
        fee, = post.call_args.args[1]["appFees"]
        self.assertEqual((LiFiClient.FEE * 100, int(fee["fee"]) / 100), (0.5, 0.5))
        readme = (Path(__file__).parent / "README.md").read_text(encoding="utf-8")
        self.assertIn("**0.5%**", readme)
        self.assertIn("**0,5%**", readme)


class WalletSecretTest(unittest.TestCase):
    def test_broken_seed_phrase_is_not_in_the_error(self):
        for phrase in ("abandon " * 11 + "zebra", "abandon " * 11 + "qqqq"):
            with self.assertRaises(ValueError) as caught:
                signer.derive_address(phrase.strip(), "mnemonic")
            self.assertNotIn("abandon", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
