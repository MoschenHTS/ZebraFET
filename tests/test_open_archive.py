"""
test_open_archive.py — a file opened from the OS waits for any open dialog.
"""
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QWidget

from src.ui.main_window import MainWindow
from src.ui.theme_manager import ThemeManager


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp, tmp_path):
    settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                         "ZebraFET", "ZebraFET OpenArchiveTest")
    w = MainWindow(settings, ThemeManager(qapp, settings))
    yield w
    w.close()


def test_a_modal_dialog_defers_the_open(window, tmp_path, monkeypatch):
    archive = tmp_path / "Study.zfet"
    archive.write_bytes(b"x")
    hub_shown = []
    monkeypatch.setattr(window, "_show_hub_internal", lambda: hub_shown.append(True))
    monkeypatch.setattr(QApplication, "activeModalWidget", staticmethod(lambda: QWidget()))
    monkeypatch.setattr("src.ui.main_window.QTimer.singleShot", lambda *_: None)

    window.open_archive(str(archive))

    assert hub_shown == []


def test_without_a_dialog_the_archive_is_opened(window, tmp_path, monkeypatch):
    archive = tmp_path / "Study.zfet"
    archive.write_bytes(b"x")
    opened = []
    monkeypatch.setattr(window, "_show_hub_internal", lambda: None)
    monkeypatch.setattr(window.hub_page, "_import_project", opened.append)

    window.open_archive(str(archive))

    assert opened == [str(archive)]
