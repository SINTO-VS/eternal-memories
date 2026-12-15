"""Admin authentication: credentials from .env, server-side sessions, CSRF, lockout, optional authenticator-app code."""
import base64
import hashlib
import hmac
import re
import secrets
import sqlite3
import struct
import threading
import time
from functools import wraps

from flask import abort, current_app, g, has_app_context, jsonify, redirect, request
from itsdangerous import BadData, URLSafeTimedSerializer
from werkzeug.security import check_password_hash

from .db import db

COOKIE = "em_admin"
_SALT = secrets.token_bytes(32)  # random per process: lets us rate-limit by IP without ever storing an IP


def ip_key():
    return hmac.new(_SALT, (request.remote_addr or "?").encode(), hashlib.sha256).hexdigest()


class Limiter:
    """Thread-safe in-memory sliding window with bounded eviction. Resets on restart (single worker)."""
    MAX_KEYS = 5000

    def __init__(self):
        self.h, self.lock = {}, threading.Lock()

    def _hits(self, key, window, now):
        if window <= 0:
            self.h.pop(key, None)
            return []
        v = [t for t in self.h.get(key, []) if now - t < window]
        if v:
            self.h[key] = v
        else:
            self.h.pop(key, None)
        return v

    def _evict_if_needed(self, window, now):
        if len(self.h) < self.MAX_KEYS:
            return
        for k in list(self.h):
            self._hits(k, window, now)
        while len(self.h) >= self.MAX_KEYS:
            oldest = min(self.h, key=lambda k: self.h[k][-1])
            self.h.pop(oldest, None)

    def try_acquire(self, key, limit, window):
        """Atomically checks whether the caller is under the limit and records an attempt."""
        now = time.time()
        with self.lock:
            if window <= 0:
                return True
            hits = self._hits(key, window, now)
            if len(hits) >= limit:
                return False
            self._evict_if_needed(window, now)
            self.h.setdefault(key, []).append(now)
            return True

    def refund(self, key):
        """Undoes the latest recorded attempt when a downstream operation fails."""
        with self.lock:
            v = self.h.get(key)
            if v:
                v.pop()
                if not v:
                    self.h.pop(key, None)

    def blocked(self, key, limit, window):
        now = time.time()
        with self.lock:
            return len(self._hits(key, window, now)) >= limit

    def add(self, key, window):
        now = time.time()
        with self.lock:
            if window <= 0:
                return
            self._hits(key, window, now)
            self._evict_if_needed(window, now)
            self.h.setdefault(key, []).append(now)

    def clear(self, key):
        with self.lock:
            self.h.pop(key, None)


login_limiter, candle_limiter = Limiter(), Limiter()


def _hotp(key, counter):
    d = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = d[-1] & 15
    return f"{(struct.unpack('>I', d[o:o + 4])[0] & 0x7fffffff) % 10**6:06d}"


_last_counter = [-1]
_totp_lock = threading.Lock()


def _match_totp_step(secret_b32, code, now=None, window=1):
    """Read-only TOTP verification: returns the matched time-step without consuming it."""
    code = re.sub(r"\s", "", code or "")
    if not (code.isdigit() and len(code) == 6):
        return None
    try:
        key = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8))
    except (ValueError, TypeError):
        return None
    ts = time.time() if now is None else now
    c = int(ts // 30)
    matched = None
    for off in range(-window, window + 1):
        step = c + off
        if step < 0:
            continue
        if hmac.compare_digest(_hotp(key, step), code) and matched is None:
            matched = step
    return matched


def _consume_totp_step(step, retries=3):
    """Atomically rejects replayed TOTP steps and persists the latest accepted step in SQLite."""
    if not has_app_context():
        with _totp_lock:
            if step <= _last_counter[0]:
                return False
            _last_counter[0] = step
            return True
    con = db()
    with _totp_lock:
        for attempt in range(retries):
            try:
                con.execute("BEGIN IMMEDIATE")
                row = con.execute("SELECT last_counter FROM totp_state WHERE id=1").fetchone()
                last_c = row["last_counter"] if row else -1
                if step <= last_c:
                    con.execute("ROLLBACK")
                    return False
                con.execute(
                    "INSERT INTO totp_state(id, last_counter) VALUES(1, ?) ON CONFLICT(id) DO UPDATE SET last_counter=excluded.last_counter",
                    (step,),
                )
                con.execute("COMMIT")
                return True
            except sqlite3.OperationalError as e:
                try:
                    con.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                if ("locked" in str(e).lower() or "busy" in str(e).lower()) and attempt < retries - 1:
                    time.sleep(0.05 * (2 ** attempt))
                    continue
                raise
            except Exception:
                try:
                    con.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
    return False


def totp_ok(secret_b32, code, now=None, window=1):
    step = _match_totp_step(secret_b32, code, now=now, window=window)
    if step is None:
        return False
    return _consume_totp_step(step)


def check_credentials(username, password, code):
    """Checks username and password in constant time and only consumes a TOTP code if both are valid."""
    cfg = current_app.config
    user_ok = hmac.compare_digest((username or "").encode(), cfg["ADMIN_USERNAME"].encode())
    pw_ok = check_password_hash(cfg["ADMIN_PW_HASH"], password or "")
    if not cfg["TOTP_SECRET"]:
        return user_ok and pw_ok
    step = _match_totp_step(cfg["TOTP_SECRET"], code)
    if not (user_ok and pw_ok and step is not None):
        return False
    return _consume_totp_step(step)


def _login_serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="em-login-csrf")


def login_token():
    return _login_serializer().dumps(secrets.token_hex(8))


def login_token_ok(tok):
    try:
        _login_serializer().loads(tok or "", max_age=3600)
        return True
    except BadData:
        return False


def _h(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_session():
    token, csrf, now = secrets.token_urlsafe(32), secrets.token_urlsafe(32), time.time()
    db().execute("DELETE FROM admin_sessions WHERE last_seen<?", (now - 86400,))
    db().execute("INSERT INTO admin_sessions VALUES(?,?,?,?)", (_h(token), csrf, now, now))
    return token


def destroy_session():
    t = request.cookies.get(COOKIE)
    if t:
        db().execute("DELETE FROM admin_sessions WHERE token_hash=?", (_h(t),))


def load_session():
    t = request.cookies.get(COOKIE)
    g.admin, g.csrf = False, ""
    if not t:
        return
    row = db().execute("SELECT * FROM admin_sessions WHERE token_hash=?", (_h(t),)).fetchone()
    cfg, now = current_app.config, time.time()
    if not row:
        return
    if now - row["last_seen"] > cfg["SESSION_IDLE_SEC"] or now - row["created_at"] > cfg["SESSION_ABS_SEC"]:
        db().execute("DELETE FROM admin_sessions WHERE token_hash=?", (row["token_hash"],))
        return
    db().execute("UPDATE admin_sessions SET last_seen=? WHERE token_hash=?", (now, row["token_hash"]))
    g.admin, g.csrf = True, row["csrf"]


def admin_required(f):
    @wraps(f)
    def w(*a, **k):
        load_session()
        if not g.admin:
            if request.path.startswith("/admin/api") or request.is_json or request.method != "GET":
                return jsonify(error="login required"), 401
            return redirect("/admin/login")
        return f(*a, **k)
    return w


def csrf_required(f):
    @wraps(f)
    def w(*a, **k):
        tok = request.headers.get("X-CSRF-Token") or request.form.get("csrf") or ""
        if not g.csrf or not hmac.compare_digest(g.csrf, tok):
            abort(403)
        return f(*a, **k)
    return w
