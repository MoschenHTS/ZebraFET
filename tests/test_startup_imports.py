"""
test_startup_imports.py — The hub must not wait for the analysis libraries.

NumPy, pandas, SciPy, matplotlib and python-docx take over a second to import
and the hub needs none of them. They are imported on a worker once the window is
up, and by the analysis pipeline when an analysis runs. These tests run in a
fresh interpreter, because the test process has already imported all of them.
"""
import json
import os
import subprocess
import sys

import pytest

pytest.importorskip("PySide6")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAVY = ["scipy", "pandas", "matplotlib", "docx", "numpy", "openpyxl"]

PROLOGUE = f"""
import json, os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, {ROOT!r})
HEAVY = {HEAVY!r}
def loaded():
    return [m for m in HEAVY if m in sys.modules]
"""


def run_probe(body: str) -> dict:
    result = subprocess.run(
        [sys.executable, "-c", PROLOGUE + body],
        capture_output=True, text=True, cwd=ROOT, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_importing_the_main_window_loads_no_analysis_library():
    out = run_probe("import src.ui.main_window\nprint(json.dumps(loaded()))")
    assert out == []


def test_opening_a_project_manager_loads_none_either(tmp_path):
    out = run_probe(f"""
from src.core.project_manager import ProjectManager
m = ProjectManager.create_new({str(tmp_path / 'P')!r}, {{"project_name": "P"}})
m.get_all_well_observations_with_layout()
print(json.dumps(loaded()))
""")
    assert out == []


def test_building_the_results_page_does_not_import_scipy(tmp_path):
    out = run_probe(f"""
from PySide6.QtWidgets import QApplication
app = QApplication([])
from src.core.project_manager import ProjectManager
from src.ui.widgets.results_analysis_widget import ResultsAnalysisWidget
m = ProjectManager.create_new({str(tmp_path / 'P')!r}, {{"project_name": "P"}})
ResultsAnalysisWidget(m)
print(json.dumps(loaded()))
""")
    assert "scipy" not in out
    assert "matplotlib" not in out
    assert "docx" not in out


def test_the_preload_warms_the_analysis_stack():
    out = run_probe("""
from src.core.preload import preload_analysis_libs
preload_analysis_libs()
print(json.dumps(loaded()))
""")
    for module in ("scipy", "pandas", "numpy", "docx"):
        assert module in out
    assert "matplotlib" not in out, "pyplot is Qt-bound and must stay on the GUI thread"


def test_the_pipeline_names_still_import_from_the_widget_module():
    out = run_probe("""
from src.ui.widgets.results_analysis_widget import (
    AnalysisWorker, ReportWorker, TIMESERIES_FITTED, _timeseries_status)
from src.ui.widgets import analysis_pipeline
print(json.dumps(AnalysisWorker is analysis_pipeline.AnalysisWorker))
""")
    assert out is True


def test_an_unknown_name_still_raises_attribute_error():
    out = run_probe("""
import src.ui.widgets.results_analysis_widget as w
try:
    w.NotAThing
except AttributeError:
    print(json.dumps("raised"))
""")
    assert out == "raised"
