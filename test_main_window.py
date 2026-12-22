"""Главное окно: чьи результаты, чем закончился прогон, занятый файл при экспорте."""
import asyncio
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QWidget

from app.core.base_module import BaseModule
from app.core.models import ColumnDef, Result, ResultStatus, RunContext
from app.core.task_runner import TaskRunner
from app.i18n import i18n
from app.resources.translations.en import TRANSLATIONS as EN
from app.resources.translations.ru import TRANSLATIONS as RU
from app.ui import main_window
from app.ui.module_views.collector_view import CollectorConfigWidget
from app.ui.module_views.discord_checker_view import DiscordCheckerConfigWidget
from app.ui.module_views.evm_balance_view import EvmBalanceConfigWidget
from app.ui.module_views.svm_balance_view import SvmBalanceConfigWidget
from app.ui.module_views.twitter_checker_view import TwitterCheckerConfigWidget
from app.ui.results_table import ResultsTable


class FakeModule(BaseModule):
    def __init__(self, name, error=None):
        self.name = name
        self._error = error
        self._widget = QWidget()

    def get_config_widget(self):
        return self._widget

    def get_item_count(self):
        return 4

    def column_schema(self):
        return [ColumnDef("item"), ColumnDef("status")]

    async def run(self, ctx):
        yield Result("row", ResultStatus.OK)
        if self._error:
            raise self._error

    async def stop(self):
        pass


def ok(name, order=None):
    return Result(name, ResultStatus.OK, {"total_usd": 1.0}, order=order)


class UiTest(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        i18n.load("en", EN)
        i18n.load("ru", RU)


class RunOwnerTest(UiTest):
    def setUp(self):
        super().setUp()
        self.a, self.b = FakeModule("A"), FakeModule("B")
        self.window = main_window.MainWindow(Mock(get_modules=lambda: [self.a, self.b]))
        self.window._task_runner.submit = Mock()      # поток не нужен: сигналы подаём сами
        self.window._sidebar = Mock()
        self.toast = patch.object(main_window, "show_toast").start()
        self.addCleanup(patch.stopall)
        self.window._on_start()

    def rows(self):
        return [r.item for r in self.window._results_table.snapshot()]

    def test_rows_go_to_the_module_that_is_running(self):
        self.window._on_result(ok("a1", 1))
        self.window._on_module_selected(self.b)
        self.window._on_result(ok("a0", 0))
        self.assertEqual(self.rows(), [])
        self.window._on_module_selected(self.a)
        self.assertEqual(self.rows(), ["a0", "a1"])

    def test_status_goes_to_the_module_that_is_running(self):
        self.window._on_module_selected(self.b)
        self.window._on_result(Result("a0", ResultStatus.ERROR))
        self.assertIs(self.window._sidebar.set_module_progress.call_args.args[0], self.a)
        self.window._on_finished("", False)
        self.window._sidebar.set_module_status.assert_called_with(self.a, "error")

    def test_crash_is_not_a_success(self):
        self.window._on_result(ok("a0"))
        self.window._on_finished("no working proxies", False)
        self.assertIn("no working proxies", self.toast.call_args.args[1])
        self.assertEqual(self.toast.call_args.kwargs["level"], "error")
        self.window._sidebar.set_module_status.assert_called_with(self.a, "error")
        self.assertEqual(self.window._progress_bar.value(), 1)

    def test_stop_is_not_a_success(self):
        self.window._on_result(ok("a0"))
        self.window._on_finished("", True)
        self.assertEqual(self.toast.call_args.kwargs["level"], "warning")
        self.assertEqual(self.window._progress_bar.value(), 1)

    def test_full_run_is_a_success(self):
        for name in "abcd":
            self.window._on_result(ok(name))
        self.window._on_finished("", False)
        self.assertEqual(self.toast.call_args.kwargs["level"], "success")
        self.assertEqual(self.window._progress_bar.value(), 4)


class TransferModule(FakeModule):
    """Как сборщик: после Stop сначала доводит начатый перевод."""

    moves_funds = True

    def __init__(self):
        super().__init__("Transfer")
        self.stop_asked = threading.Event()
        self.transfer_done = False

    async def run(self, ctx):
        yield Result("row", ResultStatus.OK)
        while not self.stop_asked.is_set():
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.2)
        self.transfer_done = True

    async def stop(self):
        self.stop_asked.set()


class CloseWhileRunningTest(UiTest):
    def setUp(self):
        super().setUp()
        self.module = TransferModule()
        self.window = main_window.MainWindow(Mock(get_modules=lambda: [self.module]))
        self.window._save_splitter_sizes = Mock()      # не трогать настройки пользователя
        self.addCleanup(self.finish)
        self.window.show()

    def finish(self):
        self.module.stop_asked.set()
        self.window._task_runner.wait(5000)
        self.window._running_module = None
        self.window.close()

    def wait_until(self, condition):
        loop, timer = QEventLoop(), QTimer()
        timer.timeout.connect(lambda: condition() and loop.quit())
        timer.start(10)
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
        self.assertTrue(condition())

    def start(self):
        self.window._on_start()
        self.wait_until(lambda: self.window._done_count == 1)

    def test_idle_window_closes_without_questions(self):
        with patch.object(self.window, "_confirm_close") as confirm:
            self.assertTrue(self.window.close())
        confirm.assert_not_called()

    def test_refusal_keeps_the_run_going(self):
        self.start()
        with patch.object(self.window, "_confirm_close", return_value=False) as confirm:
            self.assertFalse(self.window.close())
        confirm.assert_called_once_with(True)
        self.assertFalse(self.module.stop_asked.is_set())
        self.assertTrue(self.window._stop_btn.isEnabled())

    def test_window_waits_for_the_transfer_and_closes_itself(self):
        self.start()
        with patch.object(self.window, "_confirm_close", return_value=True) as confirm:
            self.assertFalse(self.window.close())
            self.assertFalse(self.window.close())      # второй клик по крестику ничего не обрывает
            confirm.assert_called_once()
            self.assertTrue(self.window.isVisible())
            self.assertFalse(self.module.transfer_done)
            self.wait_until(lambda: not self.window.isVisible())
        self.assertTrue(self.module.transfer_done)
        self.assertTrue(self.window._task_runner.isFinished())

    def test_run_finished_while_the_question_was_open(self):
        self.start()

        def answer(_moves_funds):
            self.module.stop_asked.set()
            self.wait_until(lambda: self.window._running_module is None)
            return True

        with patch.object(self.window, "_confirm_close", side_effect=answer):
            self.assertTrue(self.window.close())

    def test_enter_and_escape_do_not_stop_the_run(self):
        def press_default(box):
            self.assertIs(box.defaultButton(), box.escapeButton())
            box.defaultButton().click()

        with patch.object(QMessageBox, "exec", press_default):
            self.assertFalse(self.window._confirm_close(True))


class TaskRunnerOutcomeTest(UiTest):
    def outcome(self, module):
        finished = Mock()
        runner = TaskRunner()
        runner.on_finished.connect(finished)
        runner._module, runner._ctx = module, RunContext(items=[], proxies=[], rpc_urls=[], concurrency=1)
        runner.run()                                   # в текущем потоке
        asyncio.set_event_loop(None)
        return finished.call_args.args

    def test_reason_of_a_crash_is_reported(self):
        self.assertEqual(self.outcome(FakeModule("A", ValueError("bad file"))), ("bad file", False))
        self.assertEqual(self.outcome(FakeModule("A")), ("", False))


class BusyFileTest(UiTest):
    """Файл открыт в Excel: сообщение вместо молчания."""

    def check(self, export):
        with TemporaryDirectory() as directory:
            # Путь к папке вместо файла: запись падает с OSError на любой системе
            busy = Path(directory) / "busy.xlsx"
            busy.mkdir()
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(busy), "")), \
                    patch.object(QMessageBox, "warning") as warning:
                export()
        warning.assert_called_once()
        self.assertIn(str(busy), warning.call_args.args[2])

    def test_results_table(self):
        table = ResultsTable()
        table.add_row(ok("a"))
        for export in (table._on_export_csv, table._on_export_json, table._on_export_xlsx):
            with self.subTest(export=export.__name__):
                self.check(export)

    def test_module_panels(self):
        for panel in (EvmBalanceConfigWidget, SvmBalanceConfigWidget, TwitterCheckerConfigWidget,
                      DiscordCheckerConfigWidget, CollectorConfigWidget):
            view = panel()
            view._export_results = [ok("a")]
            for fmt in ("csv", "json", "xlsx"):
                with self.subTest(panel=panel.__name__, fmt=fmt):
                    self.check(lambda: view._on_export(fmt))


if __name__ == "__main__":
    unittest.main()
