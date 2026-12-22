from __future__ import annotations

import io
import logging
import os
from typing import Dict, Any, List
from datetime import datetime

from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
                             QTableWidget, QTableWidgetItem, QHeaderView, QComboBox,
                             QGroupBox, QTabWidget, QFileDialog, QMessageBox, QDialog,
                             QDialogButtonBox, QFrame, QSizePolicy, QDoubleSpinBox, QCheckBox)
from PySide6.QtCore import Qt, QObject, Signal, QThread
from PySide6.QtGui import QResizeEvent

from src.core.project_manager import ProjectManager
from src.core.utils import sanitize_project_name
from src.ui.components import SpinningIcon, LoadingOverlay
from src.core.constants import (
    CONTROL_MODE_POOLED, CONTROL_MODE_NEGATIVE, CONTROL_MODE_SOLVENT,
    NOEC_CORRECTION_HOLM, NOEC_CORRECTION_BONFERRONI,
    NOEC_CORRECTION_LABELS, NOEC_CORRECTION_SHORT_LABELS,
    ABSENT_POLICIES, ABSENT_POLICY_MAJORITY, ABSENT_POLICY_LABELS,
    ABSENT_POLICY_SHORT_LABELS, CONCENTRATION_BASIS_MEASURED,
)
from src.ui.typography import scaled_pt

# The numeric and plotting stack lives in analysis_pipeline and is imported where
# it is first used. The pipeline names are re-exported from here (see __getattr__).
_PIPELINE_NAMES = {
    "AnalysisWorker", "ReportWorker", "_timeseries_status",
    "TIMESERIES_FITTED", "TIMESERIES_NOT_REACHED", "TIMESERIES_NOT_ESTIMABLE",
}


def __getattr__(name: str):
    if name in _PIPELINE_NAMES:
        from src.ui.widgets import analysis_pipeline
        return getattr(analysis_pipeline, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


log = logging.getLogger(__name__)

_retired_threads: set = set()


def _retire(thread, worker=None) -> None:
    entry = (thread, worker)
    _retired_threads.add(entry)
    thread.finished.connect(lambda: _retired_threads.discard(entry))


class ResultsAnalysisWidget(QWidget):
    """
    Main widget for analyzing, visualizing, and exporting FET test results.
    """
    #: Text for the main window status bar, for actions that otherwise succeed silently.
    status_message = Signal(str)

    #: Summary table columns. Both denominators are shown: "N assigned" is the wells
    #: laid out on the plate, "N scored" is the embryos actually observed and the
    #: denominator behind every percentage in this table. _populate_table inserts
    #: "Abbott Mort. (%)" between the two halves when the correction applies; the
    #: table is built from these same lists before the first analysis so the headers
    #: on an empty table match the ones the results arrive under.
    SUMMARY_HEADERS_LEAD = ["ID", "Type", "N assigned", "N scored", "Dead", "Mortality (%)"]
    SUMMARY_HEADERS_TAIL = ["Hatched (%)", "Malformed (%)"]

    def __init__(self, manager: ProjectManager, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.analysis_thread = None
        self.analysis_worker = None
        self.report_thread = None
        self.report_worker = None
        self.analysis_results = {}
        self._results_dirty = True  # start dirty so first visit auto-runs analysis
        self._init_ui()
        self._clear_results()

    def shutdown(self) -> None:
        """Stop all background threads. Call before deleteLater() to avoid use-after-free."""
        if self.analysis_worker is not None:
            self.analysis_worker.cancel()
        try:
            if self.analysis_thread is not None and self.analysis_thread.isRunning():
                self.analysis_thread.quit()
                if not self.analysis_thread.wait(2000):
                    _retire(self.analysis_thread, self.analysis_worker)
        except RuntimeError:
            pass  # C++ object already deleted by deleteLater on finished signal
        self.analysis_thread = None
        try:
            if self.report_thread is not None and self.report_thread.isRunning():
                self.report_thread.quit()
                if not self.report_thread.wait(2000):
                    _retire(self.report_thread, self.report_worker)
        except RuntimeError:
            pass
        self.report_thread = None

    def mark_dirty(self) -> None:
        """Mark analysis as stale.  Called whenever well data changes."""
        self._results_dirty = True

    def showEvent(self, event) -> None:
        """Auto-run analysis when this tab becomes visible and data has changed."""
        super().showEvent(event)
        if self._results_dirty:
            self._results_dirty = False
            self.run_analysis()
        
    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        self.control_layout = QHBoxLayout()
        self.day_selector = QComboBox()
        num_days = self.manager.get_project_info().get("num_days", 1)
        for i in range(1, num_days + 1):
            self.day_selector.addItem(f"Day {i}", str(i))
        if num_days > 0:
            self.day_selector.setCurrentIndex(num_days - 1)
        self.day_selector.currentIndexChanged.connect(self.run_analysis)
        
        self.recalculate_btn = QPushButton("Recalculate")
        self.recalculate_btn.clicked.connect(self.run_analysis)

        self.timeseries_btn = QPushButton("LC50 Time-Series")
        self.timeseries_btn.setToolTip(
            "Fit the LC50 at every daily timepoint. Each day costs about as much "
            "as one analysis, so this is computed only on request."
        )
        self.timeseries_btn.clicked.connect(self.run_timeseries)
        
        self.export_btn = QPushButton("Export Results")
        self.export_btn.clicked.connect(self._export_results)

        self.export_fig_btn = QPushButton("Export Figure")
        self.export_fig_btn.setToolTip("Save the figure in the current plot tab (PNG, SVG or PDF, 600 dpi).")
        self.export_fig_btn.clicked.connect(self._export_current_figure)
        self.copy_fig_btn = QPushButton("Copy Figure")
        self.copy_fig_btn.setToolTip("Copy the figure in the current plot tab to the clipboard.")
        self.copy_fig_btn.clicked.connect(self._copy_current_figure)

        self.control_layout.addWidget(QLabel("Analysis Day:"))
        self.control_layout.addWidget(self.day_selector)
        self.control_layout.addStretch()
        self.control_layout.addWidget(self.timeseries_btn)
        self.control_layout.addWidget(self.recalculate_btn)
        self.control_layout.addWidget(self.export_btn)
        main_layout.addLayout(self.control_layout)

        model_row = QHBoxLayout()
        model_row.addWidget(QLabel("Model:"))
        self.model_combo = QComboBox()
        self.model_combo.addItem("Auto-select (AICc)", "auto")
        self.model_combo.addItem("4PL — all free", "LL4")
        self.model_combo.addItem("3PL — fix bottom", "LL3_bottom")
        self.model_combo.addItem("3PL — fix top", "LL3_top")
        self.model_combo.addItem("2PL — fix both", "LL2")
        model_row.addWidget(self.model_combo)
        model_row.addSpacing(16)
        self.bottom_label = QLabel("Bottom:")
        self.bottom_spin = QDoubleSpinBox()
        self.bottom_spin.setRange(0.0, 100.0)
        self.bottom_spin.setSingleStep(1.0)
        self.bottom_spin.setDecimals(1)
        self.bottom_spin.setSuffix(" %")
        self.bottom_spin.setValue(0.0)
        self.top_label = QLabel("Top:")
        self.top_spin = QDoubleSpinBox()
        self.top_spin.setRange(0.0, 100.0)
        self.top_spin.setSingleStep(1.0)
        self.top_spin.setDecimals(1)
        self.top_spin.setSuffix(" %")
        self.top_spin.setValue(100.0)
        model_row.addWidget(self.bottom_label)
        model_row.addWidget(self.bottom_spin)
        model_row.addSpacing(8)
        model_row.addWidget(self.top_label)
        model_row.addWidget(self.top_spin)
        model_row.addSpacing(16)
        self.abbott_check = QCheckBox("Abbott's correction")
        self.abbott_check.setToolTip(
            "Adjust observed mortality for control (background) mortality before curve fitting."
        )
        model_row.addWidget(self.abbott_check)
        model_row.addStretch()
        main_layout.addLayout(model_row)

        # Reference control. Which control the dose groups are compared against is
        # a scientific judgement, so it is presented as an explicit choice rather
        # than inferred: the app never switches reference on the operator's behalf.
        # The Control-vs-Solvent-Control comparison sits beside the selector and is
        # refreshed on every analysis, so the choice is never made blind.
        control_row = QHBoxLayout()
        control_row.addWidget(QLabel("Reference control:"))
        self.control_combo = QComboBox()
        self.control_combo.addItem("Pooled (control + solvent)", CONTROL_MODE_POOLED)
        self.control_combo.addItem("Negative control only", CONTROL_MODE_NEGATIVE)
        self.control_combo.addItem("Solvent control only", CONTROL_MODE_SOLVENT)
        self.control_combo.setToolTip(
            "The group that dose comparisons, Abbott's correction and the OECD "
            "validity check are measured against."
        )
        control_row.addWidget(self.control_combo)
        control_row.addSpacing(12)
        control_row.addWidget(QLabel("NOEC correction:"))
        self.correction_combo = QComboBox()
        # Short names here; the report and the CSV keep the full ones, which are
        # what a reader who is not looking at this window needs.
        self.correction_combo.addItem(
            NOEC_CORRECTION_SHORT_LABELS[NOEC_CORRECTION_HOLM], NOEC_CORRECTION_HOLM
        )
        self.correction_combo.addItem(
            NOEC_CORRECTION_SHORT_LABELS[NOEC_CORRECTION_BONFERRONI], NOEC_CORRECTION_BONFERRONI
        )
        self.correction_combo.setToolTip(
            "Multiplicity control for the dose-versus-control comparisons. "
            "Holm holds the same family-wise error rate as Bonferroni while "
            "rejecting at least as often, so it cannot miss an effect Bonferroni "
            "would have found."
        )
        control_row.addWidget(self.correction_combo)
        control_row.addSpacing(12)
        control_row.addWidget(QLabel("Absent wells:"))
        self.absent_combo = QComboBox()
        for policy in ABSENT_POLICIES:
            self.absent_combo.addItem(ABSENT_POLICY_SHORT_LABELS[policy], policy)
            self.absent_combo.setItemData(
                self.absent_combo.count() - 1, ABSENT_POLICY_LABELS[policy], Qt.ToolTipRole
            )
        self.absent_combo.setToolTip(
            "How a well recorded as absent enters the analysis. Majority gives it "
            "the commonest state of its group on that day; Exclude removes it from "
            "every count; Alive and Dead bracket the other choices."
        )
        control_row.addWidget(self.absent_combo)
        control_row.addStretch()
        main_layout.addLayout(control_row)

        # No item may be clipped, whatever the theme metrics or the system font.
        for combo in (self.model_combo, self.control_combo, self.correction_combo,
                      self.absent_combo):
            combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)

        # Disable reference options this project has no groups for, then restore
        # the persisted choice, all before wiring the change signals so that
        # reopening a project does not fire a spurious analysis run per widget.
        self._configure_control_combo()
        self._restore_analysis_settings()

        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        self.model_combo.currentIndexChanged.connect(self._on_analysis_setting_changed)
        self.bottom_spin.editingFinished.connect(self._on_analysis_setting_changed)
        self.top_spin.editingFinished.connect(self._on_analysis_setting_changed)
        self.abbott_check.stateChanged.connect(self._on_analysis_setting_changed)
        self.control_combo.currentIndexChanged.connect(self._on_analysis_setting_changed)
        self.correction_combo.currentIndexChanged.connect(self._on_analysis_setting_changed)
        self.absent_combo.currentIndexChanged.connect(self._on_analysis_setting_changed)
        self._on_model_changed()

        results_layout = QHBoxLayout()
        self._results_layout = results_layout
        left_side_layout = QVBoxLayout()
        self.table = QTableWidget()
        self._set_table_headers(self.SUMMARY_HEADERS_LEAD + self.SUMMARY_HEADERS_TAIL)

        left_side_layout.addWidget(self.table)
        
        endpoints_group = QGroupBox("Calculated Endpoints")
        endpoints_layout = QVBoxLayout(endpoints_group)
        self.model_label = QLabel("<b>Model:</b> \u2014")
        self.lc50_label = QLabel("<b>LC50:</b> Not calculated")
        self.tsk_label = QLabel("<b>LC50 (Spearman-Kärber):</b> Not calculated")
        self.slope_label = QLabel("<b>Slope:</b> Not calculated")
        self.r_squared_label = QLabel("<b>R\u00b2:</b> Not calculated")
        self.noec_label = QLabel("<b>NOEC:</b> Not calculated")
        self.loec_label = QLabel("<b>LOEC:</b> Not calculated")
        # Sits with the endpoints rather than beside the reference-control
        # selector, where its full sentence crowded the controls. The counts
        # behind the p-value move to the tooltip.
        self.control_comparison_label = QLabel("<b>Control vs solvent control:</b> Not calculated")
        self.trend_label = QLabel("<b>Trend (Cochran-Armitage):</b> Not calculated")
        self.sublethal_loec_label = QLabel("<b>Sublethal LOEC (≥1 abnormality):</b> Not calculated")
        self.ti_label = QLabel("<b>Teratogenic Index (LC50/EC50):</b> Not calculated")
        for label in [self.model_label, self.lc50_label, self.tsk_label, self.slope_label,
                      self.r_squared_label, self.noec_label, self.loec_label,
                      self.control_comparison_label, self.trend_label,
                      self.sublethal_loec_label, self.ti_label]:
            endpoints_layout.addWidget(label)
        left_side_layout.addWidget(endpoints_group)

        self.invalid_test_label = QLabel("")
        self.invalid_test_label.setObjectName("InvalidTestLabel")
        # Interface chrome follows the application font, not the serif reserved
        # for figures.
        _warning_font = self.font()
        _warning_font.setPointSizeF(scaled_pt(12))
        _warning_font.setBold(True)
        self.invalid_test_label.setFont(_warning_font)
        self.invalid_test_label.setAlignment(Qt.AlignCenter)
        self.invalid_test_label.setWordWrap(True)
        self.invalid_test_label.hide()
        left_side_layout.addWidget(self.invalid_test_label)

        # Groups excluded from the statistics for want of a scored embryo. The
        # endpoints below rest on fewer groups than the design lays out, which the
        # operator cannot infer from the summary table — it lists those groups with
        # their assigned wells like any other.
        self.unevaluable_label = QLabel("")
        self.unevaluable_label.setObjectName("UnevaluableLabel")
        self.unevaluable_label.setWordWrap(True)
        self.unevaluable_label.setAlignment(Qt.AlignCenter)
        self.unevaluable_label.hide()
        left_side_layout.addWidget(self.unevaluable_label)

        self.basis_label = QLabel("")
        self.basis_label.setObjectName("UnevaluableLabel")
        self.basis_label.setWordWrap(True)
        self.basis_label.setAlignment(Qt.AlignCenter)
        self.basis_label.hide()
        left_side_layout.addWidget(self.basis_label)

        self.data_handling_label = QLabel("")
        self.data_handling_label.setObjectName("UnevaluableLabel")
        self.data_handling_label.setWordWrap(True)
        self.data_handling_label.setAlignment(Qt.AlignCenter)
        self.data_handling_label.hide()
        left_side_layout.addWidget(self.data_handling_label)
        results_layout.addLayout(left_side_layout, 3)

        self.plot_tabs = QTabWidget()
        self.plot_container_mortality = QWidget()
        self.plot_container_hatching = QWidget()
        self.plot_container_malformation = QWidget()
        self.plot_container_timecourse = QWidget()
        self.plot_container_fate = QWidget()
        self.plot_container_lc50_series = QWidget()

        for container in [self.plot_container_mortality, self.plot_container_hatching,
                          self.plot_container_malformation, self.plot_container_timecourse,
                          self.plot_container_fate, self.plot_container_lc50_series]:
            container.setLayout(QVBoxLayout())
            container.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        self.plot_tabs.addTab(self.plot_container_mortality, "Mortality Dose-Response")
        self.plot_tabs.addTab(self.plot_container_lc50_series, "LC50 Time-Series")
        self.plot_tabs.addTab(self.plot_container_timecourse, "Mortality Time-Course")
        self.plot_tabs.addTab(self.plot_container_fate, "Fate Composition")
        self.plot_tabs.addTab(self.plot_container_hatching, "Hatching Rate")
        self.plot_tabs.addTab(self.plot_container_malformation, "Malformation Profile")
        self._data_handling = None
        self._data_handling_day = None
        self._data_handling_basis = None
        data_handling_page = QWidget()
        data_handling_layout = QVBoxLayout(data_handling_page)
        data_handling_layout.setContentsMargins(0, 0, 0, 0)
        day_row = QHBoxLayout()
        day_row.addWidget(QLabel("Show:"))
        self.data_handling_day = QComboBox()
        self.data_handling_day.addItem("Analysed day", "analysed")
        self.data_handling_day.addItem("All days", "all")
        self.data_handling_day.currentIndexChanged.connect(self._fill_data_handling_table)
        day_row.addWidget(self.data_handling_day)
        day_row.addStretch()
        data_handling_layout.addLayout(day_row)
        self.data_handling_table = QTableWidget()
        self.data_handling_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.data_handling_table.verticalHeader().setVisible(False)
        data_handling_layout.addWidget(self.data_handling_table)
        self.plot_tabs.addTab(data_handling_page, "Data Handling")
        self.plates_table = QTableWidget()
        self.plates_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.plot_tabs.addTab(self.plates_table, "Plates")
        self.plot_tabs.currentChanged.connect(self._on_plot_tab_changed)
        plot_side_layout = QVBoxLayout()
        plot_side_layout.addWidget(self.plot_tabs)
        figure_buttons = QHBoxLayout()
        figure_buttons.addStretch()
        figure_buttons.addWidget(self.copy_fig_btn)
        figure_buttons.addWidget(self.export_fig_btn)
        plot_side_layout.addLayout(figure_buttons)
        results_layout.addLayout(plot_side_layout, 2)

        self.loading_overlay = LoadingOverlay(self)
        
        main_layout.addLayout(results_layout)

    TABLE_TABS = ("Data Handling", "Plates")

    def _on_plot_tab_changed(self, index: int) -> None:
        """Give the plot pane more of the width while it shows a wide table instead of a figure."""
        wide = self.plot_tabs.tabText(index) in self.TABLE_TABS
        self._results_layout.setStretch(1, 3 if wide else 2)

    def resizeEvent(self, event: QResizeEvent):
        super().resizeEvent(event)
        self.loading_overlay.setGeometry(self.rect())

    def run_timeseries(self):
        """Recompute with the LC50 fitted at every timepoint."""
        self.run_analysis(with_timeseries=True)

    def run_analysis(self, *_args, with_timeseries: bool = False):
        day_selection = self.day_selector.currentData()
        if not day_selection:
            log.warning("Analysis skipped: No day selected or available.")
            self._clear_results()
            return

        if self.analysis_thread is not None and self.analysis_thread.isRunning():
            if self.analysis_worker is not None:
                self.analysis_worker.cancel()
                try:
                    self.analysis_worker.finished.disconnect()
                    self.analysis_worker.error.disconnect()
                except (TypeError, RuntimeError):
                    pass
            self.analysis_thread.quit()
            if not self.analysis_thread.wait(2000):
                log.warning("Previous analysis thread did not stop within 2s; abandoning it.")
                _retire(self.analysis_thread, self.analysis_worker)
        self.analysis_worker = None
        self.analysis_thread = None

        self._set_ui_enabled(
            False,
            "Fitting the LC50 at every timepoint..." if with_timeseries
            else "Calculating, please wait...",
        )
        mode = self.model_combo.currentData()
        bottom = self.bottom_spin.value() if mode in ("LL3_bottom", "LL2") else None
        top = self.top_spin.value() if mode in ("LL3_top", "LL2") else None
        abbott = self.abbott_check.isChecked()
        control_mode = self.control_combo.currentData() or CONTROL_MODE_POOLED
        noec_correction = self.correction_combo.currentData() or NOEC_CORRECTION_HOLM
        absent_policy = self.absent_combo.currentData() or ABSENT_POLICY_MAJORITY
        obs_rows = self.manager.get_all_well_observations_with_layout()
        plate_layout = self.manager.get_all_plate_layouts()
        concentrations = self.manager.get_concentrations()
        project_info = self.manager.get_project_info()
        from src.ui.widgets.analysis_pipeline import AnalysisWorker
        self.analysis_thread = QThread()
        self.analysis_worker = AnalysisWorker(
            obs_rows, plate_layout, concentrations, project_info,
            day_selection, mode=mode, bottom=bottom, top=top, abbott=abbott,
            control_mode=control_mode, noec_correction=noec_correction,
            with_timeseries=with_timeseries, absent_policy=absent_policy,
        )
        self.analysis_worker.moveToThread(self.analysis_thread)
        self.analysis_worker.finished.connect(self._handle_analysis_results)
        self.analysis_worker.error.connect(self._handle_analysis_error)
        self.analysis_thread.started.connect(self.analysis_worker.run)
        self.analysis_thread.finished.connect(self.analysis_thread.deleteLater)
        self.analysis_thread.start()

    def _handle_analysis_results(self, results: Dict[str, Any]):
        if self.analysis_thread:
            self.analysis_thread.quit()
            self.analysis_thread.wait()
            self.analysis_thread = None
        self.analysis_worker = None

        self.analysis_results = results

        if results.get("empty"):
            self._clear_results(day=results.get("day"))
        else:
            summary_df = results['summary_df']
            self._update_control_comparison_label(results.get('control_comparison', {}))
            self._check_test_validity(summary_df, results.get('control_mode', CONTROL_MODE_POOLED),
                                      day=results.get('analysis_day'))
            self._update_unevaluable_label(results.get('unevaluable_groups', []))
            self._update_data_handling(results)
            self._update_plates_table(results)
            self._update_basis_label(results)
            self._populate_table(summary_df)
            conc_unit = self.manager.get_project_info().get("concentration_unit", "unit")
            self._update_endpoint_labels(results.get('lc50_results', {}), results.get('noec_loec_results', {}),
                                         conc_unit, trend_results=results.get('trend_results', {}),
                                         sublethal_stats=results.get('sublethal_stats', {}),
                                         teratogenic_index=results.get('teratogenic_index', {}),
                                         tsk_results=results.get('tsk_results', {}))
            self._update_plots(results)
        
        self._set_ui_enabled(True)

    def _handle_analysis_error(self, message: str):
        if self.analysis_thread:
            self.analysis_thread.quit()
            self.analysis_thread.wait()
            self.analysis_thread = None
        self.analysis_worker = None
        QMessageBox.critical(self, "Analysis Error", message)
        self._clear_results()
        self._set_ui_enabled(True)
        
    def _set_table_headers(self, headers: List[str]) -> None:
        """Apply the summary table's column labels and their resize behavior."""
        self.table.setColumnCount(len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(72)
        for i, name in enumerate(headers):
            stretch = ("%" in name) or (name == "Type")
            header.setSectionResizeMode(
                i, QHeaderView.Stretch if stretch else QHeaderView.ResizeToContents
            )

    def _populate_table(self, summary_df: pd.DataFrame):
        import pandas as pd
        from src.core.biostatistics import evaluable_n

        self.table.setRowCount(0)
        has_abbott = "mortality_abbott" in summary_df.columns
        headers = list(self.SUMMARY_HEADERS_LEAD)
        if has_abbott:
            headers.append("Abbott Mort. (%)")
        headers += self.SUMMARY_HEADERS_TAIL
        self._set_table_headers(headers)

        summary_df_sorted = summary_df.drop_duplicates(subset=['conc_id']).sort_values(by='conc_value').reset_index(drop=True)
        self.table.setRowCount(len(summary_df_sorted))

        for row_idx, data in summary_df_sorted.iterrows():
            total = data['total']
            scored = evaluable_n(data)
            live = data['live'] if 'live' in summary_df.columns else scored
            mortality = (data['dead'] / scored * 100) if scored > 0 else 0
            hatching = (data['hatched'] / scored * 100) if scored > 0 else 0
            # Malformation is expressed as a percentage of surviving embryos.
            malformed = (data['malformed'] / live * 100) if live > 0 else 0

            cells = [str(data['conc_id']), str(data['conc_type']),
                     str(int(total)), str(int(scored)), str(int(data['dead'])),
                     f"{mortality:.2f}"]
            if has_abbott:
                av = data['mortality_abbott']
                cells.append("" if pd.isna(av) else f"{av:.2f}")
            cells += [f"{hatching:.2f}", f"{malformed:.2f}"]

            items = [QTableWidgetItem(c) for c in cells]
            for i in range(2, len(items)):
                items[i].setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

            for col_idx, item in enumerate(items):
                self.table.setItem(row_idx, col_idx, item)

    def _update_plots(self, results: Dict[str, Any]):
        self._update_plot_tab(self.plot_container_mortality, results.get('mortality_plot_figure'))
        self._update_plot_tab(
            self.plot_container_lc50_series,
            results.get('lc50_timeseries_figure'),
            "Press 'LC50 Time-Series' to fit the LC50 at every timepoint.",
        )
        self._update_plot_tab(self.plot_container_timecourse, results.get('timecourse_plot_figure'))
        self._update_plot_tab(self.plot_container_fate, results.get('fate_plot_figure'))
        self._update_plot_tab(self.plot_container_hatching, results.get('hatching_plot_figure'))
        self._update_plot_tab(self.plot_container_malformation, results.get('malformation_plot_figure'))

    def _update_plot_tab(self, container: QWidget, fig: Figure, message: str = None):
        layout = container.layout()
        if layout is None:
            layout = QVBoxLayout(container)
        while layout.count():
            child = layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        # Keep a handle on the figure so it can be exported / copied later.
        container._figure = fig
        if fig:
            from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
            canvas = FigureCanvas(fig)
            canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            layout.addWidget(canvas)
        else:
            label = QLabel(message or "Plot not available.")
            label.setAlignment(Qt.AlignCenter)
            _placeholder_font = label.font()
            _placeholder_font.setPointSizeF(scaled_pt(12))
            label.setFont(_placeholder_font)
            layout.addWidget(label)

    def _current_plot_figure(self):
        """The matplotlib Figure of the currently selected plot tab, or None."""
        widget = self.plot_tabs.currentWidget()
        return getattr(widget, "_figure", None) if widget is not None else None

    def _current_plot_name(self) -> str:
        return self.plot_tabs.tabText(self.plot_tabs.currentIndex()).replace(" ", "_")

    def _export_current_figure(self):
        fig = self._current_plot_figure()
        if fig is None:
            QMessageBox.information(self, "No Figure", "There is no figure in the current tab to export.")
            return
        project_name = sanitize_project_name(self.manager.get_project_name()) or "project"
        default_name = f"{project_name}_{self._current_plot_name()}.png"
        reports_dir = os.path.join(self.manager.get_project_directory(), "reports")
        os.makedirs(reports_dir, exist_ok=True)
        default_path = os.path.join(reports_dir, default_name)
        file_path, _ = QFileDialog.getSaveFileName(
            self, "Export Figure", default_path,
            "PNG image (*.png);;SVG vector (*.svg);;PDF document (*.pdf)",
        )
        if not file_path:
            return
        try:
            fig.savefig(file_path, dpi=600, bbox_inches="tight")
            QMessageBox.information(self, "Figure Exported", f"Figure saved to:\n{file_path}")
        except Exception as e:
            log.error(f"Figure export failed: {e}", exc_info=True)
            QMessageBox.critical(self, "Export Failed", f"Could not save the figure:\n{e}")

    def _copy_current_figure(self):
        fig = self._current_plot_figure()
        if fig is None:
            QMessageBox.information(self, "No Figure", "There is no figure in the current tab to copy.")
            return
        try:
            from PySide6.QtGui import QImage
            from PySide6.QtWidgets import QApplication
            buf = io.BytesIO()
            fig.savefig(buf, format="png", dpi=600, bbox_inches="tight")
            buf.seek(0)
            image = QImage.fromData(buf.getvalue(), "PNG")
            QApplication.clipboard().setImage(image)
            self.status_message.emit("Figure copied to the clipboard at 600 dpi.")
        except Exception as e:
            log.error(f"Copy figure failed: {e}", exc_info=True)
            QMessageBox.critical(self, "Copy Failed", f"Could not copy the figure:\n{e}")
            
    def _export_results(self):
        if not self.analysis_results or self.analysis_results.get("empty"):
            QMessageBox.warning(self, "No Data", "No data is available to export.")
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("Export Options")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Choose an export format:"))
        btn_csv = QPushButton("Export Raw Data (Excel or CSV)")
        btn_csv.setToolTip("One row per well observation — the input to the analysis.")
        btn_analysis = QPushButton("Export Analysis Tables (Excel + CSV)")
        btn_analysis.setToolTip(
            "The computed results: per-group summary, endpoints, sublethal tests "
            "and effect sizes, as one Excel workbook and as CSV files for a "
            "statistics package."
        )
        btn_docx = QPushButton("Generate Full Report (DOCX)")
        btn_box = QDialogButtonBox(QDialogButtonBox.Cancel)
        btn_csv.clicked.connect(lambda: [dialog.accept(), self._export_to_csv()])
        btn_analysis.clicked.connect(lambda: [dialog.accept(), self._export_analysis_tables()])
        btn_docx.clicked.connect(lambda: [dialog.accept(), self._export_to_docx()])
        btn_box.rejected.connect(dialog.reject)
        layout.addWidget(btn_csv); layout.addWidget(btn_analysis)
        layout.addWidget(btn_docx); layout.addWidget(btn_box)
        dialog.exec()

    def _export_analysis_tables(self):
        """Write the computed analysis as an Excel workbook and CSV tables into a chosen folder."""
        from src.export.analysis_export import export_analysis

        default_dir = os.path.join(self.manager.get_project_directory(), "reports")
        os.makedirs(default_dir, exist_ok=True)
        target = QFileDialog.getExistingDirectory(
            self, "Choose a folder for the analysis tables", default_dir
        )
        if not target:
            return

        project_name = sanitize_project_name(self.manager.get_project_name()) or "project"
        out_dir = os.path.join(
            target, f"FET_Analysis_{project_name}_{datetime.now().strftime('%Y-%m-%d')}"
        )
        try:
            written = export_analysis(
                self.analysis_results, self.manager.get_project_info(), out_dir
            )
        except Exception as e:
            log.error(f"Analysis export failed: {e}", exc_info=True)
            QMessageBox.critical(self, "Export Failed", f"Could not write the tables:\n{e}")
            return

        if not written:
            QMessageBox.warning(
                self, "Nothing to Export",
                "The analysis produced no tables. Run the analysis first.",
            )
            return
        QMessageBox.information(
            self, "Analysis Exported",
            f"{len(written)} table(s) written to:\n{out_dir}\n\n" + "\n".join(written),
        )

    def _export_to_csv(self):
        from src.export.analysis_export import write_raw_data

        df = self.analysis_results.get('full_df')
        if df is None or df.empty: return

        default_filename = f"FET_RawData_{sanitize_project_name(self.manager.get_project_name()) or 'project'}.xlsx"
        file_path, _ = QFileDialog.getSaveFileName(
            self, "Save Raw Data", default_filename,
            "Excel workbook (*.xlsx);;CSV (*.csv)",
        )

        if file_path:
            try:
                write_raw_data(df, file_path)
                QMessageBox.information(self, "Success", f"Data successfully exported to:\n{file_path}")
            except Exception as e:
                log.error(f"Raw data export failed: {e}", exc_info=True)
                QMessageBox.critical(self, "Error", f"Failed to save the file:\n{e}")

    def _export_to_docx(self):
        from src.core.utils import app_settings
        from src.ui.dialogs.report_sections_dialog import ReportSectionsDialog

        # The same INI-backed store the rest of the app uses; a bare QSettings()
        # resolves to NativeFormat and stranded these preferences in the
        # platform registry.
        picker = ReportSectionsDialog(app_settings(), self)
        if picker.exec() != QDialog.DialogCode.Accepted:
            return
        sections = picker.selected_sections()

        project_name = sanitize_project_name(self.manager.get_project_name()) or "project"
        current_date = datetime.now().strftime('%Y-%m-%d')
        suggested_filename = f"FET_Report_{project_name}_{current_date}.docx"

        reports_dir = os.path.join(self.manager.get_project_directory(), "reports")
        if not os.path.exists(reports_dir):
            os.makedirs(reports_dir)
        default_path = os.path.join(reports_dir, suggested_filename)
        
        file_path, _ = QFileDialog.getSaveFileName(
            self, 
            "Save Word Report", 
            default_path,
            "Word Documents (*.docx)"
        )
        
        if not file_path: 
            log.info("User cancelled the save dialog for the DOCX report.")
            return

        self._set_ui_enabled(False, "Generating report...")
        snapshot = self.manager.get_report_snapshot()
        project_dir = self.manager.get_project_directory()
        # Each Figure in analysis_results is still bound to the live
        # FigureCanvasQTAgg displayed in the Results tab, and Figure.savefig()
        # renders through that very canvas (FigureCanvasQTAgg inherits print_png,
        # so matplotlib keeps the existing canvas instead of creating an Agg one).
        # Rasterizing on the worker thread would therefore drive draw() on a widget
        # the GUI thread may be painting. Do it here, on the GUI thread, and give
        # the worker plain PNG buffers, which _add_plot_to_document already accepts.
        report_payload = self._rasterize_figures(self.analysis_results)
        from src.ui.widgets.analysis_pipeline import ReportWorker
        self.report_thread = QThread()
        self.report_worker = ReportWorker(snapshot, project_dir, file_path,
                                          report_payload, sections=sections)
        self.report_worker.moveToThread(self.report_thread)
        self.report_thread.started.connect(self.report_worker.run)
        self.report_worker.finished.connect(self._handle_report_finished)
        self.report_thread.finished.connect(self.report_thread.deleteLater)
        self.report_thread.start()

    @staticmethod
    def _rasterize_figures(results: Dict[str, Any]) -> Dict[str, Any]:
        """Shallow copy of *results* with every Figure replaced by a PNG buffer."""
        from matplotlib.figure import Figure

        payload = dict(results)
        for key, value in results.items():
            if isinstance(value, Figure):
                buffer = io.BytesIO()
                try:
                    value.savefig(buffer, format="png", dpi=600, bbox_inches="tight")
                    buffer.seek(0)
                    payload[key] = buffer
                except Exception as e:
                    log.error(f"Could not rasterize figure '{key}': {e}", exc_info=True)
                    payload[key] = None
        return payload

    def _handle_report_finished(self, success: bool, message: str):
        if self.report_thread:
            self.report_thread.quit()
            self.report_thread.wait()
        self.report_worker = None

        self._set_ui_enabled(True)
        if success:
            QMessageBox.information(self, "Success", f"Report successfully saved to:\n{message}")
        else:
            QMessageBox.critical(self, "Error", f"Failed to generate report:\n{message}")

    def _clear_results(self, day=None):
        self.table.setRowCount(0)
        day_str = f" for Day {day}" if day else ""
        no_data_msg = f"No data recorded{day_str}. Press 'Recalculate' to begin."
        self._update_endpoint_labels({}, {}, message="Press 'Recalculate' to begin.")
        # Cleared with the rest of the endpoints it now sits among, so a stale
        # p-value cannot outlive the results it came from.
        self.control_comparison_label.setText(
            "<b>Control vs solvent control:</b> Not calculated"
        )
        self.control_comparison_label.setToolTip("")

        self._update_plot_tab(self.plot_container_mortality, None, no_data_msg)
        self._update_plot_tab(self.plot_container_lc50_series, None, no_data_msg)
        self._update_plot_tab(self.plot_container_timecourse, None, no_data_msg)
        self._update_plot_tab(self.plot_container_fate, None, no_data_msg)
        self._update_plot_tab(self.plot_container_hatching, None, no_data_msg)
        self._update_plot_tab(self.plot_container_malformation, None, no_data_msg)
        
        self.invalid_test_label.hide()
        self.unevaluable_label.hide()
        self.data_handling_label.hide()
        self.basis_label.hide()
        self._data_handling = None
        self.data_handling_table.setRowCount(0)
        self.plates_table.setRowCount(0)

    def _on_model_changed(self):
        mode = self.model_combo.currentData()
        show_bottom = mode in ("LL3_bottom", "LL2")
        show_top = mode in ("LL3_top", "LL2")
        self.bottom_label.setVisible(show_bottom)
        self.bottom_spin.setVisible(show_bottom)
        self.top_label.setVisible(show_top)
        self.top_spin.setVisible(show_top)

    def _configure_control_combo_enabled_state(self) -> None:
        """Re-enable the selector only if more than one reference is available."""
        model = self.control_combo.model()
        available = sum(
            1 for i in range(self.control_combo.count())
            if model.item(i) is not None and model.item(i).isEnabled()
        )
        self.control_combo.setEnabled(available > 1)

    def _configure_control_combo(self) -> None:
        """Offer only the reference controls this project actually defines.

        Solvent controls are optional in project setup, so "solvent control only"
        is frequently a choice the data cannot support. Rather than let it be
        selected and silently fall back, the unavailable options are disabled and
        the selector is pinned when only one reference exists.
        """
        try:
            types = {c.get("type") for c in self.manager.get_concentrations()}
        except Exception as e:
            log.warning(f"Could not determine control groups: {e}")
            return

        availability = {
            CONTROL_MODE_POOLED: {"Control", "Solvent Control"} & types,
            CONTROL_MODE_NEGATIVE: "Control" in types,
            CONTROL_MODE_SOLVENT: "Solvent Control" in types,
        }
        # Pooling is only a distinct option when both controls are present.
        availability[CONTROL_MODE_POOLED] = (
            "Control" in types and "Solvent Control" in types
        )

        model = self.control_combo.model()
        first_available = None
        for index in range(self.control_combo.count()):
            mode = self.control_combo.itemData(index)
            enabled = bool(availability.get(mode))
            item = model.item(index)
            if item is not None:
                item.setEnabled(enabled)
            if enabled and first_available is None:
                first_available = index

        enabled_count = sum(1 for v in availability.values() if v)
        if first_available is not None:
            self.control_combo.setCurrentIndex(first_available)
        # With a single possible reference there is no choice left to make.
        self.control_combo.setEnabled(enabled_count > 1)
        self.control_combo.setToolTip(
            "The group that dose comparisons, Abbott's correction and the OECD "
            "validity check are measured against."
            if enabled_count > 1 else
            "This project defines only one control group, so there is no "
            "alternative reference to choose."
        )

    def _restore_analysis_settings(self) -> None:
        """Apply the project's persisted analysis settings to the controls.

        Called before the change signals are connected; see _init_ui.
        """
        settings = self.manager.get_analysis_settings()
        index = self.model_combo.findData(settings.get("model_mode"))
        if index >= 0:
            self.model_combo.setCurrentIndex(index)
        self.bottom_spin.setValue(float(settings.get("bottom", 0.0)))
        self.top_spin.setValue(float(settings.get("top", 100.0)))
        self.abbott_check.setChecked(bool(settings.get("abbott", False)))
        index = self.control_combo.findData(settings.get("control_mode"))
        item = self.control_combo.model().item(index) if index >= 0 else None
        if index >= 0 and (item is None or item.isEnabled()):
            self.control_combo.setCurrentIndex(index)
        index = self.correction_combo.findData(settings.get("noec_correction"))
        if index >= 0:
            self.correction_combo.setCurrentIndex(index)
        index = self.absent_combo.findData(settings.get("absent_policy"))
        if index >= 0:
            self.absent_combo.setCurrentIndex(index)

    def _persist_analysis_settings(self) -> None:
        """Save the current control values so the analysis is reproducible."""
        try:
            self.manager.save_analysis_settings(
                model_mode=self.model_combo.currentData(),
                bottom=self.bottom_spin.value(),
                top=self.top_spin.value(),
                abbott=self.abbott_check.isChecked(),
                control_mode=self.control_combo.currentData(),
                noec_correction=self.correction_combo.currentData(),
                absent_policy=self.absent_combo.currentData(),
            )
        except Exception as e:  # persistence must never block the analysis
            log.warning(f"Could not persist analysis settings: {e}")

    def _on_analysis_setting_changed(self, *_args) -> None:
        """Persist the changed setting, then recompute with it."""
        self._persist_analysis_settings()
        self.run_analysis()

    def _update_unevaluable_label(self, groups) -> None:
        """Name the groups the statistics had to leave out, if any."""
        if not groups:
            self.unevaluable_label.hide()
            self.unevaluable_label.clear()
            return
        names = ", ".join(str(g) for g in groups)
        plural = "group" if len(groups) == 1 else "groups"
        self.unevaluable_label.setText(
            f"Excluded from the statistics — no embryos scored in {plural} {names}. "
            f"The endpoints below are based on the remaining groups."
        )
        self.unevaluable_label.show()

    #: Short headers keep all ten columns inside the plot pane; the tooltips carry the definitions.
    DATA_HANDLING_HEADERS = {
        "conc_id": ("ID", "Concentration group"),
        "conc_value": ("Conc.", "Concentration used for estimation: nominal, or measured where "
                                "the basis is measured and a value was recorded"),
        "assigned": ("Assigned", "Wells assigned to the group in the plate layout"),
        "entered": ("Entered", "Wells whose status was entered on this day"),
        "carried_forward": ("Carried", "Wells copied from the previous day when the day was finalized"),
        "unrecorded": ("No row", "Wells with no observation on this day: counted as alive on a "
                                 "finalized day, left out on an open day"),
        "absent_recorded": ("Absent", "Wells recorded as absent"),
        "absent_imputed": ("Imputed", "Absent wells given a status by the Absent wells setting"),
        "absent_excluded": ("Excluded", "Absent wells left out of every count"),
        "scored": ("Scored", "Wells that entered the analysis"),
    }

    def _update_data_handling(self, results: Dict[str, Any]) -> None:
        """Fill the Data Handling tab and flag a day that rests on imputed, excluded or unrecorded wells."""
        table = results.get("data_handling")
        self.data_handling_label.hide()
        self._data_handling = table
        self._data_handling_day = results.get("analysis_day")
        self._data_handling_basis = results.get("concentration_basis")
        self.data_handling_day.setItemText(
            0, f"Analysed day ({self._data_handling_day})" if self._data_handling_day is not None
            else "Analysed day")
        self._fill_data_handling_table()
        if table is None or table.empty:
            return

        day = self._data_handling_day
        shown = table[table["day"] == day] if day is not None else table
        imputed = int(shown["absent_imputed"].sum())
        excluded = int(shown["absent_excluded"].sum())
        no_row = int(shown["unrecorded"].sum())
        sentences = []
        if imputed or excluded:
            policy = ABSENT_POLICY_SHORT_LABELS.get(results.get("absent_policy"), "")
            parts = []
            if imputed:
                parts.append(f"{imputed} absent well{'s' if imputed != 1 else ''} imputed")
            if excluded:
                parts.append(f"{excluded} absent well{'s' if excluded != 1 else ''} excluded")
            sentences.append(f"{' and '.join(parts)} on day {day} (policy: {policy}).")
        if no_row:
            finalized = day in set(self.manager.get_completed_days())
            fate = "counted as alive" if finalized else "left out because the day is not finalized"
            sentences.append(
                f"{no_row} well{'s have' if no_row != 1 else ' has'} no observation on day {day} "
                f"and {'are' if no_row != 1 else 'is'} {fate}."
            )
        if not sentences:
            return
        self.data_handling_label.setText(" ".join(sentences) + " See the Data Handling tab.")
        self.data_handling_label.show()

    def _fill_data_handling_table(self, *_args) -> None:
        table = self._data_handling
        self.data_handling_table.setRowCount(0)
        if table is None or table.empty:
            return
        all_days = self.data_handling_day.currentData() == "all"
        day = self._data_handling_day
        shown = table if all_days or day is None else table[table["day"] == day]
        headers = dict(self.DATA_HANDLING_HEADERS)
        if self._data_handling_basis == CONCENTRATION_BASIS_MEASURED:
            headers["conc_value"] = ("Conc. (meas.)", headers["conc_value"][1])
        if all_days:
            headers = {"day": ("Day", "Day of the test"), **headers}
        columns = list(headers)
        self.data_handling_table.setColumnCount(len(columns))
        for c, name in enumerate(columns):
            label, tip = headers[name]
            head = QTableWidgetItem(label)
            head.setToolTip(tip)
            self.data_handling_table.setHorizontalHeaderItem(c, head)
        self.data_handling_table.setRowCount(len(shown))
        for r, (_, row) in enumerate(shown.iterrows()):
            needs_attention = bool(row["absent_imputed"] or row["absent_excluded"] or row["unrecorded"])
            for c, name in enumerate(columns):
                text = f"{row[name]:g}" if name == "conc_value" else str(row[name])
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignCenter)
                if needs_attention:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self.data_handling_table.setItem(r, c, item)
        self.data_handling_table.resizeColumnsToContents()

    def _update_basis_label(self, results: Dict[str, Any]) -> None:
        """Say so when the endpoints rest on measured rather than nominal concentrations."""
        self.basis_label.hide()
        if results.get("concentration_basis") != CONCENTRATION_BASIS_MEASURED:
            return
        substances = [c for c in results.get("concentration_table", [])
                      if c.get("type") == "Substrate"]
        measured = sum(1 for c in substances if c["basis_used"] == CONCENTRATION_BASIS_MEASURED)
        text = (f"Endpoints are estimated on measured concentrations "
                f"({measured} of {len(substances)} groups).")
        if measured < len(substances):
            text += " Nominal values are used for the groups without a measurement."
        self.basis_label.setText(text)
        self.basis_label.show()

    PLATE_HEADERS = ["ID", "Conc.", "Plate", "Scored", "Dead", "Plates in group",
                     "Heterogeneity p (Holm)"]

    def _update_plates_table(self, results: Dict[str, Any]) -> None:
        """Per-plate deaths by group, with the test that the plates agree."""
        plates = results.get("plate_table")
        tests = results.get("plate_heterogeneity")
        self.plates_table.setRowCount(0)
        self.plates_table.setColumnCount(len(self.PLATE_HEADERS))
        self.plates_table.setHorizontalHeaderLabels(self.PLATE_HEADERS)
        if plates is None or plates.empty:
            return
        by_group = tests.set_index("conc_id") if tests is not None and not tests.empty else None
        self.plates_table.setRowCount(len(plates))
        for r, (_, row) in enumerate(plates.iterrows()):
            n_plates, p_text = "", "n/a"
            if by_group is not None and row["conc_id"] in by_group.index:
                info = by_group.loc[row["conc_id"]]
                n_plates = str(int(info["plates"]))
                if info["p_holm"] is not None and info["p_holm"] == info["p_holm"]:
                    p_text = f"{float(info['p_holm']):.3g}"
            values = [row["conc_id"], f"{row['conc_value']:g}", str(row["plate"]),
                      str(row["scored"]), str(row["dead"]), n_plates, p_text]
            for c, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignCenter)
                self.plates_table.setItem(r, c, item)
        self.plates_table.resizeColumnsToContents()

    def _update_control_comparison_label(self, comparison: Dict[str, Any]) -> None:
        """Show the Control-vs-Solvent-Control result among the endpoints.

        Only the p-value is shown, since that is what the reference-control
        decision turns on; the counts and percentages behind it go to the
        tooltip. Highlighted when the two differ, because that is precisely the
        case in which pooling them would fold a solvent effect into the baseline.
        """
        comparison = comparison or {}
        label = "<b>Control vs solvent control:</b>"

        if not comparison.get("applicable"):
            # Not a result but a reason — "no solvent control in this project"
            # and the like, already phrased as a sentence.
            reason = comparison.get("summary", "Not calculated").rstrip(".")
            reason = reason[0].lower() + reason[1:] if reason else "not calculated"
            self.control_comparison_label.setText(
                f"{label} <span style='color:gray'>{reason}</span>"
            )
            self.control_comparison_label.setToolTip("")
            return

        p_value = comparison.get("p_value")
        p_text = f"p = {p_value:.3g}" if p_value is not None else "not calculated"
        color = "#B36B00" if comparison.get("differ") else "gray"
        self.control_comparison_label.setText(
            f"{label} <span style='color:{color}'>{p_text}</span>"
        )
        self.control_comparison_label.setToolTip(comparison.get("summary", ""))

    def _set_ui_enabled(self, enabled: bool, message: str = "Processing..."):
        self.day_selector.setEnabled(enabled)
        self.recalculate_btn.setEnabled(enabled)
        self.export_btn.setEnabled(enabled)
        self.timeseries_btn.setEnabled(enabled)
        self.model_combo.setEnabled(enabled)
        self.bottom_spin.setEnabled(enabled)
        self.top_spin.setEnabled(enabled)
        self.abbott_check.setEnabled(enabled)
        self.correction_combo.setEnabled(enabled)
        self.absent_combo.setEnabled(enabled)
        # Left disabled when the project defines a single control group; see
        # _configure_control_combo.
        if self.control_combo.count() and enabled:
            self._configure_control_combo_enabled_state()
        else:
            self.control_combo.setEnabled(False)

        if not enabled:
            self.loading_overlay.setText(message)
            self.loading_overlay.show()
        else:
            self.loading_overlay.hide()

    def _check_test_validity(self, summary_df: pd.DataFrame,
                             control_mode: str = CONTROL_MODE_POOLED,
                             day: int = None):
        """Banner warning when an assessed OECD validity criterion is not met.

        Carries the same two criteria the report's validity section assesses —
        control mortality and, at the end of the test, control hatching rate — so
        the on-screen banner cannot pass a test the report will fail. Hatching is
        judged only on the final day, for the reason given in
        ReportGenerator._is_end_of_test.
        """
        from src.core.biostatistics import evaluable_n, select_control_rows
        from src.export.report_generator import ReportGenerator

        self.invalid_test_label.hide()
        threshold = self.manager.get_test_conditions().get("acceptable_mortality", 10.0)
        # Judged against the same reference the dose comparisons use, so the
        # validity verdict and the NOEC can never disagree about the baseline.
        control_groups = select_control_rows(summary_df, control_mode)
        if control_groups.empty:
            return
        total_control = evaluable_n(control_groups).sum()
        if total_control <= 0:
            return

        problems = []
        mortality = (control_groups['dead'].sum() / total_control) * 100
        if mortality > threshold:
            problems.append(
                f"Control mortality ({mortality:.2f}%) exceeds threshold ({threshold:.0f}%)"
            )

        minimum = ReportGenerator.CONTROL_HATCHING_MINIMUM_PCT
        if self._is_final_day(day) and 'hatched' in control_groups.columns:
            hatching = (control_groups['hatched'].sum() / total_control) * 100
            if hatching < minimum:
                problems.append(
                    f"Control hatching ({hatching:.2f}%) is below the OECD minimum ({minimum:.0f}%)"
                )

        if problems:
            self.invalid_test_label.setText("TEST INVALID: " + "; ".join(problems) + "!")
            self.invalid_test_label.show()

    def _is_final_day(self, day) -> bool:
        """True when *day* is the last day of the test."""
        try:
            num_days = self.manager.get_project_info().get("num_days")
            return num_days is not None and int(day) >= int(num_days)
        except (TypeError, ValueError, AttributeError):
            return False

    def _update_endpoint_labels(self, lc50_results, noec_loec_results, conc_unit="unit",
                                message=None, trend_results=None, sublethal_stats=None,
                                teratogenic_index=None, tsk_results=None):
        trend_results = trend_results or {}
        sublethal_stats = sublethal_stats or {}
        teratogenic_index = teratogenic_index or {}
        tsk_results = tsk_results or {}
        if message:
            self.tsk_label.setText(f"<b>LC50 (Spearman-Kärber):</b> {message}")
            base_text = f"<b>{'{label}'}:</b> {message}"
            self.lc50_label.setText(base_text.format(label="LC50"))
            self.slope_label.setText(base_text.format(label="Slope"))
            self.r_squared_label.setText(base_text.format(label="R\u00b2"))
            self.noec_label.setText(base_text.format(label="NOEC"))
            self.loec_label.setText(base_text.format(label="LOEC"))
            self.trend_label.setText(base_text.format(label="Trend (Cochran-Armitage)"))
            self.sublethal_loec_label.setText(base_text.format(label="Sublethal LOEC (≥1 abnormality)"))
            self.ti_label.setText(base_text.format(label="Teratogenic Index (LC50/EC50)"))
            self.model_label.setText("<b>Model:</b> —")
            return
        
        from src.core.biostatistics import format_with_unit, range_warnings, ec50_warnings, RANGE_WITHIN

        model_info = lc50_results.get("model_info") or {}
        model_text = model_info.get("display_name") or "—"
        self.model_label.setText(f"<b>Model:</b> {model_text}")

        lc50_val = lc50_results.get('lc50', 'N/A')
        noec_val = noec_loec_results.get('noec', 'N/A')
        loec_val = noec_loec_results.get('loec', 'N/A')
        
        conc_unit_str = f" {conc_unit}"

        # Numeric-ness comes from the fit and from each endpoint's numeric mirror,
        # never from the first character of the display string: the LC50 failure
        # message "100% mortality at all concentrations..." begins with a digit.
        if lc50_results.get('_fitted_params'):
            parts = lc50_val.split('(', 1)
            number_part = parts[0].strip()
            ci_part = f" ({parts[1]}" if len(parts) > 1 else ""
            lc50_display = f"{number_part}{conc_unit_str}{ci_part}"
        else:
            lc50_display = lc50_val
        noec_display = format_with_unit(noec_loec_results.get('noec_numeric'), noec_val, conc_unit)
        loec_display = format_with_unit(noec_loec_results.get('loec_numeric'), loec_val, conc_unit)
            
        # The threshold shown is the Bonferroni one; under Holm the decision is
        # made on adjusted p-values against a fixed alpha, so only the method is
        # named rather than a single cut-off that does not exist.
        correction_label = noec_loec_results.get('correction_label')
        if correction_label == NOEC_CORRECTION_LABELS[NOEC_CORRECTION_BONFERRONI]:
            alpha = noec_loec_results.get('alpha_adjusted', 0.05)
            alpha_str = f"  <span style='color:gray;font-size:small'>(α={alpha:.4f}, {correction_label})</span>"
        elif correction_label:
            alpha_str = f"  <span style='color:gray;font-size:small'>(α=0.05, {correction_label})</span>"
        else:
            alpha_str = ""
        warnings = range_warnings(lc50_results)
        if warnings and lc50_results.get('_fitted_params'):
            lc50_display += " \u26a0"
            if lc50_results.get('range_flag') not in (None, RANGE_WITHIN):
                lc50_display += " extrapolated"
        self.lc50_label.setText(f"<b>LC50:</b> {lc50_display}")
        self.lc50_label.setToolTip(" ".join(warnings))

        # The non-parametric estimate needs no optimiser, so it survives data the
        # curve fit cannot handle. It sits beside the model LC50 as a cross-check,
        # and is called out as the only available estimate when the fit failed.
        tsk_numeric = tsk_results.get('lc50_numeric')
        tsk_display = format_with_unit(
            tsk_numeric, tsk_results.get('lc50', 'Not calculated'), conc_unit
        )
        if tsk_numeric is not None and not lc50_results.get('_fitted_params'):
            tsk_display += (
                "  <span style='color:#B36B00;font-size:small'>"
                "(curve fitting failed; this is the reported LC50)</span>"
            )
        self.tsk_label.setText(f"<b>LC50 (Spearman-Kärber):</b> {tsk_display}")

        self.slope_label.setText(f"<b>Slope:</b> {lc50_results.get('slope', 'N/A')}")
        self.r_squared_label.setText(f"<b>R\u00b2:</b> {lc50_results.get('r_squared', 'N/A')}")
        self.noec_label.setText(f"<b>NOEC:</b> {noec_display}{alpha_str}")
        self.loec_label.setText(f"<b>LOEC:</b> {loec_display}")

        trend_text = trend_results.get('trend', 'N/A')
        p_value = trend_results.get('p_value')
        if p_value and p_value not in ("Not Calculated",):
            trend_text = f"{trend_text}  <span style='color:gray;font-size:small'>(p={p_value})</span>"
        self.trend_label.setText(f"<b>Trend (Cochran-Armitage):</b> {trend_text}")

        # Pooled sublethal NOEC/LOEC (Fisher's + Benjamini-Hochberg)
        pooled = sublethal_stats.get('pooled', {}) if sublethal_stats else {}
        sub_loec = pooled.get('loec', 'Not calculated')
        if pooled.get('no_events'):
            sub_display = "No abnormalities observed in any group"
        else:
            sub_display = format_with_unit(pooled.get('loec_numeric'), sub_loec, conc_unit)
        self.sublethal_loec_label.setText(f"<b>Sublethal LOEC (≥1 abnormality):</b> {sub_display}")

        # Teratogenic Index (LC50 / EC50-malformation)
        ti_val = teratogenic_index.get('teratogenic_index', 'Not calculated') if teratogenic_index else 'Not calculated'
        ec50_malf = teratogenic_index.get('ec50_malformation', '') if teratogenic_index else ''
        if (teratogenic_index.get('ti_numeric') is not None
                and teratogenic_index.get('ec50_numeric') is not None):
            ti_text = f"{ti_val}  <span style='color:gray;font-size:small'>(EC50 malf. = {ec50_malf}{conc_unit_str})</span>"
        else:
            ti_text = ti_val
        ti_warnings = ec50_warnings(teratogenic_index) if teratogenic_index else []
        if ti_warnings and teratogenic_index.get('ti_numeric') is not None:
            ti_text += " \u26a0 extrapolated"
        self.ti_label.setText(f"<b>Teratogenic Index (LC50/EC50):</b> {ti_text}")
        self.ti_label.setToolTip(" ".join(ti_warnings))