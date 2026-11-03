"""
Global project registry — a lightweight SQLite database that indexes all
projects so the hub page can list them with a single SQL query instead of
opening every project file.
"""
import logging
import os
import sqlite3
from typing import Any

from src.database.schema import initialize_registry_db

log = logging.getLogger(__name__)


def normalize_db_path(path: str) -> str:
    """Canonical form of a project database path, used as the registry key."""
    return os.path.normcase(os.path.abspath(path))


class ProjectRegistry:
    """
    Wraps the global registry.db.  One row per project, keyed on db_path.
    """

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        try:
            initialize_registry_db(self._conn)
            self._migrate_name_keyed_table()
        except Exception:
            self._conn.close()
            raise

    def _migrate_name_keyed_table(self) -> None:
        """Rebuild a registry whose primary key is still project_name.

        The name is editable in Project Settings and two projects may share
        one, so keying on it let a rename evict another project's row.
        """
        columns = self._conn.execute("PRAGMA table_info(projects)").fetchall()
        if not any(c["name"] == "project_name" and c["pk"] for c in columns):
            return
        rows = self._conn.execute("SELECT * FROM projects").fetchall()
        with self._conn:
            self._conn.execute("ALTER TABLE projects RENAME TO projects_old")
            self._conn.execute(
                """
                CREATE TABLE projects (
                    db_path              TEXT PRIMARY KEY,
                    project_name         TEXT NOT NULL,
                    main_researcher      TEXT NOT NULL DEFAULT '',
                    substance            TEXT NOT NULL DEFAULT '',
                    num_days             INTEGER NOT NULL DEFAULT 4,
                    completed_days_count INTEGER NOT NULL DEFAULT 0,
                    start_date           TEXT NOT NULL DEFAULT '',
                    last_modified        TEXT NOT NULL
                )
                """
            )
            # Oldest first so the freshest row wins if two collapse to one path.
            for r in sorted(rows, key=lambda r: r["last_modified"]):
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO projects
                        (db_path, project_name, main_researcher, substance,
                         num_days, completed_days_count, start_date, last_modified)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        normalize_db_path(r["db_path"]), r["project_name"],
                        r["main_researcher"], r["substance"], r["num_days"],
                        r["completed_days_count"], r["start_date"], r["last_modified"],
                    ),
                )
            self._conn.execute("DROP TABLE projects_old")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def list_projects(self) -> list[dict[str, Any]]:
        """Return all registered projects ordered by last_modified descending."""
        rows = self._conn.execute(
            "SELECT * FROM projects ORDER BY last_modified DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def upsert_project(self, meta: dict[str, Any]) -> None:
        """Insert or update the row for meta["db_path"].

        The path identifies a project; its name is editable and may repeat.
        """
        meta = {**meta, "db_path": normalize_db_path(meta["db_path"])}
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO projects
                    (project_name, db_path, main_researcher, substance,
                     num_days, completed_days_count, start_date, last_modified)
                VALUES
                    (:project_name, :db_path, :main_researcher, :substance,
                     :num_days, :completed_days_count, :start_date, :last_modified)
                ON CONFLICT(db_path) DO UPDATE SET
                    project_name         = excluded.project_name,
                    main_researcher      = excluded.main_researcher,
                    substance            = excluded.substance,
                    num_days             = excluded.num_days,
                    completed_days_count = excluded.completed_days_count,
                    start_date           = excluded.start_date,
                    last_modified        = excluded.last_modified
                """,
                meta,
            )

    def remove_project(self, db_path: str) -> None:
        """Remove a project from the registry (does not delete files)."""
        with self._conn:
            self._conn.execute(
                "DELETE FROM projects WHERE db_path = ?", (normalize_db_path(db_path),)
            )

    def relink(self, old_db_path: str, new_db_path: str) -> None:
        """Point an existing row at a new location, keeping its metadata.

        If the new path is already registered, that row stands and the old one is
        dropped, so relinking never leaves two entries for one project.
        """
        old, new = normalize_db_path(old_db_path), normalize_db_path(new_db_path)
        if old == new:
            return
        with self._conn:
            taken = self._conn.execute(
                "SELECT 1 FROM projects WHERE db_path = ?", (new,)
            ).fetchone()
            if taken:
                self._conn.execute("DELETE FROM projects WHERE db_path = ?", (old,))
            else:
                self._conn.execute(
                    "UPDATE projects SET db_path = ? WHERE db_path = ?", (new, old)
                )

    def close(self) -> None:
        self._conn.close()
