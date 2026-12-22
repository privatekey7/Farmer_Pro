from __future__ import annotations

from bisect import bisect_right

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem,
    QLineEdit, QPushButton, QHeaderView, QLabel, QComboBox, QStackedWidget,
    QApplication, QToolTip,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QCursor

from app.core.models import Result, ResultStatus, ColumnDef
from app.storage.exporters import get_columns, CsvExporter, JsonExporter, XlsxExporter
from app.ui.module_views._files import save_export
from app.ui.widgets.empty_state import EmptyState
from app.i18n import tr, i18n

# Status colors
_STATUS_COLORS = {
    "ok":    QColor("#30D158"),
    "error": QColor("#FF453A"),
    "skip":  QColor("#F0C040"),
    "unverified": QColor("#FF9F0A"),
}

_STATUS_BG = {
    "ok":    QColor(48, 209, 88, 25),
    "error": QColor(255, 69, 58, 25),
    "skip":  QColor(240, 192, 64, 25),
    "unverified": QColor(255, 159, 10, 25),
}

_ALIGN = {
    "left": Qt.AlignLeft | Qt.AlignVCenter,
    "center": Qt.AlignCenter,
    "right": Qt.AlignRight | Qt.AlignVCenter,
}

# Полное значение ячейки, если на экране показан короткий вид
_FULL_TEXT = Qt.UserRole

_ALT_ROW_COLOR = QColor(255, 255, 255, 6)


class ResultsTable(QWidget):
    """Таблица результатов с поиском, фильтром, статус-бейджами и empty state."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._results: list[Result] = []
        self._columns: list[str] = ["item", "status"]
        self._schema: dict[str, ColumnDef] = {}

        # Search bar
        self._search = QLineEdit()
        self._search.setObjectName("resultsSearch")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._apply_filter)

        # Table
        self._table = QTableWidget()
        self._table.setAlternatingRowColors(True)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self._table.verticalHeader().setVisible(False)
        self._table.setSelectionBehavior(QTableWidget.SelectRows)
        self._table.setShowGrid(False)
        self._table.setWordWrap(False)
        # Двойной клик копирует полное значение (раньше открывал правку ячейки)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.cellDoubleClicked.connect(self._copy_cell)

        # Empty state
        self._empty = EmptyState(
            icon_text="📋",
            title=tr("empty_results_title"),
            subtitle=tr("empty_results_subtitle"),
        )

        # Stacked: empty ↔ table
        self._stack = QStackedWidget()
        self._stack.addWidget(self._empty)     # index 0
        self._stack.addWidget(self._table)      # index 1
        self._stack.setCurrentIndex(0)

        # Quality filter
        self._quality_filter = QComboBox()
        self._quality_filter.addItem(tr("filter_all"), "all")
        for q in ("high", "medium", "low"):
            self._quality_filter.addItem(q, q)
        self._quality_filter.setVisible(False)

        # Export buttons
        self._export_csv = QPushButton()
        self._export_json = QPushButton()
        self._export_xlsx = QPushButton()
        self._export_csv.clicked.connect(self._on_export_csv)
        self._export_json.clicked.connect(self._on_export_json)
        self._export_xlsx.clicked.connect(self._on_export_xlsx)
        self._export_csv.setVisible(False)
        self._export_json.setVisible(False)
        self._export_xlsx.setVisible(False)

        # Footer stats
        self._total_label = QLabel("")
        self._total_label.setVisible(False)
        self._stats_label = QLabel("")
        self._stats_label.setObjectName("statsLabel")
        self._stats_label.setVisible(False)

        btn_row = QHBoxLayout()
        btn_row.addWidget(self._quality_filter)
        btn_row.addWidget(self._export_csv)
        btn_row.addWidget(self._export_json)
        btn_row.addWidget(self._export_xlsx)
        btn_row.addStretch()
        btn_row.addWidget(self._stats_label)
        btn_row.addWidget(self._total_label)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._search)
        layout.addWidget(self._stack)
        layout.addLayout(btn_row)

        self.retranslate_ui()
        i18n.language_changed.connect(self.retranslate_ui)

    def retranslate_ui(self) -> None:
        self._search.setPlaceholderText(tr("search_placeholder"))
        self._export_csv.setText(tr("export_csv_btn"))
        self._export_json.setText(tr("export_json_btn"))
        self._export_xlsx.setText(tr("export_xlsx_btn"))
        self._quality_filter.setItemText(0, tr("filter_all"))
        self._empty.set_texts(
            title=tr("empty_results_title"),
            subtitle=tr("empty_results_subtitle"),
        )

    def set_schema(self, schema: list[ColumnDef]) -> None:
        """Применяет схему колонок модуля (порядок, заголовки, ширины, формат).

        Пустой список сбрасывает схему — колонки выводятся из result.data
        (legacy-поведение). Вызывать до добавления строк (после clear_results
        или перед restore).
        """
        visible = [c for c in schema if c.visible]
        if not visible:
            self._schema = {}
            self._columns = ["item", "status"]
            self._table.setColumnCount(0)
            return
        self._schema = {c.key: c for c in visible}
        self._columns = [c.key for c in visible]
        self._table.setColumnCount(len(visible))
        self._table.setHorizontalHeaderLabels([c.label for c in visible])
        header = self._table.horizontalHeader()
        for idx, col in enumerate(visible):
            if col.width > 0:
                header.setSectionResizeMode(idx, QHeaderView.Interactive)
                self._table.setColumnWidth(idx, col.width)
            else:
                header.setSectionResizeMode(idx, QHeaderView.Stretch)
            self._table.horizontalHeaderItem(idx).setTextAlignment(_ALIGN[col.align])
        self._hide_optional_columns()

    def _hide_optional_columns(self) -> None:
        for idx, key in enumerate(self._columns):
            col = self._schema.get(key)
            self._table.setColumnHidden(idx, col is not None and col.optional)

    def _copy_cell(self, row: int, column: int) -> None:
        text = self._full_text(row, column)
        if text:
            QApplication.clipboard().setText(text)
            QToolTip.showText(QCursor.pos(), tr("cell_copied"), self._table)

    def _full_text(self, row: int, column: int) -> str:
        item = self._table.item(row, column)
        return (item.data(_FULL_TEXT) or item.text()) if item else ""

    def _format_cell(self, key: str, value) -> str:
        """Форматирует значение по fmt из схемы; при ошибке — как есть."""
        if value is None or value == "":
            return ""
        col = self._schema.get(key)
        if col is not None and col.fmt:
            try:
                return col.fmt.format(value)
            except (ValueError, TypeError):
                pass
        return str(value)

    def add_row(self, result: Result) -> None:
        # Строка с order встаёт на своё место из входного файла, остальные — в конец.
        row = len(self._results)
        if result.order is not None:
            row = bisect_right(self._results, result.order,
                               key=lambda r: r.order if r.order is not None else -1)
        self._results.insert(row, result)
        self._stack.setCurrentIndex(1)  # show table

        if not self._schema and (
            not self._table.columnCount()
            or (result.data and self._columns == ["item", "status"])
        ):
            self._columns = get_columns(self._results)
            self._table.setColumnCount(len(self._columns))
            self._table.setHorizontalHeaderLabels(self._columns)

        self._table.insertRow(row)
        row_data = {"item": result.item, "status": result.status.value}
        row_data.update(result.data)

        for col_idx, col in enumerate(self._columns):
            full_text = self._format_cell(col, row_data.get(col, ""))
            column = self._schema.get(col)
            cell_text = column.view(row_data) if column and column.view and full_text else full_text
            item = QTableWidgetItem(cell_text)
            item.setTextAlignment(_ALIGN[column.align if column else "center"])
            if cell_text != full_text:
                item.setData(_FULL_TEXT, full_text)
            if full_text and (col == "detail" or cell_text != full_text):
                item.setToolTip(full_text)
            if full_text and column and column.optional:
                self._table.setColumnHidden(col_idx, False)

            # Color status column
            if col == "status":
                if result.error:
                    item.setToolTip(result.error)
                status_val = result.status.value
                fg = _STATUS_COLORS.get(status_val)
                bg = _STATUS_BG.get(status_val)
                if fg:
                    item.setForeground(fg)
                if bg:
                    item.setBackground(bg)

            self._table.setItem(row, col_idx, item)

        if any(r.data.get("quality") for r in self._results):
            self._quality_filter.setVisible(True)
        self._export_csv.setVisible(True)
        self._export_json.setVisible(True)
        self._export_xlsx.setVisible(True)
        self._update_total()
        self._update_stats()

    def _update_total(self) -> None:
        # UNVERIFIED — значение не подтверждено, в итог не входит.
        total = sum(r.data.get("total_usd", 0) for r in self._results
                    if r.data and r.status != ResultStatus.UNVERIFIED)
        if total > 0:
            self._total_label.setText(tr("total_fmt").format(total=total))
            self._total_label.setVisible(True)
        else:
            self._total_label.setVisible(False)

    def _update_stats(self) -> None:
        ok = sum(1 for r in self._results if r.status == ResultStatus.OK)
        err = sum(1 for r in self._results if r.status == ResultStatus.ERROR)
        skip = sum(1 for r in self._results if r.status == ResultStatus.SKIP)
        unverified = sum(1 for r in self._results if r.status == ResultStatus.UNVERIFIED)
        parts = [f"✓ {ok}"]
        if err:
            parts.append(f"✗ {err}")
        if skip:
            parts.append(f"⊘ {skip}")
        if unverified:
            parts.append(f"⚠ {unverified}")
        self._stats_label.setText("  │  ".join(parts))
        self._stats_label.setVisible(True)

    def snapshot(self) -> list[Result]:
        return list(self._results)

    def restore(self, results: list[Result]) -> None:
        self.clear_results()
        for r in results:
            self.add_row(r)

    def clear_results(self) -> None:
        self._results.clear()
        self._table.setRowCount(0)
        if not self._schema:
            # Legacy-режим: колонки выводятся заново из result.data
            self._table.setColumnCount(0)
            self._columns = ["item", "status"]
        self._hide_optional_columns()
        self._quality_filter.setCurrentIndex(0)
        self._quality_filter.setVisible(False)
        self._export_csv.setVisible(False)
        self._export_json.setVisible(False)
        self._export_xlsx.setVisible(False)
        self._total_label.setVisible(False)
        self._stats_label.setVisible(False)
        self._stack.setCurrentIndex(0)  # show empty state

    def _apply_filter(self, text: str) -> None:
        text = text.lower()
        for row in range(self._table.rowCount()):
            match = any(
                text in self._full_text(row, col).lower()
                or (self._table.item(row, col) is not None and text in self._table.item(row, col).text().lower())
                for col in range(self._table.columnCount())
            )
            self._table.setRowHidden(row, not match)

    def _filtered_results(self) -> list[Result]:
        quality = self._quality_filter.currentData()
        if quality == "all":
            return self._results
        return [r for r in self._results if r.data.get("quality") == quality]

    def _on_export_csv(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(self, tr("save_csv"), "results.csv", "CSV (*.csv)")
        if path:
            save_export(self, path, lambda: CsvExporter().export(self._filtered_results(), path))

    def _on_export_json(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(self, tr("save_json"), "results.json", "JSON (*.json)")
        if path:
            save_export(self, path, lambda: JsonExporter().export(self._filtered_results(), path))

    def _on_export_xlsx(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(self, tr("save_xlsx"), "results.xlsx", "Excel (*.xlsx)")
        if path:
            save_export(self, path, lambda: XlsxExporter().export(self._filtered_results(), path))
