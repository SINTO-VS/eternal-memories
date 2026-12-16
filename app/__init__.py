import io
import logging
from pathlib import Path

from flask import Flask, abort, jsonify, render_template, request
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from . import db as dbm
from .config import load_config

CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; media-src 'self'; "
       "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'; manifest-src 'self'")
MESSAGES = {400: "Bad request", 403: "Not allowed", 404: "Page not found", 413: "File too large", 415: "Unsupported request", 429: "Too many requests", 500: "Something went wrong"}


def create_app(overrides=None):
    cfg = load_config(overrides)
    app = Flask(__name__)
    app.config.update(cfg)
    app.config["MAX_CONTENT_LENGTH"] = cfg["MAX_VIDEO_BYTES"] + 2 * 1024 * 1024
    if cfg["TRUSTED_PROXIES"]:
        n = cfg["TRUSTED_PROXIES"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=n, x_proto=n, x_host=n)
    Path(cfg["UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    from .media import cleanup_stale_parts
    cleanup_stale_parts(cfg["UPLOAD_DIR"])
    Path(cfg["DATABASE_PATH"]).parent.mkdir(parents=True, exist_ok=True)
    dbm.init_db(cfg["DATABASE_PATH"], cfg["VISITOR_LOG_RETENTION_DAYS"])
    app.teardown_appcontext(dbm.close_db)
    from . import admin, content, public
    content.register(app)
    app.register_blueprint(public.bp)
    app.register_blueprint(admin.bp)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    @app.before_request
    def enforce_body_limits():
        if request.method not in ("POST", "PUT", "PATCH"):
            return
        p = request.path
        if p == "/admin/upload":
            return  # governed by MAX_CONTENT_LENGTH and per-type limits in media.py
        if p == "/api/candles":
            limit = 4 * 1024
        elif p.startswith("/admin/save/"):
            limit = 512 * 1024
        else:
            limit = 16 * 1024
        raw_cl = (request.environ.get("CONTENT_LENGTH") or "").strip()
        has_te = bool(request.environ.get("HTTP_TRANSFER_ENCODING"))
        if raw_cl and not has_te:
            try:
                cl = int(raw_cl)
            except ValueError:
                abort(400)
            if cl < 0:
                abort(400)
            if cl > limit:
                abort(413)
            return
        # Unknown-length / chunked WSGI body (even when Transfer-Encoding was stripped by the WSGI server)
        stream = request.environ.get("wsgi.input")
        if stream is None:
            return
        buf = bytearray()
        while len(buf) <= limit:
            chunk = stream.read(limit + 1 - len(buf))
            if not chunk:
                break
            buf.extend(chunk)
        if len(buf) > limit:
            abort(413)
        raw = bytes(buf)
        request.environ["wsgi.input"] = io.BytesIO(raw)
        request.environ["CONTENT_LENGTH"] = str(len(raw))
        request.environ.pop("HTTP_TRANSFER_ENCODING", None)

    @app.after_request
    def headers(resp):
        h = resp.headers
        h["Content-Security-Policy"] = CSP
        h["X-Content-Type-Options"] = "nosniff"
        h["X-Frame-Options"] = "DENY"
        h["Referrer-Policy"] = "same-origin"
        h["Permissions-Policy"] = "geolocation=(), camera=(), microphone=(), payment=(), usb=()"
        h["Cross-Origin-Opener-Policy"] = "same-origin"
        h["Cross-Origin-Resource-Policy"] = "same-origin"
        if request.is_secure:
            h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.path.startswith(("/admin", "/api")):
            h["Cache-Control"] = "no-store"
        return resp

    @app.errorhandler(Exception)
    def fail(e):
        code = e.code if isinstance(e, HTTPException) else 500
        if code == 500:
            app.logger.exception("Unhandled error")  # details stay in the server log, never on the page
        if request.path.startswith(("/api/", "/admin/save", "/admin/upload", "/admin/candles")) or request.is_json:
            return jsonify(error=MESSAGES.get(code, "Error")), code
        return render_template("error.html", code=code, message=MESSAGES.get(code, "Error")), code

    return app
