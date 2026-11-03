"""
preload.py — Import the analysis libraries off the GUI thread.

The hub needs none of NumPy, pandas, SciPy or python-docx, so the main window no
longer imports them at start-up. They are needed as soon as a project opens, and
importing them there froze the window for about a second. Importing them on a
worker, once the hub is showing, turns that wait into time the user spends
looking at the hub. The calls are idempotent: once a module is loaded the import
is a dictionary lookup, so this may be called from several places.

matplotlib.pyplot and the Qt backends are deliberately absent. They create Qt
objects on import and so belong to the GUI thread.
"""
import importlib
import logging

log = logging.getLogger(__name__)

#: One list, in dependency order, so what "warm" means is stated in one place.
ANALYSIS_MODULES = (
    "numpy",
    "pandas",
    "scipy.optimize",
    "scipy.stats",
    "src.core.biostatistics",
    "docx",
)


def preload_analysis_libs() -> None:
    """Import every module in ANALYSIS_MODULES; a failure is logged, not raised.

    A module that cannot be imported will fail again, visibly, at the point of
    use. Raising here would only turn a background optimisation into an error
    dialog.
    """
    for name in ANALYSIS_MODULES:
        try:
            importlib.import_module(name)
        except Exception as e:
            log.warning(f"Could not preload {name}: {e}")
