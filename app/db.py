"""SQLite tables, connection and transaction helpers."""
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    domain TEXT PRIMARY KEY, name TEXT, industry TEXT, employees TEXT,
    country TEXT, tools TEXT, score INTEGER, tier TEXT, breakdown TEXT
);
CREATE TABLE IF NOT EXISTS contacts (
    email TEXT PRIMARY KEY, first_name TEXT, last_name TEXT,
    domain TEXT NOT NULL REFERENCES companies(domain),
    state TEXT NOT NULL DEFAULT 'active'          -- active | stopped | paused
);
-- Kept apart from contacts so that importing again cannot unblock anyone.
CREATE TABLE IF NOT EXISTS suppressions (email TEXT PRIMARY KEY, reason TEXT);
CREATE TABLE IF NOT EXISTS import_results (
    kind TEXT, row_no INTEGER, outcome TEXT, identifier TEXT, reason TEXT
);
CREATE TABLE IF NOT EXISTS templates (
    step INTEGER PRIMARY KEY, subject TEXT, body TEXT,
    approved INTEGER NOT NULL DEFAULT 0, problems TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS sends (
    email TEXT NOT NULL, step INTEGER NOT NULL, day INTEGER NOT NULL,
    subject TEXT, body TEXT,
    UNIQUE (email, step)                          -- the no-double-send rule
);
CREATE TABLE IF NOT EXISTS replies (
    id INTEGER PRIMARY KEY, day INTEGER NOT NULL, email TEXT NOT NULL, text TEXT NOT NULL,
    label TEXT, draft TEXT, draft_status TEXT, error TEXT,
    UNIQUE (day, email, text)
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
"""


def connect(path=None):
    default_path = "/tmp/outbound.db" if os.getenv("VERCEL") else "data/outbound.db"
    path = path or os.getenv("DB_PATH") or default_path
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    # isolation_level=None: nothing is implicit, we open transactions ourselves.
    conn = sqlite3.connect(path, timeout=30, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


@contextmanager
def transaction(conn):
    """All writes inside are saved together, or not at all."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def get_setting(conn, key, default=""):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn, key, value):
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )


def current_day(conn):
    """The day that the next press of 'Run next day' will process."""
    return int(get_setting(conn, "current_day", "1"))
