import io
import json
import re
import sqlite3
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from app import auth, candles, create_app
from app.config import ConfigError, load_config

PW = "correct horse battery"
HOST = {"base_url": "http://localhost"}


def make_app(tmp_path, **extra):
    auth.login_limiter.h.clear()
    auth.candle_limiter.h.clear()
    auth._last_counter[0] = 0
    cfg = {"APP_ENV": "testing", "SECRET_KEY": "x" * 40, "ADMIN_USERNAME": "owner", "ADMIN_PASSWORD": PW,
           "DATABASE_PATH": str(tmp_path / "t.db"), "UPLOAD_DIR": str(tmp_path / "up"), "CANDLE_COOLDOWN_MINUTES": "0", "MAX_ACTIVE_CANDLES": "5"}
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
    return c.post("/admin/upload", data={"file": (io.BytesIO(data), name), "kind": kind}, headers={"X-CSRF-Token": token or csrf(c)}, content_type="multipart/form-data")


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


def test_unused_uploads_are_cleaned_up(client, app):
    login(client)
    info = upload(client, png()).get_json()
    con = sqlite3.connect(app.config["DATABASE_PATH"])
    con.execute("UPDATE media SET created_at='2000-01-01T00:00:00Z'")
    con.commit()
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
    ok = load_config({"APP_ENV": "production", "SECRET_KEY": "k" * 40, "ADMIN_USERNAME": "owner", "ADMIN_PASSWORD": "a-long-strong-pass"})
    assert ok["SECURE_COOKIES"] is True and ok["ADMIN_PW_HASH"].startswith(("scrypt:", "pbkdf2:"))
    assert "a-long-strong-pass" not in ok["ADMIN_PW_HASH"]


def test_totp_rfc6238_vector_and_replay():
    import base64
    secret = base64.b32encode(b"12345678901234567890").decode().rstrip("=")
    assert auth.totp_ok(secret, "287082", now=59)          # RFC 6238 test vector (T=59)
    assert not auth.totp_ok(secret, "287082", now=59)      # a code works only once
    assert not auth.totp_ok(secret, "000000", now=59)


def test_totp_required_at_login(tmp_path):
    import base64
    secret = base64.b32encode(b"12345678901234567890").decode().rstrip("=")
    c = make_app(tmp_path, ADMIN_TOTP_SECRET=secret).test_client()
    assert login(c).status_code == 401                      # password alone is not enough
    assert "authenticator" in c.get("/admin/login").get_data(as_text=True)

def test_invalid_app_env_is_rejected():
    with pytest.raises(ConfigError):
        load_config({"APP_ENV": "prod", "SECRET_KEY": "k" * 40, "ADMIN_USERNAME": "owner", "ADMIN_PASSWORD": "a-long-strong-pass"})
    ok = load_config({"APP_ENV": "production", "COOKIE_SECURE": "0", "SECRET_KEY": "k" * 40, "ADMIN_USERNAME": "owner", "ADMIN_PASSWORD": "a-long-strong-pass"})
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
    assert row[2] == "QR Scan"
    login(client)
    page = client.get("/admin/visitors").get_data(as_text=True)
    assert "<script>alert(1)" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page


def test_decompression_bomb_warning_is_rejected(client, monkeypatch):
    login(client)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    # 35x35 = 1225 pixels triggers Pillow's DecompressionBombWarning (between 1x and 2x limit)
    r = upload(client, png(35, 35), "bomb.png")
    assert r.status_code == 400  
