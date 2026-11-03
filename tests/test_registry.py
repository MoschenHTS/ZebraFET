"""
test_registry.py — The hub index must survive a project rename.

Project Settings lets the name change while the database path stays put, so a
rename presents the registry with a new name for an already-registered
db_path. The UNIQUE index on db_path rejected that insert, ProjectManager
swallowed the error, and the hub kept the old name while the project's
progress count stopped advancing for the rest of its life.
"""
import pytest

import src.core.utils as utils
from src.core.project_manager import ProjectManager
from src.database.registry import ProjectRegistry, normalize_db_path


def _rows():
    # Resolved through the module so the conftest redirect into tmp_path applies;
    # a from-import would bind the real user data directory at collection time.
    registry = ProjectRegistry(utils.get_registry_db_path())
    try:
        return registry.list_projects()
    finally:
        registry.close()


def _row_for(db_path: str):
    return next((r for r in _rows() if r["db_path"] == normalize_db_path(db_path)), None)


@pytest.fixture
def project(tmp_path):
    m = ProjectManager.create_new(
        str(tmp_path / "Original"),
        {"project_name": "Original", "num_days": 3, "num_plates": 1},
    )
    yield m
    m.close()


class TestRename:
    def test_registry_follows_the_new_name(self, project):
        project.update_project_info(project_name="Renamed")
        row = _row_for(project.db_path)
        assert row is not None
        assert row["project_name"] == "Renamed"

    def test_the_old_name_does_not_linger(self, project):
        project.update_project_info(project_name="Renamed")
        assert [r["project_name"] for r in _rows()].count("Original") == 0

    def test_one_row_per_project_after_repeated_renames(self, project):
        for name in ("A", "B", "C"):
            project.update_project_info(project_name=name)
        assert len(_rows()) == 1
        assert _row_for(project.db_path)["project_name"] == "C"

    def test_progress_keeps_updating_after_a_rename(self, project):
        """The regression that made this invisible: sync failed silently."""
        project.update_project_info(project_name="Renamed")
        project.set_day_as_completed(1)
        project.set_day_as_completed(2)
        assert _row_for(project.db_path)["completed_days_count"] == 2

    def test_metadata_edits_still_reach_the_registry(self, project):
        project.update_project_info(project_name="Renamed", substance="Copper")
        assert _row_for(project.db_path)["substance"] == "Copper"


class TestOrdinaryUpserts:
    def test_repeat_sync_under_the_same_name_updates_in_place(self, project):
        project.set_day_as_completed(1)
        project.set_day_as_completed(2)
        assert len(_rows()) == 1
        assert _row_for(project.db_path)["completed_days_count"] == 2

    def test_distinct_projects_both_stay_registered(self, tmp_path):
        a = ProjectManager.create_new(
            str(tmp_path / "Alpha"), {"project_name": "Alpha", "num_days": 1}
        )
        b = ProjectManager.create_new(
            str(tmp_path / "Beta"), {"project_name": "Beta", "num_days": 1}
        )
        try:
            names = {r["project_name"] for r in _rows()}
            assert {"Alpha", "Beta"} <= names
        finally:
            a.close()
            b.close()


class TestRegistryIsKeyedOnThePath:
    def test_two_projects_with_the_same_name_both_stay_listed(self, tmp_path):
        a = ProjectManager.create_new(
            str(tmp_path / "Alpha"), {"project_name": "Alpha", "num_days": 1}
        )
        b = ProjectManager.create_new(
            str(tmp_path / "Beta"), {"project_name": "Beta", "num_days": 1}
        )
        try:
            b.update_project_info(project_name="Alpha")
            assert _row_for(a.db_path)["project_name"] == "Alpha"
            assert _row_for(b.db_path)["project_name"] == "Alpha"
            assert len(_rows()) == 2
        finally:
            a.close()
            b.close()

    def test_removing_one_leaves_its_namesake(self, tmp_path):
        a = ProjectManager.create_new(
            str(tmp_path / "Alpha"), {"project_name": "Alpha", "num_days": 1}
        )
        b = ProjectManager.create_new(
            str(tmp_path / "Beta"), {"project_name": "Beta", "num_days": 1}
        )
        try:
            b.update_project_info(project_name="Alpha")
            b.remove_from_registry()
            assert _row_for(b.db_path) is None
            assert _row_for(a.db_path) is not None
        finally:
            a.close()
            b.close()

    def test_a_renamed_project_is_removed_by_path(self, project):
        project.update_project_info(project_name="Renamed")
        project.remove_from_registry()
        assert _rows() == []

    def test_a_name_keyed_registry_is_migrated_on_open(self, tmp_path):
        import sqlite3

        path = str(tmp_path / "legacy.db")
        conn = sqlite3.connect(path)
        conn.execute(
            """CREATE TABLE projects (
                project_name TEXT PRIMARY KEY, db_path TEXT NOT NULL UNIQUE,
                main_researcher TEXT NOT NULL DEFAULT '', substance TEXT NOT NULL DEFAULT '',
                num_days INTEGER NOT NULL DEFAULT 4, completed_days_count INTEGER NOT NULL DEFAULT 0,
                start_date TEXT NOT NULL DEFAULT '', last_modified TEXT NOT NULL)"""
        )
        conn.execute(
            "INSERT INTO projects (project_name, db_path, last_modified) VALUES (?, ?, ?)",
            ("Old", str(tmp_path / "Old" / "Old.db"), "2026-01-01T00:00:00"),
        )
        conn.commit()
        conn.close()

        registry = ProjectRegistry(path)
        try:
            rows = registry.list_projects()
            assert [r["project_name"] for r in rows] == ["Old"]
            assert rows[0]["db_path"] == normalize_db_path(str(tmp_path / "Old" / "Old.db"))
            registry.upsert_project({
                "project_name": "Old", "db_path": str(tmp_path / "Other" / "Other.db"),
                "main_researcher": "", "substance": "", "num_days": 1,
                "completed_days_count": 0, "start_date": "", "last_modified": "2026-02-01T00:00:00",
            })
            assert len(registry.list_projects()) == 2
        finally:
            registry.close()


class TestProgressCountIgnoresDaysBeyondTheTestLength:
    def test_lowering_the_day_count_caps_the_registered_progress(self, project):
        for d in (1, 2, 3):
            project.set_day_as_completed(d)
        project.update_project_info(num_days=2)
        row = _row_for(project.db_path)
        assert row["num_days"] == 2
        assert row["completed_days_count"] == 2
