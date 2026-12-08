import io
import os
import sqlite3
import tempfile
import time
import zipfile
from datetime import date
from pathlib import Path
from flask import Blueprint, render_template, request, jsonify, abort, current_app, redirect, g, send_file, Response, url_for
from markupsafe import escape
from . import auth, content, media
from .db import db, audit
from .auth import admin_required, csrf_required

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
    if auth.login_limiter.blocked(key, cfg["LOGIN_MAX_FAILURES"], cfg["LOGIN_LOCKOUT_SEC"]):
        return page("Too many attempts. Please wait a while and try again.", 429)
    if not auth.check_credentials(request.form.get("username"), request.form.get("password"), request.form.get("code")):
        auth.login_limiter.add(key, cfg["LOGIN_LOCKOUT_SEC"])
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
        "candles": [{"id": r["id"], "name": r["name"], "at": r["created_at"]} for r in __import__("app.candles", fromlist=["x"]).active(con)],
        "audit": [{"at": r["at"], "event": r["event"]} for r in con.execute("SELECT at,event FROM audit ORDER BY id DESC LIMIT 15")],
        "limits": {"image_mb": cfg["MAX_IMAGE_BYTES"] // 1048576, "video_mb": cfg["MAX_VIDEO_BYTES"] // 1048576, "candle_max": cfg["CANDLE_MAX"], "candle_hours": cfg["CANDLE_HOURS"]},
    }
    return render_template("admin/dashboard.html", boot=boot, csrf=g.csrf, totp=bool(cfg["TOTP_SECRET"]))


@bp.post("/save/<section>")
@admin_required
@csrf_required
def save(section):
    con = db()
    try:
        upd = content.save_section(con, section, request.get_json(silent=True))
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if section != "strings":
        media.gc_media(con, current_app.config["UPLOAD_DIR"], content.media_refs(content.get_site(con)))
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
            info = media.save_image(f.stream, db(), cfg["UPLOAD_DIR"], cfg["MAX_IMAGE_BYTES"])
        else:
            info = media.save_video(f.stream, db(), cfg["UPLOAD_DIR"], cfg["MAX_VIDEO_BYTES"])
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
    snap = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    snap.close()
    src, dst = sqlite3.connect(cfg["DATABASE_PATH"]), sqlite3.connect(snap.name)
    src.backup(dst)
    src.close()
    dst.execute("DELETE FROM admin_sessions")  # never export login sessions
    dst.commit()
    dst.close()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(snap.name, "memorial.db")
        for p in sorted(Path(cfg["UPLOAD_DIR"]).glob("*")):
            if p.is_file() and not p.name.endswith(".part"):
                z.write(p, "uploads/" + p.name)
    os.unlink(snap.name)
    out.seek(0)
    return send_file(out, mimetype="application/zip", as_attachment=True, download_name=f"memorial-backup-{date.today().isoformat()}.zip")


def parse_ua(ua_str):
    """Extracts readable Device/OS and Browser names from User-Agent string."""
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
            except Exception:
                pass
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
        br = "Chrome / Brave"
    elif "safari/" in ul:
        br = "Safari"
    else:
        br = "Web Browser"
    return dev, br


@bp.get("/visitors")
@admin_required
def visitors():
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
    flt = request.args.get("filter", "all").lower()
    rows = con.execute("SELECT id, timestamp, ip_address, user_agent, source FROM visitor_logs ORDER BY id DESC LIMIT 1000").fetchall()

    total_count = len(rows)
    qr_count = sum(1 for r in rows if (r["source"] or "").lower().startswith("qr"))
    direct_count = total_count - qr_count

    if flt == "qr":
        rows = [r for r in rows if (r["source"] or "").lower().startswith("qr")]
    elif flt == "direct":
        rows = [r for r in rows if not (r["source"] or "").lower().startswith("qr")]

    css_url = url_for("static", filename="css/admin.css")
    fav_url = url_for("static", filename="favicon.svg")

    tr_list = []
    for idx, r in enumerate(rows, start=1):
        src_val = r["source"] or "Direct Link"
        is_qr = src_val.lower().startswith("qr")
        badge_cls = "vbadge qr" if is_qr else "vbadge"
        dev, br = parse_ua(r["user_agent"] or "")
        tr_list.append(
            f"<tr>"
            f"<td>{idx}</td>"
            f"<td>{escape(r['timestamp'] or '')}</td>"
            f"<td><span class='{badge_cls}'>{escape(src_val)}</span></td>"
            f"<td><code>{escape(r['ip_address'] or '')}</code></td>"
            f"<td><strong>{escape(dev)}</strong><br><small>{escape(br)}</small></td>"
            f"<td class='vua'>{escape(r['user_agent'] or '')}</td>"
            f"</tr>"
        )

    table_body = "".join(tr_list) if tr_list else "<tr><td colspan='6'>No visitor records found for this filter.</td></tr>"

    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Visitor Logs — Estate Administrator</title><meta name="robots" content="noindex, nofollow">
<link rel="icon" href="{fav_url}" type="image/svg+xml">
<link rel="stylesheet" href="{css_url}"></head>
<body>
<header class="top vtop">
  <div>
    <h1>Visitor Activity Sheet</h1>
    <p class="muted">Detailed log of visitors who scanned the gravestone QR code or opened the website link.</p>
  </div>
  <div class="acts">
    <a class="btn" href="/admin/">← Back to Admin</a>
  </div>
</header>
<main class="wrap vwrap">
  <div class="pickrow vbar">
    <a class="btn {'p' if flt == 'all' else ''}" href="/admin/visitors?filter=all">All Visits ({total_count})</a>
    <a class="btn {'p' if flt == 'qr' else ''}" href="/admin/visitors?filter=qr">QR Code Scans ({qr_count})</a>
    <a class="btn {'p' if flt == 'direct' else ''}" href="/admin/visitors?filter=direct">Direct Link ({direct_count})</a>
  </div>
  <div class="vscroll">
    <table class="vtable">
      <thead>
        <tr>
          <th>No.</th>
          <th>Date &amp; Time (IST)</th>
          <th>Entry Source</th>
          <th>IP Address</th>
          <th>Device &amp; Browser</th>
          <th>Full Technical Details (User-Agent / Lang)</th>
        </tr>
      </thead>
      <tbody>
        {table_body}
      </tbody>
    </table>
  </div>
</main>
</body></html>"""
    return Response(html, mimetype="text/html")