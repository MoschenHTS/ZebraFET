"""
test_status_propagation.py — Verify that propagate_day_data carries statuses
correctly and that IRREVERSIBLE_STATUSES prevents overwriting terminal states.
"""
import pytest
from src.core.project_manager import ProjectManager
from src.core.constants import (
    STATUS_LIVE_EMBRYO, STATUS_DEAD_EMBRYO,
    STATUS_LIVE_HATCHED, STATUS_DEAD_HATCHED,
    STATUS_ABSENT, IRREVERSIBLE_STATUSES,
)


INITIAL_DATA = {
    "project_name": "TestProp",
    "num_days": 4,
    "num_plates": 1,
}

CONC_ID = "ctrl"
CONCENTRATIONS = [
    {"id": CONC_ID, "type": "Control", "value": 0.0,
     "replicates": 1, "wells": 12, "per_plate": True},
]


@pytest.fixture
def manager(tmp_path):
    m = ProjectManager.create_new(str(tmp_path / "TestProp"), INITIAL_DATA)
    m.set_concentrations(CONCENTRATIONS, required_embryos=12, required_plates=1)
    layout = {"1": {"A1": CONC_ID, "A2": CONC_ID, "A3": CONC_ID}}
    m.commit_plate_layout(layout)
    yield m
    m.close()


def save(manager, day, well_id, status, sublethal=None):
    manager.save_well_data(
        day=day, plate_index=1, well_id=well_id,
        status=status,
        sublethal_conditions=sublethal or [],
        lethal_conditions=[],
        notes="",
    )


class TestPropagateDayData:
    def test_propagates_live_status_to_next_day(self, manager):
        save(manager, 1, "A1", STATUS_LIVE_EMBRYO)
        manager.propagate_day_data(from_day=1, to_day=2)
        wd = manager.get_well_data(2, 1, "A1")
        assert wd["status"] == STATUS_LIVE_EMBRYO

    def test_propagates_dead_status_to_next_day(self, manager):
        save(manager, 1, "A1", STATUS_DEAD_EMBRYO)
        manager.propagate_day_data(from_day=1, to_day=2)
        wd = manager.get_well_data(2, 1, "A1")
        assert wd["status"] == STATUS_DEAD_EMBRYO

    def test_propagates_hatched_status(self, manager):
        save(manager, 1, "A1", STATUS_LIVE_HATCHED)
        manager.propagate_day_data(from_day=1, to_day=2)
        wd = manager.get_well_data(2, 1, "A1")
        assert wd["status"] == STATUS_LIVE_HATCHED

    def test_propagate_does_not_overwrite_existing_day(self, manager):
        """propagate_day_data is a no-op when the target day already has observations."""
        save(manager, 1, "A1", STATUS_DEAD_EMBRYO)
        save(manager, 2, "A1", STATUS_LIVE_EMBRYO)  # already entered
        manager.propagate_day_data(from_day=1, to_day=2)
        wd = manager.get_well_data(2, 1, "A1")
        assert wd["status"] == STATUS_LIVE_EMBRYO  # unchanged

    def test_propagate_multiple_wells(self, manager):
        save(manager, 1, "A1", STATUS_DEAD_EMBRYO)
        save(manager, 1, "A2", STATUS_LIVE_HATCHED)
        save(manager, 1, "A3", STATUS_LIVE_EMBRYO)
        manager.propagate_day_data(from_day=1, to_day=2)
        assert manager.get_well_data(2, 1, "A1")["status"] == STATUS_DEAD_EMBRYO
        assert manager.get_well_data(2, 1, "A2")["status"] == STATUS_LIVE_HATCHED
        assert manager.get_well_data(2, 1, "A3")["status"] == STATUS_LIVE_EMBRYO

    def test_propagate_clears_notes(self, manager):
        """Propagation should carry status but not copy notes."""
        manager.save_well_data(
            day=1, plate_index=1, well_id="A1",
            status=STATUS_LIVE_EMBRYO,
            sublethal_conditions=[], lethal_conditions=[],
            notes="Some observation note",
        )
        manager.propagate_day_data(from_day=1, to_day=2)
        wd = manager.get_well_data(2, 1, "A1")
        assert wd.get("notes", "") == ""


class TestIrreversibleStatuses:
    def test_dead_is_irreversible(self):
        assert STATUS_DEAD_EMBRYO in IRREVERSIBLE_STATUSES

    def test_dead_hatched_is_irreversible(self):
        assert STATUS_DEAD_HATCHED in IRREVERSIBLE_STATUSES

    def test_absent_is_irreversible(self):
        assert STATUS_ABSENT in IRREVERSIBLE_STATUSES

    def test_live_embryo_is_not_irreversible(self):
        assert STATUS_LIVE_EMBRYO not in IRREVERSIBLE_STATUSES

    def test_live_hatched_is_not_irreversible(self):
        assert STATUS_LIVE_HATCHED not in IRREVERSIBLE_STATUSES

    def test_save_overwrites_with_any_status(self, manager):
        """
        ProjectManager.save_well_data itself does not enforce irreversibility —
        that guard lives in WellEditorWidget._propagate_states.
        Verify that a direct DB save CAN overwrite (the widget layer enforces the rule).
        """
        save(manager, 1, "A1", STATUS_DEAD_EMBRYO)
        save(manager, 1, "A1", STATUS_LIVE_EMBRYO)
        wd = manager.get_well_data(1, 1, "A1")
        assert wd["status"] == STATUS_LIVE_EMBRYO


def auto_flags(manager, day):
    return {r["well_id"]: r["auto_filled"] for r in manager._conn.execute(
        "SELECT well_id, auto_filled FROM well_observations WHERE day=?", (day,))}


class TestCarryForwardCoverage:
    def test_partial_day_is_completed_per_well(self, manager):
        save(manager, 1, "A1", STATUS_DEAD_EMBRYO)
        save(manager, 2, "A3", STATUS_LIVE_HATCHED)
        manager.propagate_day_data(from_day=1, to_day=2)
        assert manager.get_well_data(2, 1, "A1")["status"] == STATUS_DEAD_EMBRYO
        assert manager.get_well_data(2, 1, "A2")["status"] == STATUS_LIVE_EMBRYO
        assert manager.get_well_data(2, 1, "A3")["status"] == STATUS_LIVE_HATCHED

    def test_photo_on_one_well_does_not_block_the_rest(self, manager):
        save(manager, 1, "A1", STATUS_DEAD_EMBRYO)
        manager._ensure_observation_row(2, 1, "A2")
        manager.propagate_day_data(from_day=1, to_day=2)
        assert manager.get_well_data(2, 1, "A1")["status"] == STATUS_DEAD_EMBRYO

    def test_skipped_day_still_inherits(self, manager):
        save(manager, 1, "A1", STATUS_DEAD_EMBRYO)
        manager.propagate_day_data(from_day=2, to_day=3)
        assert manager.get_well_data(3, 1, "A1")["status"] == STATUS_DEAD_EMBRYO

    def test_lethal_conditions_follow_dead_wells(self, manager):
        manager.save_well_data(1, 1, "A1", STATUS_DEAD_EMBRYO, [], ["Coagulation"], "")
        manager.propagate_day_data(from_day=1, to_day=2)
        assert manager.get_well_data(2, 1, "A1")["lethal_conditions"] == ["Coagulation"]


class TestReopenKeepsLaterDays:
    def _three_days(self, manager):
        save(manager, 1, "A1", STATUS_LIVE_EMBRYO)
        manager.finalize_day(1)
        manager.propagate_day_data(from_day=1, to_day=2)
        manager.finalize_day(2)
        manager.propagate_day_data(from_day=2, to_day=3)

    def test_reopen_keeps_carried_dead_wells_on_later_days(self, manager):
        save(manager, 1, "A1", STATUS_DEAD_EMBRYO)
        manager.finalize_day(1)
        manager.propagate_day_data(from_day=1, to_day=2)
        manager.finalize_day(2)
        manager.reopen_day(1)
        assert manager.get_well_data(2, 1, "A1")["status"] == STATUS_DEAD_EMBRYO

    def test_edit_on_reopened_day_reaches_derived_rows_only(self, manager):
        self._three_days(manager)
        save(manager, 3, "A2", STATUS_LIVE_HATCHED)
        manager.reopen_day(1)
        save(manager, 1, "A1", STATUS_DEAD_EMBRYO)
        save(manager, 1, "A2", STATUS_DEAD_EMBRYO)
        assert manager.get_well_data(2, 1, "A1")["status"] == STATUS_DEAD_EMBRYO
        assert manager.get_well_data(3, 1, "A1")["status"] == STATUS_DEAD_EMBRYO
        assert manager.get_well_data(3, 1, "A2")["status"] == STATUS_LIVE_HATCHED

    def test_hand_entered_row_seeds_the_next_day(self, manager):
        self._three_days(manager)
        manager.reopen_day(2)
        save(manager, 2, "A3", STATUS_DEAD_EMBRYO)
        assert manager.get_well_data(3, 1, "A3")["status"] == STATUS_DEAD_EMBRYO
        assert auto_flags(manager, 3)["A3"] == 1

    def test_untouched_wells_stay_alive_and_derived(self, manager):
        self._three_days(manager)
        manager.reopen_day(1)
        assert manager.get_well_data(2, 1, "A2")["status"] == STATUS_LIVE_EMBRYO
        assert auto_flags(manager, 2)["A2"] == 1

    def test_finalize_does_not_touch_hand_entered_rows(self, manager):
        save(manager, 1, "A1", STATUS_DEAD_EMBRYO)
        manager.finalize_day(1)
        assert auto_flags(manager, 1)["A1"] == 0
        assert auto_flags(manager, 1)["A2"] == 1


class TestCarryForwardEdges:
    def test_jumping_straight_to_a_later_day_inherits_through_the_gap(self, manager):
        save(manager, 1, "A1", STATUS_DEAD_EMBRYO)
        manager.propagate_day_data(from_day=2, to_day=3)
        assert manager.get_well_data(3, 1, "A1")["status"] == STATUS_DEAD_EMBRYO

    def test_an_unscored_first_day_gains_no_rows(self, manager):
        save(manager, 1, "A1", STATUS_DEAD_EMBRYO)
        manager.propagate_day_data(from_day=1, to_day=2)
        assert manager.get_well_data(1, 1, "A2") == {}
        assert manager.get_well_data(2, 1, "A2")["status"] == STATUS_LIVE_EMBRYO

    def test_propagation_is_idempotent(self, manager):
        save(manager, 1, "A1", STATUS_DEAD_EMBRYO)
        manager.propagate_day_data(from_day=1, to_day=3)
        before = manager._conn.execute("SELECT COUNT(*) FROM well_observations").fetchone()[0]
        manager.propagate_day_data(from_day=1, to_day=3)
        after = manager._conn.execute("SELECT COUNT(*) FROM well_observations").fetchone()[0]
        assert before == after

    def test_a_derived_well_made_alive_again_clears_its_lethal_conditions(self, manager):
        manager.save_well_data(1, 1, "A1", STATUS_DEAD_EMBRYO, [], ["Coagulation"], "")
        manager.propagate_day_data(from_day=1, to_day=2)
        manager.save_well_data(1, 1, "A1", STATUS_LIVE_EMBRYO, [], [], "")
        assert manager.get_well_data(2, 1, "A1")["status"] == STATUS_LIVE_EMBRYO
        assert manager.get_well_data(2, 1, "A1")["lethal_conditions"] == []


class TestUnmappedWells:
    def test_a_scored_well_without_a_concentration_still_carries_forward(self, manager):
        save(manager, 1, "H12", STATUS_DEAD_EMBRYO)
        manager.propagate_day_data(from_day=1, to_day=2)
        assert manager.get_well_data(2, 1, "H12")["status"] == STATUS_DEAD_EMBRYO

    def test_unscored_unmapped_wells_get_no_rows(self, manager):
        save(manager, 1, "A1", STATUS_LIVE_EMBRYO)
        manager.propagate_day_data(from_day=1, to_day=2)
        assert manager.get_well_data(2, 1, "H12") == {}
