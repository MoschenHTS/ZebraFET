"""
test_plate_heterogeneity.py: the per-plate account and the check that plates agree.
"""
import pandas as pd
import pytest

from src.core.biostatistics import plate_heterogeneity
from src.core.constants import STATUS_DEAD_EMBRYO, STATUS_LIVE_EMBRYO
from src.ui.widgets.results_analysis_widget import AnalysisWorker

import test_analysis_worker as base


def wells(conc_id, conc_value, per_plate_deaths, n=20):
    rows = []
    for plate, deaths in enumerate(per_plate_deaths, start=1):
        for i in range(n):
            dead = int(i < deaths)
            rows.append({"conc_id": conc_id, "conc_type": "Substrate",
                         "conc_value": conc_value, "plate": plate,
                         "dead": dead, "live": 1 - dead})
    return rows


class TestHeterogeneity:
    def test_plates_that_agree_are_not_flagged(self):
        df = pd.DataFrame(wells("A", 1.0, [3, 2, 3]))
        _, tests = plate_heterogeneity(df)
        assert tests.iloc[0]["p"] > 0.5

    def test_plates_that_disagree_are_flagged(self):
        df = pd.DataFrame(wells("A", 1.0, [20, 0]))
        _, tests = plate_heterogeneity(df)
        assert tests.iloc[0]["p_holm"] < 0.01

    def test_the_counts_per_plate_are_reported(self):
        df = pd.DataFrame(wells("A", 1.0, [4, 1]))
        plates, _ = plate_heterogeneity(df)
        assert plates[["plate", "scored", "dead"]].values.tolist() == [[1, 20, 4], [2, 20, 1]]

    def test_a_single_plate_or_no_variation_is_not_tested(self):
        df = pd.DataFrame(wells("A", 1.0, [3]) + wells("B", 2.0, [0, 0]))
        _, tests = plate_heterogeneity(df)
        assert tests["p"].isna().all()
        assert tests["p_holm"].isna().all()

    def test_the_result_is_reproducible(self):
        df = pd.DataFrame(wells("A", 1.0, [6, 2, 4]))
        first = plate_heterogeneity(df)[1]
        second = plate_heterogeneity(df)[1]
        assert first.equals(second)

    def test_holm_adjustment_never_lowers_a_p_value(self):
        df = pd.DataFrame(wells("A", 1.0, [8, 2]) + wells("B", 2.0, [10, 4]))
        _, tests = plate_heterogeneity(df)
        assert (tests["p_holm"].astype(float) >= tests["p"]).all()


def run(rows, layout, concentrations, completed=(1, 2, 3, 4)):
    worker = AnalysisWorker(
        rows, layout, concentrations,
        {"concentration_unit": "mg/L", "num_days": 4, "completed_days": list(completed)}, "4",
    )
    results = {}
    worker.finished.connect(results.update)
    worker.run()
    return worker, results


class TestPipeline:
    def design(self):
        rows, layout, concentrations = base.build_observations()
        # Split every group across two plates: the first ten wells stay on plate 1.
        new_layout = {1: {}, 2: {}}
        for r in rows:
            number = int(r["well_id"][1:]) % base.WELLS_PER_GROUP
            plate = 1 if number < 10 else 2
            r["plate_index"] = plate
            new_layout[plate][r["well_id"]] = r["conc_id"]
        return rows, new_layout, concentrations

    def test_results_carry_the_plate_tables(self):
        _, results = run(*self.design())
        assert set(results["plate_table"]["plate"]) == {1, 2}
        assert len(results["plate_heterogeneity"]) == len(base.STANDARD_DESIGN)

    def test_leave_one_plate_out_refits_without_the_dropped_wells(self):
        worker, results = run(*self.design())
        out = worker.leave_one_plate_out(results["full_df"], 4)
        assert [o["plate_left_out"] for o in out] == [1, 2]
        assert all(o["lc50_numeric"] is not None for o in out)
        assert set(worker.plate_layout) == {1, 2}
