# project_hub_page.py
import datetime
import logging
import os
import shutil
import subprocess
import sys

from PySide6.QtWidgets import (QWidget, QVBoxLayout, QPushButton, QLabel,
                             QHBoxLayout, QMessageBox, QScrollArea, QGridLayout,
                             QMenu, QSizePolicy, QFrame, QFileDialog, QGraphicsBlurEffect,
                             QApplication, QInputDialog, QLineEdit, QComboBox,
                             QGraphicsOpacityEffect)
from PySide6.QtCore import Qt, Signal, QObject, QThread, QTimer
from PySide6.QtGui import QFont, QPixmap, QDragEnterEvent, QDropEvent, QResizeEvent

from src.core.utils import resource_path, app_settings, sanitize_project_name, tinted_pixmap
from src.database.registry import ProjectRegistry
from src.ui.typography import scaled_pt

log = logging.getLogger(__name__)

#: Sort orders offered on the hub, as (stored key, label). The first is the default.
SORT_OPTIONS = (
    ("modified", "Last modified"),
    ("name", "Name"),
    ("start", "Start date"),
    ("progress", "Progress"),
)
SORT_SETTING_KEY = "hub/sort"
SEARCH_DEBOUNCE_MS = 150


def _progress(row: dict) -> float:
    days = row.get("num_days") or 0
    return (row.get("completed_days_count") or 0) / days if days else 0.0


def sort_projects(rows: list, key: str) -> list:
    """Order registry rows for display; ties keep the registry's own order."""
    if key == "name":
        return sorted(rows, key=lambda r: (r.get("project_name") or "").casefold())
    if key == "start":
        # ISO dates compare as text; a project with no start date goes last.
        return sorted(rows, key=lambda r: r.get("start_date") or "", reverse=True)
    if key == "progress":
        return sorted(rows, key=_progress, reverse=True)
    return sorted(rows, key=lambda r: r.get("last_modified") or "", reverse=True)


def matches_search(row: dict, needle: str) -> bool:
    """Case-insensitive substring match over name, researcher and substance."""
    if not needle:
        return True
    return any(
        needle in (row.get(field) or "").casefold()
        for field in ("project_name", "main_researcher", "substance")
    )


class ClickableCard(QFrame):
    """ Base class for a clickable card frame. """
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.setMinimumSize(250, 130)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class ActionCard(ClickableCard):
    """ A clickable card for performing an action, like creating or browsing. """
    def __init__(self, text: str, icon_path: str, parent=None):
        super().__init__(parent)
        self._init_ui(text, icon_path)

    def _init_ui(self, text: str, icon_path: str):
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)
        layout.setSpacing(10)

        icon_label = QLabel()
        full_icon_path = resource_path(icon_path)
        if os.path.exists(full_icon_path):
            icon_label.setPixmap(tinted_pixmap(icon_path, 48))
        else:
            log.warning(f"Icon not found at path: {full_icon_path}")
        icon_label.setAlignment(Qt.AlignCenter)

        text_label = QLabel(text)
        font = self.font(); font.setPointSizeF(scaled_pt(14)); font.setBold(True)
        text_label.setFont(font)
        text_label.setAlignment(Qt.AlignCenter)

        layout.addWidget(icon_label)
        layout.addWidget(text_label)


class CreateProjectCard(ActionCard):
    def __init__(self, parent=None):
        super().__init__("Create New Project", "resources/icons/plus.svg", parent)


class BrowseProjectCard(ActionCard):
    def __init__(self, parent=None):
        super().__init__("Browse for Project", "resources/icons/folder-down.svg", parent)


class ImportProjectCard(ActionCard):
    def __init__(self, parent=None):
        super().__init__("Import Project", "resources/icons/save.svg", parent)


class ProjectCard(QFrame):
    """
    An interactive card showing a single project's metadata from the registry.
    Right-click for Open Folder / Export / Delete options.
    """
    clicked = Signal(str)                 # project directory path
    delete_requested = Signal(str)        # project directory path
    open_folder_requested = Signal(str)   # project directory path
    export_requested = Signal(str)        # project directory path
    rename_requested = Signal(str, str)   # project directory path, current display name

    def __init__(self, registry_row: dict, parent=None):
        super().__init__(parent)
        self.db_path = registry_row["db_path"]
        self.project_dir_path = os.path.dirname(registry_row["db_path"])
        self.project_name = registry_row["project_name"]
        self.setObjectName("Card")
        self._init_ui(registry_row)

    def _init_ui(self, data: dict):
        self.setMinimumSize(250, 130)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(5)

        name_label = QLabel(data["project_name"])
        font_name = self.font(); font_name.setPointSizeF(scaled_pt(16)); font_name.setBold(True)
        name_label.setFont(font_name)
        name_label.setWordWrap(True)

        font_info = self.font(); font_info.setPointSizeF(scaled_pt(10))
        researcher_label = QLabel(f"Researcher: {data.get('main_researcher') or 'N/A'}")
        researcher_label.setFont(font_info)
        researcher_label.setWordWrap(True)
        substance_label = QLabel(f"Substance: {data.get('substance') or 'N/A'}")
        substance_label.setFont(font_info)
        substance_label.setWordWrap(True)

        num_days = data.get("num_days", 0)
        completed = data.get("completed_days_count", 0)
        progress_label = QLabel(f"Progress: Day {completed}/{num_days}")
        progress_label.setFont(font_info)

        # Format the ISO last_modified timestamp for display
        last_mod_raw = data.get("last_modified", "")
        try:
            dt = datetime.datetime.fromisoformat(last_mod_raw)
            last_mod_str = dt.strftime("%d/%m/%Y")
        except (ValueError, TypeError):
            last_mod_str = "Unknown"

        date_label = QLabel(f"Last updated: {last_mod_str}")
        font_date = self.font(); font_date.setPointSizeF(scaled_pt(9)); font_date.setItalic(True)
        date_label.setFont(font_date)
        date_label.setAlignment(Qt.AlignRight)

        layout.addWidget(name_label)
        layout.addWidget(researcher_label)
        layout.addWidget(substance_label)
        layout.addWidget(progress_label)
        layout.addStretch()
        layout.addWidget(date_label)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.project_dir_path)
        super().mousePressEvent(event)

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        open_action = menu.addAction("Open Project Folder")
        rename_action = menu.addAction("Rename Project")
        export_action = menu.addAction("Export Project...")
        menu.addSeparator()
        delete_action = menu.addAction("Delete Project")
        action = menu.exec(self.mapToGlobal(event.pos()))
        if action == open_action:
            self.open_folder_requested.emit(self.project_dir_path)
        elif action == rename_action:
            self.rename_requested.emit(self.project_dir_path, self.project_name)
        elif action == export_action:
            self.export_requested.emit(self.project_dir_path)
        elif action == delete_action:
            self.delete_requested.emit(self.project_dir_path)


class MissingProjectCard(QFrame):
    """Stands in for a registered project whose folder can no longer be found.

    Skipping such a project hid it while leaving its registry row behind, with
    nothing in the interface to repair either. The card is greyed, says why, and
    offers to find the folder again or to drop the entry.
    """
    locate_requested = Signal(str)   # db_path
    remove_requested = Signal(str)   # db_path

    def __init__(self, registry_row: dict, parent=None):
        super().__init__(parent)
        self.db_path = registry_row["db_path"]
        self.project_name = registry_row["project_name"]
        self.setObjectName("Card")
        self.setMinimumSize(250, 130)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setToolTip(f"Last known location:\n{os.path.dirname(self.db_path)}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(5)

        name_label = QLabel(self.project_name)
        font_name = self.font(); font_name.setPointSizeF(scaled_pt(16)); font_name.setBold(True)
        name_label.setFont(font_name)
        name_label.setWordWrap(True)

        self.status_label = QLabel("Folder not found")
        font_info = self.font(); font_info.setPointSizeF(scaled_pt(10)); font_info.setItalic(True)
        self.status_label.setFont(font_info)

        hint = QLabel("Click to locate it, or right-click to remove it from the list.")
        hint.setFont(font_info)
        hint.setWordWrap(True)

        layout.addWidget(name_label)
        layout.addWidget(self.status_label)
        layout.addWidget(hint)
        layout.addStretch()

        effect = QGraphicsOpacityEffect(self)
        effect.setOpacity(0.55)
        self.setGraphicsEffect(effect)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.locate_requested.emit(self.db_path)
        super().mousePressEvent(event)

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        locate_action = menu.addAction("Locate Folder...")
        remove_action = menu.addAction("Remove from List")
        action = menu.exec(self.mapToGlobal(event.pos()))
        if action == locate_action:
            self.locate_requested.emit(self.db_path)
        elif action == remove_action:
            self.remove_requested.emit(self.db_path)


class ProjectHubPage(QWidget):
    """ A page for creating, selecting, and managing projects using a grid of cards. """
    project_path_selected = Signal(str)
    new_project_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        from src.core.utils import get_registry_db_path
        self._registry = ProjectRegistry(get_registry_db_path())
        self._stretch_row: int = -1
        self._filter_text = ""
        self._sort_key = self._stored_sort_key()
        self._init_ui()
        self.populate_project_grid()

    def closeEvent(self, event):
        self._registry.close()
        super().closeEvent(event)

    @staticmethod
    def _stored_sort_key() -> str:
        key = app_settings().value(SORT_SETTING_KEY, SORT_OPTIONS[0][0])
        return key if key in dict(SORT_OPTIONS) else SORT_OPTIONS[0][0]

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(15, 15, 15, 15)
        main_layout.setSpacing(15)

        title = QLabel("ZebraFET")
        font_title = self.font(); font_title.setPointSizeF(scaled_pt(20)); font_title.setBold(True)
        title.setFont(font_title)
        title.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(title)

        toolbar = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search by name, researcher or substance...")
        self.search_input.setClearButtonEnabled(True)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(SEARCH_DEBOUNCE_MS)
        self._search_timer.timeout.connect(self._commit_search)
        self.search_input.textChanged.connect(lambda _text: self._search_timer.start())

        self.sort_combo = QComboBox()
        for key, label in SORT_OPTIONS:
            self.sort_combo.addItem(label, key)
        self.sort_combo.setCurrentIndex(self.sort_combo.findData(self._sort_key))
        self.sort_combo.currentIndexChanged.connect(self._on_sort_changed)

        toolbar.addWidget(self.search_input, 1)
        toolbar.addWidget(QLabel("Sort by:"))
        toolbar.addWidget(self.sort_combo)
        main_layout.addLayout(toolbar)

        self.no_match_label = QLabel("No projects match your search.")
        self.no_match_label.setAlignment(Qt.AlignCenter)
        self.no_match_label.setVisible(False)
        main_layout.addWidget(self.no_match_label)

        container_widget = QWidget()
        container_layout = QVBoxLayout(container_widget)
        container_layout.setContentsMargins(0, 0, 0, 0)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.grid_container = QWidget()
        self.project_grid_layout = QGridLayout(self.grid_container)
        self.project_grid_layout.setSpacing(20)
        self.project_grid_layout.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.scroll_area.setWidget(self.grid_container)

        container_layout.addWidget(self.scroll_area)
        main_layout.addWidget(container_widget)

        # Drag-and-drop overlay
        self.drop_overlay = QLabel(self)
        self.drop_overlay.setObjectName("DropOverlay")
        overlay_layout = QVBoxLayout(self.drop_overlay)
        overlay_layout.setAlignment(Qt.AlignCenter)
        overlay_layout.setSpacing(20)

        icon_label = QLabel()
        icon_path = resource_path("resources/icons/folder-down.svg")
        if os.path.exists(icon_path):
            pixmap = QPixmap(icon_path)
            icon_label.setPixmap(pixmap.scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            log.warning(f"Overlay icon not found at path: {icon_path}")

        text_label = QLabel("Drop a project folder or .zfet archive here")
        font_overlay = self.font(); font_overlay.setPointSizeF(scaled_pt(20)); font_overlay.setBold(True)
        text_label.setFont(font_overlay)
        overlay_layout.addWidget(icon_label)
        overlay_layout.addWidget(text_label)
        self.drop_overlay.hide()

        self.blur_effect = QGraphicsBlurEffect()
        self.blur_effect.setBlurRadius(15)
        self.blur_effect.setEnabled(False)
        self.grid_container.setGraphicsEffect(self.blur_effect)
        self._last_col_count = 0

    def resizeEvent(self, event: QResizeEvent):
        super().resizeEvent(event)
        self.drop_overlay.resize(self.size())
        available_w = self.width() - 30
        new_cols = max(2, available_w // 290) if available_w > 0 else 3
        if new_cols != self._last_col_count:
            self._last_col_count = new_cols
            self.populate_project_grid()

    # ------------------------------------------------------------------
    # Drag-and-drop
    # ------------------------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent):
        from src.core.project_exporter import is_importable_archive
        mime = event.mimeData()
        if mime.hasUrls() and len(mime.urls()) == 1:
            path = mime.urls()[0].toLocalFile()
            if os.path.isdir(path) or is_importable_archive(path):
                event.acceptProposedAction()
                self.blur_effect.setEnabled(True)
                self.drop_overlay.show()
                self.drop_overlay.raise_()

    def dragMoveEvent(self, event):
        from src.core.project_exporter import is_importable_archive
        mime = event.mimeData()
        if mime.hasUrls() and len(mime.urls()) == 1:
            path = mime.urls()[0].toLocalFile()
            if os.path.isdir(path) or is_importable_archive(path):
                event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.blur_effect.setEnabled(False)
        self.drop_overlay.hide()

    def dropEvent(self, event: QDropEvent):
        from src.core.project_exporter import is_importable_archive
        self.blur_effect.setEnabled(False)
        self.drop_overlay.hide()
        path = event.mimeData().urls()[0].toLocalFile()
        if is_importable_archive(path):
            self._import_project(path)
        else:
            self._open_dir_path(path)

    # ------------------------------------------------------------------
    # Grid population
    # ------------------------------------------------------------------

    def refresh_icons(self) -> None:
        self.populate_project_grid()

    def populate_project_grid(self):
        if self._stretch_row >= 0:
            self.project_grid_layout.setRowStretch(self._stretch_row, 0)

        while self.project_grid_layout.count():
            child = self.project_grid_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        available_w = self.width() - 30
        columns = max(2, available_w // 290) if available_w > 0 else 3
        create_card = CreateProjectCard()
        create_card.clicked.connect(self.new_project_requested.emit)
        browse_card = BrowseProjectCard()
        browse_card.clicked.connect(self._browse_for_project)
        import_card = ImportProjectCard()
        import_card.clicked.connect(lambda: self._import_project())

        self.project_grid_layout.addWidget(create_card, 0, 0)
        self.project_grid_layout.addWidget(browse_card, 0, 1)
        self.project_grid_layout.addWidget(import_card, 0, 2)

        projects = [
            r for r in self._registry.list_projects()
            if matches_search(r, self._filter_text)
        ]
        self.no_match_label.setVisible(bool(self._filter_text) and not projects)

        row, col = 0, 3
        for registry_row in sort_projects(projects, self._sort_key):
            if col >= columns:
                col = 0; row += 1

            project_dir = os.path.dirname(registry_row["db_path"])
            if not os.path.isdir(project_dir):
                card = MissingProjectCard(registry_row)
                card.locate_requested.connect(self.locate_project)
                card.remove_requested.connect(self.remove_from_list)
            else:
                card = ProjectCard(registry_row)
                card.clicked.connect(self.project_path_selected.emit)
                card.open_folder_requested.connect(self._open_project_folder)
                card.rename_requested.connect(self._rename_project)
                card.export_requested.connect(self._export_project)
                card.delete_requested.connect(self._delete_project)
            self.project_grid_layout.addWidget(card, row, col)
            col += 1

        self._stretch_row = row + 1
        self.project_grid_layout.setRowStretch(self._stretch_row, 1)

    def project_cards(self) -> list:
        """The project cards currently shown, in grid order."""
        cards = []
        for i in range(self.project_grid_layout.count()):
            widget = self.project_grid_layout.itemAt(i).widget()
            if isinstance(widget, (ProjectCard, MissingProjectCard)):
                cards.append(widget)
        return cards

    def _commit_search(self) -> None:
        text = self.search_input.text().strip().casefold()
        if text != self._filter_text:
            self._filter_text = text
            self.populate_project_grid()

    def _on_sort_changed(self, _index: int) -> None:
        self._sort_key = self.sort_combo.currentData() or SORT_OPTIONS[0][0]
        app_settings().setValue(SORT_SETTING_KEY, self._sort_key)
        self.populate_project_grid()

    # ------------------------------------------------------------------
    # Missing projects
    # ------------------------------------------------------------------

    def locate_project(self, db_path: str) -> bool:
        """Point a registered project at its folder's new location.

        The folder is validated by the rule the loader enforces: it must hold a
        database named after itself. Returns True when the registry was updated.
        """
        old_dir = os.path.dirname(db_path)
        start = os.path.dirname(old_dir) if os.path.isdir(os.path.dirname(old_dir)) \
            else os.path.expanduser("~")
        folder = QFileDialog.getExistingDirectory(
            self, "Locate the project folder", start
        )
        if not folder:
            return False
        folder = os.path.normpath(folder)
        new_db = os.path.join(folder, f"{os.path.basename(folder)}.db")
        if not os.path.isfile(new_db):
            QMessageBox.warning(
                self, "Not a Project Folder",
                f"This folder has no '{os.path.basename(new_db)}'. A project's "
                "database must be named after its folder."
            )
            return False
        self._registry.relink(db_path, new_db)
        self.populate_project_grid()
        return True

    def remove_from_list(self, db_path: str) -> None:
        """Drop a registry row; the project's files, if any, are not touched."""
        name = os.path.splitext(os.path.basename(db_path))[0]
        reply = QMessageBox.question(
            self, "Remove from List",
            f"Remove '{name}' from the project list?\n\n"
            "No files are deleted; the project can be added again with Browse for Project.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return
        self._registry.remove_project(db_path)
        self.populate_project_grid()

    def set_ui_enabled(self, enabled: bool):
        self.scroll_area.setEnabled(enabled)
        self.blur_effect.setEnabled(not enabled)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _open_dir_path(self, path: str):
        """Try to open a dropped/browsed directory as a project."""
        project_name = os.path.basename(path)
        db_path = os.path.join(path, f"{project_name}.db")
        if not os.path.exists(db_path):
            QMessageBox.warning(
                self, "Invalid Project",
                f"The selected directory does not appear to be a valid ZebraFET project\n"
                f"(missing '{project_name}.db')."
            )
            return
        self.project_path_selected.emit(path)

    def _browse_for_project(self):
        from src.core.utils import get_projects_base_dir
        try:
            default_dir = get_projects_base_dir()
        except PermissionError:
            default_dir = os.path.expanduser("~")

        db_path, _ = QFileDialog.getOpenFileName(
            self, "Open Project Database", default_dir, "ZebraFET Project (*.db)"
        )
        if db_path and os.path.exists(db_path):
            self.project_path_selected.emit(os.path.dirname(db_path))

    def _import_project(self, archive_path: str = ""):
        from src.core import project_exporter  # noqa: PLC0415

        if not archive_path:
            archive_path, _ = QFileDialog.getOpenFileName(
                self, "Import Project Archive",
                os.path.expanduser("~"),
                "ZebraFET Archives (*.zfet *.zebravet *.zip);;All Files (*)"
            )
        if not archive_path:
            return

        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            project_dir = project_exporter.import_project(archive_path)
        except FileExistsError as e:
            QMessageBox.warning(self, "Import Failed — Project Already Exists", str(e))
            return
        except Exception as e:
            log.error(f"Import failed: {e}", exc_info=True)
            QMessageBox.critical(self, "Import Failed", f"Could not import project:\n{e}")
            return
        finally:
            QApplication.restoreOverrideCursor()

        self.populate_project_grid()
        self.project_path_selected.emit(project_dir)

    def _export_project(self, project_dir_path: str):
        """Export a project from the hub (right-click → Export)."""
        from src.core import project_exporter

        project_name = os.path.basename(project_dir_path)
        default_name = os.path.join(os.path.expanduser("~"), f"{project_name}.zfet")
        output_path, _ = QFileDialog.getSaveFileName(
            self, "Export Project", default_name, "ZebraFET Archives (*.zfet)"
        )
        if not output_path:
            return

        manager = None
        try:
            from src.core.project_manager import ProjectManager
            manager = ProjectManager(project_dir_path)
            project_exporter.export_project(manager, output_path)
            QMessageBox.information(
                self, "Export Successful",
                f"Project '{project_name}' exported to:\n{output_path}"
            )
        except Exception as e:
            log.error(f"Export failed for '{project_name}': {e}", exc_info=True)
            QMessageBox.critical(self, "Export Failed", f"Could not export project:\n{e}")
        finally:
            if manager is not None:
                manager.close()

    def _open_project_folder(self, path: str):
        if not os.path.isdir(path):
            QMessageBox.warning(self, "Directory Not Found",
                                f"The directory could not be found:\n{path}")
            return
        try:
            if sys.platform == "win32":
                os.startfile(path)
            elif sys.platform == "darwin":
                subprocess.run(["open", path], check=True)
            else:
                subprocess.run(["xdg-open", path], check=True)
        except (OSError, subprocess.CalledProcessError) as e:
            log.error(f"Failed to open folder '{path}': {e}")
            QMessageBox.critical(self, "Error", f"Could not open the project folder:\n{e}")

    def _delete_project(self, project_dir_path: str):
        project_name = os.path.basename(project_dir_path)
        reply = QMessageBox.question(
            self, "Confirm Deletion",
            f"Are you sure you want to permanently delete the project\n"
            f"'{project_name}' and all its data?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return

        try:
            self._registry.remove_project(
                os.path.join(project_dir_path, f"{project_name}.db"))
            shutil.rmtree(project_dir_path)
            log.info(f"Deleted project '{project_name}' at: {project_dir_path}")
            self.populate_project_grid()
        except OSError as e:
            log.error(f"Failed to delete project '{project_name}': {e}")
            QMessageBox.critical(self, "Error", f"Failed to delete project:\n{e}")

    def _rename_project(self, project_dir_path: str, current_name: str):
        """Rename a project's folder, .db file, and registry entry together."""
        new_name, ok = QInputDialog.getText(
            self, "Rename Project", "New project name:", text=current_name
        )
        if not ok or not new_name.strip():
            return

        sanitized = sanitize_project_name(new_name)
        if not sanitized:
            QMessageBox.warning(self, "Invalid Name", "Please enter a valid project name.")
            return

        old_folder_name = os.path.basename(project_dir_path)
        if sanitized == old_folder_name:
            return

        new_dir_path = os.path.join(os.path.dirname(project_dir_path), sanitized)
        if os.path.exists(new_dir_path):
            QMessageBox.warning(
                self, "Name Already Used",
                f"A project folder named '{sanitized}' already exists."
            )
            return

        try:
            os.rename(project_dir_path, new_dir_path)
        except OSError as e:
            log.error(f"Failed to rename project folder '{project_dir_path}': {e}")
            QMessageBox.critical(self, "Rename Failed", f"Could not rename the project folder:\n{e}")
            return

        try:
            for suffix in ("", "-wal", "-shm", "-journal"):
                old_db_file = os.path.join(new_dir_path, f"{old_folder_name}.db{suffix}")
                if os.path.exists(old_db_file):
                    new_db_file = os.path.join(new_dir_path, f"{sanitized}.db{suffix}")
                    os.rename(old_db_file, new_db_file)
        except OSError as e:
            log.error(f"Failed to rename project database files in '{new_dir_path}': {e}")
            try:
                os.rename(new_dir_path, project_dir_path)
            except OSError as rollback_error:
                log.error(f"Rollback of folder rename also failed: {rollback_error}")
            QMessageBox.critical(self, "Rename Failed", f"Could not rename the project database:\n{e}")
            return

        try:
            from src.core.project_manager import ProjectManager
            new_manager = ProjectManager(new_dir_path)
            new_manager.update_project_info(project_name=sanitized)
            new_manager.close()
            self._registry.remove_project(
                os.path.join(project_dir_path, f"{old_folder_name}.db"))
        except Exception as e:
            log.error(f"Failed to update registry after renaming '{project_dir_path}': {e}", exc_info=True)
            QMessageBox.critical(
                self, "Rename Partially Failed",
                f"The project folder was renamed, but updating its record failed:\n{e}\n"
                "Reopen the project from the hub to refresh it."
            )

        self.populate_project_grid()
