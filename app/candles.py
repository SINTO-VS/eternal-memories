"""Candle wall: at most CANDLE_MAX active candles, each lives at most CANDLE_HOURS, oldest retired first."""
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from flask import current_app, has_app_context

_CTRL = re.compile(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]")


def clean_name(v):
    return " ".join(_CTRL.sub(" ", str(v or "")).split())[:50]


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def cleanup(con, now=None):
    """Retire expired candles and delete inactive names one day after expiry (writes only when needed)."""
    now = now or datetime.now(timezone.utc)
    iso = _iso(now)
    cutoff = _iso(now - timedelta(days=1))
    try:
        stale = con.execute(
            "SELECT 1 FROM candles WHERE (active=1 AND expires_at<=?) OR (active=0 AND expires_at<=?) LIMIT 1",
            (iso, cutoff),
        ).fetchone()
        if not stale:
            return
        con.execute("UPDATE candles SET active=0 WHERE active=1 AND expires_at<=?", (iso,))
        con.execute("DELETE FROM candles WHERE active=0 AND expires_at<=?", (cutoff,))
    except sqlite3.OperationalError as e:
        if has_app_context():
            current_app.logger.warning("Candle cleanup skipped due to database error: %s", e)


def active(con):
    now = datetime.now(timezone.utc)
    cleanup(con, now)
    now_s = _iso(now)
    if has_app_context():
        hours = max(1, int(current_app.config.get("CANDLE_HOURS", 72)))
        cap = max(1, int(current_app.config.get("CANDLE_MAX", 30)))
        min_created = _iso(now - timedelta(hours=hours))
        return con.execute(
            "SELECT id,name,created_at FROM candles WHERE active=1 AND expires_at>? AND created_at>? ORDER BY created_at DESC,id DESC LIMIT ?",
            (now_s, min_created, cap),
        ).fetchall()
    return con.execute("SELECT id,name,created_at FROM candles WHERE active=1 AND expires_at>? ORDER BY created_at DESC,id DESC", (now_s,)).fetchall()


def light(con, name, cap, hours, retries=3):
    for attempt in range(retries):
        try:
            con.execute("BEGIN IMMEDIATE")
            now = datetime.now(timezone.utc)
            iso = _iso(now)
            min_created = _iso(now - timedelta(hours=max(1, int(hours))))
            con.execute("UPDATE candles SET active=0 WHERE active=1 AND (expires_at<=? OR created_at<=?)", (iso, min_created))
            n = con.execute("SELECT COUNT(*) FROM candles WHERE active=1").fetchone()[0]
            extra = n - cap + 1
            if extra > 0:  # wall is full: retire the oldest candles first
                con.execute("UPDATE candles SET active=0 WHERE id IN (SELECT id FROM candles WHERE active=1 ORDER BY created_at ASC,id ASC LIMIT ?)", (extra,))
            con.execute("DELETE FROM candles WHERE active=0 AND expires_at<=?", (_iso(now - timedelta(days=1)),))  # privacy: drop old names
            cur = con.execute("INSERT INTO candles(name,created_at,expires_at,active) VALUES(?,?,?,1)", (name, iso, _iso(now + timedelta(hours=hours))))
            con.execute("COMMIT")
            return cur.lastrowid
        except sqlite3.OperationalError as e:
            try:
                con.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            if "locked" not in str(e).lower() and "busy" not in str(e).lower():
                raise
            time.sleep(0.05 * (2 ** attempt))
        except Exception:
            try:
                con.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
    raise RuntimeError("database busy")