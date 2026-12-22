"""Сборщик: повторная отправка, выбор сетей для бриджа, статус после Stop."""
import asyncio
import dataclasses
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, patch

from PySide6.QtWidgets import QApplication

from app.core.models import ProxyConfig, ResultStatus, RunContext
from app.integrations import onchain
from app.modules import token_collector as collector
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
    def run_wallet(self, *, chains, to_exchange, stop_on=None, bridge_status="COMPLETED"):
        """Прогон одного кошелька с целевыми сетями Base и OP, кошельку выпала Base."""
        _app = QApplication.instance() or QApplication([])
        module = collector.CollectorModule()
        widget = module.get_config_widget()
        settings = dataclasses.replace(
            widget.get_settings(), target_chains=["base", "op"], send_to_exchange=to_exchange,
            delay_min=0, delay_max=0)

        async def swap(**_):
            if stop_on == "swap":
                module._stop_event.set()
            return {"address": ADDRESS, "private_key": KEY, "chains_processed": chains, "tokens_swapped": 1}

        async def bridge(**_):
            if stop_on == "bridge":
                module._stop_event.set()
            return "0xbridge", bridge_status, BASE, 1.0

        lifi = Mock()
        lifi.get_chains.return_value = [{"id": i, "name": str(i)} for i in (BASE, OP, ARB)]
        lifi.get_tools.return_value = {}
        lifi.get_gas_prices.return_value = {}
        bridge_mock, exchange_mock = AsyncMock(side_effect=bridge), AsyncMock(return_value="0xexchange")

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


if __name__ == "__main__":
    unittest.main()
