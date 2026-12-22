"""
test_layout_panes.py — panels resize, wrap and scroll at the 850x600 minimum.
"""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QScrollArea, QSplitter

from src.core.project_manager import ProjectManager
from src.core.utils import app_settings
from src.ui.pages.plate_layout_page import ConcentrationWidget, PlateLayoutPage
from src.ui.widgets.experiment_view_widget import ExperimentViewWidget
from src.ui.widgets.well_editor_widget import WellEditorWidget


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def manager(qapp, tmp_path):
    m = ProjectManager.create_new(
        str(tmp_path / "Panes"), {"project_name": "Panes", "num_days": 2, "num_plates": 1}
    )
    m.set_concentrations(
        [{"id": f"G{i}", "type": "Substrate", "value": float(i), "replicates": 1,
          "wells": 4, "per_plate": False} for i in range(1, 31)],
        required_embryos=120, required_plates=1,
    )
    yield m
    m.close()


def test_experiment_view_panes_cannot_be_collapsed(manager):
    view = ExperimentViewWidget(manager)
    splitter = view.findChild(QSplitter)
    assert splitter is not None and not splitter.childrenCollapsible()
    assert splitter.widget(0) is view.day_tabs and splitter.widget(1) is view.well_editor
    view.deleteLater()


def test_experiment_view_restores_the_saved_pane_sizes(manager):
    first = ExperimentViewWidget(manager)
    first.resize(1000, 600)
    first.show()
    first.splitter.setSizes([500, 400])
    first.splitter.splitterMoved.emit(500, 1)
    first.deleteLater()

    second = ExperimentViewWidget(manager)
    second.resize(1000, 600)
    second.show()
    sizes = second.splitter.sizes()
    assert sizes[1] > sizes[0] * 0.5
    second.deleteLater()
    app_settings().remove(ExperimentViewWidget.SPLITTER_KEY)


def test_well_editor_title_wraps_and_condition_names_are_capped(manager):
    editor = WellEditorWidget(manager)
    assert editor.info_label.wordWrap()
    assert editor.new_sublethal_input.maxLength() == WellEditorWidget.MAX_CONDITION_LENGTH
    editor.deleteLater()


def test_plate_layout_groups_scroll_instead_of_overflowing(manager):
    page = PlateLayoutPage(manager)
    page.resize(850, 600)
    page.show()
    scrolls = page.findChildren(QScrollArea)
    left = next(s for s in scrolls if s.widget() is not None
                and s.widget().findChildren(ConcentrationWidget))
    assert left.widget().sizeHint().height() > left.viewport().height()
    assert left.verticalScrollBar().maximum() > 0
    page.deleteLater()


def test_a_group_swatch_can_be_chosen_from_the_keyboard(qapp):
    swatch = ConcentrationWidget({"id": "G1", "color": "#2166ac"})
    chosen = []
    swatch.clicked.connect(lambda: chosen.append(True))

    assert swatch.focusPolicy() == Qt.StrongFocus
    assert "G1" in swatch.accessibleName()
    swatch.keyPressEvent(QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Space, Qt.NoModifier))
    assert chosen == [True] and swatch.isChecked()


def test_status_buttons_name_their_hotkeys(manager):
    editor = WellEditorWidget(manager)
    tips = [editor.status_buttons[s].toolTip() for s in (
        editor.STATUS_EMBRYO_ALIVE, editor.STATUS_EMBRYO_DEAD, editor.STATUS_HATCHED_ALIVE,
        editor.STATUS_HATCHED_DEAD, editor.STATUS_ABSENT)]
    assert all(tip.startswith(f"Press {n} to set this status.") for n, tip in enumerate(tips, 1))
    editor.deleteLater()


def test_well_editor_is_never_narrower_than_its_contents(manager):
    view = ExperimentViewWidget(manager)
    scroll = view.well_editor.findChild(QScrollArea)
    needed = (scroll.widget().minimumSizeHint().width()
              + scroll.verticalScrollBar().sizeHint().width() + 2 * scroll.frameWidth())
    assert view.well_editor.minimumWidth() >= needed
    view.deleteLater()
