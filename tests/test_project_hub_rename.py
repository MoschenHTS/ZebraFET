"""
test_project_hub_rename.py — Renaming a project card, and registry sync on load.
"""
import os

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

import src.core.utils as utils
from src.core.project_manager import ProjectManager
from src.database.registry import ProjectRegistry, normalize_db_path
from src.ui.pages.project_hub_page import ProjectHubPage
from src.ui.main_window import MainWindow
from src.ui.theme_manager import ThemeManager


def _rows():
    registry = ProjectRegistry(utils.get_registry_db_path())
    try:
        return registry.list_projects()
    finally:
        registry.close()


def _row_for(db_path: str):
    return next((r for r in _rows() if r["db_path"] == normalize_db_path(db_path)), None)


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def hub(qapp):
    page = ProjectHubPage()
    yield page
    page.close()


@pytest.fixture(autouse=True)
def _default_rename_dialog(monkeypatch):
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("Renamed", True)))


@pytest.fixture
def project(tmp_path):
    m = ProjectManager.create_new(
        str(tmp_path / "Original"),
        {"project_name": "Original", "num_days": 3, "num_plates": 1},
    )
    yield m
    try:
        m.close()
    except Exception:
        pass


class TestRenameProject:
    def test_folder_and_db_file_are_renamed(self, hub, project):
        project.close()
        old_dir = project.project_dir

        hub._rename_project(old_dir, "Original")

        new_dir = os.path.join(os.path.dirname(old_dir), "Renamed")
        assert not os.path.exists(old_dir)
        assert os.path.isdir(new_dir)
        assert os.path.isfile(os.path.join(new_dir, "Renamed.db"))
        assert not os.path.exists(os.path.join(new_dir, "Original.db"))

    def test_registry_reflects_the_new_name_and_path(self, hub, project):
        old_dir = project.project_dir
        project.close()

        hub._rename_project(old_dir, "Original")

        new_dir = os.path.join(os.path.dirname(old_dir), "Renamed")
        new_db_path = os.path.join(new_dir, "Renamed.db")
        row = _row_for(new_db_path)
        assert row is not None
        assert row["project_name"] == "Renamed"
        assert [r["project_name"] for r in _rows()].count("Original") == 0

    def test_renamed_project_reopens_with_its_data_intact(self, hub, project):
        project.set_day_as_completed(1)
        old_dir = project.project_dir
        project.close()

        hub._rename_project(old_dir, "Original")

        new_dir = os.path.join(os.path.dirname(old_dir), "Renamed")
        reopened = ProjectManager(new_dir)
        try:
            assert reopened.get_project_name() == "Renamed"
            info = reopened.get_project_info()
            assert 1 in info.get("completed_days", [])
        finally:
            reopened.close()

    def test_collision_with_existing_folder_aborts_cleanly(self, hub, project, monkeypatch, tmp_path):
        (tmp_path / "Taken").mkdir()
        monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("Taken", True)))
        warned = []
        monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: warned.append(a)))
        old_dir = project.project_dir
        project.close()

        hub._rename_project(old_dir, "Original")

        assert os.path.isdir(old_dir)
        assert warned

    def test_cancelling_the_dialog_changes_nothing(self, hub, project, monkeypatch):
        monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("", False)))
        old_dir = project.project_dir
        project.close()

        hub._rename_project(old_dir, "Original")

        assert os.path.isdir(old_dir)
        assert _row_for(project.db_path)["project_name"] == "Original"

    def test_same_name_is_a_no_op(self, hub, project, monkeypatch):
        monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("Original", True)))
        old_dir = project.project_dir
        project.close()

        hub._rename_project(old_dir, "Original")

        assert os.path.isdir(old_dir)
        assert _row_for(project.db_path)["project_name"] == "Original"


class TestProjectRegistersOnOpen:
    @pytest.fixture
    def window(self, qapp, tmp_path):
        settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                             "ZebraFET", "ZebraFET HubRegistrationTest")
        w = MainWindow(settings, ThemeManager(qapp, settings))
        yield w
        w.close()

    def test_a_never_registered_project_gets_a_row_on_load(self, window, project):
        ProjectRegistry(utils.get_registry_db_path()).remove_project(project.db_path)
        assert _row_for(project.db_path) is None

        window.on_project_loaded(project, is_new_project=False)

        assert _row_for(project.db_path) is not None


class TestDeleteAfterRename:
    def test_delete_removes_the_registry_row_of_a_renamed_project(self, hub, project, monkeypatch):
        project.update_project_info(project_name="Renamed in Settings")
        project_dir = project.project_dir
        project.close()
        monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))

        hub._delete_project(project_dir)

        assert not os.path.exists(project_dir)
        assert _row_for(project.db_path) is None


class TestRenameToAnExistingName:
    def test_a_name_another_project_already_uses_is_allowed(self, hub, project, tmp_path, monkeypatch):
        other = ProjectManager.create_new(
            str(tmp_path / "Taken"), {"project_name": "Taken", "num_days": 1}
        )
        other.update_project_info(project_name="Renamed")
        other.close()
        old_dir = project.project_dir
        project.close()

        hub._rename_project(old_dir, "Original")

        assert os.path.isdir(os.path.join(os.path.dirname(old_dir), "Renamed"))
        assert len([r for r in _rows() if r["project_name"] == "Renamed"]) == 2
