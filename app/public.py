from urllib.parse import urlparse
from datetime import datetime, timezone, timedelta
from flask import Blueprint, render_template, request, jsonify, abort, current_app, send_from_directory, Response
from . import content, candles
from .db import db
from .auth import ip_key, candle_limiter
from .media import NAME_RE

bp = Blueprint("public", __name__)
_warned = [False]
IST = timezone(timedelta(hours=5, minutes=30))


def same_origin():
    """The candle form is public and cookie-free, so we check the request really comes from our own pages."""
    site = request.headers.get("Sec-Fetch-Site")  # set by the browser itself; a web page cannot forge it
    if site:
        return site == "same-origin"
    o = request.headers.get("Origin") or request.headers.get("Referer") or ""  # older browsers
    return bool(o) and o != "null" and urlparse(o).netloc == request.host


def log_visit():
    """Logs human visitors (both QR and Direct) into SQLite safely."""
    try:
        ua = (request.headers.get("User-Agent") or "").strip()
        ua_low = ua.lower()
        # ഓട്ടോമാറ്റിക് ബോട്ടുകളെ ഒഴിവാക്കുന്നു (ഡാറ്റാബേസ് ഫുൾ ആകാതിരിക്കാൻ)
        if any(b in ua_low for b in ("bot", "spider", "crawler", "headless", "python-requests", "curl", "uptime")):
            return

        raw_src = (request.args.get("source") or request.args.get("s") or "").strip().lower()
        source = "QR Scan" if raw_src == "qr" else "Direct Link"

        ip = request.headers.get("X-Real-IP") or request.headers.get("X-Forwarded-For") or request.remote_addr or ""
        if "," in ip:
            ip = ip.split(",")[0].strip()

        lang = (request.headers.get("Accept-Language") or "").split(",")[0].strip()[:20]
        ref = (request.headers.get("Referer") or "").strip()[:100]
        full_ua = ua[:300] + (f" | Lang: {lang}" if lang else "") + (f" | Ref: {ref}" if ref else "")

        now_ist = datetime.now(IST).strftime("%d %b %Y, %I:%M:%S %p")

        con = db()
        con.execute("""
            CREATE TABLE IF NOT EXISTS visitor_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT,
                ip_address TEXT,
                user_agent TEXT,
                source TEXT
            )
        """)
        con.execute(
            "INSERT INTO visitor_logs (timestamp, ip_address, user_agent, source) VALUES (?, ?, ?, ?)",
            (now_ist, ip, full_ua, source)
        )
        # സുരക്ഷയ്ക്കായി ഏറ്റവും പുതിയ 50,000 ലോഗുകൾ മാത്രം നിലനിർത്തുന്നു (~10 MB max)
        con.execute("""
            DELETE FROM visitor_logs
            WHERE id NOT IN (SELECT id FROM visitor_logs ORDER BY id DESC LIMIT 50000)
        """)
        con.commit()
    except Exception:
        pass


@bp.get("/")
def index():
    log_visit()
    cfg, site = current_app.config, content.get_site()
    st = content.get_strings()
    return render_template("index.html", site=site, v=content.view(site, cfg), cfg=cfg, candle_list=candles.active(db()),
                           js_strings={k: {"en": st[k]["en"], "ml": st[k]["ml"]} for k in content.JS_KEYS})


@bp.get("/media/<name>")
def media(name):
    if not NAME_RE.fullmatch(name):
        abort(404)

    if name.endswith(".webp"):
        mime_type = "image/webp"
    elif name.endswith(".mp4"):
        mime_type = "video/mp4"
    elif name.endswith(".webm"):
        mime_type = "video/webm"
    else:
        abort(404)

    r = send_from_directory(
        current_app.config["UPLOAD_DIR"],
        name,
        mimetype=mime_type,
        conditional=True,
        max_age=31536000
    )

    r.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    r.headers["Content-Disposition"] = "inline"
    return r


@bp.get("/api/candles")
def api_candles():
    cfg = current_app.config
    return jsonify(candles=[{"id": r["id"], "name": r["name"]} for r in candles.active(db())], max=cfg["CANDLE_MAX"], hours=cfg["CANDLE_HOURS"])


@bp.post("/api/candles")
def api_light():
    cfg = current_app.config
    if not same_origin():
        abort(403)
    if not request.is_json:
        abort(415)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    if request.headers.get("X-Forwarded-For") and not cfg["TRUSTED_PROXIES"] and not _warned[0]:
        _warned[0] = True
        current_app.logger.warning("X-Forwarded-For header seen but TRUSTED_PROXIES=0. Behind a proxy, set TRUSTED_PROXIES=1 or every visitor looks like the same person to the rate limiter.")
    key = ip_key()
    if candle_limiter.blocked(key, 1, cfg["CANDLE_COOLDOWN_SEC"]):
        return jsonify(error="rate"), 429
    name = candles.clean_name(data.get("name"))
    try:
        cid = candles.light(db(), name, cfg["CANDLE_MAX"], cfg["CANDLE_HOURS"])
    except RuntimeError:
        return jsonify(error="busy"), 503
    candle_limiter.add(key, cfg["CANDLE_COOLDOWN_SEC"])
    return jsonify(id=cid, name=name), 201


@bp.get("/robots.txt")
def robots():
    body = "User-agent: *\nDisallow: /admin\n" if current_app.config["ALLOW_INDEXING"] else "User-agent: *\nDisallow: /\n"
    return Response(body, mimetype="text/plain")


@bp.get("/healthz")
def healthz():
    return jsonify(ok=True)