from __future__ import annotations
import asyncio
import threading
from typing import AsyncIterator

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QWidget

from app.core.base_module import BaseModule
from app.core.models import RunContext, Result, ResultStatus, ColumnDef
from app.core.task_results import STOPPED_ERROR, completed_results
from app.integrations.proxy_utils import ProxyRotator
from app.integrations.twitter_client import (
    TwitterClient,
    TwitterTokenStatus,
)

RETRY_ATTEMPTS = 3
# Прокси, отвергший подключение (407) или не ответивший, на это время
# исключается из ротации — следующие токены его не ждут.
DEAD_PROXY_COOLDOWN_SEC = 300


def _error_result(token: str, error: str) -> Result:
    return Result(
        item=token,
        status=ResultStatus.ERROR,
        error=error,
        data={"username": None, "account_status": "error", "detail": error},
    )


def _check_token_sync(
    token: str,
    rotator: ProxyRotator,
    stop_event: threading.Event,
) -> Result:
    """Module-level sync function for run_in_executor. Checks one auth_token."""
    last_error: str = "Unknown error"

    for _ in range(RETRY_ATTEMPTS):
        if stop_event.is_set():
            return _error_result(token, STOPPED_ERROR)

        proxy = rotator.next()
        if proxy is None:
            return _error_result(token, "No proxies available")

        try:
            r = TwitterClient(proxy.to_url()).check_token(token)

            if r.proxy_dead:
                # Сбой прокси/сети (не ответ Twitter) — убираем IP и пробуем другой.
                rotator.cooldown(proxy.to_url(), DEAD_PROXY_COOLDOWN_SEC)
                last_error = f"proxy error: {r.detail}"
                continue

            if r.status == TwitterTokenStatus.OK:
                return Result(
                    item=token,
                    status=ResultStatus.OK,
                    data={"username": r.username, "account_status": "ok"},
                )

            if r.status in (
                TwitterTokenStatus.INVALID,
                TwitterTokenStatus.SUSPENDED,
                TwitterTokenStatus.LOCKED,
            ):
                # Definitive answer — do not retry
                return Result(
                    item=token,
                    status=ResultStatus.SKIP,
                    error=r.status.value,
                    data={"username": None, "account_status": r.status.value},
                )

            last_error = r.detail or "API error"
        except Exception as e:
            last_error = str(e)

    return _error_result(token, last_error)


class _TwitterSignals(QObject):
    # Created in __init__ (main thread) for correct Qt thread affinity
    run_complete = Signal(list)  # list[Result]


class TwitterCheckerModule(BaseModule):
    name = "Twitter Checker"

    def column_schema(self) -> list[ColumnDef]:
        return [
            ColumnDef(key="item",            label="Token",    width=200),
            ColumnDef(key="account_status",  label="Status"),
            ColumnDef(key="username",        label="Username"),
            ColumnDef(key="detail",          label="Note",     width=240, align="left", optional=True),
        ]

    def __init__(self) -> None:
        from app.ui.module_views.twitter_checker_view import TwitterCheckerConfigWidget
        self._signals = _TwitterSignals()
        self._results: list[Result] = []
        self._widget = TwitterCheckerConfigWidget()
        self._signals.run_complete.connect(self._widget.on_run_complete)
        self._stop_event = threading.Event()

    def get_config_widget(self) -> QWidget:
        return self._widget

    def get_item_count(self) -> int:
        return len(self._widget.get_tokens())

    async def run(self, ctx: RunContext) -> AsyncIterator[Result]:
        self._results.clear()
        self._stop_event.clear()

        tokens = self._widget.get_tokens()
        proxies = self._widget.get_proxies()
        rotator = ProxyRotator(proxies)
        semaphore = asyncio.Semaphore(ctx.concurrency)
        loop = asyncio.get_running_loop()

        async def _indexed_check(idx: int, token: str) -> Result:
            async with semaphore:
                result = await loop.run_in_executor(
                    None, _check_token_sync, token, rotator, self._stop_event
                )
                result.order = idx
                return result

        tasks = [asyncio.create_task(_indexed_check(i, t)) for i, t in enumerate(tokens)]
        try:
            async for result in completed_results(tasks, self._stop_event):
                self._results.append(result)
                yield result
        finally:
            self._results.sort(key=lambda r: r.order or 0)   # экспорт — в порядке файла
            self._signals.run_complete.emit(list(self._results))

    async def stop(self) -> None:
        self._stop_event.set()
