from __future__ import annotations
import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import AsyncIterator

from PySide6.QtCore import QObject, Signal

from app.core.base_module import BaseModule
from app.core.models import RunContext, Result, ResultStatus, ColumnDef
from app.integrations.balance_verifier import MIN_VALUE_DISPLAY, check_wallet
from app.integrations.proxy_utils import ProxyRotator
from app.integrations.rabby_client import RabbyThrottle

# Защита от фантомных балансов (с 11.09.2026 Rabby отдаёт для части адресов
# чужие данные) — в app/integrations/balance_verifier.py: итог собирается
# только из проверенных компонентов, агрегат Rabby — лишь контроль, баланс
# принимается при согласии двух независимых выборок, иначе UNVERIFIED.

WALLET_CHECK_TIMEOUT_SEC = 32
MAX_WALLET_CONCURRENCY = 12

_STATUS = {
    "OK": ResultStatus.OK,
    "UNVERIFIED": ResultStatus.UNVERIFIED,
}


def _to_result(res: dict) -> Result:
    """dict из balance_verifier.check_wallet → строка таблицы."""
    address = res["address"]
    status = _STATUS.get(res.get("status", ""))
    if status is None:
        reason = res.get("error") or "EVM verification failed without a source response"
        return Result(item=address, status=ResultStatus.ERROR, data={"detail": reason}, error=reason)

    tokens_data = res["tokens_data"]
    protocols_data = res["protocols_data"]

    chain_usd: dict[str, float] = {}
    for row in tokens_data + protocols_data:
        if row.get("chain"):
            chain_usd[row["chain"]] = chain_usd.get(row["chain"], 0.0) + row["value"]
    chains = ", ".join(sorted(c for c, v in chain_usd.items() if v >= MIN_VALUE_DISPLAY))
    if chain_usd:
        best_chain = max(chain_usd, key=chain_usd.get)  # type: ignore[arg-type]
        top_chain_usd = f"{best_chain}: ${chain_usd[best_chain]:.0f}"
    else:
        top_chain_usd = ""

    return Result(
        item=address,
        status=status,
        data={
            "total_usd":      round(res["total_usd"], 2),
            "tokens_usd":     round(res["tokens_usd"], 2),
            "protocols_usd":  round(res["protocols_usd"], 2),
            "native_usd":     round(res["native_usd"], 2),
            "tokens":         len(tokens_data),
            "top_tokens":     ", ".join(f"{t['symbol']}(${t['value']:.2f})" for t in tokens_data[:3]),
            "active_chains":  chains,
            "chains":         chains,
            "top_chain_usd":  top_chain_usd,
            "skipped_sources": res.get("skipped_sources", {}),
            "detail": "; ".join(f"{name}: {reason}" for name, reason in
                                sorted(res.get("skipped_sources", {}).items())),
            "_detail":        {"tokens_data": tokens_data, "protocols_data": protocols_data},
        },
        error=res.get("error") or None,
    )


def _check_wallet_sync(
    address: str,
    rotator: ProxyRotator,
    stop_event: threading.Event,
    throttle: RabbyThrottle,
) -> Result:
    return _to_result(check_wallet(address, rotator, stop_event, timeout=WALLET_CHECK_TIMEOUT_SEC,
                                   allow_partial=True, rabby_throttle=throttle))


class _EvmSignals(QObject):
    # Создаётся в __init__ (main thread) — никогда не в run()!
    run_complete = Signal(list, dict)


class EvmBalanceCheckerModule(BaseModule):
    name = "EVM Balance"

    def column_schema(self) -> list[ColumnDef]:
        return [
            ColumnDef(key="item",           label="Address",      width=200),
            ColumnDef(key="status",         label="Status"),
            ColumnDef(key="total_usd",      label="Total $",      fmt="${:.2f}", sort_type="numeric"),
            ColumnDef(key="tokens_usd",     label="Tokens $",     fmt="${:.2f}", sort_type="numeric"),
            ColumnDef(key="protocols_usd",  label="DeFi $",       fmt="${:.2f}", sort_type="numeric"),
            ColumnDef(key="native_usd",     label="Native $",     fmt="${:.2f}", sort_type="numeric"),
            ColumnDef(key="top_tokens",     label="Top Tokens"),
            ColumnDef(key="active_chains",  label="Chains"),
            ColumnDef(key="top_chain_usd",  label="Top Chain"),
            ColumnDef(key="detail",         label="Skipped Sources", width=260),
        ]

    def __init__(self) -> None:
        from app.ui.module_views.evm_balance_view import EvmBalanceConfigWidget
        self._signals = _EvmSignals()
        self._results: list[Result] = []
        self._details: dict[str, dict] = {}
        self._widget = EvmBalanceConfigWidget()
        self._signals.run_complete.connect(self._widget.on_run_complete)
        self._stop_event = threading.Event()

    def get_config_widget(self):
        return self._widget

    def get_item_count(self) -> int:
        return len(self._widget.get_wallets())

    def get_results(self) -> list[Result]:
        return list(self._results)

    async def run(self, ctx: RunContext) -> AsyncIterator[Result]:
        self._results.clear()
        self._details.clear()
        self._stop_event.clear()

        wallets = self._widget.get_wallets()
        addresses: dict[str, list[str]] = {}
        for address in wallets:
            addresses.setdefault(address.lower(), []).append(address)
        proxies = self._widget.get_proxies()
        distinct_proxies = {proxy.to_url(): proxy for proxy in proxies}
        rotator = ProxyRotator(list(distinct_proxies.values()))
        throttle = RabbyThrottle()
        proxy_count = len(distinct_proxies)
        logger = ctx.extra.get("logger")

        concurrency = max(1, min(int(ctx.concurrency or 16), MAX_WALLET_CONCURRENCY, len(addresses)))
        # Две независимые выборки на кошелёк.
        if proxy_count:
            concurrency = min(concurrency, max(1, proxy_count // 2))
        if logger:
            logger.info(f"Checking {len(wallets)} EVM wallets with {proxy_count} distinct proxies "
                        f"({concurrency} wallets at a time)…")
            if len(addresses) != len(wallets):
                logger.info(f"Checking {len(addresses)} unique addresses; duplicate rows share the same result.")
        semaphore = asyncio.Semaphore(concurrency)
        loop = asyncio.get_running_loop()
        executor = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="evm-wallet")

        async def _check(addr: str) -> Result:
            async with semaphore:
                if self._stop_event.is_set():
                    return _to_result({"address": addr, "error": "Stopped"})
                return await loop.run_in_executor(
                    executor, _check_wallet_sync, addr, rotator, self._stop_event, throttle
                )

        tasks = [asyncio.create_task(_check(group[0])) for group in addresses.values()]
        try:
            for fut in asyncio.as_completed(tasks):
                if self._stop_event.is_set():
                    fut.close()  # as_completed yields coroutines; close unawaited one
                    break
                result = await fut
                if self._stop_event.is_set():
                    break
                detail = result.data.pop("_detail", {})
                for address in addresses[result.item.lower()]:
                    row = replace(result, item=address, data=result.data.copy())
                    self._results.append(row)
                    self._details[address] = detail
                    completed = len(self._results)
                    if logger and (completed == 1 or completed % 10 == 0 or completed == len(wallets)):
                        logger.info(f"EVM wallets checked: {completed}/{len(wallets)}")
                    yield row
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            executor.shutdown(wait=False, cancel_futures=True)
            self._signals.run_complete.emit(list(self._results), dict(self._details))

    async def stop(self) -> None:
        self._stop_event.set()
