"""
Sensitivity of the example study's endpoints to how ZebraFET handles unscored and
absent wells, replicate plates, range limits and the concentration basis.

Run from the repository folder:

    python docs/sensitivity.py --out sensitivity_output

The example archive is unpacked into a temporary folder and never modified. Every
random step uses seed 15. Each table is written as a CSV and printed.
"""
import argparse
import copy
import os
import shutil
import sys
import tempfile
import zipfile

import numpy as np
import pandas as pd

# Running docs/sensitivity.py puts docs/, not the repository, on the import path.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.core.biostatistics import (
    calculate_noec_loec_with_correction, plate_heterogeneity, select_best_model_lc50,
    sublethal_endpoint_stats,
)
from src.core.constants import (
    ABSENT_POLICIES, ABSENT_POLICY_MAJORITY, CONCENTRATION_BASIS_MEASURED,
    CONCENTRATION_BASIS_NOMINAL, DEAD_STATUSES, STATUS_ABSENT,
)
from src.core.project_manager import ProjectManager
from src.ui.widgets.analysis_pipeline import AnalysisWorker

SEED = 15
ANALYSIS_DAY = 4
ABSENT_FRACTIONS = (0.01, 0.05, 0.10)
ABSENT_DRAWS = 20
#: Illustrative measured/nominal ratios for the concentration demonstration. They
#: are generated here, not measured, and the output says so.
ILLUSTRATIVE_RATIO_RANGE = (0.80, 1.05)


class Study:
    """The example project's observations and settings, read once."""

    def __init__(self, archive: str, workdir: str):
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(workdir)
        name = next(n[:-3] for n in os.listdir(workdir) if n.endswith(".db"))
        project_dir = os.path.join(workdir, name)
        os.makedirs(project_dir, exist_ok=True)
        shutil.move(os.path.join(workdir, f"{name}.db"), os.path.join(project_dir, f"{name}.db"))
        manager = ProjectManager(project_dir)
        try:
            self.rows = manager.get_all_well_observations_with_layout()
            self.layout = manager.get_all_plate_layouts()
            self.concentrations = manager.get_concentrations()
            self.info = manager.get_project_info()
            self.settings = manager.get_analysis_settings()
            self.carries_sublethal = manager.carries_sublethal()
        finally:
            manager.close()


def worker_for(study, rows, info=None, concentrations=None, absent_policy=ABSENT_POLICY_MAJORITY):
    s = study.settings
    mode = s["model_mode"]
    return AnalysisWorker(
        rows, study.layout, concentrations or study.concentrations, info or study.info,
        str(ANALYSIS_DAY), mode=mode,
        bottom=s["bottom"] if mode in ("LL3_bottom", "LL2") else None,
        top=s["top"] if mode in ("LL3_top", "LL2") else None,
        abbott=s["abbott"], control_mode=s["control_mode"],
        noec_correction=s["noec_correction"], absent_policy=absent_policy,
    )


def endpoints(study, rows, **kwargs) -> dict:
    """LC50, interval, NOEC, LOEC and sublethal LOEC for the analysed day."""
    worker = worker_for(study, rows, **kwargs)
    df = worker._create_results_dataframe()
    day_df = df[df["day"] == ANALYSIS_DAY]
    (summary, statistical, plot_data, count_data, control_counts, _abbott, _pct
     ) = worker._prepare_day(day_df, ANALYSIS_DAY)
    lc50 = worker._calculate_lc50(plot_data, count_data, control_counts)
    noec = calculate_noec_loec_with_correction(
        statistical, worker.control_mode, worker.noec_correction)
    sublethal = sublethal_endpoint_stats(statistical, control_mode=worker.control_mode)
    pooled = sublethal.get("pooled", {})
    return {
        "n_scored": int(summary["n_scored"].sum()),
        "dead": int(summary["dead"].sum()),
        "lc50": lc50.get("lc50_numeric"),
        "ci_low": lc50.get("ci_low"), "ci_high": lc50.get("ci_high"),
        "lc50_position": lc50.get("range_flag"),
        "noec": noec.get("noec_numeric"), "loec": noec.get("loec_numeric"),
        "sublethal_loec": pooled.get("loec_numeric"),
        "malformed": int(summary["malformed"].sum()),
    }


def strip_sublethal(rows):
    out = copy.deepcopy(rows)
    for r in out:
        if r["auto_filled"]:
            r["sublethal_conditions"], r["sublethal_count"] = "", 0
    return out


def carry_sublethal(rows):
    """Derived rows take the previous day's findings, as the switch does in the program."""
    out = strip_sublethal(rows)
    by_well = {}
    for r in sorted(out, key=lambda r: r["day"]):
        previous = by_well.get((r["plate_index"], r["well_id"]))
        if r["auto_filled"] and previous is not None:
            r["sublethal_conditions"] = previous["sublethal_conditions"]
            r["sublethal_count"] = previous["sublethal_count"]
        by_well[(r["plate_index"], r["well_id"])] = r
    return out


def drop_rows(rows, keep):
    return [r for r in rows if keep(r)]


def scenario_rows(study):
    base = study.rows
    yield "default", "carry forward; absent = majority; sublethal as recorded", base, {}
    yield ("carried live wells dropped", "dead stays dead; carried live wells unscored", drop_rows(
        base, lambda r: not (r["auto_filled"] and r["day"] > 1 and r["status"] not in DEAD_STATUSES)
    ), {"info": {**study.info, "completed_days": []}})
    yield ("available cases only", "every carried-forward row dropped", drop_rows(
        base, lambda r: not r["auto_filled"]), {"info": {**study.info, "completed_days": []}})
    yield ("rows missing on finalized days unscored", "days not treated as finalized",
           base, {"info": {**study.info, "completed_days": []}})
    yield "sublethal carry-forward off", "derived rows hold no findings", strip_sublethal(base), {}
    yield "sublethal carry-forward on", "derived rows copy the previous day", carry_sublethal(base), {}


def absent_draw(study, fraction, rng):
    """The day-4 rows with a random share of wells recorded as absent."""
    rows = copy.deepcopy(study.rows)
    day_rows = [r for r in rows if r["day"] == ANALYSIS_DAY and r.get("conc_id")]
    k = int(round(fraction * len(day_rows)))
    for i in rng.choice(len(day_rows), size=k, replace=False):
        day_rows[i]["status"] = STATUS_ABSENT
    return rows


def summarize(values, discrete=False):
    """Median and range of a continuous endpoint; the counted values of NOEC and LOEC.

    A median NOEC can fall between two tested concentrations and name none of them.
    """
    values = [v for v in values if v is not None and v == v]
    if not values:
        return {"median": None, "min": None, "max": None, "values": ""}
    if discrete:
        counts = pd.Series(values).value_counts().sort_index()
        return {"median": None, "min": None, "max": None,
                "values": "; ".join(f"{v:g} ({n}/{len(values)})" for v, n in counts.items())}
    return {"median": float(np.median(values)), "min": float(np.min(values)),
            "max": float(np.max(values)), "values": ""}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", default="examples/CeO2-Gd.zfet")
    parser.add_argument("--out", default="sensitivity_output")
    parser.add_argument("--draws", type=int, default=ABSENT_DRAWS)
    args = parser.parse_args()
    os.makedirs(args.out, exist_ok=True)

    def save(table, name):
        table.to_csv(os.path.join(args.out, f"{name}.csv"), index=False)
        print(f"\n{name}\n{table.to_string(index=False)}")

    with tempfile.TemporaryDirectory() as workdir:
        study = Study(args.archive, workdir)

        scenarios = []
        for name, description, rows, kwargs in scenario_rows(study):
            scenarios.append({"scenario": name, "description": description,
                              **endpoints(study, rows, **kwargs)})
        save(pd.DataFrame(scenarios), "scenarios")

        rng = np.random.default_rng(SEED)
        absent = []
        for fraction in ABSENT_FRACTIONS:
            draws = [absent_draw(study, fraction, rng) for _ in range(args.draws)]
            for policy in ABSENT_POLICIES:
                results = [endpoints(study, rows, absent_policy=policy) for rows in draws]
                for key in ("lc50", "ci_low", "ci_high", "noec", "loec", "n_scored"):
                    stats = summarize([r[key] for r in results], discrete=key in ("noec", "loec"))
                    absent.append({"absent_fraction": fraction, "policy": policy,
                                   "endpoint": key, "draws": args.draws, **stats})
        save(pd.DataFrame(absent), "absent_wells")

        worker = worker_for(study, study.rows)
        df = worker._create_results_dataframe()
        plates, tests = plate_heterogeneity(df[df["day"] == ANALYSIS_DAY])
        save(plates, "plates")
        save(tests, "plate_heterogeneity")
        save(pd.DataFrame(worker.leave_one_plate_out(df, ANALYSIS_DAY)), "leave_one_plate_out")

        series = worker._compute_lc50_timeseries(df)
        save(pd.DataFrame([{k: e.get(k) for k in (
            "hpf", "lc50_numeric", "ci_low", "ci_high", "range_flag",
            "ci_low_flag", "ci_high_flag", "tested_max", "status")} for e in series]),
             "range_flags_example")

        constructed = []
        for label, k in (("no mortality", [0] * 6), ("all dead", [60] * 6)):
            points = [{"type": "Substrate", "x": c, "y": 100 * d / 60}
                      for c, d in zip((1.0, 2.5, 6.3, 15.8, 39.8, 100.0), k)]
            counts = [{"x": p["x"], "k": d, "n": 60} for p, d in zip(points, k)]
            fit = select_best_model_lc50(points, count_data=counts, control_counts=(0, 60))
            constructed.append({"study": label, "lc50": fit["lc50"],
                                "lc50_position": fit.get("range_flag")})
        save(pd.DataFrame(constructed), "range_flags_constructed")

        # ILLUSTRATIVE ONLY: these ratios are drawn here and are not measurements.
        ratios = np.random.default_rng(SEED).uniform(*ILLUSTRATIVE_RATIO_RANGE,
                                                     size=len(study.concentrations))
        illustrative = copy.deepcopy(study.concentrations)
        for c, ratio in zip(illustrative, ratios):
            c["measured_value"] = round(c["value"] * float(ratio), 4) if c["type"] == "Substrate" else None
        demo = []
        for basis in (CONCENTRATION_BASIS_NOMINAL, CONCENTRATION_BASIS_MEASURED):
            demo.append({"basis": basis, "values": "ILLUSTRATIVE, not measured",
                         **endpoints(study, study.rows, concentrations=illustrative,
                                     info={**study.info, "concentration_basis": basis})})
        save(pd.DataFrame(demo), "concentration_basis_illustration")
        save(pd.DataFrame([{"group": c["id"], "nominal": c["value"],
                            "illustrative_measured": c["measured_value"]}
                           for c in illustrative]), "concentration_basis_values")


if __name__ == "__main__":
    main()
