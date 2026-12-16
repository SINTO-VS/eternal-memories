"""Settings come from the .env file (or real environment variables). Never commit .env."""
import base64
import binascii
import math
import os
import secrets
from collections import Counter
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

BASE = Path(__file__).resolve().parent.parent
ALLOWED_ENVS = {"development", "production", "testing"}
WEAK = {"", "change-me", "changeme", "password", "admin", "admin123", "replace-me", "replace-with-a-long-random-string"}


class ConfigError(RuntimeError):
    pass


def _is_weak_secret(s):
    if len(s) < 32 or s.lower() in WEAK or len(set(s)) < 12:
        return True
    n = len(s)
    for period in range(1, min(17, n)):
        if s == (s[:period] * ((n // period) + 1))[:n]:
            return True
    counts = Counter(s)
    entropy_bits = -sum((c / n) * math.log2(c / n) for c in counts.values()) * n
    return entropy_bits < 128.0


def _read_env_file(path):
    out = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            out[k.strip()] = v
    return out


def load_config(overrides=None):
    env = {**_read_env_file(BASE / ".env"), **os.environ, **(overrides or {})}
    get = lambda k, d="": env.get(k, d)
    problems = []

    def geti(k, default, min_v, max_v):
        raw = str(get(k, str(default))).strip()
        try:
            val = int(raw)
        except ValueError:
            problems.append(f"{k} must be an integer (got '{raw}')")
            return default
        if val < min_v or val > max_v:
            problems.append(f"{k} must be between {min_v} and {max_v} (got {val})")
            return default
        return val

    mode = get("APP_ENV", "production").lower()
    if mode not in ALLOWED_ENVS:
        raise ConfigError(f"Invalid APP_ENV '{mode}'. Use development, production, or testing.")
    prod = mode == "production"
    secret, user, pw, pwh = get("SECRET_KEY"), get("ADMIN_USERNAME"), get("ADMIN_PASSWORD"), get("ADMIN_PASSWORD_HASH")
    totp_secret = get("ADMIN_TOTP_SECRET").replace(" ", "").upper()
    if totp_secret:
        try:
            decoded_totp_secret = base64.b32decode(totp_secret, casefold=True)
        except (binascii.Error, ValueError):
            problems.append("ADMIN_TOTP_SECRET must be valid Base32 encoding of at least 20 bytes")
        else:
            if len(decoded_totp_secret) < 20:
                problems.append("ADMIN_TOTP_SECRET must decode to at least 20 bytes")

    if pwh:
        parts = pwh.split("$")
        if len(parts) < 3 or not parts[0].startswith(("scrypt:", "pbkdf2:")) or not parts[1] or not parts[2]:
            problems.append("ADMIN_PASSWORD_HASH is malformed (expected a Werkzeug scrypt: or pbkdf2: hash)")
        else:
            try:
                check_password_hash(pwh, "")
            except (ValueError, TypeError, IndexError):
                problems.append("ADMIN_PASSWORD_HASH is malformed and cannot be parsed by Werkzeug")

    if prod:
        if _is_weak_secret(secret):
            problems.append('SECRET_KEY must be a high-entropy random secret of at least 32 characters (run: python -c "import secrets; print(secrets.token_hex(32))")')
        if len(user) < 3:
            problems.append("ADMIN_USERNAME must be at least 3 characters")
        if not pwh and (len(pw) < 12 or pw.lower() in WEAK):
            problems.append("ADMIN_PASSWORD must be at least 12 characters (or set ADMIN_PASSWORD_HASH)")

    max_image_mb = geti("MAX_IMAGE_MB", 10, 1, 50)
    max_video_mb = geti("MAX_VIDEO_MB", 60, 1, 250)
    max_upload_total_mb = geti("MAX_UPLOAD_TOTAL_MB", 400, 20, 5000)
    candle_max = geti("MAX_ACTIVE_CANDLES", 30, 1, 500)
    candle_hours = geti("CANDLE_LIFETIME_HOURS", 72, 1, 876000)
    candle_cooldown_min = geti("CANDLE_COOLDOWN_MINUTES", 3, 0, 1440)
    login_max_failures = geti("LOGIN_MAX_FAILURES", 5, 1, 50)
    login_lockout_min = geti("LOGIN_LOCKOUT_MINUTES", 15, 1, 1440)
    session_min = geti("SESSION_MINUTES", 30, 5, 1440)
    trusted_proxies = geti("TRUSTED_PROXIES", 0, 0, 10)
    visitor_retention_days = geti("VISITOR_LOG_RETENTION_DAYS", 90, 1, 3650)

    if problems:
        raise ConfigError("Fix your .env file before starting:\n  - " + "\n  - ".join(problems))

    if not secret:
        secret = secrets.token_hex(32)  # development only: sessions reset on every restart
    if not user:
        user = "admin"
    if not pwh:
        if not pw:
            pw = secrets.token_urlsafe(12)
            print(f"[dev] No ADMIN_PASSWORD set. Temporary admin password for this run: {pw}")
        pwh = generate_password_hash(pw)

    rel = lambda p: str((BASE / p) if not os.path.isabs(p) else Path(p))
    return {
        "ENV": mode, "SECRET_KEY": secret, "ADMIN_USERNAME": user, "ADMIN_PW_HASH": pwh,
        "TOTP_SECRET": totp_secret,
        "DATABASE_PATH": rel(get("DATABASE_PATH", "data/memorial.db")),
        "UPLOAD_DIR": rel(get("UPLOAD_DIR", "uploads")),
        "MAX_IMAGE_BYTES": max_image_mb * 1024 * 1024,
        "MAX_VIDEO_BYTES": max_video_mb * 1024 * 1024,
        "MAX_UPLOAD_TOTAL_BYTES": max_upload_total_mb * 1024 * 1024,
        "CANDLE_MAX": candle_max,
        "CANDLE_HOURS": candle_hours,
        "CANDLE_COOLDOWN_SEC": candle_cooldown_min * 60,
        "LOGIN_MAX_FAILURES": login_max_failures,
        "LOGIN_LOCKOUT_SEC": login_lockout_min * 60,
        "SESSION_IDLE_SEC": session_min * 60,
        "SESSION_ABS_SEC": 12 * 3600,
        "TRUSTED_PROXIES": trusted_proxies,
        "VISITOR_LOG_RETENTION_DAYS": visitor_retention_days,
        "SECURE_COOKIES": True if prod else (get("COOKIE_SECURE", "0") not in ("0", "false", "False", "")),
        "ALLOW_INDEXING": get("ALLOW_INDEXING", "0") in ("1", "true", "True"),
        "TESTING": mode == "testing",
    }
