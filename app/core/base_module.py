from __future__ import annotations
from abc import ABC, abstractmethod
from typing import AsyncIterator, TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget
    from .models import RunContext, Result, ColumnDef


class BaseModule(ABC):
    """Базовый интерфейс для всех модулей FarmerPro."""

    name: str  # Отображаемое имя в боковом меню

    # True — строка со статусом error означает сбой (прогон «завершён с
    # ошибками»). False — это обычный итог проверки (мёртвый прокси и т.п.).
    item_errors_are_failures: bool = True

    # True — модуль отправляет деньги: закрытие окна дожидается конца перевода,
    # и пользователя об этом предупреждают отдельно.
    moves_funds: bool = False

    @abstractmethod
    def get_config_widget(self) -> "QWidget | None":
        """
        Возвращает Qt-виджет настроек этого модуля.
        Возвращает None если у модуля нет настроек.
        """

    @abstractmethod
    def run(self, ctx: "RunContext") -> "AsyncIterator[Result]":
        """
        Возвращает async-генератор результатов.
        TaskRunner итерирует: async for result in module.run(ctx).
        """

    @abstractmethod
    async def stop(self) -> None:
        """
        Устанавливает внутренний флаг отмены.
        """

    def get_item_count(self) -> int:
        """Возвращает общее количество элементов для обработки. 0 = неизвестно."""
        return 0

    def column_schema(self) -> "list[ColumnDef]":
        """
        Defines which columns the ResultsTable should display, their order,
        labels, formatting, and sort type.  Return an empty list to fall back
        to the legacy auto-derive behaviour (all result.data keys).
        """
        return []
