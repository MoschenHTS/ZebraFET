"""
test_absent_policy.py: how a well recorded as absent enters the analysis, and the
per-group account of which wells were entered, carried forward, imputed or excluded.
"""
import pandas as pd
import pytest

from src.core.biostatistics import (apply_absent_policy, data_handling_table,
                                    impute_absent_as_majority)
from src.core.constants import (ABSENT_POLICIES, ABSENT_POLICY_ALIVE,
                                ABSENT_POLICY_DEAD, ABSENT_POLICY_EXCLUDE,
                                ABSENT_POLICY_MAJORITY, STATUS_ABSENT,
                                STATUS_DEAD_EMBRYO, STATUS_LIVE_EMBRYO,
                                STATUS_LIVE_HATCHED)
from src.ui.widgets.results_analysis_widget import AnalysisWorker

import test_analysis_worker as base


def frame(statuses):
    return pd.DataFrame({"day": 4, "conc_id": "C1", "status": statuses})


class TestApplyAbsentPolicy:
    STATUSES = [STATUS_LIVE_EMBRYO, STATUS_LIVE_EMBRYO, STATUS_DEAD_EMBRYO, STATUS_ABSENT]

    def test_majority_matches_the_original_imputation(self):
        df = frame(self.STATUSES)
        expected = impute_absent_as_majority(df, STATUS_ABSENT)
        got = apply_absent_policy(df, STATUS_ABSENT, ABSENT_POLICY_MAJORITY)
        assert got["status"].tolist() == expected["status"].tolist()
        assert got["status"].iloc[-1] == STATUS_LIVE_EMBRYO

    def test_exclude_keeps_the_absent_status(self):
        got = apply_absent_policy(frame(self.STATUSES), STATUS_ABSENT, ABSENT_POLICY_EXCLUDE)
        assert got["status"].iloc[-1] == STATUS_ABSENT

    def test_alive_and_dead_replace_only_absent_wells(self):
        alive = apply_absent_policy(frame(self.STATUSES), STATUS_ABSENT, ABSENT_POLICY_ALIVE)
        dead = apply_absent_policy(frame(self.STATUSES), STATUS_ABSENT, ABSENT_POLICY_DEAD)
        assert alive["status"].tolist()[:3] == self.STATUSES[:3]
        assert alive["status"].iloc[-1] == STATUS_LIVE_EMBRYO
        assert dead["status"].iloc[-1] == STATUS_DEAD_EMBRYO

    def test_a_tie_goes_to_the_live_state(self):
        df = frame([STATUS_LIVE_EMBRYO, STATUS_DEAD_EMBRYO, STATUS_ABSENT])
        got = apply_absent_policy(df, STATUS_ABSENT, ABSENT_POLICY_MAJORITY)
        assert got["status"].iloc[-1] == STATUS_LIVE_EMBRYO

    def test_a_group_with_nothing_else_stays_absent_under_majority(self):
        df = frame([STATUS_ABSENT, STATUS_ABSENT])
        got = apply_absent_policy(df, STATUS_ABSENT, ABSENT_POLICY_MAJORITY)
        assert (got["status"] == STATUS_ABSENT).all()

    def test_an_unknown_policy_falls_back_to_majority(self):
        got = apply_absent_policy(frame(self.STATUSES), STATUS_ABSENT, "nonsense")
        assert got["status"].iloc[-1] == STATUS_LIVE_EMBRYO

    def test_the_input_is_not_modified(self):
        df = frame(self.STATUSES)
        apply_absent_policy(df, STATUS_ABSENT, ABSENT_POLICY_DEAD)
        assert df["status"].iloc[-1] == STATUS_ABSENT


def worker_with_absent(policy, absent_ids, completed=(1, 2, 3, 4), drop_ids=()):
    """The standard design with the given wells recorded absent on day 4."""
    rows, layout, concentrations = base.build_observations()
    rows = [r for r in rows if not (r["day"] == 4 and r["well_id"] in drop_ids)]
    for r in rows:
        if r["day"] == 4 and r["well_id"] in absent_ids:
            r["status"] = STATUS_ABSENT
        r["auto_filled"] = 1 if r["day"] > 2 else 0
    worker = AnalysisWorker(
        rows, layout, concentrations,
        {"concentration_unit": "mg/L", "num_days": 4, "completed_days": list(completed)},
        "4", absent_policy=policy,
    )
    results, errors = {}, []
    worker.finished.connect(results.update)
    worker.error.connect(errors.append)
    worker.run()
    assert not errors, errors
    return results


#: Wells W80..W99 are group C4 (replicates 0-19); replicates 18-19 are alive on day 4.
C4_LIVE = ("W98", "W99")
C4_DEAD = ("W80", "W81")


def c4(results, key):
    return int(base.group(results["summary_df"], "C4")[key])


class TestPolicyReachesTheCounts:
    def test_each_policy_changes_the_scored_counts_as_defined(self):
        absent = C4_LIVE + C4_DEAD
        by_policy = {p: worker_with_absent(p, absent) for p in ABSENT_POLICIES}
        assert c4(by_policy[ABSENT_POLICY_EXCLUDE], "n_scored") == 16
        assert c4(by_policy[ABSENT_POLICY_ALIVE], "dead") == 16
        assert c4(by_policy[ABSENT_POLICY_DEAD], "dead") == 20
        majority = by_policy[ABSENT_POLICY_MAJORITY]
        assert c4(majority, "n_scored") == 20
        assert c4(majority, "dead") == 16 + 4  # the 16 remaining dead wells outvote the live ones


class TestDataHandlingTable:
    def table(self, results, conc_id="C4", day=4):
        t = results["data_handling"]
        return t[(t["conc_id"] == conc_id) & (t["day"] == day)].iloc[0]

    def test_every_assigned_well_is_accounted_for(self):
        t = worker_with_absent(ABSENT_POLICY_MAJORITY, C4_LIVE)["data_handling"]
        assert (t["assigned"] == t["entered"] + t["carried_forward"] + t["unrecorded"]).all()

    def test_entered_and_carried_follow_the_auto_filled_flag(self):
        results = worker_with_absent(ABSENT_POLICY_MAJORITY, ())
        assert self.table(results, day=2)["entered"] == 20
        assert self.table(results, day=3)["carried_forward"] == 20

    def test_imputed_and_excluded_counts(self):
        imputed = self.table(worker_with_absent(ABSENT_POLICY_MAJORITY, C4_LIVE))
        assert (imputed["absent_recorded"], imputed["absent_imputed"],
                imputed["absent_excluded"]) == (2, 2, 0)
        excluded = self.table(worker_with_absent(ABSENT_POLICY_EXCLUDE, C4_LIVE))
        assert (excluded["absent_imputed"], excluded["absent_excluded"],
                excluded["scored"]) == (0, 2, 18)

    def test_a_missing_row_counts_as_live_only_on_a_finalized_day(self):
        finalized = self.table(worker_with_absent(ABSENT_POLICY_MAJORITY, (), drop_ids=C4_LIVE))
        assert (finalized["unrecorded"], finalized["scored"]) == (2, 20)
        open_day = self.table(worker_with_absent(
            ABSENT_POLICY_MAJORITY, (), completed=(1, 2, 3), drop_ids=C4_LIVE))
        assert (open_day["unrecorded"], open_day["scored"]) == (2, 18)

    def test_a_group_with_no_rows_still_appears(self):
        df = pd.DataFrame({"day": [1], "conc_id": ["A"], "status": [STATUS_LIVE_HATCHED],
                           "status_recorded": [STATUS_LIVE_HATCHED], "auto_filled": [0],
                           "dead": [0], "live": [1]})
        groups = pd.DataFrame({"conc_id": ["A", "B"], "conc_type": ["Control", "Substrate"],
                               "conc_value": [0.0, 1.0]})
        t = data_handling_table(df, groups, {"A": 1, "B": 3}, [], STATUS_ABSENT)
        row = t[t["conc_id"] == "B"].iloc[0]
        assert (row["assigned"], row["unrecorded"], row["scored"]) == (3, 3, 0)

    def test_the_default_policy_reproduces_the_unpatched_endpoints(self):
        default = worker_with_absent(ABSENT_POLICY_MAJORITY, ())
        plain = base.run_worker()
        assert default["lc50_results"]["lc50_numeric"] == pytest.approx(
            plain["lc50_results"]["lc50_numeric"])
        assert default["noec_loec_results"]["noec"] == plain["noec_loec_results"]["noec"]


class TestPersistence:
    def make(self, tmp_path):
        from src.core.project_manager import ProjectManager
        return ProjectManager.create_new(str(tmp_path / "P"), {"project_name": "P", "num_days": 2})

    def test_the_default_is_majority_and_a_choice_persists(self, tmp_path):
        m = self.make(tmp_path)
        try:
            assert m.get_analysis_settings()["absent_policy"] == ABSENT_POLICY_MAJORITY
            m.save_analysis_settings(absent_policy=ABSENT_POLICY_DEAD)
            assert m.get_analysis_settings()["absent_policy"] == ABSENT_POLICY_DEAD
        finally:
            m.close()

    def test_a_version_14_project_gains_the_column_with_the_default(self, tmp_path):
        import sqlite3
        from src.core.project_manager import ProjectManager
        m = self.make(tmp_path)
        db_path = m.db_path
        m.save_analysis_settings(abbott=True)
        m.close()
        with sqlite3.connect(db_path) as conn:
            conn.execute("ALTER TABLE analysis_settings DROP COLUMN absent_policy")
            conn.execute("UPDATE schema_version SET version = 14")
        reopened = ProjectManager(str(tmp_path / "P"))
        try:
            settings = reopened.get_analysis_settings()
            assert settings["absent_policy"] == ABSENT_POLICY_MAJORITY
            assert settings["abbott"] is True
        finally:
            reopened.close()
