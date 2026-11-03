"""
test_sublethal_carry.py — Sublethal findings follow into later days of new projects.

Derived (auto_filled=1) rows carry a well's status, its lethal endpoints once
dead and, when the project's carry_sublethal switch is on, its sublethal
conditions. The switch (schema v14) is on for projects created from 2.3.0 and off
for earlier ones.
"""
import sqlite3

import pytest

from src.core.constants import STATUS_DEAD_EMBRYO, STATUS_LIVE_EMBRYO
from src.core.project_manager import ProjectManager
from src.database.schema import CURRENT_SCHEMA_VERSION

CONC = [{"id": "ctrl", "type": "Control", "value": 0.0,
         "replicates": 1, "wells": 12, "per_plate": True}]
LAYOUT = {"1": {"A1": "ctrl", "A2": "ctrl"}}
OEDEMA = "Yolk sac oedema"
TAIL = "Tail malformation"


def _prepare(m):
    m.set_concentrations(CONC, required_embryos=12, required_plates=1)
    m.commit_plate_layout(LAYOUT)
    return m


def save(manager, day, well, status=STATUS_LIVE_EMBRYO, sublethal=()):
    manager.save_well_data(
        day=day, plate_index=1, well_id=well, status=status,
        sublethal_conditions=list(sublethal), lethal_conditions=[], notes="",
    )


def conditions(manager, day, well="A1"):
    return sorted(manager.get_well_data(day, 1, well)["sublethal_conditions"])


@pytest.fixture
def new_project(tmp_path):
    m = _prepare(ProjectManager.create_new(
        str(tmp_path / "New"), {"project_name": "New", "num_days": 4, "num_plates": 1}))
    yield m
    m.close()


@pytest.fixture
def legacy_project(tmp_path):
    """A project from before the switch: v13 on disk, flag off."""
    path = str(tmp_path / "Old")
    m = ProjectManager.create_new(path, {"project_name": "Old", "num_days": 4, "num_plates": 1})
    db_path = m.db_path
    m.close()
    with sqlite3.connect(db_path) as conn:
        conn.execute("ALTER TABLE project DROP COLUMN carry_sublethal")
        conn.execute("UPDATE schema_version SET version = 13")
    m = _prepare(ProjectManager(path))
    yield m
    m.close()


class TestNewProjectsCarryFindings:
    def test_the_switch_is_on(self, new_project):
        assert new_project.carries_sublethal() is True
        assert new_project.get_full_project_data()["carry_sublethal"] is True

    def test_a_finding_reaches_the_following_days(self, new_project):
        save(new_project, 1, "A1", sublethal=[OEDEMA])
        new_project.propagate_day_data(1, 2)
        new_project.propagate_day_data(2, 3)
        assert conditions(new_project, 2) == [OEDEMA]
        assert conditions(new_project, 3) == [OEDEMA]

    def test_carried_rows_stay_derived(self, new_project):
        save(new_project, 1, "A1", sublethal=[OEDEMA])
        new_project.propagate_day_data(1, 2)
        assert new_project.get_well_data(2, 1, "A1")["auto_filled"] == 1

    def test_a_change_on_the_earlier_day_replaces_the_carried_finding(self, new_project):
        save(new_project, 1, "A1", sublethal=[OEDEMA])
        new_project.propagate_day_data(1, 2)
        save(new_project, 1, "A1", sublethal=[TAIL])
        assert conditions(new_project, 2) == [TAIL]

    def test_clearing_the_earlier_day_clears_the_carried_finding(self, new_project):
        save(new_project, 1, "A1", sublethal=[OEDEMA])
        new_project.propagate_day_data(1, 2)
        save(new_project, 1, "A1", sublethal=[])
        assert conditions(new_project, 2) == []

    def test_unticking_on_a_later_day_sticks(self, new_project):
        save(new_project, 1, "A1", sublethal=[OEDEMA])
        new_project.propagate_day_data(1, 2)
        save(new_project, 2, "A1", sublethal=[])
        save(new_project, 1, "A1", sublethal=[OEDEMA, TAIL])
        assert conditions(new_project, 2) == []

    def test_a_hand_entered_finding_is_left_alone(self, new_project):
        save(new_project, 2, "A1", sublethal=[TAIL])
        save(new_project, 1, "A1", sublethal=[OEDEMA])
        assert conditions(new_project, 2) == [TAIL]

    def test_other_wells_are_unaffected(self, new_project):
        save(new_project, 1, "A1", sublethal=[OEDEMA])
        new_project.propagate_day_data(1, 2)
        assert conditions(new_project, 2, "A2") == []

    def test_finalizing_materializes_the_carried_finding(self, new_project):
        save(new_project, 1, "A1", sublethal=[OEDEMA])
        new_project.finalize_day(1)
        new_project.finalize_day(2)
        assert conditions(new_project, 2) == [OEDEMA]

    def test_lethal_endpoints_still_carry_for_dead_wells(self, new_project):
        new_project.save_well_data(
            day=1, plate_index=1, well_id="A1", status=STATUS_DEAD_EMBRYO,
            sublethal_conditions=[OEDEMA], lethal_conditions=["Coagulation"], notes="")
        new_project.propagate_day_data(1, 2)
        wd = new_project.get_well_data(2, 1, "A1")
        assert wd["lethal_conditions"] == ["Coagulation"]
        assert wd["sublethal_conditions"] == [OEDEMA]

    def test_the_photo_fallback_row_carries_it_too(self, new_project):
        save(new_project, 1, "A1", sublethal=[OEDEMA])
        new_project._ensure_observation_row(2, 1, "A1")
        assert conditions(new_project, 2) == [OEDEMA]


class TestExistingProjectsAreUnchanged:
    def test_the_switch_is_off(self, legacy_project):
        assert legacy_project.carries_sublethal() is False
        assert legacy_project.get_full_project_data()["carry_sublethal"] is False

    def test_nothing_is_carried(self, legacy_project):
        save(legacy_project, 1, "A1", sublethal=[OEDEMA])
        legacy_project.propagate_day_data(1, 2)
        assert conditions(legacy_project, 2) == []

    def test_the_photo_fallback_row_carries_nothing(self, legacy_project):
        save(legacy_project, 1, "A1", sublethal=[OEDEMA])
        legacy_project._ensure_observation_row(2, 1, "A1")
        assert conditions(legacy_project, 2) == []

    def test_a_bare_manager_on_a_fresh_database_stays_off(self, tmp_path):
        (tmp_path / "Bare").mkdir()
        m = ProjectManager(str(tmp_path / "Bare"))
        try:
            assert m.carries_sublethal() is False
        finally:
            m.close()


class TestMigrationToV14:
    def test_the_column_is_added_with_the_switch_off(self, legacy_project):
        row = legacy_project._conn.execute(
            "SELECT carry_sublethal FROM project WHERE id = 1").fetchone()
        assert row[0] == 0
        version = legacy_project._conn.execute(
            "SELECT version FROM schema_version").fetchone()[0]
        assert version == CURRENT_SCHEMA_VERSION == 14

    def test_a_project_that_already_has_the_column_still_opens(self, tmp_path):
        path = str(tmp_path / "Dup")
        m = ProjectManager.create_new(path, {"project_name": "Dup", "num_days": 2})
        db_path = m.db_path
        m.close()
        with sqlite3.connect(db_path) as conn:
            conn.execute("UPDATE schema_version SET version = 13")
        m = ProjectManager(path)
        try:
            assert m.carries_sublethal() is True
        finally:
            m.close()
