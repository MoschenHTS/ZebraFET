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


def test_day_review_shows_notes_containing_angle_brackets(view, monkeypatch):
    from PySide6.QtWidgets import QDialog, QTextEdit

    shown = []

    def capture(dialog):
        shown.append(dialog.findChild(QTextEdit).toPlainText())
        return 0

    monkeypatch.setattr(QDialog, "exec", capture)
    view.manager.save_well_data(
        day=1, plate_index=1, well_id="A1", status=STATUS_DEAD_EMBRYO,
        sublethal_conditions=[], lethal_conditions=[], notes="dead at <3 hpf",
    )
    view._review_day(1)
    assert "dead at <3 hpf" in shown[0]


class TestWaterQualityDialog:
    def _run(self, view, monkeypatch, entries):
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLineEdit, QMessageBox

        warned = []
        monkeypatch.setattr(QMessageBox, "warning", lambda *args: warned.append(args[2]))
        monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Yes)

        def fill_and_save(dialog):
            edits = dialog.findChildren(QLineEdit)
            for edit, text in zip(edits, entries):
                edit.setText(text)
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Save).click()
            return QDialog.DialogCode.Accepted if dialog.result() else QDialog.DialogCode.Rejected

        monkeypatch.setattr(QDialog, "exec", fill_and_save)
        view._edit_water_quality(1)
        return warned

    def test_text_that_is_not_a_number_is_refused(self, view, monkeypatch):
        warned = self._run(view, monkeypatch, ["abc", "", "", "", ""])
        assert warned and "Temperature" in warned[0]
        assert view.manager.get_water_quality_log() == {}

    def test_a_negative_value_is_refused(self, view, monkeypatch):
        warned = self._run(view, monkeypatch, ["", "", "-7", "", ""])
        assert warned and "pH" in warned[0]

    def test_valid_measurements_are_saved(self, view, monkeypatch):
        warned = self._run(view, monkeypatch, ["26.1", "92", "7.4", "", ""])
        assert warned == []
        assert view.manager.get_water_quality_log()[1]["temperature"] == "26.1"


def test_finalize_lists_a_limited_number_of_inconsistencies(view, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    messages = [f"Well A{i} (Plate 1): Inconsistent state" for i in range(1, 31)]
    monkeypatch.setattr(view, "_check_inconsistencies", lambda day: messages)
    monkeypatch.setattr(view, "_is_day_complete", lambda day: day == 1)
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: shown.append(args[2]))

    view._handle_finalize_button_click(2)

    assert "A12 (Plate 1)" in shown[0] and "A13 (Plate 1)" not in shown[0]
    assert "and 18 more" in shown[0]
