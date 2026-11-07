"""
test_results_thread_retire.py — a worker thread that outlives its wait is kept alive.
"""
import gc
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, QThread, Slot
from PySide6.QtWidgets import QApplication

from src.ui.widgets import results_analysis_widget as raw


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class SlowWorker(QObject):
    def cancel(self):
        pass

    @Slot()
    def run(self):
        time.sleep(2.6)


def wait_until(app, condition, seconds=10):
    deadline = time.time() + seconds
    while not condition() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.02)
    return condition()


def test_shutdown_keeps_a_slow_thread_referenced_until_it_finishes(qapp):
    thread = QThread()
    worker = SlowWorker()
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    thread.start()
    host = SimpleNamespace(
        analysis_thread=thread, analysis_worker=worker, report_thread=None, report_worker=None,
    )

    raw.ResultsAnalysisWidget.shutdown(host)
    del thread, worker
    gc.collect()

    assert len(raw._retired_threads) == 1
    assert wait_until(qapp, lambda: not raw._retired_threads)


def test_a_thread_that_stops_in_time_is_not_retired(qapp):
    thread = QThread()
    thread.start()
    host = SimpleNamespace(
        analysis_thread=thread, analysis_worker=None, report_thread=None, report_worker=None,
    )

    raw.ResultsAnalysisWidget.shutdown(host)

    assert not raw._retired_threads
