"""
test_report_fixes.py: what the generated report says about plates, mortality,
concentrations and absent wells has to agree with the analysis behind it.
"""
import copy
import os
import re

import pandas as pd
import pytest
from docx import Document
from matplotlib.figure import Figure

from src.core.constants import STATUS_ABSENT, STATUS_LIVE_EMBRYO, status_label
from src.export.report_generator import ReportGenerator

from test_report_generator import minimal_snapshot, minimal_analysis, full_analysis  # noqa: F401  (fixtures)


def render(tmp_path, snapshot, analysis, sections=None, name="r.docx"):
    out = str(tmp_path / name)
    assert ReportGenerator(snapshot, str(tmp_path), analysis, sections=sections).generate_report(out)
    doc = Document(out)
    text = " ".join(p.text for p in doc.paragraphs)
    tables = [[[c.text for c in r.cells] for r in t.rows] for t in doc.tables]
    return out, text, tables


def plate_frames(rows):
    """rows: (group, conc, plates, dead per plate, scored per plate, p_holm)."""
    plates, tests = [], []
    for group, conc, dead, scored, p_holm in rows:
        for plate, (d, n) in enumerate(zip(dead, scored), start=1):
            plates.append({"conc_id": group, "conc_type": "Substrate", "conc_value": conc,
                           "plate": plate, "scored": n, "dead": d})
        tests.append({"conc_id": group, "conc_type": "Substrate", "conc_value": conc,
                      "plates": len(dead), "chi2": None, "p": p_holm, "p_holm": p_holm})
    return pd.DataFrame(plates), pd.DataFrame(tests)


class TestPlateSentence:
    def test_no_group_can_be_tested(self, tmp_path, minimal_snapshot, minimal_analysis):
        minimal_analysis["plate_table"], minimal_analysis["plate_heterogeneity"] = plate_frames([
            ("s1", 1.0, [0, 0], [6, 6], None), ("s2", 2.0, [6, 6], [6, 6], None)])
        _, text, _ = render(tmp_path, minimal_snapshot, minimal_analysis)
        assert "No group could be tested" in text
        assert "showed a difference" not in text

    def test_a_group_with_one_death_is_not_described_as_deaths_on_several_plates(
            self, tmp_path, minimal_snapshot, minimal_analysis):
        minimal_analysis["plate_table"], minimal_analysis["plate_heterogeneity"] = plate_frames([
            ("s1", 1.0, [1, 0], [6, 6], 1.0), ("s2", 2.0, [0, 0], [6, 6], None)])
        _, text, _ = render(tmp_path, minimal_snapshot, minimal_analysis)
        assert "1 of 2 groups on more than one plate" in text
        assert "No tested group showed a difference between plates." in text
        assert "deaths on more than one plate" not in text

    def test_a_flagged_group_is_named(self, tmp_path, minimal_snapshot, minimal_analysis):
        minimal_analysis["plate_table"], minimal_analysis["plate_heterogeneity"] = plate_frames([
            ("s1", 1.0, [6, 0], [6, 6], 0.01)])
        _, text, _ = render(tmp_path, minimal_snapshot, minimal_analysis)
        assert "The plates differed in s1." in text


class TestMortalityTable:
    def test_the_point_estimate_is_the_observed_proportion(
            self, tmp_path, minimal_snapshot, full_analysis):
        full_analysis["summary_df"] = pd.DataFrame([
            {"conc_id": "ctrl", "conc_type": "Control", "conc_value": 0.0, "total": 60, "n_scored": 60,
             "live": 60, "dead": 0, "hatched": 0, "malformed": 0},
            {"conc_id": "s1", "conc_type": "Substrate", "conc_value": 1.0, "total": 60, "n_scored": 60,
             "live": 60, "dead": 0, "hatched": 0, "malformed": 0},
            {"conc_id": "s2", "conc_type": "Substrate", "conc_value": 2.0, "total": 60, "n_scored": 60,
             "live": 7, "dead": 53, "hatched": 0, "malformed": 0},
        ])
        _, _, tables = render(tmp_path, minimal_snapshot, full_analysis)
        table = next(t for t in tables if t[0][:2] == ["Conc. (mg/L)", "Mortality % (95% CI)"])
        by_conc = {row[0]: row[1] for row in table[1:]}
        assert by_conc["1"].startswith("0.0 (0.0")
        assert by_conc["2"].startswith("88.3 (")


def measured_snapshot(snapshot, basis="nominal"):
    snap = copy.deepcopy(snapshot)
    snap["concentration_basis"] = basis
    for c in snap["concentration_settings"]["concentrations"]:
        c["measured_value"] = {"s1": 0.8, "s2": 0.0}.get(c["id"])
    return snap


class TestConcentrationBasis:
    def without_methods(self):
        return set(ReportGenerator.ALL_SECTIONS) - {"methods"}

    def test_the_basis_and_the_table_survive_without_methods(
            self, tmp_path, minimal_snapshot, minimal_analysis):
        minimal_analysis["concentration_basis"] = "measured"
        _, text, tables = render(tmp_path, measured_snapshot(minimal_snapshot, "measured"),
                                 minimal_analysis, sections=self.without_methods())
        assert "Endpoints were estimated on the measured concentrations (1 of 2 groups" in text
        table = next(t for t in tables if t[0] == ["Group ID", "Nominal", "Measured",
                                                    "Deviation (%)", "Used for estimation"])
        assert {row[0]: row[4] for row in table[1:]} == {
            "s1": "Measured", "s2": "Nominal (measured value not above zero)"}

    def test_with_methods_the_results_point_to_the_one_table(
            self, tmp_path, minimal_snapshot, minimal_analysis):
        minimal_analysis["concentration_basis"] = "measured"
        _, text, tables = render(tmp_path, measured_snapshot(minimal_snapshot, "measured"),
                                 minimal_analysis)
        assert re.search(r"; see Table \d+\.", text)
        headers = [t[0] for t in tables]
        assert headers.count(["Group ID", "Nominal", "Measured", "Deviation (%)",
                              "Used for estimation"]) == 1

    def test_the_report_follows_the_analysis_not_the_database(
            self, tmp_path, minimal_snapshot, minimal_analysis):
        """A basis changed after the analysis ran must not be reported as what it used."""
        minimal_analysis["concentration_basis"] = "nominal"
        _, text, _ = render(tmp_path, measured_snapshot(minimal_snapshot, "measured"), minimal_analysis)
        assert "Endpoints were estimated on the nominal concentrations" in text
        assert "estimated on the measured concentrations" not in text

    def test_nothing_is_said_when_nothing_was_measured(
            self, tmp_path, minimal_snapshot, minimal_analysis):
        _, text, _ = render(tmp_path, minimal_snapshot, minimal_analysis,
                            sections=self.without_methods())
        assert "Endpoints were estimated on" not in text


class TestAbsentLabel:
    def test_the_stored_status_keeps_its_value_and_displays_as_absent(self):
        assert STATUS_ABSENT == "Absent (use majority)"
        assert status_label(STATUS_ABSENT) == "Absent"
        assert status_label(STATUS_LIVE_EMBRYO) == STATUS_LIVE_EMBRYO

    def test_the_raw_data_appendix_does_not_name_a_policy(
            self, tmp_path, minimal_snapshot, minimal_analysis):
        minimal_snapshot["well_data"] = {"1": {"1": {
            "A1": {"status": STATUS_ABSENT, "sublethal_conditions": [], "notes": ""}}}}
        minimal_snapshot["completed_days"] = [1]
        minimal_analysis["analysis_day"] = 1
        out, _, _ = render(tmp_path, minimal_snapshot, minimal_analysis)
        text = open(os.path.splitext(out)[0] + "_RawData.csv", encoding="utf-8-sig").read()
        assert "use majority" not in text
        assert ",Absent," in text


class TestRangeSentences:
    def test_an_extrapolated_ec50_is_said_to_be_one(self, tmp_path, minimal_snapshot, minimal_analysis):
        minimal_analysis["teratogenic_index"] = {
            "ti_numeric": 0.8, "ec50_numeric": 120.0, "ec50_malformation": "120.0000",
            "teratogenic_index": "0.80", "interpretation": "", "ec50_range_flag": "above",
            "lc50_range_flag": "within", "ti_extrapolated": True,
        }
        _, text, _ = render(tmp_path, minimal_snapshot, minimal_analysis)
        assert "The malformation EC50 lies above the highest concentration tested" in text
        assert "inherits that uncertainty" in text

    def series(self, flag):
        return [{"day": 1, "hpf": 24, "lc50_numeric": 90.0, "ci_low": 80.0, "ci_high": 101.0,
                 "range_flag": "within", "ci_low_flag": "within", "ci_high_flag": flag,
                 "tested_max": 100.0, "model": "2PL", "tsk_numeric": None, "n_groups": 6}]

    @pytest.mark.parametrize("flag,expected", [("above", True), ("within", False)])
    def test_the_figure_caption_explains_the_markers_only_when_there_are_any(
            self, tmp_path, minimal_snapshot, minimal_analysis, flag, expected):
        minimal_analysis["lc50_timeseries"] = self.series(flag)
        minimal_analysis["lc50_timeseries_figure"] = Figure()
        _, text, _ = render(tmp_path, minimal_snapshot, minimal_analysis)
        assert ("Open markers" in text) is expected
