"""
analysis_pipeline.py — The analysis and report workers, apart from the widget.

AnalysisWorker computes everything the Results page shows, and ReportWorker
writes the Word report. They carry the numeric and plotting stack (NumPy,
pandas, SciPy, matplotlib, python-docx), which is by far the heaviest part of the
application to import. Keeping them out of results_analysis_widget means opening
a project builds the page without that cost; it is paid when an analysis is run.
"""
import logging
from collections import Counter
from typing import Dict, Any, List

import numpy as np
import pandas as pd
from PySide6.QtCore import QObject, Signal

from matplotlib.figure import Figure
import matplotlib.pyplot as plt
from scipy.stats import t, fisher_exact

from src.export.report_generator import ReportGenerator
from src.ui.plot_style import (apply_style, PUB_COLORS,
                               style_axes_ticks, get_malformation_colors)
from src.core.biostatistics import (logistic_function, calculate_lc50_robust,
                                    select_best_model_lc50, calculate_noec_loec_with_correction,
                                    apply_absent_policy, data_handling_table, plate_heterogeneity,
                                    resolve_concentrations,
                                    abbott_correct,
                                    pooled_control_mortality_pct, cochran_armitage_trend_test,
                                    wilson_ci, sublethal_endpoint_stats,
                                    calculate_teratogenic_index, format_with_unit,
                                    evaluable_n, select_control_rows,
                                    compare_control_groups, CONTROL_MODE_POOLED,
                                    CONTROL_MODE_NEGATIVE, CONTROL_MODE_SOLVENT,
                                    NOEC_CORRECTION_HOLM, NOEC_CORRECTION_BONFERRONI,
                                    NOEC_CORRECTION_LABELS, NOEC_CORRECTION_SHORT_LABELS,
                                    trimmed_spearman_karber, RANGE_WITHIN, RANGE_ABOVE, RANGE_BELOW)
from src.core.constants import (
    STATUS_DEAD_EMBRYO as STATUS_EMBRYO_DEAD,
    STATUS_DEAD_HATCHED as STATUS_HATCHED_DEAD,
    STATUS_LIVE_EMBRYO as STATUS_EMBRYO_ALIVE,
    STATUS_LIVE_HATCHED as STATUS_HATCHED_ALIVE,
    STATUS_ABSENT, ABSENT_POLICY_MAJORITY, CONCENTRATION_BASIS_NOMINAL,
    CONCENTRATION_BASIS_MEASURED,
    DEAD_STATUSES, LIVE_STATUSES, HATCHED_STATUSES, CONDITION_SEPARATOR,
)
from src.ui.typography import scaled_pt

log = logging.getLogger(__name__)

apply_style()


#: Outcomes a single day of the LC50 time-series can have.
TIMESERIES_FITTED = "fitted"
TIMESERIES_NOT_REACHED = "lc50 not reached"
TIMESERIES_NOT_ESTIMABLE = "not estimable"


def _timeseries_status(lc50_results: Dict[str, Any]) -> str:
    """Classify one day of the time-series.

    Three outcomes, not two. A day with too few groups to fit is a different
    fact from a day whose fitted curve tops out below 50% mortality: the first
    says nothing about the compound, the second says the compound did not kill
    half the embryos at any tested concentration. Collapsing them would hide an
    early-timepoint dose-response behind the same label as missing data.
    """
    if lc50_results.get("lc50_numeric") is not None:
        return TIMESERIES_FITTED
    if lc50_results.get("_fitted_params"):
        return TIMESERIES_NOT_REACHED
    return TIMESERIES_NOT_ESTIMABLE


class AnalysisWorker(QObject):
    """
    Performs all heavy data processing and plot generation in a separate thread
    to keep the main UI responsive and ensure analytical consistency.

    Supports cooperative cancellation via cancel(): the worker checks
    self._cancelled between each pipeline stage and exits early if set.
    """
    finished = Signal(dict)
    error = Signal(str)

    def __init__(self, obs_rows: list, plate_layout: dict, concentrations: list,
                 project_info: dict, day_selection: str,
                 mode: str = "LL4", bottom: float = None, top: float = None,
                 abbott: bool = False, control_mode: str = CONTROL_MODE_POOLED,
                 noec_correction: str = NOEC_CORRECTION_HOLM,
                 with_timeseries: bool = False,
                 absent_policy: str = ABSENT_POLICY_MAJORITY):
        super().__init__()
        self.obs_rows = obs_rows
        self.plate_layout = plate_layout
        self.concentration_basis = (project_info or {}).get(
            "concentration_basis", CONCENTRATION_BASIS_NOMINAL)
        self.concentrations = resolve_concentrations(concentrations, self.concentration_basis)
        self.project_info = project_info
        self.day_selection = day_selection
        self.mode = mode
        self.bottom = bottom
        self.top = top
        self.abbott = abbott
        self.control_mode = control_mode
        self.noec_correction = noec_correction
        self.with_timeseries = with_timeseries
        self.absent_policy = absent_policy
        self._cancelled = False

    def cancel(self) -> None:
        """Request early exit.  The worker checks this flag between pipeline stages."""
        self._cancelled = True

    def run(self):
        """The main execution method that will be run in the secondary thread."""
        try:
            results = {}
            df = self._create_results_dataframe()
            if self._cancelled:
                return
            if df.empty:
                self.finished.emit({"empty": True})
                return

            results['full_df'] = df
            day = int(self.day_selection)
            # The report renders every timepoint from this; without it the document
            # falls back to a hard-coded 96 hpf regardless of the test's length.
            results['analysis_day'] = day
            results['num_days'] = self.project_info.get("num_days")
            day_df = df[df['day'] == day]

            if day_df.empty:
                self.finished.emit({"empty": True, "day": day})
                return

            (summary_df, statistical_df, plot_data_mortality, count_data,
             control_counts, abbott_on, control_pct) = self._prepare_day(day_df, day)
            results['summary_df'] = summary_df
            results['absent_policy'] = self.absent_policy
            results['concentration_basis'] = self.concentration_basis
            results['concentration_table'] = self.concentrations
            results['data_handling'] = self._data_handling(df)
            results['plate_table'], results['plate_heterogeneity'] = plate_heterogeneity(
                df[df['day'] == day]
            )
            if self._cancelled:
                return

            # A group with wells assigned but nothing scored (never observed, or
            # every well "Absent" with no majority to impute from) has total > 0
            # and n_scored == 0. Left in the statistical frame it reads as 0%
            # mortality and shifts the NOEC/LOEC, the curve fit and the trend
            # test; it is excluded in _prepare_day and still shown in the table.
            results['unevaluable_groups'] = sorted(
                summary_df.loc[
                    (summary_df['n_scored'] <= 0) & (summary_df['total'] > 0), 'conc_id'
                ].astype(str)
            )

            results['plate_control_failures'] = self._internal_plate_control_failures(day_df)

            # The Control-vs-Solvent-Control comparison is computed on every pass,
            # whatever reference is selected, so the operator always has the evidence
            # in front of them when choosing. ZebraFET never switches on its own.
            results['control_comparison'] = compare_control_groups(statistical_df)
            results['control_mode'] = self.control_mode
            results['abbott_applied'] = abbott_on
            results['control_pct'] = control_pct

            if abbott_on:
                # Positive Control is a sensitivity check, not a dose group — do not
                # background-correct it against the negative control.
                def _abbott_row(r):
                    if r["conc_type"] == "Positive Control":
                        return float("nan")
                    scored = evaluable_n(r)
                    if not scored:
                        return float("nan")
                    return abbott_correct(r["dead"] / scored * 100, control_pct)
                summary_df["mortality_abbott"] = summary_df.apply(_abbott_row, axis=1)

            lc50_results = self._calculate_lc50(plot_data_mortality, count_data, control_counts)
            results['lc50_results'] = lc50_results
            results['tsk_results'] = self._calculate_tsk(
                statistical_df, abbott_on, control_pct
            )
            if self._cancelled:
                return

            results['noec_loec_results'] = self._calculate_noec_loec(statistical_df)
            results['trend_results'] = cochran_armitage_trend_test(statistical_df, self.control_mode)
            results['sublethal_stats'] = sublethal_endpoint_stats(
                statistical_df, control_mode=self.control_mode
            )
            lc50_numeric = lc50_results.get("lc50_numeric")
            # TI is LC50/EC50, so the two fits must be comparable: take the
            # asymptotes actually used for mortality (which under auto-selection
            # are the chosen model's, not the widget's) and match its correction.
            fitted_model = lc50_results.get("model_info") or {}
            results['teratogenic_index'] = calculate_teratogenic_index(
                statistical_df, lc50_numeric,
                bottom=fitted_model.get("bottom"),
                top=fitted_model.get("top"),
                abbott=abbott_on,
                control_mode=self.control_mode,
                lc50_range_flag=lc50_results.get("range_flag"),
            )
            if self._cancelled:
                return

            conc_unit = self.project_info.get("concentration_unit", "unit")
            results['mortality_plot_figure'] = self._plot_mortality(plot_data_mortality, lc50_results, conc_unit, abbott_on)
            if self._cancelled:
                return

            results['hatching_plot_figure'] = self._plot_barchart(summary_df, "hatched", "Hatching Rate")
            if self._cancelled:
                return

            results['malformation_plot_figure'] = self._plot_malformation_details(summary_df)
            if self._cancelled:
                return

            results['timecourse_plot_figure'] = self._plot_timecourse(df, conc_unit)
            results['fate_plot_figure'] = self._plot_fate(day_df)
            if self._cancelled:
                return

            # Refitting every day costs roughly as much as the analysed day over
            # again, per day, so the series is computed only when asked for.
            if self.with_timeseries:
                series = self._compute_lc50_timeseries(df)
                if self._cancelled:
                    return
                results['lc50_timeseries'] = series
                results['lc50_timeseries_figure'] = self._plot_lc50_timeseries(
                    series, conc_unit
                )

            self.finished.emit(results)

        except Exception as e:
            log.error(f"Error during analysis in worker thread: {e}", exc_info=True)
            self.error.emit(f"An unexpected error occurred during analysis: {e}")

    def _create_results_dataframe(self) -> pd.DataFrame:
        records = []

        for row in self.obs_rows:
            if not row.get("conc_id"):
                continue
            sublethal_raw = row.get("sublethal_conditions") or ""
            sublethal_list = [s for s in sublethal_raw.split(CONDITION_SEPARATOR) if s]
            records.append({
                "day": row["day"],
                "plate": row["plate_index"],
                "well": row["well_id"],
                "conc_id": row["conc_id"],
                "conc_type": row.get("conc_type", "N/A"),
                "conc_value": row.get("conc_value", 0),
                "status": row.get("status", STATUS_EMBRYO_ALIVE),
                "auto_filled": int(row.get("auto_filled") or 0),
                "sublethal": sublethal_list,
            })

        if not records:
            return pd.DataFrame()

        df = pd.DataFrame(records)
        df['sublethal'] = df['sublethal'].apply(lambda x: x if isinstance(x, list) else [])
        if self.concentration_basis == CONCENTRATION_BASIS_MEASURED:
            used = {c["id"]: c["value"] for c in self.concentrations}
            df['conc_value'] = df['conc_id'].map(used).fillna(df['conc_value'])
        df['status_recorded'] = df['status']
        df = apply_absent_policy(df, STATUS_ABSENT, self.absent_policy,
                                 group_cols=("day", "conc_id"))
        df['dead'] = df['status'].isin(DEAD_STATUSES).astype(int)
        df['live'] = df['status'].isin(LIVE_STATUSES).astype(int)
        df['hatched'] = df['status'].isin(HATCHED_STATUSES).astype(int)
        df['malformed'] = df['sublethal'].apply(lambda x: 1 if x else 0)
        return df

    def leave_one_plate_out(self, df: pd.DataFrame, day: int) -> list:
        """LC50 refitted with each plate removed in turn, on the analysed day.

        The layout is narrowed with the observations: a group's assigned wells set
        its denominator on a finalized day, so removing rows alone would turn the
        dropped plate's wells into unrecorded live embryos.
        """
        full_layout = self.plate_layout
        out = []
        try:
            for plate in sorted(int(p) for p in df.loc[df['day'] == day, 'plate'].unique()):
                self.plate_layout = {p: w for p, w in full_layout.items() if int(p) != plate}
                day_df = df[(df['day'] == day) & (df['plate'] != plate)]
                if day_df.empty:
                    continue
                (_summary, _stat, plot_data, count_data,
                 control_counts, _abbott, _pct) = self._prepare_day(day_df, day)
                lc50 = self._calculate_lc50(plot_data, count_data, control_counts)
                out.append({"plate_left_out": plate,
                            "lc50_numeric": lc50.get("lc50_numeric"),
                            "ci_low": lc50.get("ci_low"), "ci_high": lc50.get("ci_high")})
        finally:
            self.plate_layout = full_layout
        return out

    def _data_handling(self, df: pd.DataFrame) -> pd.DataFrame:
        groups = pd.DataFrame(self.concentrations or [])
        if groups.empty:
            return pd.DataFrame()
        groups = groups.rename(columns={"id": "conc_id", "type": "conc_type",
                                        "value": "conc_value"})
        return data_handling_table(
            df, groups[["conc_id", "conc_type", "conc_value"]],
            self._assigned_wells_per_group(),
            self.project_info.get("completed_days"), STATUS_ABSENT,
        )

    def _aggregate_daily_data(self, day_df: pd.DataFrame, day: int) -> pd.DataFrame:
        """Per-group counts for *day*, whose rows are *day_df*.

        The day is an argument rather than ``self.day_selection`` because this runs
        for the analysed day and again for every day of the LC50 time-series; the
        finalized/not-finalized distinction below is about the day being
        aggregated.
        """
        if day_df.empty: return pd.DataFrame()
        
        grouped_by_id = day_df.groupby('conc_id')
        summary = grouped_by_id.agg(
            dead=('dead', 'sum'),
            hatched=('hatched', 'sum'),
            live=('live', 'sum'),
            observed=('live', 'size'),
        ).reset_index()

        # Malformations are scored among surviving (live) embryos only — a dead
        # embryo cannot be assessed for morphological abnormalities (standard
        # zebrafish teratogenicity practice). Both the malformed count and the
        # per-endpoint Counter are therefore derived from live wells.
        live_df = day_df[day_df['live'] == 1]
        malformed_live = live_df.groupby('conc_id')['malformed'].sum()
        summary['malformed'] = summary['conc_id'].map(malformed_live).fillna(0).astype(int)

        conc_totals = Counter()
        for plate_id, wells in self.plate_layout.items():
            for well_id, conc_id in wells.items():
                conc_totals[conc_id] += 1

        summary['total'] = summary['conc_id'].map(conc_totals).fillna(0).astype(int)

        conc_info = day_df.groupby('conc_id').agg(
            conc_type=('conc_type', 'first'),
            conc_value=('conc_value', 'first')
        ).reset_index()
        summary = pd.merge(summary, conc_info, on='conc_id', how='left')

        # Per-group malformation counts (live wells only) as a plain
        # {conc_id: Counter} mapping. Built explicitly rather than via
        # groupby.apply(...).reset_index(), which some pandas versions expand
        # (a dict/Counter return becomes extra columns), leaving
        # malformation_details as a scalar instead of a Counter — which silently
        # empties both the malformation chart and the sublethal endpoint statistics.
        def safe_counter(series):
            flat_list = [item for sublist in series if isinstance(sublist, list) for item in sublist]
            return Counter(flat_list)

        malf_map = {cid: safe_counter(grp['sublethal']) for cid, grp in live_df.groupby('conc_id')}

        final_summary = summary
        all_conc_ids = pd.DataFrame(list(conc_totals.keys()), columns=['conc_id'])
        final_summary = pd.merge(all_conc_ids, final_summary, on='conc_id', how='left')

        final_summary['total'] = final_summary['conc_id'].map(conc_totals)
        final_summary[['dead', 'hatched', 'live', 'malformed', 'observed']] = \
            final_summary[['dead', 'hatched', 'live', 'malformed', 'observed']].fillna(0)

        concentrations_list = self.concentrations
        if concentrations_list:
            all_conc_info = pd.DataFrame(concentrations_list)[['id', 'type', 'value']].rename(
                columns={'id': 'conc_id', 'type': 'conc_type', 'value': 'conc_value'}
            ).drop_duplicates()
            final_summary = final_summary.drop(columns=['conc_type', 'conc_value'], errors='ignore')
            final_summary = pd.merge(final_summary, all_conc_info, on='conc_id', how='left')

        final_summary = final_summary.fillna(0)

        # Embryos actually scored, as distinct from wells assigned ('total').
        # This is the denominator for every mortality and hatching statistic; see
        # biostatistics.evaluable_n for why 'total' is unsafe for that purpose.
        #
        # A well with no observation row means one of two different things, and
        # whether the day was finalized tells them apart:
        #
        #   - Day not finalized: the well genuinely has not been scored yet, and
        #     must stay out of the denominator rather than read as a survivor.
        #   - Day finalized: the day was declared complete, so every assigned well
        #     was examined. Versions before the day-end materialization model only
        #     wrote a row when the operator *changed* a well, so a well left at the
        #     carried-forward live status has no row at all. Excluding those would
        #     discard most of a legacy finalized day — on a real 7-concentration
        #     project this moved the day-1 NOEC from 0.48 to 7.5 mg/L and dropped
        #     four groups entirely. Such wells are counted as observed and alive,
        #     which is what the absence of a change recorded.
        #
        # Wells that do carry a row but no scoreable status (all "Absent" with no
        # majority to impute from) remain excluded either way: they were examined
        # and could not be assessed.
        unrecorded = (final_summary['total'] - final_summary['observed']).clip(lower=0)
        if self._day_is_finalized(day):
            final_summary['live'] = final_summary['live'] + unrecorded
        final_summary['n_scored'] = final_summary['live'] + final_summary['dead']
        # Assigned last so the Counter objects are not coerced by fillna; groups
        # with no observations map to an empty Counter.
        final_summary['malformation_details'] = final_summary['conc_id'].map(
            lambda cid: malf_map.get(cid, Counter())
        )
        return final_summary

    @staticmethod
    def _prepare_plot_data(summary_df: pd.DataFrame, key: str) -> list:
        plot_data = []
        for _, row in summary_df.iterrows():
            scored = evaluable_n(row)
            if scored > 0:
                value = row.get(key, 0)
                percent = (value / scored) * 100
                plot_data.append({'id': row['conc_id'], 'type': row['conc_type'],
                                  'x': row['conc_value'], 'y': percent,
                                  'k': int(value), 'n': int(scored)})
        return plot_data

    def _day_is_finalized(self, day) -> bool:
        """True when *day* was finalized by the operator.

        Finalizing declares the day fully observed, which is what licenses
        treating a well with no observation row as an unchanged live embryo
        rather than as an unscored one. *day* is required: every caller aggregates
        a specific day, and the LC50 time-series runs this for all of them.
        """
        try:
            completed = self.project_info.get("completed_days") or []
            return int(day) in {int(d) for d in completed}
        except (TypeError, ValueError):
            return False

    #: OECD TG 236 §23 rejects a plate whose internal control exceeds this many deaths.
    _INTERNAL_CONTROL_MAX_DEATHS = 1

    def _internal_plate_control_failures(self, day_df: pd.DataFrame) -> list:
        """Plates whose internal (dilution-water) control exceeded TG 236 §23.

        A dilution-water control laid out on every plate is that plate's internal
        control, which is what the `per_plate` flag records. Solvent controls are
        excluded: §23 specifies dilution water for this role. The guideline rejects
        a plate carrying more than one dead embryo in it, so the analysis names the
        failing plates and leaves the decision to the operator — rejecting a plate
        removes whichever concentrations it held, which is a judgement about the
        study rather than an arithmetic consequence of it.

        Returns one entry per failing plate and group, ascending by plate.
        """
        per_plate_controls = {
            c["id"] for c in self.concentrations or []
            if c.get("per_plate") and c.get("type") == "Control"
        }
        if not per_plate_controls or day_df.empty:
            return []

        wells = day_df[day_df["conc_id"].isin(per_plate_controls)]
        if wells.empty:
            return []

        failures = []
        for (plate, conc_id), group in wells.groupby(["plate", "conc_id"]):
            dead = int(group["dead"].sum())
            if dead > self._INTERNAL_CONTROL_MAX_DEATHS:
                failures.append({
                    "plate": int(plate), "conc_id": str(conc_id),
                    "dead": dead, "n": int(len(group)),
                })
        return sorted(failures, key=lambda f: (f["plate"], f["conc_id"]))

    def _assigned_wells_per_group(self) -> Counter:
        """Wells laid out on the plate per concentration group."""
        totals: Counter = Counter()
        for wells in self.plate_layout.values():
            for conc_id in wells.values():
                totals[conc_id] += 1
        return totals

    def _calculate_lc50(self, plot_data: list, count_data=None, control_counts=None) -> dict:
        if self.mode == "auto":
            return select_best_model_lc50(plot_data, count_data=count_data,
                                          control_counts=control_counts)
        return calculate_lc50_robust(plot_data, bottom=self.bottom, top=self.top,
                                     count_data=count_data, control_counts=control_counts)

    def _prepare_day(self, day_df: pd.DataFrame, day: int):
        """Everything a single day's endpoints are computed from.

        Returns (summary_df, statistical_df, plot_data, count_data,
        control_counts, abbott_on, control_pct). Shared by the analysed day and
        by every day of the time-series so the series cannot be built on a
        different footing from the headline result — which is also why *day* is
        an argument: every day-dependent decision below must be made about the
        day being prepared, not about the analysed one.
        """
        summary_df = self._aggregate_daily_data(day_df, day)
        evaluable = summary_df['n_scored'] > 0
        statistical_df = summary_df[
            (summary_df['conc_type'] != 'Positive Control') & evaluable
        ].copy()

        control_pct = pooled_control_mortality_pct(statistical_df, self.control_mode)
        abbott_on = bool(
            self.abbott and control_pct is not None and control_pct < 100.0
        )

        plot_data = self._prepare_plot_data(statistical_df, "dead")
        if abbott_on:
            plot_data = [
                {**p, "y": abbott_correct(p["y"], control_pct)} for p in plot_data
            ]

        # Built unconditionally: the rigorous, count-aware bootstrap in
        # _resolve_bootstrap_ci() has no dependency on Abbott's correction, only
        # on whether real per-well counts are available — which they always
        # are. Gating this behind abbott_on left every fit with Abbott's
        # correction off using the coarser case-resampling bootstrap for no
        # statistical reason, silently widening the reported LC50 CI.
        subs = statistical_df[statistical_df["conc_type"] == "Substrate"]
        count_data = [
            {"x": float(r["conc_value"]), "k": int(r["dead"]), "n": int(evaluable_n(r))}
            for _, r in subs.iterrows()
            if evaluable_n(r) > 0 and r["conc_value"] > 0
        ]
        ctrl = select_control_rows(statistical_df, self.control_mode)
        control_counts = (int(ctrl["dead"].sum()), int(evaluable_n(ctrl).sum()))
        if not abbott_on:
            # The fit is on raw mortality, so the bootstrap must not subtract
            # control deaths from its resamples either.
            control_counts = (0, control_counts[1])

        return (summary_df, statistical_df, plot_data, count_data,
                control_counts, abbott_on, control_pct)

    def _compute_lc50_timeseries(self, df: pd.DataFrame) -> list:
        """LC50 at each daily timepoint, under the settings of the main analysis.

        A single-day LC50 says how toxic the compound is; the series says how
        that changes with exposure time, which is the form OECD TG 236 results
        are normally presented in. Every day is fitted with the same model,
        asymptotes, correction and reference control as the analysed day, so the
        points are comparable with one another and with the headline value.
        """
        series = []
        num_days = int(self.project_info.get("num_days") or 0)
        for day in range(1, num_days + 1):
            if self._cancelled:
                return series
            day_df = df[df['day'] == day]
            if day_df.empty:
                continue

            (_summary, statistical_df, plot_data, count_data,
             control_counts, abbott_on, control_pct) = self._prepare_day(day_df, day)

            lc50 = self._calculate_lc50(plot_data, count_data, control_counts)
            tsk = self._calculate_tsk(statistical_df, abbott_on, control_pct)
            series.append({
                "day": day,
                "hpf": day * 24,
                "lc50_numeric": lc50.get("lc50_numeric"),
                "ci_low": lc50.get("ci_low"),
                "ci_high": lc50.get("ci_high"),
                "range_flag": lc50.get("range_flag"),
                "ci_low_flag": lc50.get("ci_low_flag"),
                "ci_high_flag": lc50.get("ci_high_flag"),
                "tested_min": lc50.get("tested_min"),
                "tested_max": lc50.get("tested_max"),
                "model": lc50.get("model_info", {}).get("display_name", "—"),
                "slope": lc50.get("slope"),
                "r_squared": lc50.get("r_squared"),
                "n_groups": int((statistical_df["conc_type"] == "Substrate").sum()),
                "abbott_applied": abbott_on,
                "tsk_numeric": tsk.get("lc50_numeric"),
                "tsk_ci_low": tsk.get("ci_low"),
                "tsk_ci_high": tsk.get("ci_high"),
                # A day that could not be fitted is carried with its reason rather
                # than dropped: an absent point and an unfittable one are different
                # facts, and only one of them is about the compound. A third case
                # sits between them — the curve fitted but tops out below 50%, so
                # the day has a dose-response and no LC50 within the tested range.
                "status": _timeseries_status(lc50),
                "message": "" if lc50.get("lc50_numeric") is not None else str(lc50.get("lc50", "")),
            })
        return series

    def _calculate_tsk(self, summary_df: pd.DataFrame, abbott_on: bool,
                       control_pct) -> Dict[str, Any]:
        """Non-parametric LC50 for the dose groups in *summary_df*.

        Abbott's correction is carried through when it was applied to the curve
        fit, so the two LC50 estimates are on the same footing; reporting a
        background-corrected model LC50 beside an uncorrected non-parametric one
        would invite the reader to compare quantities that differ by more than
        method. The correction is applied to the proportion and scaled back to a
        count, which is what the estimator consumes.
        """
        subs = summary_df[summary_df["conc_type"] == "Substrate"]
        x, k, n = [], [], []
        for _, row in subs.iterrows():
            scored = evaluable_n(row)
            if scored <= 0 or row["conc_value"] <= 0:
                continue
            dead = float(row["dead"])
            if abbott_on and control_pct is not None:
                dead = abbott_correct(dead / scored * 100.0, control_pct) / 100.0 * scored
            x.append(float(row["conc_value"]))
            k.append(dead)
            n.append(float(scored))
        return trimmed_spearman_karber(x, k, n)

    def _calculate_noec_loec(self, summary_df: pd.DataFrame) -> Dict[str, Any]:
        """Delegate to the standalone biostatistics module."""
        return calculate_noec_loec_with_correction(
            summary_df, self.control_mode, self.noec_correction
        )

    def _plot_mortality(self, plot_data, lc50_results, conc_unit, abbott_on=False) -> Figure:
        fig = Figure(figsize=(3.5, 3.0), layout='constrained')  # single-column width (~89 mm)
        ax = fig.add_subplot(111)

        substrates = [p for p in plot_data if p['type'] == 'Substrate' and p['x'] > 0]
        if substrates:
            x_data = np.array([p['x'] for p in substrates])
            y_data = np.array([p['y'] for p in substrates])
            # Wilson 95% CI error bars on the observed points. Skipped when Abbott
            # correction is on, since the plotted y is background-corrected and no
            # longer a raw binomial proportion.
            if not abbott_on:
                lo_err, hi_err = [], []
                for p in substrates:
                    _c, lo, hi = wilson_ci(p.get('k', 0), p.get('n', 0))
                    lo_err.append(max(0.0, p['y'] - lo))
                    hi_err.append(max(0.0, hi - p['y']))
                ax.errorbar(x_data, y_data, yerr=[lo_err, hi_err], fmt='none',
                            ecolor='black', elinewidth=0.6, capsize=2, zorder=9)
            ax.scatter(x_data, y_data, label="Observed", color=PUB_COLORS['Substrate'],
                       zorder=10, s=30, marker='o', edgecolors='black', linewidths=0.5)

            # Drawn from the parameters the analysis fitted, and only when it
            # fitted some: the figure must not assert a curve the statistics
            # declined to report.
            raw_params = lc50_results.get('_fitted_params')
            if raw_params:
                try:
                    params = np.array(raw_params)

                    min_x, max_x = min(x_data), max(x_data)
                    if min_x > 0 and max_x > 0:
                        x_fit = np.logspace(np.log10(min_x * 0.9), np.log10(max_x * 1.1), 200)
                        y_fit = logistic_function(x_fit, *params)
                        fit_label = lc50_results.get("model_info", {}).get("display_name", "Logistic Fit")
                        ax.plot(x_fit, y_fit, color=PUB_COLORS['Positive Control'],
                                linestyle='-', label=fit_label)
                except Exception as e:
                    log.warning(f"Could not plot logistic fit: {e}")

        control = next((p for p in plot_data if p['type'] == 'Control'), None)
        if control:
            ax.axhline(y=control['y'], color=PUB_COLORS['Control'], linestyle='--',
                       linewidth=1.0, label=f"Negative Control ({control['y']:.1f}%)")

        ax.set_xscale('log')
        ax.set_ylim(-5, 105)
        ax.set_xlabel(f"Concentration ({conc_unit})")
        ax.set_ylabel("Mortality (%)")
        if any([substrates, control]):
            fig.legend(loc='outside lower center', ncol=3, fontsize=8)
        return fig

    def _plot_barchart(self, summary_df, key, title) -> Figure:
        fig = Figure(figsize=(3.5, 3.0), layout='constrained')  # single-column width
        ax = fig.add_subplot(111)

        plot_df = summary_df.copy()
        plot_df['_denominator'] = evaluable_n(plot_df)
        plot_df['percent'] = plot_df[key] / plot_df['_denominator'].replace(0, np.nan) * 100
        plot_df['color'] = plot_df['conc_type'].map(PUB_COLORS).fillna(PUB_COLORS['Substrate'])
        plot_df = plot_df.sort_values(by='conc_value')

        bars = ax.bar(plot_df['conc_id'], plot_df['percent'],
                      color=plot_df['color'], edgecolor='black', linewidth=0.5)

        # Wilson 95% CI error bars per group
        lo_err, hi_err = [], []
        for _, r in plot_df.iterrows():
            _c, lo, hi = wilson_ci(int(r[key]), int(r['_denominator']))
            lo_err.append(0.0 if pd.isna(r['percent']) else max(0.0, r['percent'] - lo))
            hi_err.append(0.0 if pd.isna(r['percent']) else max(0.0, hi - r['percent']))
        ax.errorbar(range(len(plot_df)), plot_df['percent'], yerr=[lo_err, hi_err],
                    fmt='none', ecolor='black', elinewidth=0.6, capsize=2, zorder=5)

        # Legend: one entry per unique group type present
        from matplotlib.patches import Patch
        seen = {}
        for _, row in plot_df.iterrows():
            ctype = row['conc_type']
            if ctype not in seen:
                seen[ctype] = row['color']
        legend_handles = [Patch(facecolor=col, edgecolor='black', linewidth=0.5, label=lbl)
                          for lbl, col in seen.items()]
        if legend_handles:
            fig.legend(handles=legend_handles, loc='outside lower center', ncol=3, fontsize=8)

        ax.set_ylim(0, 105)
        ax.set_ylabel(f"{title} (%)")
        ax.set_xlabel("Treatment Group")
        style_axes_ticks(ax, rotate_xticks=True)
        return fig

    def _plot_timecourse(self, full_df: pd.DataFrame, conc_unit: str) -> Figure:
        """Cumulative mortality (%) per group across the daily observation
        timepoints (24/48/72/96 hpf)."""
        fig = Figure(figsize=(3.5, 3.0), layout='constrained')
        ax = fig.add_subplot(111)
        if full_df is None or full_df.empty:
            return fig

        # Order groups control-first then ascending concentration
        type_rank = {'Control': 0, 'Solvent Control': 1, 'Substrate': 2, 'Positive Control': 3}
        order = full_df.drop_duplicates('conc_id').copy()
        order['_rank'] = order['conc_type'].map(type_rank).fillna(2)
        order = order.sort_values(['_rank', 'conc_value'])
        group_ids = list(order['conc_id'])
        colors = get_malformation_colors(max(1, len(group_ids)))

        # Denominators follow the same rule as the summary table — embryos scored,
        # with wells left unrecorded on a finalized day counted as survivors — so
        # the curve meets the table's mortality at the analysed day instead of
        # dividing by however many rows happen to exist.
        assigned_per_group = self._assigned_wells_per_group()

        for gid, color in zip(group_ids, colors):
            g = full_df[full_df['conc_id'] == gid]
            per_day = g.groupby('day').agg(
                dead=('dead', 'sum'), live=('live', 'sum'), observed=('dead', 'size'),
            ).reset_index()
            if per_day.empty:
                continue
            assigned = assigned_per_group.get(gid, 0)
            unrecorded = (assigned - per_day['observed']).clip(lower=0)
            finalized = per_day['day'].map(lambda d: self._day_is_finalized(d))
            per_day['n_scored'] = (
                per_day['live'] + per_day['dead'] + unrecorded.where(finalized, 0)
            )
            per_day = per_day[per_day['n_scored'] > 0].sort_values('day')
            if per_day.empty:
                continue
            hpf = per_day['day'] * 24
            pct = per_day['dead'] / per_day['n_scored'] * 100
            ax.plot(hpf, pct, marker='o', markersize=4, linewidth=1.2, color=color, label=str(gid))

        ax.set_ylim(-5, 105)
        ax.set_xlabel("Time (hpf)")
        ax.set_ylabel("Cumulative mortality (%)")
        days = sorted(full_df['day'].unique())
        ax.set_xticks([int(d) * 24 for d in days])
        if group_ids:
            fig.legend(loc='outside lower center', ncol=4, fontsize=7)
        return fig

    def _plot_lc50_timeseries(self, series: list, conc_unit: str) -> Figure:
        """LC50 against exposure time, with its bootstrap interval."""
        fig = Figure(figsize=(3.5, 3.0), layout='constrained')
        ax = fig.add_subplot(111)

        fitted = [e for e in series if e["lc50_numeric"] is not None]
        if not fitted:
            ax.text(0.5, 0.5, "No LC50 could be estimated at any timepoint.",
                    ha='center', va='center', transform=ax.transAxes)
            return fig

        hpf = np.array([e["hpf"] for e in fitted], dtype=float)
        lc50 = np.array([e["lc50_numeric"] for e in fitted], dtype=float)
        # Asymmetric on a log axis, and absent wherever the bootstrap could not
        # produce an interval; those points are drawn without a bar rather than
        # with a bar of zero length, which would imply a precision not measured.
        lo_err, hi_err = [], []
        for entry in fitted:
            low, high = entry.get("ci_low"), entry.get("ci_high")
            value = entry["lc50_numeric"]
            lo_err.append(max(0.0, value - low) if low is not None else 0.0)
            hi_err.append(max(0.0, high - value) if high is not None else 0.0)

        ax.errorbar(hpf, lc50, yerr=[lo_err, hi_err], fmt='none',
                    ecolor='black', elinewidth=0.6, capsize=2, zorder=9)
        ax.plot(hpf, lc50, marker='o', markersize=4, linewidth=1.2,
                color=PUB_COLORS['Substrate'], zorder=10, label="Model LC50")
        # An interval limit past the tested range is an extrapolation even when
        # the point estimate is not, so either one earns the open marker.
        extrapolated = [
            e for e in fitted
            if any(e.get(k) not in (None, RANGE_WITHIN)
                   for k in ("range_flag", "ci_low_flag", "ci_high_flag"))
        ]
        if extrapolated:
            ax.plot([e["hpf"] for e in extrapolated],
                    [e["lc50_numeric"] for e in extrapolated],
                    linestyle='none', marker='o', markersize=4, markerfacecolor='white',
                    markeredgecolor=PUB_COLORS['Substrate'], zorder=11,
                    label="Extrapolated")
            # A reference line only for the side that is crossed: drawing the
            # lowest concentration as well would stretch the log axis over a
            # range the estimates never visit.
            flags = {e.get(k) for e in extrapolated for k in ("range_flag", "ci_low_flag", "ci_high_flag")}
            tops = [e["tested_max"] for e in fitted if e.get("tested_max")]
            bottoms = [e["tested_min"] for e in fitted if e.get("tested_min")]
            if RANGE_ABOVE in flags and tops:
                ax.axhline(max(tops), color='gray', linestyle=':', linewidth=0.8,
                           zorder=1, label="Highest tested")
            if RANGE_BELOW in flags and bottoms:
                ax.axhline(min(bottoms), color='gray', linestyle=':', linewidth=0.8,
                           zorder=1, label="Lowest tested")

        tsk = [(e["hpf"], e["tsk_numeric"]) for e in series if e.get("tsk_numeric")]
        if tsk:
            ax.plot([t[0] for t in tsk], [t[1] for t in tsk], marker='s', markersize=3,
                    linewidth=1.0, linestyle='--', color=PUB_COLORS['Control'],
                    label="Spearman-Kärber")

        ax.set_yscale('log')
        ax.set_xlabel("Time (hpf)")
        ax.set_ylabel(f"LC50 ({conc_unit})")
        ax.set_xticks([e["hpf"] for e in series])
        fig.legend(loc='outside lower center', ncol=2, fontsize=8)
        return fig

    def _plot_fate(self, day_df: pd.DataFrame) -> Figure:
        """Stacked fate composition (live embryo / hatched / dead / dead hatched)
        per group at the selected day."""
        fig = Figure(figsize=(3.5, 3.0), layout='constrained')
        ax = fig.add_subplot(111)
        if day_df is None or day_df.empty:
            return fig

        fate_order = [
            (STATUS_EMBRYO_ALIVE,  "Live embryo",  PUB_COLORS.get('Control', '#4d4d4d')),
            (STATUS_HATCHED_ALIVE, "Live hatched", PUB_COLORS.get('Substrate', '#2166ac')),
            (STATUS_EMBRYO_DEAD,   "Dead embryo",  '#b2182b'),
            (STATUS_HATCHED_DEAD,  "Dead hatched", '#f4a582'),
        ]
        # A well that stayed "Absent" with no majority to impute from belongs to
        # none of the four fates. Without a segment of its own it left the bar
        # short of 100% with nothing to explain the gap.
        _UNSCORED = "__unscored__"
        fate_order.append((_UNSCORED, "Not scored", '#d9d9d9'))

        groups = (day_df.drop_duplicates('conc_id').sort_values('conc_value')['conc_id'].tolist())
        counts = {st: [] for st, _, _ in fate_order}
        totals = []
        for gid in groups:
            g = day_df[day_df['conc_id'] == gid]
            n = len(g)
            totals.append(n)
            vc = g['status'].value_counts()
            scored = 0
            for st, _, _ in fate_order:
                if st == _UNSCORED:
                    continue
                value = vc.get(st, 0)
                scored += value
                counts[st].append(value)
            counts[_UNSCORED].append(max(0, n - scored))

        import numpy as _np
        bottoms = _np.zeros(len(groups))
        totals_arr = _np.array(totals, dtype=float)
        totals_arr[totals_arr == 0] = _np.nan
        for st, label, color in fate_order:
            # Carrying an always-empty "Not scored" entry into the legend of every
            # complete plate would be noise; it appears only when it has a value.
            if st == _UNSCORED and not any(counts[st]):
                continue
            pct = _np.array(counts[st], dtype=float) / totals_arr * 100
            pct = _np.nan_to_num(pct)
            ax.bar(range(len(groups)), pct, bottom=bottoms, color=color,
                   edgecolor='black', linewidth=0.4, label=label)
            bottoms += pct

        ax.set_xticks(range(len(groups)))
        ax.set_xticklabels(groups)
        ax.set_ylim(0, 105)
        ax.set_ylabel("Composition (%)")
        ax.set_xlabel("Treatment Group")
        style_axes_ticks(ax, rotate_xticks=True)
        fig.legend(loc='outside lower center', ncol=4, fontsize=7)
        return fig

    def _plot_malformation_details(self, summary_df: pd.DataFrame) -> Figure:
        fig = Figure(figsize=(5.0, 3.5), layout='constrained')  # wider to accommodate legend
        ax = fig.add_subplot(111)

        malf_data = {
            row['conc_id']: row['malformation_details']
            for _, row in summary_df.iterrows()
            if isinstance(row['malformation_details'], Counter) and row['malformation_details']
        }

        if not malf_data:
            ax.text(0.5, 0.5, "No malformations recorded for this day.",
                    ha='center', va='center', transform=ax.transAxes)
            return fig

        all_malformations = sorted(list(set(m for details in malf_data.values() for m in details.keys())))

        group_order = summary_df.sort_values('conc_value')['conc_id'].unique()
        group_labels = [g for g in group_order if g in malf_data]

        has_live = 'live' in summary_df.columns
        df_data = {}
        for malf in all_malformations:
            percentages = []
            for group in group_labels:
                grow = summary_df.loc[summary_df['conc_id'] == group]
                # Malformation incidence is expressed per surviving embryo.
                denom = grow['live'].iloc[0] if has_live else grow['total'].iloc[0]
                count = malf_data.get(group, {}).get(malf, 0)
                percentages.append((count / denom) * 100 if denom > 0 else 0)
            df_data[malf] = percentages

        plot_df = pd.DataFrame(df_data, index=group_labels)

        n_malfs = len(all_malformations)
        colors = get_malformation_colors(n_malfs)
        plot_df.plot(kind='bar', stacked=True, ax=ax, color=colors, edgecolor='black', linewidth=0.4)

        ax.set_ylim(0, 105)
        ax.set_ylabel("Incidence (%)")
        ax.set_xlabel("Treatment Group")
        ax.legend(title="Sublethal endpoint", bbox_to_anchor=(1.02, 1), loc='upper left',
                  fontsize=8, title_fontsize=8)
        style_axes_ticks(ax, rotate_xticks=True)
        return fig


class ReportWorker(QObject):
    finished = Signal(bool, str)

    def __init__(self, snapshot: dict, project_dir: str, file_path: str,
                 analysis_results: Dict, sections=None):
        super().__init__()
        self.snapshot = snapshot
        self.project_dir = project_dir
        self.file_path = file_path
        self.analysis_results = analysis_results
        self.sections = sections

    def run(self):
        try:
            generator = ReportGenerator(self.snapshot, self.project_dir,
                                        self.analysis_results, sections=self.sections)
            success = generator.generate_report(self.file_path)
            message = self.file_path if success else (generator.last_error or "An unknown error occurred during report generation.")
            self.finished.emit(success, message)
        except Exception as e:
            log.error(f"Error in ReportWorker: {e}", exc_info=True)
            self.finished.emit(False, str(e))
