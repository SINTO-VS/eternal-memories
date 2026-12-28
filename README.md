# Eternal Memories

[![CI](https://github.com/SINTO-VS/eternal-memories/actions/workflows/ci.yml/badge.svg)](https://github.com/SINTO-VS/eternal-memories/actions/workflows/ci.yml)

## Screenshots

### Desktop — English
![Desktop English](docs/screenshots/desktop-home-en.jpg)

### Desktop — Malayalam
![Desktop Malayalam](docs/screenshots/desktop-home-ml.jpg)

### Mobile
![Mobile homepage](docs/screenshots/mobile-home-en.jpg)

![Mobile footer](docs/screenshots/mobile-footer-en.jpg)

## Demo

[Watch the site walkthrough](docs/demo/site-walkthrough.mp4)

A mobile-first, bilingual memorial website built with **Python 3.12, Flask, SQLite, and vanilla HTML, CSS, and JavaScript**. It provides a public memorial page, a shared candle wall, a life timeline, a photo gallery, video support, English/Malayalam language switching, and an administrator dashboard for managing memorial content.

The application is designed to be self-hosted. This repository contains the application source code and sample configuration; it does **not** contain the hosted site's private database, uploaded media, or personal memorial content.

Public pages do not set visitor-tracking cookies. The administrator area uses an authenticated session cookie. The application does not include advertising, third-party analytics, external CDNs, or third-party frontend scripts. Fonts and frontend assets are hosted locally.

## Features

- **Bilingual public page:** English and Malayalam language switching (`EN / മലയാളം`).
- **Memorial content:** Biography, chapters, family information, life timeline, photographs, and video.
- **Shared candle wall:** Server-backed candles stored in SQLite, with configurable limits, expiry, and per-IP cooldowns.
- **Administrator dashboard:** Password-protected content management with optional TOTP two-factor authentication.
- **Media management:** Image and video uploads with format checks, size limits, storage quotas, and cleanup.
- **Visitor activity:** A private administrator view of limited visitor-log records, with retention and row caps.
- **Backups:** Downloadable ZIP backup containing the SQLite database and uploaded media; active admin sessions are excluded from the database snapshot.
- **Accessibility:** Keyboard support, skip link, reduced-motion support, and progressive enhancement for key content.
- **Self-hosted frontend:** Vanilla JavaScript and CSS, locally bundled fonts, and no frontend build system.

## Technology

| Area | Technology |
| :--- | :--- |
| Runtime | Python 3.12 |
| Web framework | Flask |
| Database | SQLite |
| Image processing | Pillow |
| Production server | Gunicorn |
| Frontend | HTML, CSS, vanilla JavaScript, SVG |
| Automated tests | pytest, pytest-cov |
| Static checks | Ruff, Bandit, pip-audit |

## Architecture overview

```text
Browser (Public / Admin)
        | HTTPS
        v
Reverse Proxy (Caddy / Nginx / hosting provider)
        | Internal HTTP
        v
Flask Application (single Gunicorn worker, threaded)
   |-- Public routes
   |     Homepage, candle API, media, health check
   |
   |-- Admin routes
   |     Login/TOTP, content editor, media uploads, backups, visitor activity
   |
   |-- SQLite
   |     Settings, media metadata, candles, admin sessions, audit and visitor logs
   |
   `-- Local storage
         Uploaded images and videos
```

The deployment model is intentionally a **single-node SQLite application**. The documented production configuration uses one Gunicorn worker with multiple threads. This matches the application's process-local login lockout and candle cooldown implementation.

For trust boundaries, threats, controls, and deployment dependencies, see [`docs/threat-model.md`](docs/threat-model.md).

## Local setup

### Requirements

- Python 3.12.
- `pip`.
- Git, or an archive utility if downloading the source ZIP.
- A local directory where the application can create its SQLite database and uploaded-media files.

### 1. Get the source

```bash
git clone https://github.com/SINTO-VS/eternal-memories.git
cd eternal-memories
```

You can also select **Code → Download ZIP** on GitHub and extract the archive. The source repository intentionally excludes the production `.env` file, SQLite database files, uploaded media, personal memorial content, and local virtual environments. A fresh clone or source ZIP is therefore a clean application instance, not a copy of the hosted site's content.

### 2. Create a virtual environment and install dependencies

#### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

If PowerShell prevents virtual-environment activation, call the interpreter directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

#### Linux and macOS

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

### 3. Configure the local environment

Open `.env` and configure at least the following values:

| Variable | Purpose |
| :--- | :--- |
| `APP_ENV` | Use `development` for local work and `production` for a live deployment. |
| `SECRET_KEY` | A unique, random application secret. Use at least 32 characters in production. |
| `ADMIN_USERNAME` | Administrator login name. |
| `ADMIN_PASSWORD` | Administrator password, at least 12 characters in production; alternatively configure `ADMIN_PASSWORD_HASH`. |

Generate a random secret with:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Do not commit `.env`, share it, or paste its contents into public issue reports. `.env.example` is a template; it is not a production secret file.

### 4. Run the application

```bash
python run.py
```

Open these local addresses:

- Public page: `http://127.0.0.1:5000/`
- Administrator login: `http://127.0.0.1:5000/admin/`

The application initializes its SQLite tables on startup. The database is stored at `data/memorial.db` by default, and uploaded files are stored in `uploads/` by default. Both locations can be changed through environment configuration.

In production mode, startup validation rejects invalid environment values, short or placeholder secrets/passwords, malformed password hashes, and invalid non-empty TOTP secrets. Configure the production environment before deployment rather than relying on development defaults. The application validates the production `SECRET_KEY`; it does not automatically measure the strength of an operator-supplied administrator password hash.

## Administrator dashboard

The administrator dashboard is available under `/admin/`. It allows the site operator to manage the memorial without editing application source code.

| Dashboard area | Managed content |
| :--- | :--- |
| Memorial details | Name, dates, quote, Bible verse and reference, and portrait |
| Biography and chapters | Main biography and expandable chapter cards |
| Family | Relationship, name, photograph, and display order |
| Life timeline | Dates, titles, descriptions, single images, and stacked image/certificate decks |
| Gallery and video | Photo uploads, captions, ordering, and one MP4/WebM video |
| Visit and contact | Resting-place information, map link, service details, anniversary note, and family contact address |
| Candle settings | Optional candle-wall background and candle moderation |
| Sections and order | Show, hide, and reorder page sections |
| Texts and labels | English and Malayalam interface text and labels |
| Backup and activity | ZIP backup, administrator audit activity, and visitor activity |

The current application enforces list limits in both frontend and backend code. These include up to 8 chapters, 20 family members, 40 timeline events, 30 images per timeline event, and 60 gallery photos.

### Optional administrator hardening

**Enable authenticator-based TOTP:**

```bash
python scripts/totp_setup.py
```

Add the generated Base32 secret to `.env` as `ADMIN_TOTP_SECRET`, then configure the same secret in a compatible authenticator application. Treat the secret like a password.

**Use a password hash instead of a plaintext environment value:**

```bash
python scripts/make_hash.py
```

Set the resulting value as `ADMIN_PASSWORD_HASH` in `.env` and remove or leave unset `ADMIN_PASSWORD`. Protect the `.env` file and any backups that contain it; the application backup does not need to contain `.env`.

## Shared candle wall

- Candle records are stored in SQLite, so visitors see the same wall when the page is refreshed or a candle is added.
- Writes use explicit SQLite transactions to enforce the active-candle limit under concurrent requests.
- Default configuration: 30 active candles, 72-hour lifetime, and a 3-minute per-IP cooldown.
- The oldest active candle is retired first when the configured limit is reached.
- Names are optional plain text, limited to 50 characters, and control characters are removed.
- Expired candles are retired and deleted automatically one day after expiry.
- Cooldown state is held in process memory. It resets when the application process restarts, and visitors sharing the same public IP address may share a cooldown bucket.

Relevant environment variables:

```dotenv
MAX_ACTIVE_CANDLES=30
CANDLE_LIFETIME_HOURS=72
CANDLE_COOLDOWN_MINUTES=3
```

## Visitor activity and privacy

The administrator can view a limited visitor activity log. It is intended to help distinguish visits through a QR-tagged link (`/?source=qr`) from direct visits; it is not an advertising or analytics system.

The log may contain:

- Client IP address as seen by Flask (`request.remote_addr`).
- Browser User-Agent.
- Primary browser language.
- Referrer origin only; credentials, paths, query strings, and fragments are removed.
- Visit timestamp and visit source (QR-tagged or direct).

Known/empty bot User-Agents are skipped. Repeat visits from the same IP and source are deduplicated for 60 seconds. Records are pruned according to `VISITOR_LOG_RETENTION_DAYS` (90 days by default) and the table is capped at 50,000 rows.

**Deployment privacy responsibility:** The site operator should make the visitor-log collection clear to visitors and choose a retention period appropriate for the deployment. Backups also contain visitor logs and uploaded media, so backup ZIP files must be stored privately.

### Reverse-proxy IP configuration

The application uses Flask's `request.remote_addr` and does not directly trust raw `X-Forwarded-For` or `X-Real-IP` values. Configure `TRUSTED_PROXIES` to the exact number of trusted reverse-proxy hops in front of Flask. The proxy must strip untrusted forwarding headers and provide the expected forwarding information. Do not expose the Flask application port directly to the public internet when `TRUSTED_PROXIES` is greater than zero.

## Deployment

The production dependencies include Gunicorn. A typical deployment places the application behind a reverse proxy that terminates HTTPS and forwards requests to Gunicorn over a private interface.

Example Gunicorn command:

```bash
gunicorn -w 1 --threads 8 -b 127.0.0.1:8000 run:app
```

Example Caddy configuration:

```caddy
your-domain.example {
    reverse_proxy 127.0.0.1:8000
    request_body {
        max_size 70MB
    }
}
```

Production checklist:

1. Set `APP_ENV=production`.
2. Generate and configure a unique `SECRET_KEY` and strong administrator credentials.
3. Set `TRUSTED_PROXIES` to the correct proxy-hop count.
4. Terminate HTTPS at a correctly configured reverse proxy.
5. Keep the Flask/Gunicorn port private; do not expose it directly to the internet.
6. Restrict access to `.env`, `data/`, `uploads/`, and backup files at the operating-system level.
7. Use one Gunicorn worker (`-w 1`) with the current process-local rate-limit design.
8. Test backup restoration before relying on backups for recovery.

### Backups and restoration

Use **Admin → Backup and activity → Download backup** to download the ZIP snapshot. It contains the SQLite database snapshot and uploaded media. The `admin_sessions` table is removed from the backup database. Visitor logs and personal media remain in the backup, so treat the ZIP as sensitive data.

To restore a backup:

1. Stop the application.
2. Keep a separate copy of the current `data/` and `uploads/` directories before replacing anything.
3. Restore the database file to the configured database location.
4. Restore the media files to the configured upload directory.
5. Start the application and verify the public page and administrator dashboard.

The deployment operator is responsible for keeping backups off-server, limiting access to them, and periodically testing restoration.

## Security controls

The following controls are implemented in the current source. They are not a claim that the application has undergone an independent security certification or penetration test.

- **Authentication and sessions:** Constant-time username comparison, Werkzeug password hashing, optional RFC 6238 TOTP with replay state persisted in SQLite, atomic login lockout, and random server-side session tokens stored as SHA-256 hashes. Sessions have a 30-minute idle timeout and a 12-hour absolute timeout. Administrator cookies use `HttpOnly`, `SameSite=Strict`, `Secure`, and `Path=/admin` attributes.
- **CSRF and request origin:** Authenticated administrator POST actions require per-session CSRF tokens. The public candle endpoint checks `Sec-Fetch-Site` when present and otherwise validates the scheme and host using `Origin` or `Referer`.
- **Request-size limits:** Route-specific request body limits are applied, including handling for chunked or unknown-length WSGI request bodies.
- **SQL safety:** Database operations use parameterized SQL. Explicit `BEGIN IMMEDIATE` transactions protect selected concurrent updates, including candle creation, content saves, and TOTP replay-state consumption.
- **Browser protections:** Content Security Policy, `X-Content-Type-Options: nosniff`, frame restrictions, referrer and permissions policies, and other response headers are configured by the application.
- **Template and DOM safety:** Jinja auto-escaping is used in templates, and admin-side dynamic text is rendered through safe DOM text APIs rather than HTML-string insertion.
- **Image uploads:** JPEG, PNG, and WebP are allow-listed. Image dimensions/pixel count are checked, images are re-encoded to WebP, and metadata such as EXIF/GPS is not retained in the re-encoded output.
- **Upload storage:** Upload size and total-storage quotas, temporary-file handling, database-failure cleanup, orphan cleanup, and shared storage coordination are implemented.
- **Backups:** Backup downloads require administrator authentication and CSRF protection. The database snapshot excludes active admin sessions.
- **Accessibility and progressive enhancement:** Skip navigation, keyboard-accessible interactions, reduced-motion handling, and non-JavaScript fallbacks are included for supported content.

## Known limitations and deployment responsibilities

- **Single-worker deployment:** Login lockout and candle cooldown state are process-local and reset after a process restart. The documented deployment therefore uses one Gunicorn worker. This is not a multi-instance/distributed rate-limiting design.
- **Video processing:** Admin video uploads are checked using file signatures and size limits; the application does not perform full server-side video transcoding.
- **Infrastructure:** TLS termination, operating-system patching, firewall rules, reverse-proxy hardening, denial-of-service protection, filesystem permissions, and infrastructure log retention depend on the hosting environment and operator.
- **Independent assessment:** Automated tests and static checks are useful regression controls, but this project has not undergone an independent third-party penetration test.
- **Backup sensitivity:** Backup files include visitor-log data and family media. They must be protected like private application data.

### Temporary Pillow advisory exception

The pinned dependency `Pillow==13.0.0` is currently affected by the GitHub advisory for **CVE-2026-137940**. The advisory describes a denial-of-service condition in Pillow's `ImageMath` integer divide/modulo operations when particular data from a mode-`I` image is processed, and currently lists no patched version. See the [GitHub security advisory](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9).

The current application upload path accepts JPEG, PNG, and WebP images, rejects TIFF uploads, re-encodes accepted images, and does not call Pillow `ImageMath`. This reduces exposure through the application's normal image-upload path; it does **not** mean the installed Pillow dependency is vulnerability-free.

CI temporarily passes `--ignore-vuln CVE-2026-137940` to `pip-audit` so that this one disclosed advisory does not hide other dependency findings. The exception must be removed after an officially patched Pillow release is available, the dependency is upgraded, and the advisory has been rechecked. Do not add broad vulnerability ignores to make CI pass.

## Development and tests

Install the development requirements. `requirements-dev.txt` includes `-r requirements.txt`, so it installs both runtime and development dependencies:

```bash
python -m pip install -r requirements-dev.txt
```

Run the same checks locally:

```bash
ruff check app tests
bandit -r app -ll
pip-audit -r requirements.txt --ignore-vuln CVE-2026-137940
pip-audit -r requirements-dev.txt --ignore-vuln CVE-2026-137940
pytest -q --cov=app --cov-report=term-missing
```

The current test suite contains **59 pytest cases**. GitHub Actions runs linting, Bandit, dependency auditing, and pytest coverage checks on pushes to `main` and pull requests targeting `main`.

The tests cover areas including authentication, TOTP replay protection, configuration validation, rate limiting, CSRF, template escaping, security headers, request-size limits, media validation, upload rollback and cleanup, concurrent content updates, candle expiry/retirement, visitor-log migration and pruning, backup consistency/restoration, and progressive-enhancement markup.

## Repository structure

```text
.github/workflows/ci.yml  GitHub Actions CI workflow
app/                      Flask application modules
app/templates/            Public, admin, visitor, and error templates
app/static/               CSS, vanilla JavaScript, SVG, and local fonts
docs/threat-model.md      Trust boundaries, threats, controls, limitations
scripts/                  Password-hash and TOTP setup helpers
tests/                    Automated pytest suite
data/                     SQLite database directory (database files are ignored by Git)
uploads/                  Uploaded-media directory (media files are ignored by Git)
.env.example              Sample environment configuration
.gitignore                Local secrets, database, uploads, and generated files exclusions
LICENSE                   Root MIT license
requirements.txt          Runtime dependencies
requirements-dev.txt      Development and test dependencies
run.py                    Application entry point
```

## License

The application source is released under the [MIT License](LICENSE). Bundled third-party fonts retain their own licenses in the corresponding files under `app/static/fonts/`. Those font assets are not covered solely by the root MIT license; review their individual license files before redistributing them.
