# Threat Model & Security Architecture — Eternal Memories

## 1. System Architecture & Trust Boundaries

    [Public Visitor / Admin Browser]
            |  HTTPS (TLS terminated at reverse proxy)
            v
    [Reverse Proxy (Caddy / Nginx / PythonAnywhere)]
- Only entry point exposed to the internet
- Strips untrusted forwarding headers; adds known hop count (TRUSTED_PROXIES)
            |  HTTP (loopback / internal only)
            v
    [Flask Application (Single Gunicorn Worker, Threaded)]
       |-- Public Routes (/, /api/candles, /media/<name>, /robots.txt, /healthz)
       |     * Cookie-free, strict CSP, same-origin check on POST /api/candles
       |     * Per-route request body limits (4 KB on candle API), including chunked/unknown-length WSGI streams
       |
       |-- Admin Routes (/admin/login, /admin/, /admin/save/*, /admin/upload, /admin/backup, /admin/visitors)
       |     * Constant-time username check + Werkzeug password hash + optional durable SQLite TOTP
       |     * Server-side SHA-256 hashed session tokens + HttpOnly/SameSite=Strict/Secure cookie
       |     * Signed, time-limited form token on login; per-session CSRF token required on authenticated admin POST actions
       |
       |-- SQLite Database (data/memorial.db)
       |     * Parameterized queries throughout
       |     * Explicit BEGIN IMMEDIATE transactions for candle wall, content saves, and TOTP replay state
       |
       +-- Local Upload Directory (uploads/)
- Re-encoded WebP images (EXIF/GPS stripped) & signature-checked MP4/WebM videos
- Process-wide storage lock coordinating upload quotas, media GC, and consistent ZIP backups
- Random UUID filenames served through strict regex allow-list

## 2. Threat Analysis

| Threat | Implemented Controls | Known Limitations / Deployment Dependencies |
| :--- | :--- | :--- |
| **Brute-force, Credential Stuffing & OTP Abuse** | Constant-time username comparison (`hmac.compare_digest`), Werkzeug password hashing (`scrypt`/`pbkdf2`), high-entropy production `SECRET_KEY` validation, optional RFC 6238 TOTP with SQLite-persisted replay counter (`totp_state` updated via `BEGIN IMMEDIATE`), OTP consumption deferred until username and password succeed, atomic per-IP sliding-window lockout (`LOGIN_MAX_FAILURES` / `LOGIN_LOCKOUT_MINUTES`) with bounded key eviction, and 16 KB login body limit. | Rate-limit counters live in process memory (single-worker architecture) and reset on app restart. Strength of an operator-chosen `ADMIN_PASSWORD_HASH` still depends on operator discipline. |
| **Session Hijacking & CSRF** | Random 32-byte session tokens stored only as SHA-256 hashes in SQLite; 30-min idle and 12-hour absolute timeouts; `HttpOnly; SameSite=Strict; Secure; Path=/admin` cookie; login uses a signed, time-limited form token while authenticated admin `POST` actions require the per-session CSRF token; the cookie-free `/api/candles` endpoint checks `Sec-Fetch-Site` when available and otherwise validates the scheme and host using `Origin` or `Referer`. | A compromised admin browser/device or leaked `.env` file compromises the admin session. |
| **Cross-Site Scripting (XSS)** | Jinja2 auto-escaping across all templates (`index.html`, `visitors.html`, `login.html`, `dashboard.html`); `textContent` DOM rendering in `admin.js`; strict CSP (`default-src 'none'; script-src 'self'; style-src 'self'`); no static inline scripts or styles. | Runtime CSP enforcement across all interactive views (including JS style updates and canvas rendering) must be verified in a real browser console. |
| **Request Flooding & Chunked Body Bypass** | Global `MAX_CONTENT_LENGTH` cap plus strict per-route limits (`4 KB` `/api/candles`, `512 KB` `/admin/save/*`, `16 KB` other non-upload POSTs). Enforces limits against raw WSGI `CONTENT_LENGTH` and reads unknown-length/chunked `wsgi.input` streams up to `limit + 1` bytes before rejecting with `413`. | Reverse proxy should also enforce connection/request timeouts and upstream body caps to mitigate slow-loris attacks. |
| **SQL Injection & Concurrent Write Races** | Parameterized SQL queries across all modules; `BEGIN IMMEDIATE` transactions in `candles.light()`, `content.save_section()`, and `auth._consume_totp_step()` prevent candle cap bypasses, lost section updates, and concurrent OTP replays. | Single-node SQLite design is scoped for low-to-moderate memorial traffic under one Gunicorn worker (`-w 1 --threads 8`). |
| **Malicious Uploads, Quota Races & Backup Drift** | Allow-listed image formats (JPEG/PNG/WebP), pixel-count check before decoding (`MAX_IMAGE_PIXELS` decompression-bomb guard), full Pillow re-encoding to WebP (removes EXIF/GPS), atomic `.part` writes with DB-failure rollback, and a shared `storage_lock` coordinating `MAX_UPLOAD_TOTAL_MB` quota checks including `.part` files across concurrent image/video uploads, orphan GC, and consistent DB+media ZIP backups. Stale `.part` files older than one hour are removed at startup and during GC; fresh in-flight files remain protected by the same lock. | Videos are admin-only and validated by MP4/WebM header signature and size cap rather than full server-side transcoding. |
| **IP Spoofing & Visitor Log Flooding** | Visitor logger reads only `request.remote_addr` (never raw `X-Forwarded-For` / `X-Real-IP`); 60-second per-(IP, source) deduplication with a hard 5,000-key ceiling (evicting oldest entries under flood); bot/empty User-Agent filtering; referrer stored as an origin assembled from hostname and safe non-default port, excluding credentials and paths; startup, hourly time-throttled, and admin-view retention pruning (`VISITOR_LOG_RETENTION_DAYS`, 90 days by default) plus 50,000-row cap. Visitors are told that logs contain IP address, User-Agent, browser language, referrer origin, timestamp, and source, and that no third-party analytics or ads are used. | `ProxyFix` trusts the configured hop count (`TRUSTED_PROXIES`). Flask's port must never be exposed directly to the public internet when `TRUSTED_PROXIES > 0`. |
| **Backup & Repo Data Exposure** | Backup downloads require authenticated admin + CSRF, strip `admin_sessions` from the snapshot, spool large ZIPs to disk (`SpooledTemporaryFile`), and delete temporary `.db` snapshots in `finally`. `.gitignore` excludes `.env`, SQLite databases, `-wal`, `-shm`, and `-journal` rollback files, and `uploads/`. | Backup ZIPs contain visitor logs and family media and must be stored privately off-server. |

## 3. Intentional Non-Goals (Scope Discipline)

To keep the attack surface small and maintainable for a single-administrator memorial site, the following enterprise components are intentionally excluded:

- **No external database or cache server (PostgreSQL / Redis):** Single-worker SQLite with `BEGIN IMMEDIATE` and process-wide locking satisfies the concurrency and durability needs without extra network services or credential surfaces.
- **No server-side video transcoding or antivirus daemon:** Uploads are strictly authenticated admin actions; enforcing magic-byte signatures, size/total quotas, and `nosniff` serving avoids heavy FFmpeg/ClamAV attack surfaces.
- **No frontend build chain or third-party CDN assets:** Self-hosted fonts and vanilla JS/CSS eliminate supply-chain risks and enable a strict `'self'`-only CSP, with progressive enhancement fallback when JavaScript is disabled.

## 4. Verification Status

- **Automated (59 pytest cases + CI static checks):** Authentication, durable SQLite TOTP replay across restarts & wrong-password OTP preservation, Base32 config validation and minimum secret length, atomic rate limiting & eviction, CSRF, XSS escaping, CSP headers & no inline HTML styles, strict `APP_ENV`, `SECRET_KEY` entropy & numeric config bounds, fixed/malformed and chunked/unknown-length request body limits, upload validation, decompression-bomb guard, `.part` quota and stale cleanup, concurrent image/video storage quota & DB rollback, malformed strings validation, concurrent section saves, backup/GC consistency & failure cleanup plus end-to-end ZIP restore, candle FIFO retirement & expiry boundaries, legacy visitor schema migration & pruning, sanitized `ProxyFix` visitor logging, dedup hard cap, startup & hourly time-throttled pruning, and no-JS progressive enhancement markup/CSS.
- **Manual / Runtime Checks (perform before public launch):** Live browser console CSP check (desktop & mobile), keyboard/screen-reader walkthrough, no-JS certificate deck visual check, Lighthouse accessibility audit, reverse-proxy header stripping verification, and HTTPS/header check (SSL Labs / SecurityHeaders).