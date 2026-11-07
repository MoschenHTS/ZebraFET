"""
test_group_counts.py — retyping a group count must not wipe the entered rows.
"""
import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from src.ui.pages.project_creation_page import ProjectCreationPage


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def page(qapp):
    p = ProjectCreationPage()
    yield p
    p.close()


def type_count(page, text):
    edit = page.concentrations_spin
    edit.setText(text)
    edit.line_edit.editingFinished.emit()


def test_typing_does_not_rebuild_until_the_field_is_left(page):
    page.table.cellWidget(2, 2).setValue(3.5)
    rows = page.table.rowCount()
    page.concentrations_spin.setText("")
    page.concentrations_spin.setText("1")
    assert page.table.rowCount() == rows
    assert page.table.cellWidget(2, 2).value() == 3.5


def test_an_emptied_field_goes_back_to_the_applied_count(page):
    page.table.cellWidget(2, 2).setValue(3.5)
    type_count(page, "")
    assert page.concentrations_spin.text() == "5"
    assert page.table.cellWidget(2, 2).value() == 3.5


def test_growing_keeps_the_values_already_entered(page):
    page.table.cellWidget(2, 2).setValue(3.5)
    type_count(page, "8")
    assert page.table.rowCount() == 1 + 8 + 1 + 1
    assert page.table.cellWidget(2, 2).value() == 3.5


def test_shrinking_over_filled_rows_asks_and_can_be_refused(page, monkeypatch):
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a: asked.append(a[1]) or QMessageBox.No)
    page.table.cellWidget(5, 2).setValue(9.0)
    rows = page.table.rowCount()
    type_count(page, "2")
    assert asked == ["Remove Groups"]
    assert page.table.rowCount() == rows
    assert page.concentrations_spin.text() == "5"


def test_shrinking_over_untouched_rows_does_not_ask(page, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a: pytest.fail("asked"))
    type_count(page, "2")
    assert page.table.rowCount() == 1 + 2 + 1 + 1
