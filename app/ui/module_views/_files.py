"""Общие для панелей модулей сообщения о загрузке и сохранении файлов."""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QMessageBox, QWidget

from app.i18n import tr


def loaded_status(text_key: str, count: int, skipped: int) -> str:
    """«✓ 5 адресов загружено; пропущено строк: 2» — раньше строки пропадали молча."""
    if not count:
        return tr("no_suitable_lines").format(n=skipped)
    text = tr(text_key).format(n=count)
    return text + tr("lines_skipped_suffix").format(n=skipped) if skipped else text


def save_export(parent: QWidget, path: str, write: Callable[[], None]) -> None:
    """Сохраняет файл; если он занят (открыт в Excel) — говорит об этом."""
    try:
        write()
    except OSError:
        QMessageBox.warning(parent, tr("save_error_title"), tr("save_error_msg").format(path=path))
