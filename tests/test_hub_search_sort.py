"""
test_hub_search_sort.py — Finding, ordering and recovering projects on the hub.

The hub filters by name, researcher or substance and sorts by the chosen order.
A project whose folder is missing is shown as a card that can be located again
or removed from the list.
"""
import os

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

import src.core.utils as utils
from src.database.registry import ProjectRegistry, normalize_db_path
from src.ui.pages.project_hub_page import MissingProjectCard, ProjectCard, ProjectHubPage


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _row(tmp_path, name, *, researcher="", substance="", modified="2026-01-01T00:00:00",
         start="2026-01-01", days=4, done=0, exists=True):
    folder = tmp_path / "projects" / name
    if exists:
        folder.mkdir(parents=True, exist_ok=True)
    return {
        "project_name": name, "db_path": str(folder / f"{name}.db"),
        "main_researcher": researcher, "substance": substance, "num_days": days,
        "completed_days_count": done, "start_date": start, "last_modified": modified,
    }


def _register(*rows):
    registry = ProjectRegistry(utils.get_registry_db_path())
    try:
        for row in rows:
            registry.upsert_project(row)
    finally:
        registry.close()


def _registered():
    registry = ProjectRegistry(utils.get_registry_db_path())
    try:
        return registry.list_projects()
    finally:
        registry.close()


@pytest.fixture
def make_hub(qapp):
    pages = []

    def _make():
        page = ProjectHubPage()
        pages.append(page)
        return page

    yield _make
    for page in pages:
        page.close()


def names(hub):
    return [card.project_name for card in hub.project_cards()]


def search(hub, text):
    hub.search_input.setText(text)
    hub.search_input.textChanged.emit(text)
    hub._search_timer.stop()
    hub._commit_search()


def choose_sort(hub, key):
    hub.sort_combo.setCurrentIndex(hub.sort_combo.findData(key))


@pytest.fixture
def three(tmp_path):
    _register(
        _row(tmp_path, "Copper run", researcher="Ana", substance="CuSO4",
             modified="2026-03-01T00:00:00", start="2026-02-01", days=4, done=1),
        _row(tmp_path, "Zinc pilot", researcher="Bruno", substance="ZnCl2",
             modified="2026-05-01T00:00:00", start="2026-04-01", days=4, done=4),
        _row(tmp_path, "alpha screen", researcher="Carla", substance="Aniline",
             modified="2026-04-01T00:00:00", start="2026-03-01", days=4, done=2),
    )


class TestSearch:
    def test_empty_search_lists_everything(self, make_hub, three):
        assert len(names(make_hub())) == 3

    def test_matches_the_name_ignoring_case(self, make_hub, three):
        hub = make_hub()
        search(hub, "ZINC")
        assert names(hub) == ["Zinc pilot"]

    def test_matches_the_researcher(self, make_hub, three):
        hub = make_hub()
        search(hub, "carla")
        assert names(hub) == ["alpha screen"]

    def test_matches_the_substance(self, make_hub, three):
        hub = make_hub()
        search(hub, "cuso4")
        assert names(hub) == ["Copper run"]

    def test_surrounding_spaces_are_ignored(self, make_hub, three):
        hub = make_hub()
        search(hub, "  zinc  ")
        assert names(hub) == ["Zinc pilot"]

    def test_clearing_the_search_restores_the_list(self, make_hub, three):
        hub = make_hub()
        search(hub, "zinc")
        search(hub, "")
        assert len(names(hub)) == 3

    def test_no_match_says_so(self, make_hub, three):
        hub = make_hub()
        search(hub, "nothing like this")
        assert names(hub) == []
        assert not hub.no_match_label.isHidden()

    def test_the_action_cards_stay(self, make_hub, three):
        hub = make_hub()
        search(hub, "nothing like this")
        assert hub.project_grid_layout.count() >= 3

    def test_typing_is_debounced(self, make_hub, three):
        hub = make_hub()
        hub.search_input.setText("zinc")
        assert hub._search_timer.isActive()
        assert len(names(hub)) == 3, "the list must not rebuild on every keystroke"


class TestSort:
    def test_default_is_most_recently_modified(self, make_hub, three):
        assert names(make_hub()) == ["Zinc pilot", "alpha screen", "Copper run"]

    def test_by_name_ignores_case(self, make_hub, three):
        hub = make_hub()
        choose_sort(hub, "name")
        assert names(hub) == ["alpha screen", "Copper run", "Zinc pilot"]

    def test_by_start_date_newest_first(self, make_hub, three):
        hub = make_hub()
        choose_sort(hub, "start")
        assert names(hub) == ["Zinc pilot", "alpha screen", "Copper run"]

    def test_by_progress_most_complete_first(self, make_hub, three):
        hub = make_hub()
        choose_sort(hub, "progress")
        assert names(hub) == ["Zinc pilot", "alpha screen", "Copper run"]

    def test_sort_applies_within_a_search(self, make_hub, three):
        hub = make_hub()
        search(hub, "o")  # Copper run, Zinc pilot
        choose_sort(hub, "name")
        assert names(hub) == ["Copper run", "Zinc pilot"]

    def test_the_choice_is_remembered(self, make_hub, three):
        choose_sort(make_hub(), "name")
        assert names(make_hub()) == ["alpha screen", "Copper run", "Zinc pilot"]

    def test_an_unknown_stored_choice_falls_back(self, make_hub, three):
        utils.app_settings().setValue("hub/sort", "no-such-key")
        assert names(make_hub()) == ["Zinc pilot", "alpha screen", "Copper run"]


class TestMissingProjects:
    @pytest.fixture
    def with_missing(self, tmp_path):
        _register(
            _row(tmp_path, "Present", modified="2026-02-01T00:00:00"),
            _row(tmp_path, "Moved away", modified="2026-03-01T00:00:00", exists=False),
        )

    def test_a_missing_project_is_shown_not_skipped(self, make_hub, with_missing):
        hub = make_hub()
        cards = hub.project_cards()
        assert [c.project_name for c in cards] == ["Moved away", "Present"]
        assert isinstance(cards[0], MissingProjectCard)
        assert isinstance(cards[1], ProjectCard)

    def test_the_missing_card_says_why(self, make_hub, with_missing):
        card = make_hub().project_cards()[0]
        assert "Folder not found" in card.status_label.text()

    def test_missing_projects_are_searchable_too(self, make_hub, with_missing):
        hub = make_hub()
        search(hub, "moved")
        assert names(hub) == ["Moved away"]

    def test_clicking_a_missing_card_offers_to_locate_it(self, make_hub, with_missing, monkeypatch):
        hub = make_hub()
        asked = []
        monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                            staticmethod(lambda *a, **k: asked.append(a) or ""))
        QTest.mouseClick(hub.project_cards()[0], Qt.LeftButton)
        assert asked

    def test_locating_a_moved_folder_relinks_the_row(self, make_hub, with_missing, tmp_path, monkeypatch):
        hub = make_hub()
        old_db = hub.project_cards()[0].db_path
        new_dir = tmp_path / "elsewhere" / "Moved away"
        new_dir.mkdir(parents=True)
        (new_dir / "Moved away.db").write_bytes(b"")
        monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                            staticmethod(lambda *a, **k: str(new_dir)))

        assert hub.locate_project(old_db) is True

        paths = {r["db_path"] for r in _registered()}
        assert normalize_db_path(str(new_dir / "Moved away.db")) in paths
        assert normalize_db_path(old_db) not in paths
        assert all(isinstance(c, ProjectCard) for c in hub.project_cards())

    def test_a_folder_without_the_database_is_refused(self, make_hub, with_missing, tmp_path, monkeypatch):
        hub = make_hub()
        old_db = hub.project_cards()[0].db_path
        wrong = tmp_path / "wrong"
        wrong.mkdir()
        warned = []
        monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                            staticmethod(lambda *a, **k: str(wrong)))
        monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: warned.append(a[1])))

        assert hub.locate_project(old_db) is False

        assert warned
        assert normalize_db_path(old_db) in {r["db_path"] for r in _registered()}

    def test_cancelling_the_dialog_changes_nothing(self, make_hub, with_missing, monkeypatch):
        hub = make_hub()
        old_db = hub.project_cards()[0].db_path
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: ""))
        assert hub.locate_project(old_db) is False
        assert len(_registered()) == 2

    def test_remove_from_list_deletes_only_the_row(self, make_hub, with_missing, monkeypatch):
        hub = make_hub()
        old_db = hub.project_cards()[0].db_path
        monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))

        hub.remove_from_list(old_db)

        assert [r["project_name"] for r in _registered()] == ["Present"]
        assert names(hub) == ["Present"]

    def test_declining_the_removal_keeps_the_row(self, make_hub, with_missing, monkeypatch):
        hub = make_hub()
        old_db = hub.project_cards()[0].db_path
        monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.No))
        hub.remove_from_list(old_db)
        assert len(_registered()) == 2


class TestRelinkInTheRegistry:
    def test_relink_moves_the_row_and_keeps_its_data(self, tmp_path):
        old = _row(tmp_path, "Old", researcher="Ana", done=2, exists=False)
        _register(old)
        registry = ProjectRegistry(utils.get_registry_db_path())
        try:
            new_db = str(tmp_path / "new" / "Old.db")
            registry.relink(old["db_path"], new_db)
            rows = registry.list_projects()
        finally:
            registry.close()
        assert [r["db_path"] for r in rows] == [normalize_db_path(new_db)]
        assert rows[0]["main_researcher"] == "Ana"
        assert rows[0]["completed_days_count"] == 2

    def test_relinking_onto_a_registered_path_merges_the_rows(self, tmp_path):
        old = _row(tmp_path, "Old", exists=False)
        other = _row(tmp_path, "Other")
        _register(old, other)
        registry = ProjectRegistry(utils.get_registry_db_path())
        try:
            registry.relink(old["db_path"], other["db_path"])
            rows = registry.list_projects()
        finally:
            registry.close()
        assert [r["project_name"] for r in rows] == ["Other"]


class TestRecentMenuOffersToLocate:
    @pytest.fixture
    def window(self, qapp):
        from src.ui.main_window import MainWindow
        from src.ui.theme_manager import ThemeManager

        settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                             "ZebraFET", "ZebraFET RecentMenuTest")
        w = MainWindow(settings, ThemeManager(qapp, settings))
        yield w
        w.close()

    def test_a_missing_entry_is_enabled_and_relinks(self, window, tmp_path, monkeypatch):
        row = _row(tmp_path, "Moved away", exists=False)
        _register(row)
        window._populate_recent_menu()
        action = next(a for a in window.menu_open_recent.actions() if "Moved away" in a.text())
        assert action.isEnabled()
        assert "missing" in action.text()

        new_dir = tmp_path / "elsewhere" / "Moved away"
        new_dir.mkdir(parents=True)
        (new_dir / "Moved away.db").write_bytes(b"")
        monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                            staticmethod(lambda *a, **k: str(new_dir)))
        action.trigger()

        assert [r["db_path"] for r in _registered()] == [
            normalize_db_path(str(new_dir / "Moved away.db"))]
        assert all("missing" not in a.text() for a in window.menu_open_recent.actions())
