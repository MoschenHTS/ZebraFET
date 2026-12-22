"""
test_measured_concentrations.py: nominal and measured concentrations are recorded
side by side, the chosen basis drives the estimates, and the exports and the report
say which values were used.
"""
import copy
import os
import sqlite3

import pytest
from docx import Document

from PySide6.QtWidgets import QApplication

from src.core.biostatistics import resolve_concentrations
from src.core.constants import CONCENTRATION_BASIS_MEASURED, CONCENTRATION_BASIS_NOMINAL
from src.core.project_manager import ProjectManager
from src.export.analysis_export import export_analysis
from src.export.report_generator import ReportGenerator
from src.ui.widgets.results_analysis_widget import AnalysisWorker

import test_analysis_worker as base
from test_report_generator import minimal_snapshot, minimal_analysis  # noqa: F401  (fixtures)

GROUPS = [
    {"id": "Co1", "type": "Control", "value": 0.0, "measured_value": None},
    {"id": "C1", "type": "Substrate", "value": 10.0, "measured_value": 8.0},
    {"id": "C2", "type": "Substrate", "value": 20.0, "measured_value": None},
    {"id": "C3", "type": "Substrate", "value": 40.0, "measured_value": 0.0},
]


class TestResolver:
    def test_nominal_basis_keeps_every_value(self):
        resolved = resolve_concentrations(GROUPS, CONCENTRATION_BASIS_NOMINAL)
        assert [c["value"] for c in resolved] == [0.0, 10.0, 20.0, 40.0]
        assert {c["basis_used"] for c in resolved} == {CONCENTRATION_BASIS_NOMINAL}

    def test_measured_basis_replaces_only_usable_substance_values(self):
        resolved = {c["id"]: c for c in resolve_concentrations(GROUPS, CONCENTRATION_BASIS_MEASURED)}
        assert resolved["C1"]["value"] == 8.0
        assert resolved["C1"]["basis_used"] == CONCENTRATION_BASIS_MEASURED
        assert resolved["C2"]["value"] == 20.0
        assert resolved["C2"]["basis_used"] == CONCENTRATION_BASIS_NOMINAL
        assert resolved["C3"]["value"] == 40.0  # a measured zero cannot be placed on a log axis
        assert resolved["Co1"]["value"] == 0.0

    def test_deviation_is_relative_to_nominal(self):
        resolved = {c["id"]: c for c in resolve_concentrations(GROUPS, CONCENTRATION_BASIS_MEASURED)}
        assert resolved["C1"]["deviation_pct"] == pytest.approx(-20.0)
        assert resolved["Co1"]["deviation_pct"] is None
        assert resolved["C2"]["deviation_pct"] is None

    def test_a_measured_zero_is_recorded_but_marked_unusable(self):
        resolved = {c["id"]: c for c in resolve_concentrations(GROUPS, CONCENTRATION_BASIS_MEASURED)}
        assert resolved["C3"]["measured_unusable"] is True
        assert resolved["C3"]["measured_value"] == 0.0
        assert not resolved["C1"]["measured_unusable"] and not resolved["Co1"]["measured_unusable"]

    def test_the_input_is_not_modified(self):
        original = copy.deepcopy(GROUPS)
        resolve_concentrations(GROUPS, CONCENTRATION_BASIS_MEASURED)
        assert GROUPS == original


class TestPersistence:
    def make(self, tmp_path):
        return ProjectManager.create_new(str(tmp_path / "M"), {"project_name": "M", "num_days": 2})

    def test_measured_values_and_basis_round_trip(self, tmp_path):
        m = self.make(tmp_path)
        try:
            m.set_concentrations(GROUPS, 20, 1)
            by_id = {c["id"]: c for c in m.get_concentrations()}
            assert by_id["C1"]["measured_value"] == 8.0
            assert by_id["C2"]["measured_value"] is None
            assert m.get_project_info()["concentration_basis"] == CONCENTRATION_BASIS_NOMINAL
            m.update_project_info(concentration_basis=CONCENTRATION_BASIS_MEASURED)
            assert m.get_full_project_data()["concentration_basis"] == CONCENTRATION_BASIS_MEASURED
        finally:
            m.close()

    def test_a_version_14_project_gains_the_columns_without_changing_values(self, tmp_path):
        m = self.make(tmp_path)
        m.set_concentrations(GROUPS, 20, 1)
        db_path = m.db_path
        m.close()
        with sqlite3.connect(db_path) as conn:
            conn.execute("ALTER TABLE concentration_groups DROP COLUMN measured_value")
            conn.execute("ALTER TABLE project DROP COLUMN concentration_basis")
            conn.execute("UPDATE schema_version SET version = 14")
        reopened = ProjectManager(str(tmp_path / "M"))
        try:
            assert os.path.exists(f"{db_path}.pre-migration-v14.bak")
            by_id = {c["id"]: c for c in reopened.get_concentrations()}
            assert by_id["C2"]["value"] == 20.0
            assert by_id["C2"]["measured_value"] is None
            assert reopened.get_project_info()["concentration_basis"] == CONCENTRATION_BASIS_NOMINAL
        finally:
            reopened.close()


def run_with_basis(basis, scale=2.0):
    rows, layout, concentrations = base.build_observations()
    for c in concentrations:
        if c["type"] == "Substrate":
            c["measured_value"] = c["value"] * scale
    worker = AnalysisWorker(
        rows, layout, concentrations,
        {"concentration_unit": "mg/L", "num_days": 4, "concentration_basis": basis}, "4",
    )
    results = {}
    worker.finished.connect(results.update)
    worker.run()
    return results


class TestAnalysisFollowsTheBasis:
    def test_the_lc50_moves_with_the_concentrations_used(self):
        nominal = run_with_basis(CONCENTRATION_BASIS_NOMINAL)
        measured = run_with_basis(CONCENTRATION_BASIS_MEASURED)
        ratio = measured["lc50_results"]["lc50_numeric"] / nominal["lc50_results"]["lc50_numeric"]
        assert ratio == pytest.approx(2.0, rel=0.02)

    def test_counts_and_the_noec_group_are_unchanged_by_a_uniform_rescaling(self):
        nominal = run_with_basis(CONCENTRATION_BASIS_NOMINAL)
        measured = run_with_basis(CONCENTRATION_BASIS_MEASURED)
        assert (nominal["summary_df"]["dead"].tolist() == measured["summary_df"]["dead"].tolist())
        assert measured["noec_loec_results"]["noec_numeric"] == pytest.approx(
            2.0 * nominal["noec_loec_results"]["noec_numeric"])

    def test_the_results_name_the_basis_and_both_values(self):
        results = run_with_basis(CONCENTRATION_BASIS_MEASURED)
        assert results["concentration_basis"] == CONCENTRATION_BASIS_MEASURED
        c1 = next(c for c in results["concentration_table"] if c["id"] == "C1")
        assert (c1["nominal_value"], c1["measured_value"], c1["value"]) == (1.0, 2.0, 2.0)

    def test_export_lists_both_values_and_the_one_used(self, tmp_path):
        results = run_with_basis(CONCENTRATION_BASIS_MEASURED)
        written = export_analysis(results, {"project_name": "M", "concentration_unit": "mg/L"},
                                  str(tmp_path))
        assert "concentrations.csv" in written
        text = (tmp_path / "concentrations.csv").read_text(encoding="utf-8-sig")
        assert "used_for_estimation" in text and "measured" in text


class TestExportNote:
    def test_a_measured_zero_is_explained_in_the_export(self, tmp_path):
        results = {"concentration_basis": CONCENTRATION_BASIS_MEASURED,
                   "concentration_table": resolve_concentrations(GROUPS, CONCENTRATION_BASIS_MEASURED)}
        from src.export.analysis_export import _concentration_table
        table = _concentration_table(results).set_index("group_id")
        assert table.loc["C3", "note"] == "measured value not above zero"
        assert table.loc["C1", "note"] == ""


class TestReport:
    def snapshot(self, minimal_snapshot, basis):
        snap = copy.deepcopy(minimal_snapshot)
        snap["concentration_basis"] = basis
        for c in snap["concentration_settings"]["concentrations"]:
            if c["id"] == "s1":
                c["measured_value"] = 0.8
        return snap

    def test_the_report_states_the_basis_and_tabulates_both_values(
            self, tmp_path, minimal_snapshot, minimal_analysis):
        out = str(tmp_path / "r.docx")
        snap = self.snapshot(minimal_snapshot, CONCENTRATION_BASIS_MEASURED)
        ReportGenerator(snap, str(tmp_path), minimal_analysis).generate_report(out)
        doc = Document(out)
        text = " ".join(p.text for p in doc.paragraphs)
        assert "measured analytically in 1 of 2 groups" in text
        assert "estimated on the measured concentrations (1 of 2 groups" in text
        headers = [[c.text for c in t.rows[0].cells] for t in doc.tables]
        assert ["Group ID", "Nominal", "Measured", "Deviation (%)", "Used for estimation"] in headers

    def test_without_measurements_the_report_is_unchanged(
            self, tmp_path, minimal_snapshot, minimal_analysis):
        out = str(tmp_path / "r.docx")
        ReportGenerator(minimal_snapshot, str(tmp_path), minimal_analysis).generate_report(out)
        text = " ".join(p.text for p in Document(out).paragraphs)
        assert "measured analytically" not in text


class TestPlanner:
    @pytest.fixture
    def planner(self, tmp_path):
        from src.ui.pages.concentration_planner_page import ConcentrationPlannerPage
        QApplication.instance() or QApplication([])
        manager = ProjectManager.create_new(str(tmp_path / "Pl"), {"project_name": "Pl", "num_plates": 1})
        manager.set_concentrations(GROUPS[:3], required_embryos=12, required_plates=1)
        data = {"project_name": "Pl", "concentration_settings": {
            "concentrations": manager.get_concentrations(),
            **manager.get_concentration_settings()}}
        page = ConcentrationPlannerPage(data, is_editing=True, manager=manager)
        yield page, manager
        page.close()
        manager.close()

    def test_saved_values_load_with_their_deviation(self, planner):
        page, _ = planner
        assert page.table.cellWidget(1, 6).value() == 8.0
        assert page.table.item(1, 7).text() == "-20.0"
        assert page.table.cellWidget(2, 6).value() < 0  # shown as not measured

    def test_entering_a_value_and_choosing_the_basis_saves_both(self, planner):
        page, manager = planner
        page.table.cellWidget(2, 6).setValue(21.0)
        page.basis_combo.setCurrentIndex(page.basis_combo.findData(CONCENTRATION_BASIS_MEASURED))
        page._save_settings()
        by_id = {c["id"]: c for c in manager.get_concentrations()}
        assert by_id["C2"]["measured_value"] == 21.0
        assert by_id["Co1"]["measured_value"] is None
        assert manager.get_project_info()["concentration_basis"] == CONCENTRATION_BASIS_MEASURED

    def test_the_basis_selector_sits_above_the_table_and_not_in_the_side_panel(self, planner):
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QGroupBox
        page, _ = planner
        page.resize(1100, 760)
        page.show()
        QApplication.processEvents()
        assert page.basis_combo.mapTo(page, QPoint(0, 0)).y() < page.table.mapTo(page, QPoint(0, 0)).y()
        assert "Concentration Basis" not in [g.title() for g in page.findChildren(QGroupBox)]

    def test_only_substance_rows_take_a_measured_value(self, planner):
        page, manager = planner
        assert not page.table.cellWidget(0, 6).isEnabled()
        assert page.table.cellWidget(1, 6).isEnabled()
        assert page._measured_at(0) is None

    def test_a_row_that_stops_being_a_substance_loses_its_measured_value(self, planner):
        page, _ = planner
        page.controls_spin.setText("2")
        page._update_table_structure()
        assert page.table.item(1, 1).text() == page.TYPE_MAP["Control"]
        assert not page.table.cellWidget(1, 6).isEnabled()
        assert page.table.cellWidget(1, 6).value() < 0
        assert page._measured_at(1) is None

    def test_a_zero_is_kept_and_said_not_to_be_used(self, planner):
        page, manager = planner
        page.table.cellWidget(2, 6).setValue(0.0)
        assert page.table.item(2, 7).text() == "not used (zero)"
        assert "1 recorded as zero is not used" in page.basis_note.text()
        assert page._measured_at(2) == 0.0
        page._save_settings()
        assert {c["id"]: c["measured_value"] for c in manager.get_concentrations()}["C2"] == 0.0
