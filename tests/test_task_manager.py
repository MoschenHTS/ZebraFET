"""
test_task_manager.py — TaskManager.wait_for_group waits for one project's tasks.

Closing a project must not return while a photo import is still writing to its
database, but must also not stall on unrelated pool work such as the update
check.
"""
import threading

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from src.core.task_manager import TaskManager


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def tasks(qapp):
    return TaskManager.instance()


def _blocked_task(started: threading.Event, release: threading.Event):
    def run():
        started.set()
        release.wait(5)
        return "done"
    return run


def test_wait_returns_once_the_group_has_finished(tasks):
    started, release = threading.Event(), threading.Event()
    tasks.submit(_blocked_task(started, release), group="projA")
    assert started.wait(5)

    assert tasks.wait_for_group("projA", timeout_ms=50) is False
    release.set()
    assert tasks.wait_for_group("projA", timeout_ms=5000) is True


def test_other_groups_are_not_waited_for(tasks):
    started, release = threading.Event(), threading.Event()
    tasks.submit(_blocked_task(started, release), group="projB")
    assert started.wait(5)
    try:
        assert tasks.wait_for_group("projC", timeout_ms=50) is True
    finally:
        release.set()
        tasks.wait_for_group("projB", timeout_ms=5000)


def test_a_failing_task_still_releases_its_group(tasks):
    def boom():
        raise RuntimeError("fail")

    tasks.submit(boom, group="projD")
    assert tasks.wait_for_group("projD", timeout_ms=5000) is True


def test_group_with_several_tasks_waits_for_all(tasks):
    started, release = [threading.Event(), threading.Event()], threading.Event()
    for ev in started:
        tasks.submit(_blocked_task(ev, release), group="projE")
    assert all(ev.wait(5) for ev in started)

    assert tasks.wait_for_group("projE", timeout_ms=50) is False
    release.set()
    assert tasks.wait_for_group("projE", timeout_ms=5000) is True


def test_ungrouped_submit_still_works(tasks):
    results = []
    done = threading.Event()
    worker = tasks.submit(lambda: 7)
    worker.signals.finished.connect(done.set)
    for _ in range(200):
        QCoreApplication.processEvents()
        if done.is_set():
            break
        threading.Event().wait(0.01)
    assert done.is_set()
