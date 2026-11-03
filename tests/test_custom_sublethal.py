"""
test_custom_sublethal.py — A sublethal condition typed once is offered everywhere.

Custom conditions are remembered per computer, and conditions already recorded
in the open project are offered too. Names are normalized so that case variants
do not split an endpoint in the statistics, and the analysis query joins
condition names with CONDITION_SEPARATOR so a name may contain a comma.
"""
import pytest
from PySide6.QtWidgets import QApplication

import src.core.utils as utils
from src.core.constants import CONDITION_SEPARATOR, NON_LETHAL_ENDPOINTS
from src.core.project_manager import ProjectManager
from src.ui.widgets.well_editor_widget import WellEditorWidget


@pytest.fixture(scope="module")
def qapp():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def manager(tmp_path):
    m = ProjectManager.create_new(
        str(tmp_path / "Custom"), {"project_name": "Custom", "num_days": 2, "num_plates": 1}
    )
    yield m
    m.close()


@pytest.fixture
def editor(qapp, manager):
    widget = WellEditorWidget(manager)
    yield widget
    widget.deleteLater()


def offered(editor):
    return [cb.text() for cb in editor.sublethal_checkboxes]


def type_condition(editor, text):
    editor.new_sublethal_input.setText(text)
    editor._add_new_sublethal_condition()


class TestComputerWideList:
    def test_starts_empty(self, qapp):
        assert utils.get_custom_sublethal_conditions() == []

    def test_added_names_persist_in_order(self, qapp):
        utils.add_custom_sublethal_condition("Curved notochord")
        utils.add_custom_sublethal_condition("Cardiac arrhythmia")
        assert utils.get_custom_sublethal_conditions() == ["Curved notochord", "Cardiac arrhythmia"]

    def test_case_variant_reuses_the_existing_spelling(self, qapp):
        utils.add_custom_sublethal_condition("Curved notochord")
        assert utils.add_custom_sublethal_condition("CURVED   notochord") == "Curved notochord"
        assert utils.get_custom_sublethal_conditions() == ["Curved notochord"]

    def test_a_predefined_name_is_not_added_to_the_list(self, qapp):
        assert utils.add_custom_sublethal_condition("yolk SAC oedema") == "Yolk sac oedema"
        assert utils.get_custom_sublethal_conditions() == []


class TestEditorOffersCustomConditions:
    def test_condition_typed_on_one_well_is_offered_on_another(self, editor):
        editor.set_active_well("A1", 1, 1)
        type_condition(editor, "Curved notochord")
        editor.set_active_well("A2", 1, 1)
        assert "Curved notochord" in offered(editor)
        assert not next(cb for cb in editor.sublethal_checkboxes
                        if cb.text() == "Curved notochord").isChecked()

    def test_condition_is_offered_in_another_project(self, qapp, editor, tmp_path):
        editor.set_active_well("A1", 1, 1)
        type_condition(editor, "Curved notochord")

        other = ProjectManager.create_new(
            str(tmp_path / "Other"), {"project_name": "Other", "num_days": 1}
        )
        try:
            fresh = WellEditorWidget(other)
            fresh.set_active_well("A1", 1, 1)
            assert "Curved notochord" in offered(fresh)
            fresh.deleteLater()
        finally:
            other.close()

    def test_typing_saves_the_condition_on_the_well(self, editor, manager):
        editor.set_active_well("A1", 1, 1)
        type_condition(editor, "Curved notochord")
        assert "Curved notochord" in manager.get_well_data(1, 1, "A1")["sublethal_conditions"]

    def test_conditions_recorded_in_the_project_are_offered(self, qapp, manager):
        manager.save_well_data(
            day=1, plate_index=1, well_id="B2", status="Live Embryo",
            sublethal_conditions=["Imported finding"], lethal_conditions=[], notes="",
        )
        fresh = WellEditorWidget(manager)
        fresh.set_active_well("A1", 1, 1)
        assert "Imported finding" in offered(fresh)
        fresh.deleteLater()

    def test_a_comma_is_rejected_inline(self, editor, manager):
        editor.set_active_well("A1", 1, 1)
        type_condition(editor, "Tail, bent")
        assert "Tail, bent" not in offered(editor)
        assert not editor.sublethal_message.isHidden()
        assert utils.get_custom_sublethal_conditions() == []

    def test_a_case_variant_ticks_the_existing_box(self, editor, manager):
        editor.set_active_well("A1", 1, 1)
        type_condition(editor, "pericardial OEDEMA")
        assert offered(editor).count("Pericardial oedema") == 1
        assert "pericardial OEDEMA" not in offered(editor)
        assert "Pericardial oedema" in manager.get_well_data(1, 1, "A1")["sublethal_conditions"]
        assert utils.get_custom_sublethal_conditions() == []

    def test_a_case_variant_of_a_custom_name_reuses_its_spelling(self, editor):
        editor.set_active_well("A1", 1, 1)
        type_condition(editor, "Curved notochord")
        type_condition(editor, "CURVED NOTOCHORD")
        assert offered(editor).count("Curved notochord") == 1
        assert len([c for c in offered(editor) if c.casefold() == "curved notochord"]) == 1


class TestAnalysisQueryKeepsNamesWhole:
    def _save(self, manager, conditions):
        manager.set_concentrations(
            [{"id": "Co1", "type": "Control", "value": 0.0, "replicates": 1, "wells": 1}],
            required_embryos=1, required_plates=1)
        manager.commit_plate_layout({1: {"A1": "Co1"}})
        manager.save_well_data(
            day=1, plate_index=1, well_id="A1", status="Live Embryo",
            sublethal_conditions=conditions, lethal_conditions=[], notes="",
        )

    def test_a_name_with_a_comma_stays_one_condition(self, manager):
        self._save(manager, ["Tail, bent", "Yolk sac oedema"])
        row = manager.get_all_well_observations_with_layout()[0]
        assert sorted(row["sublethal_conditions"].split(CONDITION_SEPARATOR)) == [
            "Tail, bent", "Yolk sac oedema"]
        assert row["sublethal_count"] == 2

    def test_a_well_without_conditions_reads_as_none(self, manager):
        self._save(manager, [])
        row = manager.get_all_well_observations_with_layout()[0]
        assert row["sublethal_conditions"] is None
        assert row["sublethal_count"] == 0
        assert row["lethal_conditions"] is None


class TestCustomConditionsReachTheStatistics:
    def test_a_custom_condition_is_an_endpoint(self, monkeypatch):
        import tests.test_analysis_worker as taw
        monkeypatch.setattr(taw, "MALFORMATIONS", "Curved notochord")
        stats = taw.run_worker()["sublethal_stats"]
        assert "Curved notochord" in str(stats)

    def test_a_legacy_name_with_a_comma_stays_one_endpoint(self, monkeypatch):
        import tests.test_analysis_worker as taw
        monkeypatch.setattr(taw, "MALFORMATIONS", "Tail, bent")
        stats = taw.run_worker()["sublethal_stats"]
        assert "Tail, bent" in str(stats)
        assert "bent" not in str(stats).replace("Tail, bent", "")
