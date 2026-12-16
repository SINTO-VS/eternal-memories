import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    jsonify,
    render_template,
    request,
    send_from_directory,
)

from . import candles, content
from .auth import candle_limiter, ip_key
from .db import db, now_iso, prune_visitor_logs
from .media import NAME_RE

bp = Blueprint("public", __name__)
_warned = [False]
IST = timezone(timedelta(hours=5, minutes=30))
_DEDUP_SEC = 60
_MAX_DEDUP_KEYS = 5000
_PRUNE_INTERVAL_SEC = 3600


def _visit_state():
    st = current_app.extensions.get("visit_state")
    if st is None:
        st = {"lock": threading.Lock(), "dedup": {}, "count": 0, "last_prune": 0.0}
        current_app.extensions["visit_state"] = st
    return st


def same_origin():
    """The candle form is public and cookie-free, so we check the request really comes from our own pages."""
    site = request.headers.get("Sec-Fetch-Site")  # set by the browser itself; a web page cannot forge it
    if site:
        return site == "same-origin"
    o = request.headers.get("Origin") or request.headers.get("Referer") or ""  # older browsers
    if not o or o == "null":
        return False
    p = urlparse(o)
    return bool(p.scheme and p.netloc) and p.scheme == request.scheme and p.netloc == request.host


def _safe_ref_origin(raw_ref):
    if not raw_ref:
        return ""
    p = urlparse(raw_ref)
    if p.scheme in ("http", "https") and p.hostname:
        host = p.hostname
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        try:
            port = p.port
        except ValueError:
            return ""
        default_port = 80 if p.scheme == "http" else 443
        suffix = f":{port}" if port is not None and port != default_port else ""
        return f"{p.scheme}://{host}{suffix}"[:100]
    return ""


def log_visit():
    """Logs human visitors (both QR-tagged and Direct) into SQLite with bounded dedup and retention."""
    try:
        ua = (request.headers.get("User-Agent") or "").strip()
        if not ua:
            return
        ua_low = ua.lower()
        if any(b in ua_low for b in ("bot", "spider", "crawler", "headless", "python-requests", "curl", "uptime")):
            return

        raw_src = (request.args.get("source") or request.args.get("s") or "").strip().lower()
        source = "QR-tagged visit" if raw_src == "qr" else "Direct Link"

        # Trust only request.remote_addr (normalized by ProxyFix when TRUSTED_PROXIES > 0)
        ip = (request.remote_addr or "")[:64]

        st = _visit_state()
        now_ts = time.time()
        should_prune = False
        with st["lock"]:
            dedup = st["dedup"]
            dkey = (ip, source)
            if now_ts - dedup.get(dkey, 0) < _DEDUP_SEC:
                return
            if len(dedup) >= _MAX_DEDUP_KEYS:
                cutoff_ts = now_ts - _DEDUP_SEC
                dedup = {k: t for k, t in dedup.items() if t > cutoff_ts}
                while len(dedup) >= _MAX_DEDUP_KEYS:
                    oldest = min(dedup, key=dedup.get)
                    dedup.pop(oldest, None)
                st["dedup"] = dedup
            dedup[dkey] = now_ts
            st["count"] += 1
            if (st["count"] % 50 == 0) or (now_ts - st["last_prune"] >= _PRUNE_INTERVAL_SEC):
                st["last_prune"] = now_ts
                should_prune = True

        lang = (request.headers.get("Accept-Language") or "").split(",")[0].strip()[:20]
        ref = _safe_ref_origin((request.headers.get("Referer") or "").strip())
        full_ua = ua[:300] + (f" | Lang: {lang}" if lang else "") + (f" | Ref: {ref}" if ref else "")
        now_ist = datetime.now(IST).strftime("%d %b %Y, %I:%M:%S %p")
        created_utc = now_iso()

        con = db()
        con.execute(
            "INSERT INTO visitor_logs (timestamp, ip_address, user_agent, source, created_at) VALUES (?, ?, ?, ?, ?)",
            (now_ist, ip, full_ua, source, created_utc),
        )
        if should_prune:
            prune_visitor_logs(con, current_app.config.get("VISITOR_LOG_RETENTION_DAYS", 90))
    except Exception:
        current_app.logger.exception("Visitor logging failed")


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
    if not candle_limiter.try_acquire(key, 1, cfg["CANDLE_COOLDOWN_SEC"]):
        return jsonify(error="rate"), 429
    name = candles.clean_name(data.get("name"))
    try:
        cid = candles.light(db(), name, cfg["CANDLE_MAX"], cfg["CANDLE_HOURS"])
    except RuntimeError:
        candle_limiter.refund(key)
        return jsonify(error="busy"), 503
    except Exception:
        candle_limiter.refund(key)
        raise
    return jsonify(id=cid, name=name), 201


@bp.get("/robots.txt")
def robots():
    body = "User-agent: *\nDisallow: /admin\n" if current_app.config["ALLOW_INDEXING"] else "User-agent: *\nDisallow: /\n"
    return Response(body, mimetype="text/plain")


@bp.get("/healthz")
def healthz():
    return jsonify(ok=True)
