from __future__ import annotations

import asyncio
import re
import threading
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, Signal

from app.core.base_module import BaseModule
from app.core.models import ColumnDef, Result, ResultStatus, RunContext
from app.integrations.balance_verifier import MIN_VALUE_DISPLAY, check_wallet
from app.integrations.proxy_utils import ProxyRotator

# Защита от фантомных балансов (с 11.09.2026 Rabby отдаёт для части адресов
# чужие данные) — в app/integrations/balance_verifier.py: итог собирается
# только из проверенных компонентов (токены — с подтверждением в сети, DeFi —
# перекрёстно, app-chain — нативными API).

WALLET_CHECK_TIMEOUT_SEC = 90
# Кошелёк со статусом UNVERIFIED/ERROR перепроверяется в конце прогона: сбой
# Rabby или RPC обычно проходит за десятки секунд.
RECHECK_DELAY_SEC = 20
# Кошельков одновременно на один прокси. Rabby режет путь cache_token_list
# глобально, поэтому больше параллельности ≠ быстрее (замер 20.12.2026).
WALLETS_PER_PROXY = 0.4
MAX_CONCURRENCY = 40


def default_concurrency(proxy_count: int) -> int:
    return max(1, min(MAX_CONCURRENCY, int(proxy_count * WALLETS_PER_PROXY)))


def _view_address(row: dict) -> str:
    address = row["item"]
    return f"{address[:8]}…{address[-6:]}" if len(address) > 16 else address


def _view_defi(row: dict) -> str:
    """Прочерк вместо $0.00: ненулевой DeFi сразу заметен."""
    value = row["protocols_usd"]
    return f"${value:.2f}" if value else "–"


def _view_top_tokens(row: dict) -> str:
    """«USDT($72.10), ETH($3.85)» → «USDT $72.10 · ETH $3.85», без нулевых."""
    tokens = re.findall(r"(.+?)\(\$([\d.]+)\)(?:, |$)", row["top_tokens"])
    return "  ·  ".join(f"{symbol} ${value}" for symbol, value in tokens if float(value)) or "–"


def _view_chains(row: dict) -> str:
    """Сначала сеть, где больше всего денег, затем ещё две и «+N»."""
    chains = row["active_chains"].split(", ")
    top = row.get("top_chain_usd", "").partition(":")[0]
    chains.sort(key=lambda chain: chain != top)
    rest = len(chains) - 3
    return ", ".join(chains[:3]) + (f"  +{rest}" if rest > 0 else "")


_STATUS = {
    "OK": ResultStatus.OK,
    "UNVERIFIED": ResultStatus.UNVERIFIED,
}


def _to_result(res: dict) -> Result:
    """dict из balance_verifier.check_wallet → строка таблицы."""
    address = res["address"]
    status = _STATUS.get(res.get("status", ""))
    if status is None:
        error = res.get("error") or "Unknown error"
        return Result(item=address, status=ResultStatus.ERROR, data={"detail": error}, error=error)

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
            "detail":         res.get("error") or "",
            "_detail":        {"tokens_data": tokens_data, "protocols_data": protocols_data},
        },
        error=res.get("error") or None,
    )


def _check_wallet_sync(
    address: str,
    rotator: ProxyRotator,
    stop_event: threading.Event,
) -> Result:
    return _to_result(check_wallet(address, rotator, stop_event, timeout=WALLET_CHECK_TIMEOUT_SEC))


class _EvmSignals(QObject):
    # Создаётся в __init__ (main thread) — никогда не в run()!
    run_complete = Signal(list, dict)


class EvmBalanceCheckerModule(BaseModule):
    name = "EVM Balance"

    def column_schema(self) -> list[ColumnDef]:
        return [
            ColumnDef(key="item",           label="Address",      width=145, view=_view_address),
            ColumnDef(key="status",         label="Status",       width=95),
            ColumnDef(key="total_usd",      label="Total",        width=90, fmt="${:.2f}", sort_type="numeric",
                      align="right"),
            ColumnDef(key="protocols_usd",  label="DeFi",         width=80, fmt="${:.2f}", sort_type="numeric",
                      align="right", view=_view_defi),
            ColumnDef(key="top_tokens",     label="Top Tokens",   align="left", view=_view_top_tokens),
            ColumnDef(key="active_chains",  label="Chains",       width=175, align="left", view=_view_chains),
            ColumnDef(key="detail",         label="Note",         width=240, align="left", optional=True),
            # Только в экспорте: в таблице повторяли Total, токены и сети.
            ColumnDef(key="tokens_usd",     label="Tokens $",     visible=False),
            ColumnDef(key="native_usd",     label="Native $",     visible=False),
            ColumnDef(key="top_chain_usd",  label="Top Chain",    visible=False),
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
        proxies = self._widget.get_proxies()
        distinct_proxies = {proxy.to_url(): proxy for proxy in proxies}
        rotator = ProxyRotator(list(distinct_proxies.values()))
        proxy_count = len(distinct_proxies)
        logger = ctx.extra.get("logger")

        concurrency = max(1, min(int(ctx.concurrency or 16), len(wallets) or 1, default_concurrency(proxy_count)))
        if logger:
            logger.info(f"Checking {len(wallets)} EVM wallets with {proxy_count} distinct proxies "
                        f"({concurrency} wallets at a time)…")
        semaphore = asyncio.Semaphore(concurrency)
        loop = asyncio.get_running_loop()
        executor = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="evm-wallet")
        stop = self._stop_event

        async def _check(order: int, addr: str) -> Result:
            result = Result(item=addr, status=ResultStatus.ERROR, error="Stopped")
            for attempt in range(2):
                if attempt:
                    # Пауза вне семафора: слот занимают другие кошельки.
                    for _ in range(RECHECK_DELAY_SEC * 2):
                        if stop.is_set():
                            return result
                        await asyncio.sleep(0.5)
                async with semaphore:
                    if stop.is_set():
                        return result
                    result = await loop.run_in_executor(executor, _check_wallet_sync, addr, rotator, stop)
                    result.order = order
                if result.status == ResultStatus.OK or rotator.is_empty():
                    break
            return result

        tasks = [asyncio.create_task(_check(i, addr)) for i, addr in enumerate(wallets)]
        try:
            for fut in asyncio.as_completed(tasks):
                if stop.is_set():
                    break
                result = await fut
                if stop.is_set():
                    break
                detail = result.data.pop("_detail", {})
                self._results.append(result)
                self._details[result.item] = detail
                completed = len(self._results)
                if logger and (completed == 1 or completed % 10 == 0 or completed == len(wallets)):
                    logger.info(f"EVM wallets checked: {completed}/{len(wallets)}")
                yield result
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            executor.shutdown(wait=False, cancel_futures=True)
            # Экспорт — в порядке файла кошельков, а не в порядке готовности.
            self._results.sort(key=lambda r: r.order or 0)
            self._signals.run_complete.emit(list(self._results), dict(self._details))

    async def stop(self) -> None:
        self._stop_event.set()
