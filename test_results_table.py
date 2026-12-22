"""Таблица результатов: короткий вид ячеек не теряет данные."""
import unittest

from PySide6.QtWidgets import QApplication

from app.core.models import Result, ResultStatus
from app.modules import evm_balance_checker as evm
from app.storage.exporters import get_columns
from app.ui.results_table import ResultsTable

ADDRESS = "0x" + "aB12" * 10
DATA = {"total_usd": 77.52, "tokens_usd": 77.52, "protocols_usd": 0.0, "native_usd": 3.85,
        "top_tokens": "USD(T)($72.10), ETH($3.85), PEPE($0.00)", "active_chains": "arb, base, bsc, eth, op",
        "top_chain_usd": "bsc: $72", "detail": ""}


class EvmTableTest(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.view = ResultsTable()
        self.view.set_schema(evm.EvmBalanceCheckerModule().column_schema())
        self.table = self.view._table

    def column(self, key):
        return self.view._columns.index(key)

    def text(self, key, row=0):
        return self.table.item(row, self.column(key)).text()

    def test_cells_are_short_and_readable(self):
        self.view.add_row(Result(ADDRESS, ResultStatus.OK, dict(DATA)))
        self.assertEqual(self.text("item"), "0xaB12aB…12aB12")
        self.assertEqual(self.text("protocols_usd"), "–")
        self.assertEqual(self.text("top_tokens"), "USD(T) $72.10  ·  ETH $3.85")
        self.assertEqual(self.text("active_chains"), "bsc, arb, base  +2")

    def test_full_value_is_kept_for_tooltip_copy_and_search(self):
        self.view.add_row(Result(ADDRESS, ResultStatus.OK, dict(DATA)))
        self.assertEqual(self.table.item(0, 0).toolTip(), ADDRESS)
        self.view._copy_cell(0, 0)
        self.assertEqual(QApplication.clipboard().text(), ADDRESS)
        for query, hidden in ((ADDRESS[10:30], False), ("eth", False), ("no such", True)):
            self.view._apply_filter(query)
            self.assertEqual(self.table.isRowHidden(0), hidden, query)

    def test_removed_columns_stay_in_export(self):
        columns = get_columns([Result(ADDRESS, ResultStatus.OK, dict(DATA))])
        self.assertLessEqual({"tokens_usd", "native_usd", "top_chain_usd"}, set(columns))

    def test_note_is_shown_only_when_needed(self):
        note = self.column("detail")
        self.view.add_row(Result(ADDRESS, ResultStatus.OK, dict(DATA)))
        self.assertTrue(self.table.isColumnHidden(note))
        self.view.add_row(Result(ADDRESS, ResultStatus.UNVERIFIED, {**DATA, "detail": "нет RPC"}, "нет RPC"))
        self.assertFalse(self.table.isColumnHidden(note))
        self.view.clear_results()
        self.assertTrue(self.table.isColumnHidden(note))

    def test_error_row_without_data(self):
        self.view.add_row(evm._to_result({"address": ADDRESS, "status": "ERROR", "error": "нет списка токенов"}))
        self.assertEqual(self.text("detail"), "нет списка токенов")
        self.assertEqual(self.text("top_tokens"), "")
        self.assertEqual(self.table.item(0, self.column("status")).toolTip(), "нет списка токенов")


if __name__ == "__main__":
    unittest.main()
