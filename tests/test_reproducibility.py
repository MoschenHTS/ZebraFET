"""
test_reproducibility.py: the example study's numbers are pinned, and the edge cases
of the data-handling, range, plate and concentration-basis code behave as defined.
"""
import os
import shutil
import sys
import zipfile

import numpy as np
import pandas as pd
import pytest

from src.core.biostatistics import (annotate_range, apply_absent_policy, classify_range,
                                    data_handling_table, plate_heterogeneity,
                                    range_warnings, resolve_concentrations)
from src.core.constants import (ABSENT_POLICIES, ABSENT_POLICY_EXCLUDE, ABSENT_POLICY_MAJORITY,
                                CONCENTRATION_BASIS_MEASURED, STATUS_ABSENT,
                                STATUS_DEAD_EMBRYO, STATUS_LIVE_EMBRYO)
from src.core.project_manager import ProjectManager
from src.ui.widgets.results_analysis_widget import AnalysisWorker

import test_analysis_worker as base

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARCHIVE = os.path.join(ROOT, "examples", "CeO2-Gd.zfet")


@pytest.fixture(scope="module")
def example(tmp_path_factory):
    work = tmp_path_factory.mktemp("example")
    with zipfile.ZipFile(ARCHIVE) as zf:
        zf.extractall(work)
    name = next(n[:-3] for n in os.listdir(work) if n.endswith(".db"))
    project = work / name
    project.mkdir()
    shutil.move(str(work / f"{name}.db"), str(project / f"{name}.db"))
    manager = ProjectManager(str(project))
    try:
        data = {
            "rows": manager.get_all_well_observations_with_layout(),
            "layout": manager.get_all_plate_layouts(),
            "concentrations": manager.get_concentrations(),
            "info": manager.get_project_info(),
            "settings": manager.get_analysis_settings(),
        }
    finally:
        manager.close()
    return data


def run_example(example, day="4", **kwargs):
    s = example["settings"]
    mode = s["model_mode"]
    worker = AnalysisWorker(
        example["rows"], example["layout"], kwargs.pop("concentrations", example["concentrations"]),
        kwargs.pop("info", example["info"]), day, mode=mode,
        bottom=s["bottom"] if mode in ("LL3_bottom", "LL2") else None,
        top=s["top"] if mode in ("LL3_top", "LL2") else None,
        abbott=s["abbott"], control_mode=s["control_mode"],
        noec_correction=s["noec_correction"], with_timeseries=True, **kwargs,
    )
    results = {}
    worker.finished.connect(results.update)
    worker.run()
    return worker, results


class TestExampleIsPinned:
    def test_the_default_endpoints_match_the_published_values(self, example):
        _, r = run_example(example)
        lc50 = r["lc50_results"]
        assert lc50["lc50_numeric"] == pytest.approx(65.5189, abs=5e-5)
        assert lc50["ci_low"] == pytest.approx(56.9176, abs=5e-4)
        assert lc50["ci_high"] == pytest.approx(74.9826, abs=5e-4)
        assert lc50["model_info"]["display_name"].startswith("2PL")
        assert r["noec_loec_results"]["noec_numeric"] == 39.8
        assert r["noec_loec_results"]["loec_numeric"] == 100.0
        assert r["tsk_results"]["lc50_numeric"] == pytest.approx(64.3098, abs=5e-5)

    def test_two_runs_give_identical_results(self, example):
        a = run_example(example)[1]["lc50_results"]
        b = run_example(example)[1]["lc50_results"]
        assert (a["lc50_numeric"], a["ci_low"], a["ci_high"]) == (
            b["lc50_numeric"], b["ci_low"], b["ci_high"])

    def test_every_absent_policy_agrees_when_no_well_is_absent(self, example):
        reference = run_example(example)[1]["lc50_results"]["lc50_numeric"]
        for policy in ABSENT_POLICIES:
            got = run_example(example, absent_policy=policy)[1]["lc50_results"]["lc50_numeric"]
            assert got == reference

    def test_the_account_of_observations_reconciles(self, example):
        worker, r = run_example(example)
        table = r["data_handling"]
        assert (table["assigned"] == table["entered"] + table["carried_forward"]
                + table["unrecorded"]).all()
        assert int(table["entered"].sum()) == 671
        assert int(table["carried_forward"].sum()) == 1009
        day4 = table[table["day"] == 4]
        assert (int(day4["entered"].sum()), int(day4["carried_forward"].sum())) == (30, 390)
        assert int(day4["scored"].sum()) == 420
        assert table["absent_recorded"].sum() == 0

    def test_the_series_flags_the_upper_limits_at_24_and_48_hpf(self, example):
        _, r = run_example(example)
        flags = {e["hpf"]: (e["range_flag"], e["ci_high_flag"]) for e in r["lc50_timeseries"]}
        assert flags[24] == ("within", "above")
        assert flags[48] == ("within", "above")
        assert flags[96] == ("within", "within")

    def test_the_plate_check_is_reproducible_and_pinned(self, example):
        _, r = run_example(example)
        tests = r["plate_heterogeneity"].set_index("conc_id")
        assert tests.loc["C5", "p"] == pytest.approx(0.356064, abs=1e-6)
        assert tests.loc["C1", "p"] != tests.loc["C1", "p"]  # no deaths: nothing to test
        again = plate_heterogeneity(r["full_df"][r["full_df"]["day"] == 4])[1].set_index("conc_id")
        assert again.loc["C5", "p"] == tests.loc["C5", "p"]

    def test_leave_one_plate_out_restores_the_layout(self, example):
        worker, r = run_example(example)
        out = worker.leave_one_plate_out(r["full_df"], 4)
        assert [o["plate_left_out"] for o in out] == [1, 2, 3, 4, 5, 6]
        assert len(worker.plate_layout) == 6


def frame(statuses, groups=None):
    rows = []
    for i, status in enumerate(statuses):
        rows.append({"day": 1, "conc_id": (groups or ["A"] * len(statuses))[i],
                     "status": status, "status_recorded": status, "auto_filled": 0,
                     "dead": int(status == STATUS_DEAD_EMBRYO),
                     "live": int(status == STATUS_LIVE_EMBRYO)})
    return pd.DataFrame(rows)


class TestAbsentEdgeCases:
    def test_a_frame_with_no_absent_wells_is_unchanged_by_every_policy(self):
        df = frame([STATUS_LIVE_EMBRYO, STATUS_DEAD_EMBRYO])
        for policy in ABSENT_POLICIES:
            assert apply_absent_policy(df, STATUS_ABSENT, policy)["status"].tolist() == \
                df["status"].tolist()

    def test_an_empty_frame_is_returned_empty(self):
        df = pd.DataFrame({"day": [], "conc_id": [], "status": []})
        for policy in ABSENT_POLICIES:
            assert apply_absent_policy(df, STATUS_ABSENT, policy).empty

    def test_groups_are_imputed_independently(self):
        df = frame([STATUS_DEAD_EMBRYO, STATUS_DEAD_EMBRYO, STATUS_ABSENT,
                    STATUS_LIVE_EMBRYO, STATUS_LIVE_EMBRYO, STATUS_ABSENT],
                   groups=["A", "A", "A", "B", "B", "B"])
        got = apply_absent_policy(df, STATUS_ABSENT, ABSENT_POLICY_MAJORITY)["status"].tolist()
        assert got[2] == STATUS_DEAD_EMBRYO and got[5] == STATUS_LIVE_EMBRYO

    def test_data_handling_with_no_rows_is_empty_with_its_columns(self):
        groups = pd.DataFrame({"conc_id": ["A"], "conc_type": ["Control"], "conc_value": [0.0]})
        empty = pd.DataFrame(columns=["day", "conc_id", "status", "status_recorded",
                                      "auto_filled", "dead", "live"])
        table = data_handling_table(empty, groups, {"A": 4}, [1], STATUS_ABSENT)
        assert table.empty and "scored" in table.columns

    def test_an_all_absent_group_is_excluded_not_counted_alive(self):
        results = base.run_worker(all_absent_group="C3")
        summary = base.group(results["summary_df"], "C3")
        assert summary["n_scored"] == 0
        assert "C3" in results["unevaluable_groups"]
        table = results["data_handling"]
        row = table[(table["conc_id"] == "C3") & (table["day"] == 4)].iloc[0]
        assert row["absent_excluded"] == base.WELLS_PER_GROUP and row["scored"] == 0


class TestRangeEdgeCases:
    def test_boundaries_count_as_inside(self):
        assert classify_range(1.0, 1.0, 16.0) == "within"
        assert classify_range(16.0, 1.0, 16.0) == "within"

    def test_missing_interval_limits_are_not_flagged(self):
        r = annotate_range({"lc50_numeric": 5.0, "ci_low": None, "ci_high": None}, [1, 16])
        assert r["ci_low_flag"] is None and r["ci_high_flag"] is None
        assert range_warnings(r) == []

    def test_both_limits_and_the_estimate_can_be_flagged_together(self):
        r = annotate_range({"lc50_numeric": 40.0, "ci_low": 0.1, "ci_high": 900.0}, [1, 16])
        assert (r["range_flag"], r["ci_low_flag"], r["ci_high_flag"]) == ("above", "below", "above")
        assert len(range_warnings(r)) == 3

    def test_a_single_tested_concentration_still_classifies(self):
        r = annotate_range({"lc50_numeric": 2.0}, [2.0])
        assert r["range_flag"] == "within"


class TestPlateEdgeCases:
    def test_a_frame_with_no_scored_wells_returns_empty_tables(self):
        df = pd.DataFrame({"conc_id": ["A"], "conc_type": ["Control"], "conc_value": [0.0],
                           "plate": [1], "dead": [0], "live": [0]})
        plates, tests = plate_heterogeneity(df)
        assert plates.empty and tests.empty

    def test_unequal_plate_sizes_are_handled(self):
        rows = []
        for plate, n, dead in ((1, 5, 5), (2, 20, 0), (3, 1, 1)):
            for i in range(n):
                d = int(i < dead)
                rows.append({"conc_id": "A", "conc_type": "Substrate", "conc_value": 1.0,
                             "plate": plate, "dead": d, "live": 1 - d})
        _, tests = plate_heterogeneity(pd.DataFrame(rows))
        assert 0 < tests.iloc[0]["p"] <= 1

    def test_p_values_are_never_zero(self):
        rows = [{"conc_id": "A", "conc_type": "Substrate", "conc_value": 1.0, "plate": p,
                 "dead": int(p == 1), "live": int(p != 1)} for p in (1, 2) for _ in range(30)]
        _, tests = plate_heterogeneity(pd.DataFrame(rows), n_perm=200)
        assert tests.iloc[0]["p"] >= 1 / 201


class TestBasisEdgeCases:
    def test_no_concentrations_resolve_to_an_empty_list(self):
        assert resolve_concentrations([], CONCENTRATION_BASIS_MEASURED) == []
        assert resolve_concentrations(None, CONCENTRATION_BASIS_MEASURED) == []

    def test_measured_controls_never_replace_the_zero_nominal(self):
        got = resolve_concentrations(
            [{"id": "Co1", "type": "Control", "value": 0.0, "measured_value": 0.3}],
            CONCENTRATION_BASIS_MEASURED)[0]
        assert got["value"] == 0.0 and got["measured_value"] == 0.3

    def test_a_basis_with_no_measurements_equals_the_nominal_analysis(self):
        rows, layout, concentrations = base.build_observations()
        results = {}
        for basis in ("nominal", "measured"):
            worker = AnalysisWorker(
                rows, layout, concentrations,
                {"concentration_unit": "mg/L", "num_days": 4, "concentration_basis": basis}, "4")
            out = {}
            worker.finished.connect(out.update)
            worker.run()
            results[basis] = out
        assert results["nominal"]["lc50_results"]["lc50_numeric"] == \
            results["measured"]["lc50_results"]["lc50_numeric"]
        assert {c["basis_used"] for c in results["measured"]["concentration_table"]} == {"nominal"}

    def test_a_measured_value_below_zero_is_ignored(self):
        got = resolve_concentrations(
            [{"id": "C1", "type": "Substrate", "value": 5.0, "measured_value": -1.0}],
            CONCENTRATION_BASIS_MEASURED)[0]
        assert got["value"] == 5.0 and got["basis_used"] == "nominal"
