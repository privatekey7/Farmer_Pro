"""Выдача результатов параллельных проверок по мере готовности."""
from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator

from app.core.models import Result

# Ошибка строки, до которой очередь не дошла из-за Stop.
STOPPED_ERROR = "Stopped"


async def completed_results(
    tasks: list[asyncio.Task[Result]], stop_event: threading.Event,
) -> AsyncIterator[Result]:
    """Результаты в порядке готовности; место в таблице задаёт Result.order.

    Порядок файла раньше держал буфер: всё, что проверено после одного медленного
    элемента, ждало его и пропадало при Stop. После Stop отдаётся всё, что успело
    завершиться, незаконченные задачи отменяются.
    """
    seen: set[int | None] = set()
    try:
        for future in asyncio.as_completed(tasks):
            if stop_event.is_set():
                future.close()  # корутина as_completed, которую уже не будут ждать
                break
            result = await future
            seen.add(result.order)
            if not (stop_event.is_set() and result.error == STOPPED_ERROR):
                yield result
        for task in tasks:
            if task.done() and not task.cancelled() and task.exception() is None:
                result = task.result()
                if result.order not in seen and result.error != STOPPED_ERROR:
                    yield result
    finally:
        for task in tasks:
            task.cancel()
