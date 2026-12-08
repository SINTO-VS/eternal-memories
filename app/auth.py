"""Admin authentication: credentials from .env, server-side sessions, CSRF, lockout, optional authenticator-app code."""
import base64
import hashlib
import hmac
import re
import secrets
import struct
import threading
import time
from functools import wraps
from flask import request, g, abort, redirect, jsonify, current_app
from itsdangerous import URLSafeTimedSerializer, BadData
from werkzeug.security import check_password_hash
from .db import db

COOKIE = "em_admin"
_SALT = secrets.token_bytes(32)  # random per process: lets us rate-limit by IP without ever storing an IP


def ip_key():
    return hmac.new(_SALT, (request.remote_addr or "?").encode(), hashlib.sha256).hexdigest()


class Limiter:
    """In-memory sliding window. Resets on restart (run a single gunicorn worker, see README)."""
    def __init__(self):
        self.h, self.lock = {}, threading.Lock()

    def _hits(self, key, window):
        now = time.time()
        v = [t for t in self.h.get(key, []) if now - t < window]
        if v:
            self.h[key] = v
        else:
            self.h.pop(key, None)
        return v

    def blocked(self, key, limit, window):
        with self.lock:
            if len(self.h) > 5000:
                self.h.clear()
            return len(self._hits(key, window)) >= limit

    def add(self, key, window):
        with self.lock:
            self._hits(key, window)
            self.h.setdefault(key, []).append(time.time())

    def clear(self, key):
        with self.lock:
            self.h.pop(key, None)


login_limiter, candle_limiter = Limiter(), Limiter()


def _hotp(key, counter):
    d = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = d[-1] & 15
    return f"{(struct.unpack('>I', d[o:o + 4])[0] & 0x7fffffff) % 10**6:06d}"


_last_counter = [0]


def totp_ok(secret_b32, code, now=None, window=1):
    code = re.sub(r"\s", "", code or "")
    if not (code.isdigit() and len(code) == 6):
        return False
    try:
        key = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8))
    except Exception:
        return False
    c = int((now or time.time()) // 30)
    for off in range(-window, window + 1):
        if hmac.compare_digest(_hotp(key, c + off), code):
            if c + off <= _last_counter[0]:
                return False  # a code can be used only once
            _last_counter[0] = c + off
            return True
    return False


def check_credentials(username, password, code):
    """Always does the same work whether or not the username is right (no timing hints)."""
    cfg = current_app.config
    user_ok = hmac.compare_digest((username or "").encode(), cfg["ADMIN_USERNAME"].encode())
    pw_ok = check_password_hash(cfg["ADMIN_PW_HASH"], password or "")
    otp_ok = totp_ok(cfg["TOTP_SECRET"], code) if cfg["TOTP_SECRET"] else True
    return user_ok and pw_ok and otp_ok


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
