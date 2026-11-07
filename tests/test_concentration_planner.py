"""
test_concentration_planner.py — the planner's save, series and precision.
"""
import pytest
from PySide6.QtWidgets import QApplication

from src.core.project_manager import ProjectManager
from src.ui.pages.concentration_planner_page import ConcentrationPlannerPage

CONCENTRATIONS = [
    {"id": "C1", "type": "Control", "value": 0.0, "replicates": 1, "wells": 4, "per_plate": True},
    {"id": "S1", "type": "Substrate", "value": 1.0, "replicates": 1, "wells": 4, "per_plate": False},
    {"id": "S2", "type": "Substrate", "value": 2.0, "replicates": 1, "wells": 4, "per_plate": False},
]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def planner(qapp, tmp_path):
    manager = ProjectManager.create_new(str(tmp_path / "Plan"), {"project_name": "Plan", "num_plates": 1})
    manager.set_concentrations(CONCENTRATIONS, required_embryos=12, required_plates=1)
    data = {
        "project_name": "Plan",
        "concentration_settings": {
            "concentrations": manager.get_concentrations(),
            **manager.get_concentration_settings(),
        },
    }
    page = ConcentrationPlannerPage(data, is_editing=True, manager=manager)
    yield page, manager
    page.close()
    manager.close()


def _set_wells(page, row, wells):
    page.table.cellWidget(row, 3).setValue(wells)


def test_saving_stores_the_requirements_of_the_edited_table(planner):
    page, manager = planner
    for row in range(page.table.rowCount()):
        _set_wells(page, row, 20)
    page._calculate_requirements()
    page._save_settings()

    settings = manager.get_concentration_settings()
    assert settings["required_embryos"] != 12
    assert settings["required_plates"] >= 1


def test_the_highest_concentration_field_drives_the_series(planner):
    page, _ = planner
    page.factor_spin.setText("2")
    page.highest_conc_spin.setText("80")
    page._generate_series()
    values = [page.table.cellWidget(r, 2).value() for r in range(page.table.rowCount())
              if page.table.item(r, 1).text() == page.TYPE_MAP["Substrate"]]
    assert max(values) == pytest.approx(80)

    page.highest_conc_spin.setText("40")
    page._generate_series()
    values = [page.table.cellWidget(r, 2).value() for r in range(page.table.rowCount())
              if page.table.item(r, 1).text() == page.TYPE_MAP["Substrate"]]
    assert max(values) == pytest.approx(40)


def test_low_concentrations_keep_four_decimals(planner):
    page, _ = planner
    row = next(r for r in range(page.table.rowCount())
               if page.table.item(r, 1).text() == page.TYPE_MAP["Substrate"])
    page.table.cellWidget(row, 2).setValue(0.0046)
    assert page._get_concentration_data()[row]["value"] == pytest.approx(0.0046)


def test_reducing_groups_that_hold_values_asks_first(planner, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    page, _ = planner
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a: asked.append(a[1]) or QMessageBox.No)
    rows = page.table.rowCount()
    page.concentrations_spin.setText("1")
    page.concentrations_spin.line_edit.editingFinished.emit()
    assert asked == ["Remove Groups"]
    assert page.table.rowCount() == rows
    assert page.concentrations_spin.text() == "2"
