import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from app.core.models import ProxyConfig, ResultStatus, RunContext
from app.integrations.http_pool import ProxyDead
from app.integrations.proxy_utils import ProxyRotator
from app.modules.evm_balance_checker import EvmBalanceCheckerModule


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
        app = QApplication.instance() or QApplication([])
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

        with patch("app.integrations.balance_verifier._fetch_snapshot",
                   side_effect=ProxyDead(proxy.to_url(), "Proxy authentication rejected (407)")) as fetch:
            (result,) = asyncio.run(asyncio.wait_for(run(), timeout=5))

        self.assertEqual(result.item, address)
        self.assertEqual(result.status, ResultStatus.ERROR)
        self.assertIn("407", result.error)
        self.assertLessEqual(fetch.call_count, 2)
