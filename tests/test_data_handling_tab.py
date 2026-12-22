"""
test_data_handling_tab.py: the Data Handling tab opens on the analysed day, and the
notice under the endpoints names every kind of well the analysis had to decide about.
"""
import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication

from src.core.biostatistics import DATA_HANDLING_COLUMNS
from src.core.project_manager import ProjectManager
from src.ui.widgets.results_analysis_widget import ResultsAnalysisWidget

SHORT_HEADERS = ["ID", "Conc.", "Assigned", "Entered", "Carried", "No row", "Absent",
                 "Imputed", "Excluded", "Scored"]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def widget(qapp, tmp_path):
    manager = ProjectManager.create_new(str(tmp_path / "DH"), {
        "project_name": "DH", "num_days": 4, "num_plates": 1})
    w = ResultsAnalysisWidget(manager)
    yield w, manager
    w.close()
    manager.close()


def table(**day4):
    """Two groups on days 3 and 4; keyword values override the day-4 group A row."""
    base = dict(conc_type="Substrate", assigned=10, entered=2, carried_forward=8, unrecorded=0,
                absent_recorded=0, absent_imputed=0, absent_excluded=0, scored=10)
    rows = []
    for day in (3, 4):
        for gid, conc in (("A", 1.0), ("B", 36.099999)):
            row = {"day": day, "conc_id": gid, "conc_value": conc, **base}
            if day == 4 and gid == "A":
                row.update(day4)
            rows.append(row)
    return pd.DataFrame(rows, columns=DATA_HANDLING_COLUMNS)


def headers(tbl):
    return [tbl.horizontalHeaderItem(i).text() for i in range(tbl.columnCount())]


class TestTab:
    def test_it_opens_on_the_analysed_day_with_short_headers(self, widget):
        w, _ = widget
        w._update_data_handling({"data_handling": table(), "analysis_day": 4})
        assert w.data_handling_table.rowCount() == 2
        assert headers(w.data_handling_table) == SHORT_HEADERS
        assert w.data_handling_day.itemText(0) == "Analysed day (4)"

    def test_all_days_adds_a_day_column(self, widget):
        w, _ = widget
        w._update_data_handling({"data_handling": table(), "analysis_day": 4})
        w.data_handling_day.setCurrentIndex(w.data_handling_day.findData("all"))
        assert w.data_handling_table.rowCount() == 4
        assert headers(w.data_handling_table)[0] == "Day"

    def test_concentrations_are_rounded_for_display(self, widget):
        w, _ = widget
        w._update_data_handling({"data_handling": table(), "analysis_day": 4})
        assert w.data_handling_table.item(1, 1).text() == "36.1"

    def test_the_header_says_when_the_concentrations_are_measured(self, widget):
        w, _ = widget
        w._update_data_handling({"data_handling": table(), "analysis_day": 4,
                                 "concentration_basis": "measured"})
        assert headers(w.data_handling_table)[1] == "Conc. (meas.)"

    def test_a_row_that_needed_a_decision_is_bold(self, widget):
        w, _ = widget
        w._update_data_handling({"data_handling": table(absent_recorded=2, absent_imputed=2),
                                 "analysis_day": 4})
        assert w.data_handling_table.item(0, 0).font().bold()
        assert not w.data_handling_table.item(1, 0).font().bold()


class TestPaneWidth:
    def test_a_table_tab_gets_more_of_the_width_than_a_figure_tab(self, widget):
        w, _ = widget
        tabs = [w.plot_tabs.tabText(i) for i in range(w.plot_tabs.count())]
        layout = w._results_layout
        w.plot_tabs.setCurrentIndex(tabs.index("Data Handling"))
        wide = layout.stretch(1)
        w.plot_tabs.setCurrentIndex(tabs.index("Mortality Dose-Response"))
        assert wide > layout.stretch(1)
        w.plot_tabs.setCurrentIndex(tabs.index("Plates"))
        assert layout.stretch(1) == wide

    def test_row_numbers_are_hidden(self, widget):
        w, _ = widget
        assert w.data_handling_table.verticalHeader().isHidden()


class TestNotice:
    def notice(self, w, **day4):
        w._update_data_handling({"data_handling": table(**day4), "analysis_day": 4,
                                 "absent_policy": "majority"})
        return None if w.data_handling_label.isHidden() else w.data_handling_label.text()

    def test_nothing_to_report_shows_no_notice(self, widget):
        assert self.notice(widget[0]) is None

    def test_wells_without_a_row_on_a_finalized_day_are_said_to_count_as_alive(self, widget):
        w, manager = widget
        manager.set_day_as_completed(4)
        text = self.notice(w, unrecorded=3, entered=0, carried_forward=7)
        assert "3 wells have no observation on day 4 and are counted as alive." in text

    def test_on_an_open_day_they_are_left_out(self, widget):
        w, _ = widget
        text = self.notice(w, unrecorded=1, entered=0, carried_forward=9, scored=9)
        assert "1 well has no observation on day 4 and is left out because the day is not finalized." in text

    def test_absent_and_unrecorded_wells_share_one_notice(self, widget):
        w, manager = widget
        manager.set_day_as_completed(4)
        text = self.notice(w, unrecorded=1, absent_recorded=2, absent_imputed=2)
        assert "2 absent wells imputed on day 4 (policy: Majority)." in text
        assert "1 well has no observation" in text
        assert text.endswith("See the Data Handling tab.")
