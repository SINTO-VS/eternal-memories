import base64
import io
import os
import re
import secrets
import sqlite3
import tempfile
import threading
import time
import zipfile
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from PIL import Image

from app import auth, candles, content, create_app, media, public
from app import config as app_config
from app import db as dbm
from app.config import ConfigError, load_config

PW = "correct horse battery"


def make_app(tmp_path, **extra):
    auth.login_limiter.h.clear()
    auth.candle_limiter.h.clear()
    auth._last_counter[0] = -1
    cfg = {
        "APP_ENV": "testing",
        "SECRET_KEY": "x" * 40,
        "ADMIN_USERNAME": "owner",
        "ADMIN_PASSWORD": PW,
        "DATABASE_PATH": str(tmp_path / "t.db"),
        "UPLOAD_DIR": str(tmp_path / "up"),
        "CANDLE_COOLDOWN_MINUTES": "0",
        "MAX_ACTIVE_CANDLES": "5",
    }
    cfg.update(extra)
    return create_app(cfg)


@pytest.fixture()
def app(tmp_path):
    return make_app(tmp_path)


@pytest.fixture()
def client(app):
    return app.test_client()


def login(c, pw=PW, user="owner"):
    tok = re.search(r'name="t" value="([^"]+)"', c.get("/admin/login").get_data(as_text=True)).group(1)
    return c.post("/admin/login", data={"t": tok, "username": user, "password": pw})


def csrf(c):
    return re.search(r'name="csrf" value="([^"]+)"', c.get("/admin/").get_data(as_text=True)).group(1)


def save(c, section, data, token=None):
    return c.post(f"/admin/save/{section}", json=data, headers={"X-CSRF-Token": token or csrf(c)})


def png(w=40, h=30, color=(200, 30, 30)):
    b = io.BytesIO()
    Image.new("RGB", (w, h), color).save(b, "PNG")
    return b.getvalue()


def upload(c, data, name="a.png", kind="image", token=None):
    return c.post(
        "/admin/upload",
        data={"file": (io.BytesIO(data), name), "kind": kind},
        headers={"X-CSRF-Token": token or csrf(c)},
        content_type="multipart/form-data",
    )


def test_public_page_and_security_headers(client):
    r = client.get("/")
    assert r.status_code == 200
    h = r.headers
    assert "script-src 'self'" in h["Content-Security-Policy"] and "'unsafe-inline'" not in h["Content-Security-Policy"]
    assert h["X-Content-Type-Options"] == "nosniff" and h["X-Frame-Options"] == "DENY"
    assert "Set-Cookie" not in h  # visitors get no cookies at all
    assert h["Referrer-Policy"] == "same-origin"  # "no-referrer" would make browsers send Origin: null and break the candle form
    assert b"noindex" in r.data


def test_admin_requires_login(client):
    assert client.get("/admin/").status_code == 302
    assert client.post("/admin/save/identity", json={}).status_code == 401
    assert client.post("/admin/upload").status_code == 401
    assert client.post("/admin/backup").status_code == 401


def test_wrong_password_then_lockout(client):
    for _ in range(5):
        assert login(client, pw="wrong-password").status_code == 401
    assert login(client).status_code == 429  # even the right password is refused while locked


def test_login_cookie_flags_and_session(client):
    r = login(client)
    assert r.status_code == 302
    sc = r.headers["Set-Cookie"]
    assert "HttpOnly" in sc and "SameSite=Strict" in sc and "Path=/admin" in sc
    assert client.get("/admin/").status_code == 200


def test_wrong_username_rejected(client):
    assert login(client, user="intruder").status_code == 401


def test_csrf_required_on_save(client):
    login(client)
    assert client.post("/admin/save/identity", json={"name": "A"}).status_code == 403
    assert client.post("/admin/save/identity", json={"name": "A"}, headers={"X-CSRF-Token": "forged"}).status_code == 403
    assert save(client, "identity", {"name": "Mary"}).status_code == 200


def test_xss_is_escaped_on_public_page(client):
    login(client)
    save(client, "identity", {"name": "<script>alert(1)</script>", "quote": {"en": "<img src=x onerror=alert(1)>", "ml": ""}})
    save(client, "story", {"bio": {"en": "<b onmouseover=alert(1)>hi</b>", "ml": ""}, "chapters": []})
    html = client.get("/").get_data(as_text=True)
    assert "<script>alert(1)" not in html and "<img src=x" not in html and "<b onmouseover" not in html
    assert "&lt;script&gt;" in html


def test_candle_names_are_escaped(client):
    r = client.post("/api/candles", json={"name": "<script>x</script>"}, headers={"Origin": "http://localhost"})
    assert r.status_code == 201
    assert "<script>x" not in client.get("/").get_data(as_text=True)


def test_upload_rejects_non_images(client):
    login(client)
    t = csrf(client)
    assert upload(client, b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", "x.svg", token=t).status_code == 400
    assert upload(client, b"<?php system($_GET['c']); ?>", "shell.png", token=t).status_code == 400
    assert upload(client, b"\x00" * 100, "zero.png", token=t).status_code == 400
    assert upload(client, b"", "empty.png", token=t).status_code == 400
    gif = io.BytesIO()
    Image.new("P", (4, 4)).save(gif, "GIF")
    assert upload(client, gif.getvalue(), "a.gif", token=t).status_code == 400


def test_upload_size_limit(tmp_path):
    c = make_app(tmp_path, MAX_IMAGE_MB="1").test_client()
    login(c)
    big = io.BytesIO()
    Image.effect_noise((1200, 1200), 90).convert("RGB").save(big, "PNG")
    assert len(big.getvalue()) > 1048576
    assert upload(c, big.getvalue()).status_code == 400


def test_upload_reencodes_and_strips_metadata(client, app):
    login(client)
    img = Image.new("RGB", (64, 48), (10, 120, 200))
    ex = Image.Exif()
    ex[0x010F] = "SecretPhoneMaker"
    ex[0x8825] = {1: "N", 2: (10.0, 20.0, 30.0)}  # GPS block
    b = io.BytesIO()
    img.save(b, "JPEG", exif=ex)
    assert b"SecretPhoneMaker" in b.getvalue()
    r = upload(client, b.getvalue(), "photo.jpg")
    assert r.status_code == 200
    info = r.get_json()
    for name in (info["url"], info["thumb"]):
        f = Path(app.config["UPLOAD_DIR"]) / name.split("/")[-1]
        raw = f.read_bytes()
        assert raw[:4] == b"RIFF" and b"SecretPhoneMaker" not in raw and b"EXIF" not in raw
        with Image.open(f) as im:
            assert im.format == "WEBP" and not im.getexif()
    served = client.get(info["url"])
    assert served.status_code == 200 and served.headers["Content-Type"] == "image/webp" and served.headers["X-Content-Type-Options"] == "nosniff"


def test_media_path_traversal_blocked(client):
    for p in ["/media/../.env", "/media/..%2f..%2fapp%2f__init__.py", "/media/abc.webp", "/media/%2e%2e/%2e%2e/etc/passwd", "/media/" + "a" * 32 + ".php"]:
        assert client.get(p).status_code == 404


def test_video_validation(client, app):
    login(client)
    t = csrf(client)
    assert upload(client, b"not a video at all, just text....", "v.mp4", "video", t).status_code == 400
    mp4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 200
    r = upload(client, mp4, "v.mp4", "video", t)
    assert r.status_code == 200 and r.get_json()["url"].endswith(".mp4")
    assert client.get(r.get_json()["url"]).headers["X-Content-Type-Options"] == "nosniff"


def test_candles_cap_fifo_and_expiry(client, app):
    names = [f"n{i}" for i in range(8)]
    for n in names:
        assert client.post("/api/candles", json={"name": n}, headers={"Origin": "http://localhost"}).status_code == 201
    got = [c["name"] for c in client.get("/api/candles").get_json()["candles"]]
    assert len(got) == 5 and got[0] == "n7" and "n0" not in got and "n2" not in got  # newest first, oldest retired
    con = sqlite3.connect(app.config["DATABASE_PATH"])
    con.execute("UPDATE candles SET expires_at='2000-01-01T00:00:00Z'")
    con.commit()
    con.close()
    assert client.get("/api/candles").get_json()["candles"] == []


def test_candle_api_input_rules(client):
    H = {"Origin": "http://localhost"}
    assert client.post("/api/candles", json={"name": "a"}).status_code == 403  # no Origin
    assert client.post("/api/candles", json={"name": "a"}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/candles", json={"name": "a"}, headers={"Origin": "null"}).status_code == 403
    assert client.post("/api/candles", json={"name": "a"}, headers={"Sec-Fetch-Site": "cross-site", "Origin": "http://localhost"}).status_code == 403
    assert client.post("/api/candles", json={"name": "a"}, headers={"Sec-Fetch-Site": "same-site"}).status_code == 403
    assert client.post("/api/candles", json={"name": "ok"}, headers={"Sec-Fetch-Site": "same-origin"}).status_code == 201
    assert client.post("/api/candles", data="name=a", headers=H).status_code == 415
    assert client.post("/api/candles", json=["x"], headers=H).status_code == 400
    r = client.post("/api/candles", json={"name": "A\x00B\u202eC" + "z" * 100}, headers=H)
    assert r.status_code == 201 and len(r.get_json()["name"]) <= 50 and "\x00" not in r.get_json()["name"] and "\u202e" not in r.get_json()["name"]


def test_candle_cooldown(tmp_path):
    c = make_app(tmp_path, CANDLE_COOLDOWN_MINUTES="3").test_client()
    H = {"Origin": "http://localhost"}
    assert c.post("/api/candles", json={"name": "a"}, headers=H).status_code == 201
    assert c.post("/api/candles", json={"name": "b"}, headers=H).status_code == 429


def test_failed_candle_is_not_counted(client, monkeypatch):
    monkeypatch.setattr(candles, "light", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("database busy")))
    assert client.post("/api/candles", json={"name": "x"}, headers={"Origin": "http://localhost"}).status_code == 503
    assert client.get("/api/candles").get_json()["candles"] == []


def test_content_validation(client):
    login(client)
    assert save(client, "visit", {"email": "not-an-email"}).status_code == 400
    assert save(client, "nonsense", {}).status_code == 400
    ghost = "a" * 32
    assert save(client, "identity", {"name": "X", "portrait": ghost}).status_code == 200
    assert client.get("/").get_data(as_text=True).count(ghost) == 0
    assert save(client, "visit", {"email": "family@example.org", "rest_addr": "12 Church Road, Thrissur"}).status_code == 200
    html = client.get("/").get_data(as_text=True)
    assert "mailto:family@example.org" in html and "google.com/maps/search/?api=1&amp;query=12%20Church%20Road" in html


def test_empty_sections_hidden_until_filled(client):
    html = client.get("/").get_data(as_text=True)
    for s in ("story", "family", "life", "gallery", "visit"):
        assert f'id="{s}"' not in html
    login(client)
    save(client, "story", {"bio": {"en": "Hello", "ml": "ഹലോ"}, "chapters": []})
    assert 'id="story"' in client.get("/").get_data(as_text=True)
    save(client, "layout", {"layout": [{"key": "story", "on": False}]})
    assert 'id="story"' not in client.get("/").get_data(as_text=True)


def test_logout_kills_session(client):
    login(client)
    t = csrf(client)
    assert client.post("/admin/logout", data={"csrf": t}).status_code == 302
    assert client.get("/admin/").status_code == 302
    assert client.post("/admin/logout", data={"csrf": t}).status_code == 401


def test_idle_session_expires(client, app):
    login(client)
    con = sqlite3.connect(app.config["DATABASE_PATH"])
    con.execute("UPDATE admin_sessions SET last_seen = last_seen - 99999")
    con.commit()
    con.close()
    assert client.get("/admin/").status_code == 302


def test_backup_zip_has_data_but_no_sessions(client, app):
    login(client)
    save(client, "identity", {"name": "Backup Test"})
    assert client.post("/admin/backup").status_code == 403
    r = client.post("/admin/backup", data={"csrf": csrf(client)})
    assert r.status_code == 200 and r.mimetype == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.data))
    assert "memorial.db" in z.namelist()
    tmp = Path(app.config["UPLOAD_DIR"]).parent / "restored.db"
    tmp.write_bytes(z.read("memorial.db"))
    con = sqlite3.connect(tmp)
    assert con.execute("SELECT COUNT(*) FROM admin_sessions").fetchone()[0] == 0
    assert "Backup Test" in con.execute("SELECT value FROM settings WHERE key='site'").fetchone()[0]
    con.close()


def test_unused_uploads_are_cleaned_up(client, app):
    login(client)
    info = upload(client, png()).get_json()
    con = sqlite3.connect(app.config["DATABASE_PATH"])
    con.execute("UPDATE media SET created_at='2000-01-01T00:00:00Z'")
    con.commit()
    con.close()
    save(client, "identity", {"name": "x", "portrait": ""})
    assert client.get(info["url"]).status_code == 404


def test_errors_do_not_leak_details(app, client):
    @app.get("/boom")
    def boom():
        raise RuntimeError("secret path /etc/passwd")
    app.config["PROPAGATE_EXCEPTIONS"] = False
    r = client.get("/boom")
    assert r.status_code == 500 and b"secret" not in r.data and b"Traceback" not in r.data
    assert client.get("/nope").status_code == 404


def test_production_refuses_weak_settings():
    with pytest.raises(ConfigError):
        load_config({"APP_ENV": "production", "SECRET_KEY": "short", "ADMIN_USERNAME": "a", "ADMIN_PASSWORD": "pw"})
    with pytest.raises(ConfigError):
        load_config({"APP_ENV": "production", "SECRET_KEY": "k" * 40, "ADMIN_USERNAME": "owner", "ADMIN_PASSWORD": "a-long-strong-pass"})
    with pytest.raises(ConfigError):
        load_config({"APP_ENV": "production", "SECRET_KEY": "abcd" * 10, "ADMIN_USERNAME": "owner", "ADMIN_PASSWORD": "a-long-strong-pass"})
    ok = load_config({"APP_ENV": "production", "SECRET_KEY": secrets.token_hex(32), "ADMIN_USERNAME": "owner", "ADMIN_PASSWORD": "a-long-strong-pass"})
    assert ok["SECURE_COOKIES"] is True and ok["ADMIN_PW_HASH"].startswith(("scrypt:", "pbkdf2:"))
    assert "a-long-strong-pass" not in ok["ADMIN_PW_HASH"]


def test_totp_rfc6238_vector_and_replay():
    auth._last_counter[0] = -1
    secret = base64.b32encode(b"12345678901234567890").decode().rstrip("=")
    assert auth.totp_ok(secret, "287082", now=59)          # RFC 6238 test vector (T=59)
    assert not auth.totp_ok(secret, "287082", now=59)      # a code works only once
    assert not auth.totp_ok(secret, "000000", now=59)


def test_totp_required_at_login(tmp_path):
    secret = base64.b32encode(b"12345678901234567890").decode().rstrip("=")
    c = make_app(tmp_path, ADMIN_TOTP_SECRET=secret).test_client()
    assert login(c).status_code == 401                      # password alone is not enough
    assert "authenticator" in c.get("/admin/login").get_data(as_text=True)


def test_invalid_app_env_is_rejected():
    strong_key = secrets.token_hex(32)
    with pytest.raises(ConfigError):
        load_config({"APP_ENV": "prod", "SECRET_KEY": strong_key, "ADMIN_USERNAME": "owner", "ADMIN_PASSWORD": "a-long-strong-pass"})
    ok = load_config({"APP_ENV": "production", "COOKIE_SECURE": "0", "SECRET_KEY": strong_key, "ADMIN_USERNAME": "owner", "ADMIN_PASSWORD": "a-long-strong-pass"})
    assert ok["SECURE_COOKIES"] is True


def test_public_page_has_no_inline_styles(client):
    html = client.get("/").get_data(as_text=True)
    assert "style=" not in html


def test_expired_candle_names_are_deleted_on_read(client, app):
    r = client.post("/api/candles", json={"name": "OldGuest"}, headers={"Origin": "http://localhost"})
    assert r.status_code == 201
    con = sqlite3.connect(app.config["DATABASE_PATH"])
    con.execute("UPDATE candles SET expires_at='2000-01-01T00:00:00Z'")
    con.commit()
    con.close()
    assert client.get("/api/candles").get_json()["candles"] == []
    con = sqlite3.connect(app.config["DATABASE_PATH"])
    assert con.execute("SELECT COUNT(*) FROM candles").fetchone()[0] == 0
    con.close()


def test_visitor_log_ignores_spoofed_headers_and_escapes_xss(client, app):
    r = client.get("/?source=qr", headers={
        "X-Forwarded-For": "1.2.3.4",
        "X-Real-IP": "5.6.7.8",
        "User-Agent": "Mozilla/5.0 <script>alert(1)</script>",
    })
    assert r.status_code == 200
    con = sqlite3.connect(app.config["DATABASE_PATH"])
    row = con.execute("SELECT ip_address, user_agent, source FROM visitor_logs ORDER BY id DESC LIMIT 1").fetchone()
    con.close()
    assert row is not None
    assert row[0] not in ("1.2.3.4", "5.6.7.8")
    assert row[2] == "QR-tagged visit"
    login(client)
    page = client.get("/admin/visitors").get_data(as_text=True)
    assert "<script>alert(1)" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page


def test_oversized_pixel_dimensions_rejected(client, monkeypatch):
    login(client)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    with pytest.warns(Image.DecompressionBombWarning):
        r = upload(client, png(35, 35), "bomb.png")
    assert r.status_code == 400


def test_numeric_config_bounds_and_bad_hash():
    base = {"APP_ENV": "testing", "SECRET_KEY": "k" * 40, "ADMIN_USERNAME": "owner", "ADMIN_PASSWORD": PW}
    for bad in (
        {"LOGIN_MAX_FAILURES": "0"},
        {"SESSION_MINUTES": "-1"},
        {"CANDLE_LIFETIME_HOURS": "0"},
        {"MAX_IMAGE_MB": "not-a-number"},
        {"TRUSTED_PROXIES": "-1"},
        {"ADMIN_PASSWORD_HASH": "malformed-hash"},
    ):
        with pytest.raises(ConfigError):
            load_config({**base, **bad})


def test_body_size_limits_on_non_upload_routes(client):
    big_json = '{"name":"' + ("a" * 5000) + '"}'
    r1 = client.post("/api/candles", data=big_json, content_type="application/json", headers={"Origin": "http://localhost"})
    assert r1.status_code == 413
    r2 = client.post("/admin/login", data={"username": "a" * 20000, "password": "b"})
    assert r2.status_code == 413


def test_limiter_evicts_without_clearing_all_and_is_atomic(monkeypatch):
    lim = auth.Limiter()
    barrier = threading.Barrier(10)
    results = []
    rlock = threading.Lock()

    def worker():
        barrier.wait()
        ok = lim.try_acquire("same-ip", 3, 60)
        with rlock:
            results.append(ok)

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 3 and results.count(False) == 7

    lim2 = auth.Limiter()
    monkeypatch.setattr(lim2, "MAX_KEYS", 3)
    for k in ("k1", "k2", "k3", "k4"):
        assert lim2.try_acquire(k, 1, 60)
    assert len(lim2.h) == 3 and "k4" in lim2.h and "k3" in lim2.h


def test_totp_time_zero_and_concurrent_replay():
    raw = b"12345678901234567890"
    secret = base64.b32encode(raw).decode().rstrip("=")
    auth._last_counter[0] = -1
    code0 = auth._hotp(raw, 0)
    assert auth.totp_ok(secret, code0, now=0)
    assert not auth.totp_ok(secret, code0, now=0)

    barrier = threading.Barrier(6)
    results = []
    rlock = threading.Lock()

    def worker():
        barrier.wait()
        ok = auth.totp_ok(secret, "287082", now=59)
        with rlock:
            results.append(ok)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 1


def test_content_limits_and_layout_boolean_validation(client):
    login(client)
    too_many = [{"title": {"en": f"c{i}", "ml": ""}, "text": {"en": "t", "ml": ""}} for i in range(9)]
    assert save(client, "story", {"bio": {"en": "", "ml": ""}, "chapters": too_many}).status_code == 400
    assert save(client, "layout", {"layout": [{"key": "story", "on": "false"}]}).status_code == 400


def test_concurrent_section_saves_do_not_overwrite(app):
    barrier = threading.Barrier(2)
    errors = []

    def save_part(section, payload):
        con = dbm.connect(app.config["DATABASE_PATH"])
        try:
            with app.app_context():
                barrier.wait()
                content.save_section(con, section, payload)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
        finally:
            con.close()

    t1 = threading.Thread(target=save_part, args=("identity", {"name": "Saved Name"}))
    t2 = threading.Thread(target=save_part, args=("story", {"bio": {"en": "Saved Bio", "ml": ""}, "chapters": []}))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert not errors
    con = dbm.connect(app.config["DATABASE_PATH"])
    try:
        with app.app_context():
            s = content.get_site(con)
    finally:
        con.close()
    assert s["name"] == "Saved Name" and s["bio"]["en"] == "Saved Bio"


def test_media_storage_quota_and_db_failure_rollback(client, app):
    login(client)
    app.config["MAX_UPLOAD_TOTAL_BYTES"] = 50
    assert upload(client, png()).status_code == 400

    class FailingCon:
        def execute(self, *a, **k):
            raise sqlite3.OperationalError("simulated db failure")

    with pytest.raises(sqlite3.OperationalError):
        media.save_image(io.BytesIO(png()), FailingCon(), app.config["UPLOAD_DIR"], 1024 * 1024)
    assert list(Path(app.config["UPLOAD_DIR"]).glob("*.webp*")) == []


def test_backup_cleans_temp_file_on_failure(client, monkeypatch):
    login(client)
    tok = csrf(client)
    created = []
    orig_ntf = tempfile.NamedTemporaryFile

    def tracked_ntf(*a, **k):
        f = orig_ntf(*a, **k)
        created.append(f.name)
        return f

    def broken_zip(*a, **k):
        raise RuntimeError("zip failure")

    monkeypatch.setattr(tempfile, "NamedTemporaryFile", tracked_ntf)
    monkeypatch.setattr(zipfile, "ZipFile", broken_zip)
    client.application.config["PROPAGATE_EXCEPTIONS"] = False
    r = client.post("/admin/backup", data={"csrf": tok})
    assert r.status_code == 500
    assert created and not Path(created[0]).exists()


def test_same_origin_scheme_check_and_proxyfix_visitor_log(tmp_path):
    app2 = make_app(tmp_path, TRUSTED_PROXIES="1")
    c2 = app2.test_client()
    assert c2.post("/api/candles", json={"name": "a"}, headers={"Origin": "https://localhost"}).status_code == 403
    assert c2.get("/?source=qr", headers={
        "X-Forwarded-For": "203.0.113.9",
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://example.org/private?token=secret",
    }).status_code == 200
    assert c2.get("/", headers={"X-Forwarded-For": "203.0.113.10", "User-Agent": "curl/8.0"}).status_code == 200
    assert c2.get("/", headers={"X-Forwarded-For": "203.0.113.11", "User-Agent": ""}).status_code == 200

    con = sqlite3.connect(app2.config["DATABASE_PATH"])
    rows = con.execute("SELECT ip_address, user_agent, source FROM visitor_logs").fetchall()
    con.close()
    assert len(rows) == 1
    assert rows[0][0] == "203.0.113.9"
    assert rows[0][2] == "QR-tagged visit"
    assert "token=secret" not in rows[0][1] and "https://example.org" in rows[0][1]

    login(c2)
    page = c2.get("/admin/visitors?filter=qr").get_data(as_text=True)
    assert "203.0.113.9" in page and "QR-Tagged Visits (1)" in page


def test_public_accessibility_and_candle_retention_boundary(client, app):
    html = client.get("/").get_data(as_text=True)
    assert 'class="skip-link"' in html and 'aria-labelledby="lbTitle"' in html

    assert client.post("/api/candles", json={"name": "BoundaryGuest"}, headers={"Origin": "http://localhost"}).status_code == 201
    con = sqlite3.connect(app.config["DATABASE_PATH"])
    one_hour_ago = (datetime.now(UTC) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    con.execute("UPDATE candles SET expires_at=?", (one_hour_ago,))
    con.commit()
    con.close()
    assert client.get("/api/candles").get_json()["candles"] == []
    con = sqlite3.connect(app.config["DATABASE_PATH"])
    row = con.execute("SELECT active FROM candles").fetchone()
    assert row is not None and row[0] == 0  # retired, kept for 24h after expiry

    over_day_ago = (datetime.now(UTC) - timedelta(hours=25)).strftime("%Y-%m-%dT%H:%M:%SZ")
    con.execute("UPDATE candles SET expires_at=?", (over_day_ago,))
    con.commit()
    con.close()
    assert client.get("/api/candles").get_json()["candles"] == []
    con = sqlite3.connect(app.config["DATABASE_PATH"])
    assert con.execute("SELECT COUNT(*) FROM candles").fetchone()[0] == 0
    con.close()


def test_unknown_length_chunked_body_limit_on_candles(client):
    oversized = b'{"name":"' + (b"a" * 5000) + b'"}'
    r1 = client.post(
        "/api/candles",
        data=b"",
        content_type="application/json",
        headers={"Origin": "http://localhost"},
        environ_overrides={"CONTENT_LENGTH": "", "wsgi.input": io.BytesIO(oversized)},
    )
    assert r1.status_code == 413

    small = b'{"name":"ChunkedOk"}'
    r2 = client.post(
        "/api/candles",
        data=b"",
        content_type="application/json",
        headers={"Origin": "http://localhost"},
        environ_overrides={"CONTENT_LENGTH": "", "wsgi.input": io.BytesIO(small)},
    )
    assert r2.status_code == 201 and r2.get_json()["name"] == "ChunkedOk"


def test_totp_persists_across_restart_and_wrong_password_keeps_otp(tmp_path):
    raw = b"12345678901234567890"
    secret = base64.b32encode(raw).decode().rstrip("=")
    app1 = make_app(tmp_path, ADMIN_TOTP_SECRET=secret)
    c1 = app1.test_client()
    code = auth._hotp(raw, int(time.time() // 30))

    def login_otp(c_obj, pw, otp):
        tok = re.search(r'name="t" value="([^"]+)"', c_obj.get("/admin/login").get_data(as_text=True)).group(1)
        return c_obj.post("/admin/login", data={"t": tok, "username": "owner", "password": pw, "code": otp})

    # Wrong password must not consume a valid OTP
    assert login_otp(c1, "wrong-password", code).status_code == 401
    assert login_otp(c1, PW, code).status_code == 302

    # Simulated restart: new app instance + reset memory counter, same SQLite DB
    app2 = make_app(tmp_path, ADMIN_TOTP_SECRET=secret)
    c2 = app2.test_client()
    assert login_otp(c2, PW, code).status_code == 401


def test_concurrent_uploads_respect_storage_quota(tmp_path):
    app = make_app(tmp_path)
    img_buf = io.BytesIO()
    Image.effect_noise((200, 200), 90).convert("RGB").save(img_buf, "PNG")
    noisy_png = img_buf.getvalue()

    probe_dir = tmp_path / "probe"
    probe_dir.mkdir()
    probe_db = str(tmp_path / "probe.db")
    dbm.init_db(probe_db)
    probe_con = dbm.connect(probe_db)
    try:
        media.save_image(io.BytesIO(noisy_png), probe_con, str(probe_dir), 5 * 1024 * 1024)
    finally:
        probe_con.close()
    one_size = media._dir_bytes(probe_dir)
    quota = int(one_size * 1.5)

    barrier = threading.Barrier(4)
    ok_count, err_count = [], []
    lock = threading.Lock()

    def worker():
        con = dbm.connect(app.config["DATABASE_PATH"])
        try:
            barrier.wait()
            media.save_image(io.BytesIO(noisy_png), con, app.config["UPLOAD_DIR"], 5 * 1024 * 1024, max_total_bytes=quota)
            with lock:
                ok_count.append(1)
        except ValueError:
            with lock:
                err_count.append(1)
        finally:
            con.close()

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(ok_count) == 1 and len(err_count) == 3
    assert media._dir_bytes(app.config["UPLOAD_DIR"]) <= quota


def test_backup_consistent_under_concurrent_save_and_gc(client, app):
    login(client)
    tok = csrf(client)
    info = upload(client, png(), token=tok).get_json()
    assert save(client, "identity", {"name": "Sync", "portrait": info["id"]}, token=tok).status_code == 200
    con = sqlite3.connect(app.config["DATABASE_PATH"])
    con.execute("UPDATE media SET created_at='2000-01-01T00:00:00Z'")
    con.commit()
    con.close()

    c_backup = app.test_client()
    login(c_backup)
    tok_backup = csrf(c_backup)

    c_save = app.test_client()
    login(c_save)
    tok_save = csrf(c_save)

    barrier = threading.Barrier(2)
    backup_bytes, errors = [], []

    def run_backup():
        try:
            barrier.wait()
            r = c_backup.post("/admin/backup", data={"csrf": tok_backup})
            assert r.status_code == 200
            backup_bytes.append(r.data)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    def run_unreference():
        try:
            barrier.wait()
            r = save(c_save, "identity", {"name": "Sync", "portrait": ""}, token=tok_save)
            assert r.status_code == 200
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    t1 = threading.Thread(target=run_backup)
    t2 = threading.Thread(target=run_unreference)
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert not errors and len(backup_bytes) == 1

    z = zipfile.ZipFile(io.BytesIO(backup_bytes[0]))
    names = set(z.namelist())
    restored = Path(app.config["UPLOAD_DIR"]).parent / "consistency.db"
    restored.write_bytes(z.read("memorial.db"))
    rcon = sqlite3.connect(restored)
    media_rows = rcon.execute("SELECT filename, thumb FROM media").fetchall()
    rcon.close()
    for fname, thumb in media_rows:
        assert ("uploads/" + fname) in names
        if thumb:
            assert ("uploads/" + thumb) in names


def test_visitor_dedup_hard_cap_and_startup_prune(tmp_path, monkeypatch):
    monkeypatch.setattr(public, "_MAX_DEDUP_KEYS", 3)
    app2 = make_app(tmp_path, TRUSTED_PROXIES="1", VISITOR_LOG_RETENTION_DAYS="90")
    c2 = app2.test_client()
    for i in range(5):
        assert c2.get("/", headers={"X-Forwarded-For": f"198.51.100.{i + 1}", "User-Agent": "Mozilla/5.0"}).status_code == 200
    assert len(app2.extensions["visit_state"]["dedup"]) <= 3

    con = sqlite3.connect(app2.config["DATABASE_PATH"])
    con.execute(
        "INSERT INTO visitor_logs(timestamp, ip_address, user_agent, source, created_at) VALUES(?,?,?,?,?)",
        ("01 Jan 2000, 12:00:00 AM", "198.51.100.99", "Mozilla/5.0", "Direct Link", "2000-01-01T00:00:00Z"),
    )
    con.commit()
    con.close()
    dbm.init_db(app2.config["DATABASE_PATH"], retention_days=90)
    con = sqlite3.connect(app2.config["DATABASE_PATH"])
    old = con.execute("SELECT COUNT(*) FROM visitor_logs WHERE ip_address='198.51.100.99'").fetchone()[0]
    con.close()
    assert old == 0


def test_no_js_certificate_deck_progressive_enhancement(client):
    html = client.get("/").get_data(as_text=True)
    assert re.search(r"<html\b[^>]*\bclass=[\"'][^\"']*\bjs\b", html) is None

    css_resp = client.get("/static/css/site.css")
    assert css_resp.status_code == 200
    css = css_resp.get_data(as_text=True)
    assert re.search(r"(?m)^\.cstack-deck\s*\{[^}]*display:\s*grid", css)
    assert re.search(r"(?m)^\.cstack-bar\s*\{[^}]*display:\s*none", css)
    assert re.search(r"html\.js\s+\.cstack-card\s*\{[^}]*position:\s*absolute", css)
    assert re.search(r"html\.js\s+\.cstack-bar\s*\{[^}]*display:\s*flex", css)


def test_video_quota_cleanup_and_malformed_body_headers(client, app):
    login(client)
    tok = csrf(client)
    app.config["MAX_UPLOAD_TOTAL_BYTES"] = 100
    mp4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 500
    r = upload(client, mp4, "quota.mp4", "video", tok)
    assert r.status_code == 400
    assert list(Path(app.config["UPLOAD_DIR"]).glob("*.mp4*")) == []
    assert list(Path(app.config["UPLOAD_DIR"]).glob("*.part")) == []

    h = {"Origin": "http://localhost"}
    r_bad_cl = client.post(
        "/api/candles",
        data=b"{}",
        content_type="application/json",
        headers=h,
        environ_overrides={"CONTENT_LENGTH": "not-a-number"},
    )
    assert r_bad_cl.status_code == 400

    r_neg_cl = client.post(
        "/api/candles",
        data=b"{}",
        content_type="application/json",
        headers=h,
        environ_overrides={"CONTENT_LENGTH": "-5"},
    )
    assert r_neg_cl.status_code == 400

    oversized = b'{"name":"' + (b"a" * 5000) + b'"}'
    r_te = client.post(
        "/api/candles",
        data=b"",
        content_type="application/json",
        headers=h,
        environ_overrides={
            "CONTENT_LENGTH": "10",
            "HTTP_TRANSFER_ENCODING": "chunked",
            "wsgi.input": io.BytesIO(oversized),
        },
    )
    assert r_te.status_code == 413


def test_visitor_log_time_throttled_pruning(tmp_path):
    app2 = make_app(tmp_path, TRUSTED_PROXIES="1", VISITOR_LOG_RETENTION_DAYS="30")
    c2 = app2.test_client()
    assert c2.get("/", headers={"X-Forwarded-For": "198.51.100.1", "User-Agent": "Mozilla/5.0"}).status_code == 200

    con = sqlite3.connect(app2.config["DATABASE_PATH"])
    con.execute(
        "INSERT INTO visitor_logs(timestamp, ip_address, user_agent, source, created_at) VALUES(?,?,?,?,?)",
        ("01 Jan 2000, 12:00:00 AM", "198.51.100.200", "Mozilla/5.0", "Direct Link", "2000-01-01T00:00:00Z"),
    )
    con.commit()
    con.close()

    # Simulate more than 1 hour elapsed with fewer than 50 visits
    app2.extensions["visit_state"]["last_prune"] = 0.0
    assert c2.get("/", headers={"X-Forwarded-For": "198.51.100.2", "User-Agent": "Mozilla/5.0"}).status_code == 200

    con = sqlite3.connect(app2.config["DATABASE_PATH"])
    expired = con.execute("SELECT COUNT(*) FROM visitor_logs WHERE ip_address='198.51.100.200'").fetchone()[0]
    fresh = con.execute("SELECT COUNT(*) FROM visitor_logs WHERE ip_address='198.51.100.2'").fetchone()[0]
    con.close()
    assert expired == 0 and fresh == 1


def test_legacy_visitor_schema_migrates_and_prunes(tmp_path):
    db_path = tmp_path / "legacy.db"
    con = sqlite3.connect(db_path)
    con.execute("CREATE TABLE visitor_logs(id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, ip_address TEXT NOT NULL, user_agent TEXT NOT NULL, source TEXT NOT NULL)")
    recent_ist = (datetime.now(UTC) + timedelta(hours=5, minutes=30)).strftime("%d %b %Y, %I:%M:%S %p")
    con.executemany("INSERT INTO visitor_logs(timestamp,ip_address,user_agent,source) VALUES(?,?,?,?)", [
        ("01 Jan 2000, 12:00:00 AM", "198.51.100.1", "Mozilla", "Direct Link"),
        ("not a timestamp", "198.51.100.2", "Mozilla", "Direct Link"),
        (recent_ist, "198.51.100.3", "Mozilla", "Direct Link"),
    ])
    con.commit()
    con.close()
    dbm.init_db(str(db_path), retention_days=90)
    con = sqlite3.connect(db_path)
    rows = con.execute("SELECT ip_address,created_at FROM visitor_logs ORDER BY id").fetchall()
    con.close()
    assert len(rows) == 2
    assert rows[0][0] == "198.51.100.2"
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", rows[0][1])
    expected = datetime.strptime(recent_ist, "%d %b %Y, %I:%M:%S %p").replace(
        tzinfo=timezone(timedelta(hours=5, minutes=30))
    ).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert rows[1] == ("198.51.100.3", expected)


def test_part_file_quota_and_stale_cleanup(tmp_path):
    upload_dir = tmp_path / "parts"
    upload_dir.mkdir()
    old = upload_dir / "old.part"
    fresh = upload_dir / "fresh.part"
    old.write_bytes(b"old bytes")
    fresh.write_bytes(b"fresh bytes")
    os.utime(old, (time.time() - 3601, time.time() - 3601))
    assert media._dir_bytes(upload_dir) == len(b"old bytesfresh bytes")
    assert media.cleanup_stale_parts(upload_dir) == 1
    assert not old.exists() and fresh.exists()


def test_invalid_totp_secret_rejected():
    with pytest.raises(ConfigError, match="ADMIN_TOTP_SECRET.*Base32"):
        load_config({"APP_ENV": "testing", "ADMIN_TOTP_SECRET": "not-base32!!!"})


def test_short_totp_secret_rejected_during_app_creation(tmp_path, monkeypatch):
    monkeypatch.setattr(app_config, "BASE", tmp_path)
    with pytest.raises(ConfigError, match="ADMIN_TOTP_SECRET.*20 bytes"):
        make_app(tmp_path, ADMIN_TOTP_SECRET="AAAAAAAA")


@pytest.mark.parametrize("strings", [["bad"], "bad"])
def test_malformed_strings_payload_returns_400(client, strings):
    login(client)
    response = save(client, "strings", {"strings": strings})
    assert response.status_code == 400
    assert response.get_json()["error"] == "Invalid strings data."


def test_referrer_credentials_are_not_logged(tmp_path):
    app2 = make_app(tmp_path, TRUSTED_PROXIES="1")
    client2 = app2.test_client()
    client2.get("/", headers={"X-Forwarded-For": "198.51.100.40", "User-Agent": "Mozilla/5.0", "Referer": "https://user:pass@example.org/p"})
    con = sqlite3.connect(app2.config["DATABASE_PATH"])
    ua = con.execute("SELECT user_agent FROM visitor_logs").fetchone()[0]
    con.close()
    assert "https://example.org" in ua
    assert "user" not in ua and "pass" not in ua and "@" not in ua


def test_fifo_retired_candles_remain_until_privacy_expiry(client, app):
    for n in range(6):
        assert client.post("/api/candles", json={"name": f"fifo{n}"}, headers={"Origin": "http://localhost"}).status_code == 201
    con = sqlite3.connect(app.config["DATABASE_PATH"])
    rows = con.execute("SELECT name,active FROM candles ORDER BY id").fetchall()
    con.close()
    assert rows[0] == ("fifo0", 0)
    assert sum(active for _, active in rows) == 5


def test_backup_zip_restores_database_and_media(tmp_path, client, app):
    login(client)
    save(client, "identity", {"name": "Restore Test"})
    uploaded = upload(client, png(), "restore.png", token=csrf(client)).get_json()
    save(client, "identity", {"name": "Restore Test", "portrait": uploaded["id"]})
    response = client.post("/admin/backup", data={"csrf": csrf(client)})
    assert response.status_code == 200
    restore_dir = tmp_path / "restored"
    restore_dir.mkdir()
    with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
        archive.extract("memorial.db", restore_dir)
        archive.extractall(restore_dir, [name for name in archive.namelist() if name.startswith("uploads/")])
    restored_app = make_app(tmp_path, DATABASE_PATH=str(restore_dir / "memorial.db"), UPLOAD_DIR=str(restore_dir / "uploads"))
    restored_client = restored_app.test_client()
    page = restored_client.get("/").get_data(as_text=True)
    assert "Restore Test" in page
    assert restored_client.get(uploaded["url"]).status_code == 200
