"""
test_inconsistency_flags.py — The alert on a contradictory well must follow the data.

The flag is raised when a well is dead on one day and alive on the next, and is
cleared when either day is corrected, including by reopening the earlier day.
"""
import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication

from src.core.constants import STATUS_DEAD_EMBRYO, STATUS_LIVE_EMBRYO
from src.core.project_manager import ProjectManager
from src.ui.widgets.experiment_view_widget import ExperimentViewWidget


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def view(app, tmp_path):
    m = ProjectManager.create_new(
        str(tmp_path / "Flags"), {"project_name": "Flags", "num_days": 3, "num_plates": 1}
    )
    v = ExperimentViewWidget(m)
    v._ensure_day_built(1)
    v._ensure_day_built(2)
    yield v
    v.deleteLater()
    m.close()


def _save(view, day, status, well="A1"):
    view.manager.save_well_data(
        day=day, plate_index=1, well_id=well, status=status,
        sublethal_conditions=[], lethal_conditions=[], notes="",
    )
    view._handle_well_update(well, 1, day, status)


def _well(view, day, well="A1"):
    return view.plate_widgets[(day, 1)].well_widgets[well]


def _flagged(view, day, well="A1"):
    return not _well(view, day, well).alert_icon.isHidden()


def _contradict(view):
    _save(view, 1, STATUS_DEAD_EMBRYO)
    _save(view, 2, STATUS_LIVE_EMBRYO)


class TestFlagsFollowTheData:
    def test_flag_appears_on_save_without_finalizing(self, view):
        _contradict(view)
        assert _flagged(view, 2)
        assert not _flagged(view, 1)

    def test_flag_clears_when_the_current_day_is_fixed(self, view):
        _contradict(view)
        _save(view, 2, STATUS_DEAD_EMBRYO)
        assert not _flagged(view, 2)

    def test_flag_clears_when_the_previous_day_is_reopened_and_fixed(self, view):
        _contradict(view)
        view.manager.set_day_as_completed(1)
        view.manager.reopen_day(1)
        _save(view, 1, STATUS_LIVE_EMBRYO)
        assert not _flagged(view, 2)

    def test_flag_clears_after_an_undo(self, view):
        _contradict(view)
        view.manager.save_well_data(
            day=2, plate_index=1, well_id="A1", status=STATUS_DEAD_EMBRYO,
            sublethal_conditions=[], lethal_conditions=[], notes="",
        )
        view.reload_well(2, 1, "A1")
        assert not _flagged(view, 2)

    def test_other_wells_are_not_flagged(self, view):
        _contradict(view)
        assert not _flagged(view, 2, "A2")


class TestFlagTooltip:
    def test_flag_survives_a_refresh_with_its_text(self, view):
        _contradict(view)
        view.refresh_view()
        assert _flagged(view, 2)
        tip = _well(view, 2).toolTip()
        assert tip.startswith("INCONSISTENCY:")
        assert "dead embryo cannot be alive" in tip
        assert "Well A1" in tip

    def test_repeated_flagging_does_not_stack_the_prefix(self, view):
        _contradict(view)
        for _ in range(3):
            view.refresh_view()
            _save(view, 2, STATUS_LIVE_EMBRYO)
        assert _well(view, 2).toolTip().count("INCONSISTENCY:") == 1

    def test_tooltip_loses_the_prefix_once_fixed(self, view):
        _contradict(view)
        _save(view, 2, STATUS_DEAD_EMBRYO)
        assert "INCONSISTENCY" not in _well(view, 2).toolTip()


class TestFinalizeCheckStillWorks:
    def test_messages_match_the_flagged_wells(self, view):
        _contradict(view)
        msgs = view._check_inconsistencies(2)
        assert len(msgs) == 1
        assert msgs[0].startswith("Well A1 (Plate 1)")

    def test_day_one_has_nothing_to_compare_against(self, view):
        assert view._check_inconsistencies(1) == []
