# Eternal Memories

[![CI](https://github.com/SINTO-VS/eternal-memories/actions/workflows/ci.yml/badge.svg)](https://github.com/SINTO-VS/eternal-memories/actions/workflows/ci.yml)

A mobile-first bilingual memorial web application built with Python, Flask, SQLite, and vanilla HTML/CSS/JavaScript. It includes a shared server-backed candle wall, a life timeline with stacked photo/certificate decks, a masonry photo gallery, video support, native English and Malayalam switching (`EN / മലയാളം`), and a password/TOTP-protected administrator dashboard where every text, photo, video, label, and section can be edited without touching code.

No advertising, no visitor cookies, and no external CDN or third-party scripts (all fonts are bundled locally).

Eternal Memories is intended for families who want a small, self-hosted place to remember a loved one. This repository contains the application source and sample configuration; it does not include the hosted site's private content or data.

### Features

- Bilingual public memorial page (English and Malayalam) with family-editable stories, timeline, gallery, and video.
- Shared candle wall with configurable limits, lifetime, and rate limiting.
- Admin dashboard with authentication, optional TOTP, CSRF protection, media uploads, visitor activity, and ZIP backups.
- Local fonts and static assets; no third-party analytics, advertising, or CDN dependencies.

### Technology

Python 3.12, Flask, SQLite, Pillow, Gunicorn, and vanilla HTML, CSS, and JavaScript.

## 1. Architecture Overview

```text
Browser (Public / Admin)
   │  HTTPS
   ▼
Reverse Proxy (Caddy / Nginx / PythonAnywhere)
   │  Internal HTTP (ProxyFix hop count via TRUSTED_PROXIES)
   ▼
Flask App (Single Gunicorn Worker, Threaded)
   ├── Public Blueprint  ──► Homepage, /api/candles, /media/<name>, /healthz
   ├── Admin Blueprint   ──► Auth/TOTP, Content Editor, Uploads, ZIP Backup, /admin/visitors
   ├── SQLite            ──► data/memorial.db (BEGIN IMMEDIATE transactions)
   └── Local Storage     ──► uploads/ (WebP images, MP4/WebM videos, total size quota)
```

For full trust-boundary analysis and security trade-offs, see [`docs/threat-model.md`](docs/threat-model.md).

## 2. Local Setup

Clone the repository and enter its directory:

```bash
git clone https://github.com/SINTO-VS/eternal-memories.git
cd eternal-memories
```

Alternatively, choose **Code → Download ZIP** on GitHub, extract the archive, and open a terminal in the extracted `eternal-memories` folder. The source ZIP intentionally omits the production `.env`, SQLite database, uploaded media and family photographs, and local Python virtual environment. These files are private or machine-specific; a downloaded copy is a clean local instance and does not contain the hosted site's content.

### Requirements

- Python 3.12 and `pip`.
- Git for cloning, or an archive utility for the GitHub source ZIP.
- A local folder writable by the app for its SQLite database and uploads.

Install the production/server dependencies from `requirements.txt`. On Windows, use `py` in place of `python` if needed.

#### Windows PowerShell

```bash
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

If PowerShell blocks activation, use `.\.venv\Scripts\python.exe` directly, for example `.\.venv\Scripts\python.exe -m pip install -r requirements.txt` or `.\.venv\Scripts\python.exe run.py`.

#### Linux and macOS

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Edit your local `.env` and set at least:

| Setting | Description |
| :--- | :--- |
| `APP_ENV` | `development` locally, `production` on a live server (`development`, `production`, or `testing` only) |
| `SECRET_KEY` | Random string from `python -c "import secrets; print(secrets.token_hex(32))"` (minimum 32 chars in production) |
| `ADMIN_USERNAME` | Administrator login username (minimum 3 chars) |
| `ADMIN_PASSWORD` | Administrator password (minimum 12 chars, or use `ADMIN_PASSWORD_HASH`) |

Run locally:

```bash
python run.py
```

Open `http://127.0.0.1:5000` for the public memorial page and `http://127.0.0.1:5000/admin/` for the administrator dashboard.

SQLite tables (`settings`, `media`, `candles`, `admin_sessions`, `audit`, `visitor_logs`) are created automatically on startup via `app/db.py`. Older `visitor_logs` tables are migrated by parsing their legacy IST timestamps into UTC retention timestamps; unparseable timestamps are assigned the current time so retention still applies. In `production` mode, the app fails closed on invalid `APP_ENV`, out-of-range numeric settings, malformed `ADMIN_PASSWORD_HASH`, invalid non-empty Base32 `ADMIN_TOTP_SECRET`, short/placeholder secrets or passwords, and enforces `Secure` session cookies.

## 3. Administrator Dashboard (`/admin/`)

Every section saves atomically inside a SQLite `BEGIN IMMEDIATE` transaction and enforces matching list limits on both frontend and backend (8 chapters, 20 family members, 40 timeline events, 30 photos per event, 60 gallery photos).

| Section | Managed Data |
| :--- | :--- |
| Memorial details | Name, dates, quote, Bible verse and reference (EN + ML), portrait photo |
| Biography and chapters | Main biography and expandable chapter cards |
| Family | Relationship, name, photo, display order |
| Life timeline | Year/date, title, description, single photo or multi-image stacked certificate deck |
| Photographs and video | Batch photo uploads, captions, order, and one MP4/WebM video |
| Visit, remember and contact | Resting place & address (generates Google Maps link), service details, anniversary note, family `mailto:` address |
| Candle | Optional background photo and active candle moderation |
| Sections and order | Show, hide, and reorder sections (empty sections hide automatically) |
| Texts and labels | Every UI label, dock title, and status message in English and Malayalam |
| Backup and activity | Full ZIP backup (DB + uploads), recent admin audit log, and Visitor Activity Sheet (`/admin/visitors`) |

### Optional Login Hardening
* **Authenticator 2FA (TOTP):** Run `python scripts/totp_setup.py`, add `ADMIN_TOTP_SECRET=...` to `.env`, and add the secret to your authenticator app.
* **Password hash in `.env`:** Run `python scripts/make_hash.py` and set `ADMIN_PASSWORD_HASH=` instead of plain-text `ADMIN_PASSWORD=`.

## 4. Shared Candle Wall
* Stored server-side in SQLite with `BEGIN IMMEDIATE` transactions; every visitor sees the same wall on load or after lighting a candle (not WebSocket real-time push).
* Configurable defaults: **30 active candles**, **72 hours lifetime**, oldest retired first (`MAX_ACTIVE_CANDLES`, `CANDLE_LIFETIME_HOURS`).
* Rate limit: one candle per **source IP** every 3 minutes (`CANDLE_COOLDOWN_MINUTES`), tracked via an atomic in-memory sliding window using a per-process salted HMAC (people sharing the same Wi-Fi/NAT share a rate-limit bucket).
* Visitor names are optional plain text (max 50 chars, control characters stripped). Expired candles are retired and deleted automatically one day after expiry.

## 5. Visitor Activity Sheet (`/admin/visitors`)
* Public homepage visits are logged privately for the family administrator to compare `QR-tagged visit` entries (`/?source=qr`) against direct links.
* Visitor logs store the client IP from `request.remote_addr`, browser User-Agent, primary browser language, referrer origin only (credentials, paths, query strings, and fragments are stripped), visit timestamp (IST display plus UTC retention timestamp), and source (QR-tagged or direct). Logs are automatically pruned after `VISITOR_LOG_RETENTION_DAYS` (90 days by default). There are no third-party analytics or ads.
* Protections: empty and known bot User-Agents are skipped; repeat visits from the same `(IP, source)` are deduplicated for 60 seconds; records are pruned by age (`VISITOR_LOG_RETENTION_DAYS`, default 90 days) and capped at 50,000 rows.
* **Proxy safety:** Raw `X-Forwarded-For` and `X-Real-IP` headers are never trusted directly. Set `TRUSTED_PROXIES` to the exact number of trusted reverse proxies directly in front of Flask, and never expose Flask's port directly to the public internet when `TRUSTED_PROXIES > 0`.

## 6. Deployment & Backups

The same `requirements.txt` installs the production server dependencies, including Gunicorn. Configure production values in `.env` before starting the server.

Run a single threaded Gunicorn worker behind a reverse proxy with HTTPS:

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

* Set `APP_ENV=production`, configure the exact `TRUSTED_PROXIES` hop count, and run `chmod 600 .env`.
* Use **one worker** (`-w 1`): login lockouts and candle cooldowns live in process memory. TOTP replay protection is persisted in SQLite and remains effective across app restarts.
* **Backups:** Go to **Admin → Backup and activity → Download backup** to export a ZIP (`memorial.db` with `admin_sessions` stripped, plus `uploads/`). Treat backup ZIPs as sensitive administrative data because they include visitor logs and family media. To restore, stop the app, replace `data/memorial.db` and `uploads/`, and restart.

## 7. Security Controls & Honest Limitations

### Implemented
* **Auth & sessions:** Constant-time username check, Werkzeug password hashing, optional RFC 6238 TOTP with replay counters persisted transactionally in SQLite, atomic per-IP lockout with bounded key eviction, SHA-256 hashed server-side sessions in SQLite (30-min idle / 12-hour absolute), `HttpOnly; SameSite=Strict; Secure; Path=/admin` cookies. Production startup checks that `SECRET_KEY` has high entropy and at least 32 characters.
* - **CSRF, origin & body limits:** Per-session CSRF tokens on authenticated admin `POST` routes; `/api/candles` checks `Sec-Fetch-Site: same-origin` when supplied, otherwise validates the scheme and host from `Origin` or `Referer`; per-route body size limits (4 KB on `/api/candles`, 16 KB on login/misc, 512 KB on content saves). Limits also cover chunked or unknown-length WSGI request bodies.verification on `/api/candles`; per-route body size limits (4 KB on `/api/candles`, 16 KB on login/misc, 512 KB on content saves). Limits also cover chunked or unknown-length WSGI request bodies.
* **Headers, CSP & encoding:** Strict CSP (`default-src 'none'; script-src 'self'; style-src 'self'`), `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, `Permissions-Policy`, COOP/CORP, `Cache-Control: no-store` on `/admin` and `/api`, HSTS over HTTPS; Jinja2 auto-escaping and `textContent` DOM rendering.
* **Upload hardening:** JPEG/PNG/WebP allow-list, explicit pixel-count decompression-bomb check before decoding, full Pillow re-encoding to WebP (strips EXIF/GPS), atomic temp-file writes with DB-failure rollback, total upload storage quota (`MAX_UPLOAD_TOTAL_MB`, including incomplete `.part` files), and orphan-file cleanup. Stale `.part` files older than one hour are removed at startup and during media GC; fresh in-flight files are retained. A shared `storage_lock` coordinates quota checks, media garbage collection, and consistent ZIP backups.
* **Accessibility & progressive enhancement:** Skip-to-main-content link, accessible lightbox dialog title with focus trap, `inert`/`tabindex` management on hidden certificate cards, `prefers-reduced-motion` support, and visible content even if JavaScript fails to load. Certificate decks render as a grid without JavaScript; scripting adds the interactive deck controls.

### Known Limitations
* Production startup checks estimate `SECRET_KEY` entropy and block short, repetitive, or low-entropy values; they do not validate the entropy of administrator passwords. The strength of a supplied `ADMIN_PASSWORD_HASH` still depends on operator discipline.
* Login lockout counters and candle cooldowns are in memory and reset on process restart (single-worker model). TOTP replay counters are stored durably in SQLite.
* Admin-only video uploads are validated by MP4/WebM header signature and size cap rather than full server-side transcoding.
* DDoS mitigation, TLS termination, OS patching, and infrastructure access logs depend on the hosting provider.
* Automated tests verify backend and template security regressions; this project has not undergone an independent third-party penetration test.

## 8. Running Tests

Install the development and test dependencies. `requirements-dev.txt` includes `-r requirements.txt`, so this installs both runtime and development requirements; then run the checks:

```bash
python -m pip install -r requirements-dev.txt
ruff check app tests
bandit -r app -ll -q
pip-audit -r requirements.txt
pip-audit -r requirements-dev.txt
pytest -q --cov=app --cov-report=term-missing
```

The test suite contains **59 pytest cases** (also executed automatically via GitHub Actions on push/PR). CI runs `ruff`, `bandit`, `pip-audit` for runtime and development requirements, and pytest with coverage. Coverage includes authentication, durable TOTP replay and Base32 validation, minimum TOTP secret length, atomic rate limiting, CSRF, XSS escaping, security headers, config and `SECRET_KEY` validation, fixed and chunked/unknown-length request body limits, upload validation and rollback, stale `.part` cleanup and quota accounting, concurrent section saves, candle FIFO retirement and expiry, legacy visitor-log migration and pruning, sanitized visitor logging, backup/GC consistency, end-to-end backup restore, and no-JavaScript certificate grid rendering.

## 9. Project Structure

```text
.github/workflows/ci.yml  GitHub Actions CI (ruff, bandit, pip-audit, pytest coverage; 59 cases)
app/                      Flask application (config, auth, db, candles, media, content, routes)
app/templates/            Public memorial page, admin login/dashboard/visitors, and error page
app/static/               CSS, vanilla JS, SVG favicon, and locally bundled WOFF2 fonts
docs/threat-model.md      Architecture, trust boundaries, and threat model
scripts/                  Helper scripts (make_hash.py, totp_setup.py)
tests/                    Automated pytest suite (59 cases)
data/                     SQLite database directory (memorial.db is git-ignored)
uploads/                  Uploaded media directory (media files are git-ignored)
.env.example              Environment configuration template (never commit .env)
LICENSE                   MIT License
pytest.ini                Pytest configuration
requirements.txt          Production dependencies
requirements-dev.txt      Development and testing dependencies
run.py                    Application entry point
```

## License

The application is released under the [MIT License](LICENSE). Bundled third-party fonts retain their own licenses in the corresponding files under `app/static/fonts/`; those assets are not covered solely by the root MIT license. Review the applicable font license before redistributing those files.
