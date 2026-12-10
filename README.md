# Eternal Memories

A mobile-first digital memorial website with a shared server-backed candle wall, a life timeline with stacked photo/certificate decks, a masonry photo gallery, video support, and an administrator dashboard where every text, photo, video, label, and section can be edited without touching code. Built with native English and Malayalam support via a visible `EN / മലയാളം` switch.

**Stack:** Python 3, Flask, SQLite, plain HTML/CSS/JavaScript. No advertising, no visitor cookies, and no external CDN or third-party scripts (all fonts are bundled locally).

## 1. Local setup

```bash
python -m venv .venv
# Linux / macOS:
source .venv/bin/activate
# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# Windows (CMD):
.venv\Scripts\activate

pip install -r requirements.txt
# Copy environment template:
cp .env.example .env          # Windows CMD: copy .env.example .env
```

Open `.env` and configure at least:

| Setting | Value |
| :--- | :--- |
| `APP_ENV` | `development` locally, `production` on a live server (only `development`, `production`, and `testing` are accepted) |
| `SECRET_KEY` | Output of `python -c "import secrets; print(secrets.token_hex(32))"` (minimum 32 characters in production) |
| `ADMIN_USERNAME` | Administrator login username (minimum 3 characters) |
| `ADMIN_PASSWORD` | Administrator password (minimum 12 characters, or use `ADMIN_PASSWORD_HASH`) |

Start the application:

```bash
python run.py
```

Open `http://127.0.0.1:5000` for the public memorial page and `http://127.0.0.1:5000/admin/` for the administrator dashboard.

All SQLite tables (including `settings`, `media`, `candles`, `admin_sessions`, `audit`, and `visitor_logs`) are created automatically by `create_app()` via `app/db.py` on startup—no separate database setup script is required.

In `production` mode, the application fails closed and refuses to start if `APP_ENV` is invalid, `SECRET_KEY` is weak or short, `ADMIN_USERNAME` is missing, or the password is weak. Secure cookies are always enforced in `production`.

## 2. Administrator dashboard (`/admin/`)

Sign in with the credentials configured in `.env`. Each section saves independently and updates the live site immediately.

| Section | What you manage |
| :--- | :--- |
| Memorial details | Name, dates, quote, Bible verse and reference (EN + ML), portrait photo |
| Biography and chapters | Main biography and expandable chapter cards (add, reorder, remove) |
| Family | Relationship, name, photo, display order |
| Life timeline | Year/date, title, description, single photo or multi-image stacked certificate deck |
| Photographs and video | Batch photo uploads, captions, order, and one MP4/WebM video |
| Visit, remember and contact | Resting place name and address (generates a Google Maps link), service details, anniversary note, family `mailto:` email |
| Candle | Optional sanctuary background photo and moderation of active candle names |
| Sections and order | Show, hide, and reorder public sections (empty sections hide automatically) |
| Texts and labels | Every UI label and status message in English and Malayalam |
| Backup and activity | Full ZIP backup (database + uploads), recent admin audit trail, and Visitor Activity Sheet (`/admin/visitors`) |

### Optional login hardening
* **Authenticator 2FA (TOTP):** Run `python scripts/totp_setup.py`, add `ADMIN_TOTP_SECRET=...` to `.env`, and add the secret to an authenticator app (Google Authenticator, Bitwarden, etc.).
* **Hashed password in `.env`:** Run `python scripts/make_hash.py` and set `ADMIN_PASSWORD_HASH=` instead of storing a plain-text `ADMIN_PASSWORD=`.

## 3. Shared candle wall
* Candles are stored on the server in SQLite using `BEGIN IMMEDIATE` transactions; every visitor sees the same wall.
* Defaults: up to **30 active candles**, each lasting **72 hours**, oldest retired first (`MAX_ACTIVE_CANDLES`, `CANDLE_LIFETIME_HOURS`).
* Rate limit: one candle per visitor every 3 minutes (`CANDLE_COOLDOWN_MINUTES`), tracked in memory via a per-process salted HMAC so the candle limiter itself does not store raw IPs.
* Visitor names are optional plain text (max 50 characters, control characters stripped). Expired candles are retired and deleted automatically one day after expiry during candle reads and writes.

## 4. Visitor Activity Sheet (`/admin/visitors`)
* Public homepage visits are recorded privately for the family administrator to distinguish gravestone QR scans (`/?source=qr`) from direct links.
* Logged fields: IST timestamp, entry source (`QR Scan` or `Direct Link`), client IP from `request.remote_addr`, User-Agent, primary language header, and referrer (automated bots/crawlers are filtered out by User-Agent).
* Retention: capped at the most recent 50,000 rows in SQLite.
* **Proxy safety:** Raw `X-Forwarded-For` and `X-Real-IP` headers are never read directly by the logger. Set `TRUSTED_PROXIES=1` in `.env` when running behind a reverse proxy so Werkzeug `ProxyFix` populates `request.remote_addr` safely.

## 5. Deployment

Run behind a reverse proxy with HTTPS (for example, Gunicorn + Caddy or PythonAnywhere):

```bash
pip install -r requirements.txt
gunicorn -w 1 --threads 8 -b 127.0.0.1:8000 run:app
```

Example `Caddyfile`:

```caddy
your-domain.example {
    reverse_proxy 127.0.0.1:8000
    request_body { max_size 70MB }
}
```

* Set `APP_ENV=production` and `TRUSTED_PROXIES=1` in `.env`, and restrict permissions (`chmod 600 .env`).
* Use a **single worker** (`-w 1`) with threads: login lockouts, candle cooldowns, and TOTP replay tracking live in process memory.

## 6. Backups and restore
Go to **Admin → Backup and activity → Download backup** to export a ZIP containing a clean SQLite snapshot (`memorial.db` with `admin_sessions` stripped) and all files in `uploads/`.

To restore: stop the application, replace `data/memorial.db` and the `uploads/` directory from the backup archive, and restart the application.

## 7. Security controls and limitations

### Implemented controls
* **Authentication & sessions:** Constant-time username check, Werkzeug password hashing, optional RFC 6238 TOTP with replay prevention, per-visitor login lockout (5 failures / 15 minutes), server-side SHA-256 hashed session tokens in SQLite (30-minute idle / 12-hour absolute timeout), and `HttpOnly; SameSite=Strict; Secure; Path=/admin` cookies.
* **CSRF & origin checks:** Per-session CSRF tokens on all admin `POST` routes; `Sec-Fetch-Site` / `Origin` verification on the cookie-free public candle API.
* **Headers & strict CSP:** `default-src 'none'; script-src 'self'; style-src 'self'` (no inline scripts or inline styles), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, `Permissions-Policy`, COOP/CORP, `Cache-Control: no-store` on `/admin` and `/api`, and HSTS over HTTPS.
* **Output encoding & SQL safety:** Jinja2 auto-escaping, explicit `markupsafe.escape` on visitor log rendering, `textContent` DOM rendering in `admin.js`, and parameterized SQLite queries throughout.
* **Upload hardening:** JPEG/PNG/WebP allow-list, size limits, explicit pixel-count decompression-bomb check before decoding, full Pillow re-encoding to WebP (stripping EXIF/GPS metadata), random UUID filenames, and regex-validated media serving. Videos (admin-only) are checked by MP4/WebM header signature and size cap.

### Known limitations
* Rate limits and TOTP replay state are stored in memory and reset on server restart (single-worker architecture).
* Video files are validated by file signature and size cap rather than full server-side transcoding.
* Large-scale DDoS mitigation, OS patching, TLS termination, and infrastructure access logs depend on the hosting provider.
* Automated tests verify core behaviors, but the application has **not** undergone an independent third-party penetration test.

## 8. Running automated tests

Install development dependencies (which include `pytest`) and run the test suite:

```bash
pip install -r requirements-dev.txt
pytest
```

The suite currently includes **32 automated tests** covering authentication, TOTP, CSRF, XSS escaping, security headers, strict CSP compliance, upload validation, decompression-bomb rejection, candle FIFO/expiry cleanup, proxy-safe visitor logging, backups, and fail-closed production configuration.

## 9. Project structure

```text
app/                  Flask application (config, auth, db, candles, media, content, public/admin routes)
app/templates/        Public memorial template, admin login/dashboard, and error page
app/static/           CSS, vanilla JS, SVG favicon, and locally bundled WOFF2 fonts
scripts/              Helper scripts (make_hash.py, totp_setup.py)
tests/                Automated pytest suite (32 tests)
data/                 SQLite database directory (memorial.db is git-ignored)
uploads/              Uploaded media directory (media files are git-ignored)
.env.example          Environment configuration template (never commit .env)
pytest.ini            Pytest configuration
requirements.txt      Production dependencies
requirements-dev.txt  Development and testing dependencies
run.py                Application entry point
```