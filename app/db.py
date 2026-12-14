import sqlite3
from datetime import datetime, timezone
from flask import g, current_app

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS media(id TEXT PRIMARY KEY, filename TEXT NOT NULL, thumb TEXT, kind TEXT NOT NULL,
  width INTEGER, height INTEGER, bytes INTEGER, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS candles(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, expires_at TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1);
CREATE INDEX IF NOT EXISTS candles_active ON candles(active, created_at, id);
CREATE TABLE IF NOT EXISTS admin_sessions(token_hash TEXT PRIMARY KEY, csrf TEXT NOT NULL, created_at REAL NOT NULL, last_seen REAL NOT NULL);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, event TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS visitor_logs(id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT NOT NULL,
  ip_address TEXT NOT NULL, user_agent TEXT NOT NULL, source TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT '');
"""


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(path):
    con = sqlite3.connect(path, timeout=5, isolation_level=None)  # autocommit; transactions are explicit
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=DELETE")
    con.execute("PRAGMA busy_timeout=5000")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def init_db(path):
    con = connect(path)
    try:
        con.executescript(SCHEMA)
        cols = {r["name"] for r in con.execute("PRAGMA table_info(visitor_logs)").fetchall()}
        if "created_at" not in cols:
            con.execute("ALTER TABLE visitor_logs ADD COLUMN created_at TEXT NOT NULL DEFAULT ''")
        con.execute("CREATE INDEX IF NOT EXISTS visitor_logs_created ON visitor_logs(created_at)")
    finally:
        con.close()


def db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE_PATH"])
    return g.db


def close_db(_exc=None):
    con = g.pop("db", None)
    if con is not None:
        con.close()


def audit(event):
    """Admin activity log. Stores what happened, never passwords and never IP addresses."""
    db().execute("INSERT INTO audit(at,event) VALUES(?,?)", (now_iso(), event[:200]))
    db().execute("DELETE FROM audit WHERE id NOT IN (SELECT id FROM audit ORDER BY id DESC LIMIT 500)")