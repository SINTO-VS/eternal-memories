"""Settings come from the .env file (or real environment variables). Never commit .env."""
import os
import secrets
from pathlib import Path
from werkzeug.security import generate_password_hash

BASE = Path(__file__).resolve().parent.parent
ALLOWED_ENVS = {"development", "production", "testing"}
WEAK = {"", "change-me", "changeme", "password", "admin", "admin123", "replace-me", "replace-with-a-long-random-string"}


class ConfigError(RuntimeError):
    pass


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
    geti = lambda k, d: int(get(k, str(d)))
    mode = get("APP_ENV", "production").lower()
    if mode not in ALLOWED_ENVS:
        raise ConfigError(f"Invalid APP_ENV '{mode}'. Use development, production, or testing.")
    prod = mode == "production"
    secret, user, pw, pwh = get("SECRET_KEY"), get("ADMIN_USERNAME"), get("ADMIN_PASSWORD"), get("ADMIN_PASSWORD_HASH")
    problems = []
    if prod:
        if len(secret) < 32 or secret.lower() in WEAK:
            problems.append("SECRET_KEY must be a random string of at least 32 characters")
        if len(user) < 3:
            problems.append("ADMIN_USERNAME must be at least 3 characters")
        if not pwh and (len(pw) < 12 or pw.lower() in WEAK):
            problems.append("ADMIN_PASSWORD must be at least 12 characters (or set ADMIN_PASSWORD_HASH)")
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
        "TOTP_SECRET": get("ADMIN_TOTP_SECRET").replace(" ", "").upper(),
        "DATABASE_PATH": rel(get("DATABASE_PATH", "data/memorial.db")),
        "UPLOAD_DIR": rel(get("UPLOAD_DIR", "uploads")),
        "MAX_IMAGE_BYTES": geti("MAX_IMAGE_MB", 10) * 1024 * 1024,
        "MAX_VIDEO_BYTES": geti("MAX_VIDEO_MB", 60) * 1024 * 1024,
        "CANDLE_MAX": geti("MAX_ACTIVE_CANDLES", 30),
        "CANDLE_HOURS": geti("CANDLE_LIFETIME_HOURS", 72),
        "CANDLE_COOLDOWN_SEC": geti("CANDLE_COOLDOWN_MINUTES", 3) * 60,
        "LOGIN_MAX_FAILURES": geti("LOGIN_MAX_FAILURES", 5),
        "LOGIN_LOCKOUT_SEC": geti("LOGIN_LOCKOUT_MINUTES", 15) * 60,
        "SESSION_IDLE_SEC": geti("SESSION_MINUTES", 30) * 60,
        "SESSION_ABS_SEC": 12 * 3600,
        "TRUSTED_PROXIES": geti("TRUSTED_PROXIES", 0),
        "SECURE_COOKIES": True if prod else (get("COOKIE_SECURE", "0") not in ("0", "false", "False", "")),
        "ALLOW_INDEXING": get("ALLOW_INDEXING", "0") in ("1", "true", "True"),
        "TESTING": mode == "testing",
    }