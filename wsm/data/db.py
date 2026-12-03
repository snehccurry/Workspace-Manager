"""SQLite connection, schema migrations and corruption recovery.

One file, ``wsm.db``, in the data folder. Connection: autocommit, WAL journal (falls back to
DELETE), ``synchronous=NORMAL``, ``foreign_keys=ON`` and a 3 s busy timeout so the command line
(``wsm switch``) and the app can write at the same time. ``PRAGMA user_version`` drives
migrations. A file that is not a database or fails ``quick_check`` is renamed
``wsm.corrupt-<time>.db`` and a fresh one is created.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from pathlib import Path

__all__ = ["SCHEMA_VERSION", "connect", "migrate", "open_database", "user_version"]

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1

_V1 = [
    """
    CREATE TABLE IF NOT EXISTS switches(
        id INTEGER PRIMARY KEY,
        at TEXT NOT NULL,
        from_index INTEGER,
        to_index INTEGER NOT NULL,
        to_name TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS switches_at ON switches(at)",
    """
    CREATE TABLE IF NOT EXISTS spans(
        id INTEGER PRIMARY KEY,
        desktop_index INTEGER NOT NULL,
        desktop_name TEXT NOT NULL DEFAULT '',
        started_at TEXT NOT NULL,
        ended_at TEXT NOT NULL,
        seconds INTEGER NOT NULL DEFAULT 0
    )
    """,
    "CREATE INDEX IF NOT EXISTS spans_started ON spans(started_at)",
    """
    CREATE TABLE IF NOT EXISTS actions(
        id INTEGER PRIMARY KEY,
        at TEXT NOT NULL,
        kind TEXT NOT NULL,
        key TEXT NOT NULL,
        name TEXT NOT NULL DEFAULT '',
        steps INTEGER NOT NULL DEFAULT 0
    )
    """,
    "CREATE INDEX IF NOT EXISTS actions_at ON actions(at)",
    """
    CREATE TABLE IF NOT EXISTS macros(
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        icon TEXT NOT NULL DEFAULT 'bolt',
        color TEXT NOT NULL DEFAULT 'accent',
        steps TEXT NOT NULL DEFAULT '[]',
        position INTEGER NOT NULL DEFAULT 0,
        stop_on_error INTEGER NOT NULL DEFAULT 1
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS workspaces(
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        icon TEXT NOT NULL DEFAULT 'layers',
        desktops TEXT NOT NULL DEFAULT '[]',
        create_missing INTEGER NOT NULL DEFAULT 1,
        rename_desktops INTEGER NOT NULL DEFAULT 1,
        settle_ms INTEGER NOT NULL DEFAULT 1200,
        return_to INTEGER NOT NULL DEFAULT 1,
        position INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS kv(
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
]

MIGRATIONS: dict[int, list[str]] = {1: _V1}


def connect(path: Path | str) -> sqlite3.Connection:
    """Open *path* with the app's pragmas (autocommit; use explicit BEGIN for transactions)."""
    conn = sqlite3.connect(str(path), isolation_level=None, timeout=3.0, check_same_thread=False)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=3000")
        try:
            mode = conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            if str(mode).lower() != "wal":
                conn.execute("PRAGMA journal_mode=DELETE")
        except sqlite3.OperationalError:
            conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
    except BaseException:
        conn.close()  # a damaged file must not stay open (Windows could not move it aside)
        raise
    return conn


def user_version(conn: sqlite3.Connection) -> int:
    """``PRAGMA user_version``."""
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def migrate(conn: sqlite3.Connection) -> int:
    """Bring the schema up to :data:`SCHEMA_VERSION`; returns the version found before."""
    found = user_version(conn)
    if found > SCHEMA_VERSION:
        log.warning("Database schema %s is newer than this app (%s); using it as is", found, SCHEMA_VERSION)
        return found
    for version in range(found + 1, SCHEMA_VERSION + 1):
        conn.execute("BEGIN IMMEDIATE")
        try:
            for stmt in MIGRATIONS[version]:
                conn.execute(stmt)
            conn.execute(f"PRAGMA user_version={version}")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    return found


def _quarantine(path: Path) -> Path | None:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = path.with_name(f"wsm.corrupt-{stamp}.db")
    try:
        path.replace(target)
    except OSError:
        log.exception("Could not move the damaged database aside")
        return None
    for suffix in ("-wal", "-shm"):
        side = path.with_name(path.name + suffix)
        try:
            side.unlink(missing_ok=True)
        except OSError:
            pass
    return target


def open_database(path: Path | str) -> tuple[sqlite3.Connection, Path | None]:
    """Connect and migrate. Returns ``(connection, quarantined file or None)``.

    A damaged file (not a database, failed ``quick_check``) is set aside and replaced by a new
    one; a locked file raises ``sqlite3.OperationalError`` (never treated as damage).
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    moved: Path | None = None
    try:
        conn = connect(path)
        ok = conn.execute("PRAGMA quick_check").fetchone()[0]
        if str(ok).lower() != "ok":
            raise sqlite3.DatabaseError(f"quick_check: {ok}")
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError:
        log.exception("Database %s is damaged; starting a new one", path)
        try:
            conn.close()  # type: ignore[possibly-undefined]
        except Exception:  # noqa: BLE001
            pass
        moved = _quarantine(path)
        conn = connect(path)
    migrate(conn)
    return conn, moved
