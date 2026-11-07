"""
test_project_creation_design.py — a design that cannot run is refused up front.
"""
import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from src.ui.pages.project_creation_page import ProjectCreationPage


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def page(qapp, monkeypatch):
    p = ProjectCreationPage()
    p.name_input.setText("N")
    p.user_input.setText("U")
    p.substance_input.setText("S")
    p.warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: p.warnings.append(args[2]))
    p.emitted = []
    p.project_created.connect(p.emitted.append)
    yield p
    p.close()


def test_the_default_design_is_accepted(page):
    page._finalize_project()
    assert page.warnings == [] and len(page.emitted) == 1


def test_a_duplicate_group_id_is_refused(page):
    page.table.item(1, 0).setText(page.table.item(0, 0).text())
    page._finalize_project()
    assert page.emitted == []
    assert "unique" in page.warnings[0]


def test_an_empty_days_field_is_refused(page):
    page.days_input.setText("")
    page._finalize_project()
    assert page.emitted == []
    assert "days" in page.warnings[0]


def test_a_blank_plate_count_is_refused(page):
    page.num_plates_spin.setText("")
    page._finalize_project()
    assert page.emitted == []
    assert "plates" in page.warnings[0]
