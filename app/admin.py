import os
import sqlite3
import tempfile
import time
import zipfile
from datetime import date
from pathlib import Path

from flask import (
    Blueprint,
    abort,
    current_app,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
)

from . import auth, candles, content, media
from .auth import admin_required, csrf_required
from .db import audit, db, prune_visitor_logs

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/login", methods=["GET", "POST"])
def login():
    cfg = current_app.config

    def page(error="", status=200):
        return render_template("admin/login.html", token=auth.login_token(), totp=bool(cfg["TOTP_SECRET"]), error=error), status

    if request.method == "GET":
        return page()
    tok = request.form.get("t") or request.form.get("csrf")
    if not auth.login_token_ok(tok):
        abort(400)
    key = auth.ip_key()
    if not auth.login_limiter.try_acquire(key, cfg["LOGIN_MAX_FAILURES"], cfg["LOGIN_LOCKOUT_SEC"]):
        return page("Too many attempts. Please wait a while and try again.", 429)
    if not auth.check_credentials(request.form.get("username"), request.form.get("password"), request.form.get("code")):
        audit("login failed")
        time.sleep(0.4)
        return page("Wrong username, password or code.", 401)
    auth.login_limiter.clear(key)
    token = auth.create_session()
    audit("login ok")
    resp = redirect("/admin/")
    resp.set_cookie(auth.COOKIE, token, httponly=True, samesite="Strict", secure=cfg["SECURE_COOKIES"], path="/admin")
    return resp


@bp.post("/logout")
@admin_required
@csrf_required
def logout():
    auth.destroy_session()
    resp = redirect("/admin/login")
    resp.delete_cookie(auth.COOKIE, path="/admin")
    return resp


@bp.get("/")
@admin_required
def dashboard():
    cfg, con = current_app.config, db()
    st = content.get_strings()
    boot = {
        "csrf": g.csrf, "site": content.get_site(), "media": media.all_media(con),
        "strings": [{"key": k, "en": v["en"], "ml": v["ml"], "den": v["den"], "dml": v["dml"]} for k, v in st.items()],
        "candles": [{"id": r["id"], "name": r["name"], "at": r["created_at"]} for r in candles.active(con)],
        "audit": [{"at": r["at"], "event": r["event"]} for r in con.execute("SELECT at,event FROM audit ORDER BY id DESC LIMIT 15")],
        "limits": {
            "image_mb": cfg["MAX_IMAGE_BYTES"] // 1048576,
            "video_mb": cfg["MAX_VIDEO_BYTES"] // 1048576,
            "candle_max": cfg["CANDLE_MAX"],
            "candle_hours": cfg["CANDLE_HOURS"],
            **content.LIMITS,
        },
    }
    return render_template("admin/dashboard.html", boot=boot, csrf=g.csrf, totp=bool(cfg["TOTP_SECRET"]))


@bp.post("/save/<section>")
@admin_required
@csrf_required
def save(section):
    con = db()
    payload = request.get_json(silent=True)
    if section == "strings":
        try:
            upd = content.save_section(con, section, payload)
        except ValueError as e:
            return jsonify(error=str(e)), 400
    else:
        with media.storage_lock:
            try:
                upd = content.save_section(con, section, payload)
            except ValueError as e:
                return jsonify(error=str(e)), 400
            try:
                media.gc_media(con, current_app.config["UPLOAD_DIR"], content.media_refs(content.get_site(con)))
            except Exception:
                current_app.logger.exception("Media cleanup failed after save")
    audit("saved " + section)
    return jsonify(ok=True, updated=upd)


@bp.post("/upload")
@admin_required
@csrf_required
def upload():
    cfg, f, kind = current_app.config, request.files.get("file"), request.form.get("kind", "image")
    if not f or kind not in ("image", "video"):
        abort(400)
    try:
        if kind == "image":
            info = media.save_image(f.stream, db(), cfg["UPLOAD_DIR"], cfg["MAX_IMAGE_BYTES"], cfg["MAX_UPLOAD_TOTAL_BYTES"])
        else:
            info = media.save_video(f.stream, db(), cfg["UPLOAD_DIR"], cfg["MAX_VIDEO_BYTES"], cfg["MAX_UPLOAD_TOTAL_BYTES"])
    except ValueError as e:
        return jsonify(error=str(e)), 400
    audit("uploaded " + kind)
    return jsonify(info)


@bp.post("/candles/<int:cid>/delete")
@admin_required
@csrf_required
def candle_delete(cid):
    db().execute("DELETE FROM candles WHERE id=?", (cid,))
    audit("removed a candle")
    return jsonify(ok=True)


@bp.post("/backup")
@admin_required
@csrf_required
def backup():
    cfg = current_app.config
    audit("downloaded backup")
    db().commit()
    snap_path = None
    out = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as snap:
            snap_path = snap.name
        out = tempfile.SpooledTemporaryFile(max_size=2 * 1024 * 1024)  # noqa: SIM115
        with media.storage_lock:
            src, dst = None, None
            try:
                src = sqlite3.connect(cfg["DATABASE_PATH"])
                dst = sqlite3.connect(snap_path)
                src.backup(dst)
                dst.execute("DELETE FROM admin_sessions")  # never export login sessions
                dst.commit()
            finally:
                if dst is not None:
                    dst.close()
                if src is not None:
                    src.close()
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
                z.write(snap_path, "memorial.db")
                for p in sorted(Path(cfg["UPLOAD_DIR"]).glob("*")):
                    if p.is_file() and p.name != ".gitkeep" and not p.name.endswith(".part"):
                        z.write(p, "uploads/" + p.name)
    except BaseException:
        if out is not None:
            out.close()
        raise
    finally:
        if snap_path and os.path.exists(snap_path):
            os.unlink(snap_path)
    out.seek(0)
    return send_file(out, mimetype="application/zip", as_attachment=True, download_name=f"memorial-backup-{date.today().isoformat()}.zip")


def parse_ua(ua_str):
    """Extracts approximate Device/OS and Browser names from User-Agent string."""
    u = ua_str or ""
    ul = u.lower()
    if "iphone" in ul:
        dev = "iPhone (iOS)"
    elif "ipad" in ul:
        dev = "iPad (iOS)"
    elif "android" in ul:
        dev = "Android Phone"
        if "build/" in ul:
            try:
                part = u.split("Build/")[0].split(";")[-1].strip()
                if part:
                    dev = f"Android ({part})"
            except (ValueError, IndexError):
                dev = "Android"
    elif "windows" in ul:
        dev = "Windows PC"
    elif "macintosh" in ul or "mac os" in ul:
        dev = "Mac"
    elif "linux" in ul:
        dev = "Linux PC"
    else:
        dev = "Other Device"

    if "whatsapp" in ul:
        br = "WhatsApp Browser"
    elif "instagram" in ul:
        br = "Instagram Browser"
    elif "fbav" in ul or "fban" in ul:
        br = "Facebook Browser"
    elif "edg/" in ul:
        br = "Microsoft Edge"
    elif "opr/" in ul or "opera" in ul:
        br = "Opera"
    elif "firefox/" in ul:
        br = "Firefox"
    elif "chrome/" in ul and "safari/" in ul:
        br = "Chromium-based Browser"
    elif "safari/" in ul:
        br = "Safari"
    else:
        br = "Web Browser"
    return dev, br


@bp.get("/visitors")
@admin_required
def visitors():
    con = db()
    days = current_app.config.get("VISITOR_LOG_RETENTION_DAYS", 90)
    prune_visitor_logs(con, days)

    flt = request.args.get("filter", "all").lower()
    if flt not in ("all", "qr", "direct"):
        flt = "all"

    counts = con.execute(
        "SELECT COUNT(*) AS total, SUM(CASE WHEN lower(source) LIKE 'qr%' THEN 1 ELSE 0 END) AS qr FROM visitor_logs"
    ).fetchone()
    total_count = counts["total"] or 0
    qr_count = counts["qr"] or 0
    direct_count = total_count - qr_count

    display_limit = 1000
    if flt == "qr":
        raw_rows = con.execute(
            "SELECT id, timestamp, ip_address, user_agent, source FROM visitor_logs WHERE lower(source) LIKE 'qr%' ORDER BY id DESC LIMIT ?",
            (display_limit,),
        ).fetchall()
    elif flt == "direct":
        raw_rows = con.execute(
            "SELECT id, timestamp, ip_address, user_agent, source FROM visitor_logs WHERE lower(source) NOT LIKE 'qr%' ORDER BY id DESC LIMIT ?",
            (display_limit,),
        ).fetchall()
    else:
        raw_rows = con.execute(
            "SELECT id, timestamp, ip_address, user_agent, source FROM visitor_logs ORDER BY id DESC LIMIT ?",
            (display_limit,),
        ).fetchall()

    entries = []
    for idx, r in enumerate(raw_rows, start=1):
        src_val = r["source"] or "Direct Link"
        is_qr = src_val.lower().startswith("qr")
        dev, br = parse_ua(r["user_agent"] or "")
        entries.append({
            "idx": idx,
            "timestamp": r["timestamp"] or "",
            "source": src_val,
            "is_qr": is_qr,
            "ip": r["ip_address"] or "",
            "dev": dev,
            "br": br,
            "ua": r["user_agent"] or "",
        })

    return render_template(
        "admin/visitors.html",
        flt=flt,
        total_count=total_count,
        qr_count=qr_count,
        direct_count=direct_count,
        entries=entries,
        display_limit=display_limit,
        retention_days=days,
    )
