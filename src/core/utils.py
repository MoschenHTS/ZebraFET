# utils.py
import os
import re
import sys
import logging

# Configure logging
log = logging.getLogger(__name__)

# Project root: navigate up from src/core/ → src/ → project root
_PROJECT_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)

def resource_path(relative_path: str) -> str:
    """
    Get the absolute path to a resource, works for dev and for PyInstaller.
    All resource paths are relative to the project root (e.g. 'resources/icons/house.svg').
    """
    try:
        # PyInstaller creates a temp folder and stores path in _MEIPASS
        base_path = sys._MEIPASS
    except AttributeError:
        base_path = _PROJECT_ROOT
    return os.path.join(base_path, relative_path)

_icon_cache: dict = {}

#: Which variant of a two-tone icon suits each theme. The suffix names the ink,
#: not the background: a dark theme needs light strokes. Themes not listed here
#: fall back to the dark-ink variant, which reads on any pale background.
_ICON_VARIANT_FOR_THEME = {"dark": "light", "light": "dark"}

_active_icon_theme = "dark"


def set_icon_theme(theme_name: str) -> None:
    """
    Selects the icon variant to serve and drops the cache.

    QIcon instances already handed out keep the old artwork, so callers that
    hold on to icons have to ask for them again after a theme change; see
    MainWindow._refresh_themed_icons.
    """
    global _active_icon_theme
    if theme_name == _active_icon_theme:
        return
    _active_icon_theme = theme_name
    _icon_cache.clear()


def themed_icon_name(base_name: str) -> str:
    """
    Resolves a two-tone icon's base name to the file for the active theme.

    'eye' becomes 'eye-light.svg' under the dark theme and 'eye-dark.svg' under
    the light one. A base name with no variant on disk resolves to itself, so
    single-tone icons can be requested the same way.
    """
    variant = _ICON_VARIANT_FOR_THEME.get(_active_icon_theme, "dark")
    candidate = f"{base_name}-{variant}.svg"
    if os.path.exists(resource_path(f"resources/icons/{candidate}")):
        return candidate
    return f"{base_name}.svg"


def create_icon(icon_name: str):
    """
    Returns a cached QIcon for the given icon file name.

    The cache is keyed on the file name and cleared whenever the theme changes,
    so a themed variant is never served after the theme it belongs to is gone.
    """
    from PySide6.QtGui import QIcon
    if icon_name not in _icon_cache:
        _icon_cache[icon_name] = QIcon(resource_path(f"resources/icons/{icon_name}"))
    return _icon_cache[icon_name]


_ICON_STROKE_FOR_THEME = {"dark": "#e6e6e6", "nini": "#0F3D39"}
_tinted_cache: dict = {}


def tinted_pixmap(rel_path: str, size: int = 48):
    from PySide6.QtCore import QByteArray, Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
    from PySide6.QtSvg import QSvgRenderer
    key = (rel_path, size, _active_icon_theme)
    if key not in _tinted_cache:
        with open(resource_path(rel_path), "r", encoding="utf-8") as f:
            svg = f.read()
        stroke = _ICON_STROKE_FOR_THEME.get(_active_icon_theme, "#000000")
        renderer = QSvgRenderer(QByteArray(svg.replace("currentColor", stroke).encode("utf-8")))
        scale = 2
        image = QImage(size * scale, size * scale, QImage.Format_ARGB32_Premultiplied)
        image.fill(QColor(0, 0, 0, 0))
        painter = QPainter(image)
        renderer.render(painter)
        painter.end()
        pixmap = QPixmap.fromImage(image)
        pixmap.setDevicePixelRatio(scale)
        _tinted_cache[key] = pixmap
    return _tinted_cache[key]


def tinted_icon(rel_path: str):
    from PySide6.QtGui import QIcon
    return QIcon(tinted_pixmap(rel_path, 48))


def create_themed_icon(base_name: str):
    """Returns the QIcon for *base_name* in the variant matching the active theme."""
    return create_icon(themed_icon_name(base_name))


#: The organization and application the settings file is filed under. Releases up
#: to 2.1.4 filed it under "ZebraFET Hub", a name that appeared nowhere else and
#: leaked into the window manager; _migrate_legacy_settings carries those keys over.
SETTINGS_ORG = "ZebraFET"
SETTINGS_APP = "ZebraFET"
_LEGACY_SETTINGS_APP = "ZebraFET Hub"

_settings_migrated = False


def app_settings():
    """
    Returns the application settings store.

    Every caller must go through here: a bare QSettings() resolves to NativeFormat
    and would read a different file from the one the setup wizard writes.
    """
    from PySide6.QtCore import QSettings
    settings = QSettings(
        QSettings.Format.IniFormat,
        QSettings.Scope.UserScope,
        SETTINGS_ORG,
        SETTINGS_APP,
    )
    _migrate_legacy_settings(settings)
    return settings


_CUSTOM_SUBLETHAL_KEY = "sublethal/custom_conditions"


def normalize_condition_name(name: str) -> str:
    """Trim a condition name and collapse runs of whitespace."""
    return " ".join(name.split())


def get_custom_sublethal_conditions() -> list:
    """Sublethal conditions the user has added on this computer, in the order added.

    Stored as a JSON string: Qt's INI backend returns a one-item list as a bare
    string, which would make a list-valued setting unreliable.
    """
    import json
    raw = app_settings().value(_CUSTOM_SUBLETHAL_KEY, "")
    if isinstance(raw, (list, tuple)):
        return [str(c) for c in raw]
    try:
        value = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return []
    return [str(c) for c in value] if isinstance(value, list) else []


def add_custom_sublethal_condition(name: str) -> str:
    """Remember a custom sublethal condition on this computer.

    A name matching an existing entry case-insensitively reuses that entry's
    spelling, so "pericardial OEDEMA" never becomes a second endpoint. Returns
    the spelling in force. The caller validates the name; this only normalizes.
    """
    import json
    from src.core.constants import NON_LETHAL_ENDPOINTS
    name = normalize_condition_name(name)
    known = list(NON_LETHAL_ENDPOINTS) + get_custom_sublethal_conditions()
    for existing in known:
        if existing.casefold() == name.casefold():
            return existing
    settings = app_settings()
    settings.setValue(
        _CUSTOM_SUBLETHAL_KEY,
        json.dumps(get_custom_sublethal_conditions() + [name]),
    )
    settings.sync()
    return name


def _migrate_legacy_settings(settings) -> None:
    """
    Copies keys from the pre-2.2 settings file the first time it is needed.

    Without this an upgrade would lose the data directory and re-run the setup
    wizard on a machine that had already completed it. Existing keys win, so the
    copy is skipped once the current file has been written.
    """
    global _settings_migrated
    if _settings_migrated or settings.contains("setup/completed"):
        _settings_migrated = True
        return

    from PySide6.QtCore import QSettings
    legacy = QSettings(
        QSettings.Format.IniFormat,
        QSettings.Scope.UserScope,
        SETTINGS_ORG,
        _LEGACY_SETTINGS_APP,
    )
    for key in legacy.allKeys():
        if not settings.contains(key):
            settings.setValue(key, legacy.value(key))
    settings.sync()
    _settings_migrated = True


def _get_base_data_dir() -> str:
    """
    Returns the user-configured data directory (from the setup wizard) or the
    OS default if no custom directory has been set.
    """
    settings = app_settings()
    custom = settings.value("setup/data_dir", "")
    if custom:
        custom = os.path.normpath(custom)
        parent = os.path.dirname(custom) or custom
        if os.path.isdir(parent):
            os.makedirs(custom, exist_ok=True)
            return custom
        log.warning(f"Configured data directory '{custom}' is unavailable; using the default.")

    # OS default
    app_name = "ZebraFET"
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", app_name)
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(appdata, app_name)
    return os.path.join(os.path.expanduser("~"), "Documents", app_name)


def get_registry_db_path() -> str:
    """
    Returns the path to the global project registry database.
    The file lives in the ZebraFET data directory (user-configured or OS default).
    """
    base_path = _get_base_data_dir()
    os.makedirs(base_path, exist_ok=True)
    return os.path.join(base_path, "registry.db")


def get_projects_base_dir() -> str:
    """
    Determines and creates the base directory for projects.
    Respects a custom data directory set during the setup wizard.
    Raises PermissionError if the directory cannot be created.
    """
    base_path = _get_base_data_dir()
    projects_path = os.path.join(base_path, "projects")

    try:
        os.makedirs(projects_path, exist_ok=True)
        log.info(f"Projects base directory is set to: {projects_path}")
        return projects_path
    except OSError as e:
        log.error(f"Could not create projects directory at {projects_path}: {e}")
        raise PermissionError(
            f"Failed to create the directory '{projects_path}'. "
            "Please check your system's permissions."
        )


def sanitize_project_name(name: str) -> str:
    """Folder name for a project, or "" when nothing usable remains.

    Trailing dots and spaces are dropped because Windows ignores them, which
    would turn "." or ".." into the projects folder itself or its parent.
    """
    return re.sub(r'[<>:"/\\|?*]', '_', name.strip()).rstrip(" .")
