from __future__ import annotations
import asyncio
import threading
from typing import AsyncIterator

import httpx

from app.core.base_module import BaseModule
from app.core.models import RunContext, Result, ResultStatus, ProxyConfig, ColumnDef
from app.core.task_results import STOPPED_ERROR, completed_results
from app.integrations.pixelscan_client import check_quality

# Одновременных проверок. Без батчей: новый прокси стартует, как только
# освободилось место, а не когда закончится самый медленный в пачке.
CONCURRENCY = 100


async def _check_proxy_async(proxy: ProxyConfig, stop_event: threading.Event) -> Result:
    proxy_type = proxy.protocol.upper()
    if stop_event.is_set():
        detail = STOPPED_ERROR
    else:
        try:
            data = await check_quality(proxy)
        except httpx.ProxyError as e:
            status_code = str(e).partition(" ")[0]
            if status_code == "407":
                detail = "Proxy authentication required (HTTP 407)"
            elif len(status_code) == 3 and status_code.isascii() and status_code.isdecimal():
                detail = f"Proxy rejected the connection (HTTP {status_code})"
            else:
                detail = "Proxy connection rejected"
        except (TimeoutError, asyncio.TimeoutError, httpx.TimeoutException):
            detail = "Connection timed out"
        except Exception as e:
            detail = type(e).__name__
        else:
            data["proxy_type"] = proxy_type
            return Result(item=proxy.to_url(), status=ResultStatus.OK, data=data)
    return Result(
        item=proxy.to_url(), status=ResultStatus.ERROR,
        data={"proxy_type": proxy_type, "detail": detail}, error=detail,
    )


class ProxyCheckerModule(BaseModule):
    name = "Proxy Check"
    # Мёртвый прокси — результат проверки, а не сбой прогона.
    item_errors_are_failures = False

    def column_schema(self) -> list[ColumnDef]:
        return [
            ColumnDef(key="item",        label="Proxy",       width=220),
            ColumnDef(key="status",      label="Status"),
            ColumnDef(key="proxy_type",  label="Type"),
            ColumnDef(key="quality",     label="Quality"),
            ColumnDef(key="latency_ms",  label="Latency",     fmt="{} ms", sort_type="numeric"),
            ColumnDef(key="detail",      label="Details",    width=260),
        ]

    def __init__(self) -> None:
        from app.ui.module_views.proxy_checker_view import ProxyCheckerConfigWidget
        self._widget = ProxyCheckerConfigWidget()
        self._stop_event = threading.Event()

    def get_config_widget(self):
        return self._widget

    async def run(self, ctx: RunContext) -> AsyncIterator[Result]:
        self._stop_event.clear()
        proxies = self._widget.get_proxies()
        logger = ctx.extra.get("logger")
        total = len(proxies)

        if logger:
            logger.info(f"Checking {total} proxies ({min(CONCURRENCY, total)} at a time)…")

        semaphore = asyncio.Semaphore(CONCURRENCY)

        async def _limited(idx: int, proxy: ProxyConfig) -> Result:
            async with semaphore:
                result = await _check_proxy_async(proxy, self._stop_event)
                result.order = idx
                return result

        tasks = [asyncio.create_task(_limited(i, p)) for i, p in enumerate(proxies)]
        alive = 0
        # Результаты — по мере готовности: таблица и прогресс не ждут медленных.
        async for result in completed_results(tasks, self._stop_event):
            alive += result.status == ResultStatus.OK
            yield result
        if logger and not self._stop_event.is_set():
            logger.info(f"Done: {alive} alive, {total - alive} dead")

    async def stop(self) -> None:
        self._stop_event.set()

    def get_item_count(self) -> int:
        return len(self._widget.get_proxies())
