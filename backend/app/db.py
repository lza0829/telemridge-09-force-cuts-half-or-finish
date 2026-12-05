from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def db(immediate: bool = False):
    conn = connect()
    try:
        if immediate:
            # Serialize the critical section so same-beat settle/drop always read
            # each other's committed effects, regardless of arrival order.
            conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
        CREATE TABLE IF NOT EXISTS devices(
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL UNIQUE,
          online TEXT NOT NULL DEFAULT '是',
          last_seen TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS policy(
          id INTEGER PRIMARY KEY CHECK(id=1),
          buffer_cap INTEGER NOT NULL,
          soft_water INTEGER NOT NULL,
          hard_water INTEGER NOT NULL,
          backpressure TEXT NOT NULL,
          downsample_n INTEGER NOT NULL,
          replay_window_sec INTEGER NOT NULL,
          frozen TEXT NOT NULL DEFAULT '否',
          half_close_beat TEXT NOT NULL DEFAULT '半缓先完成'
        );
        CREATE TABLE IF NOT EXISTS buffer_rows(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          device_id INTEGER NOT NULL,
          seq INTEGER NOT NULL,
          payload TEXT NOT NULL,
          status TEXT NOT NULL,
          at TEXT NOT NULL,
          half_id INTEGER,
          UNIQUE(device_id, seq)
        );
        CREATE TABLE IF NOT EXISTS disconnects(
          device_id INTEGER PRIMARY KEY,
          since TEXT,
          pending INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS acks(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          device_id INTEGER NOT NULL,
          seq INTEGER NOT NULL,
          cloud_ref TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS half_ingest(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          device_id INTEGER NOT NULL,
          payload TEXT NOT NULL,
          status TEXT NOT NULL,
          at TEXT NOT NULL,
          arbitration TEXT,
          beat_mode TEXT,
          buffer_seq INTEGER,
          drop_id INTEGER,
          depth_before INTEGER,
          depth_after INTEGER
        );
        CREATE TABLE IF NOT EXISTS events(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          device_id INTEGER,
          kind TEXT NOT NULL,
          detail TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS verify_proj(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          kind TEXT NOT NULL,
          projection TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS drop_log(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          device_id INTEGER,
          mode TEXT NOT NULL,
          depth_before INTEGER NOT NULL,
          depth_after INTEGER NOT NULL,
          device_depth_before INTEGER,
          device_depth_after INTEGER,
          dropped INTEGER NOT NULL,
          cleared_seqs TEXT NOT NULL,
          halfs_interrupted TEXT NOT NULL,
          halfs_protected TEXT NOT NULL,
          halfs_after TEXT NOT NULL,
          touched_half TEXT NOT NULL,
          at TEXT NOT NULL
        );
"""


def _columns(conn: sqlite3.Connection, table: str) -> dict[str, sqlite3.Row]:
    return {r["name"]: r for r in conn.execute("PRAGMA table_info(%s)" % table)}


def _ensure_column(conn: sqlite3.Connection, table: str, name: str, ddl: str) -> None:
    if name in _columns(conn, table):
        return
    conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, name, ddl))


def migrate(conn: sqlite3.Connection) -> None:
    """Upgrade a database created before the same-beat switch existed."""
    _ensure_column(conn, "policy", "half_close_beat", "TEXT NOT NULL DEFAULT '半缓先完成'")
    _ensure_column(conn, "buffer_rows", "half_id", "INTEGER")
    _ensure_column(conn, "half_ingest", "arbitration", "TEXT")
    _ensure_column(conn, "half_ingest", "beat_mode", "TEXT")
    _ensure_column(conn, "half_ingest", "buffer_seq", "INTEGER")
    _ensure_column(conn, "half_ingest", "drop_id", "INTEGER")
    _ensure_column(conn, "half_ingest", "depth_before", "INTEGER")
    _ensure_column(conn, "half_ingest", "depth_after", "INTEGER")
    if "halfs_after" not in _columns(conn, "drop_log"):
        # drop_log may or may not exist yet
        if _columns(conn, "drop_log"):
            conn.execute("ALTER TABLE drop_log ADD COLUMN halfs_after TEXT NOT NULL DEFAULT '[]'")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS drop_log(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          device_id INTEGER,
          mode TEXT NOT NULL,
          depth_before INTEGER NOT NULL,
          depth_after INTEGER NOT NULL,
          device_depth_before INTEGER,
          device_depth_after INTEGER,
          dropped INTEGER NOT NULL,
          cleared_seqs TEXT NOT NULL,
          halfs_interrupted TEXT NOT NULL,
          halfs_protected TEXT NOT NULL,
          halfs_after TEXT NOT NULL,
          touched_half TEXT NOT NULL,
          at TEXT NOT NULL
        );
        """
    )


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    migrate(conn)
