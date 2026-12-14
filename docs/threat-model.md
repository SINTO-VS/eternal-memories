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
       |     * Small per-route request body limits (4 KB on candle API)
       |
       |-- Admin Routes (/admin/login, /admin/, /admin/save/*, /admin/upload, /admin/backup, /admin/visitors)
       |     * Constant-time username check + Werkzeug password hash + optional TOTP
       |     * Server-side SHA-256 hashed session tokens + HttpOnly/SameSite=Strict/Secure cookie
       |     * Per-session CSRF token required on all admin POST actions
       |
       |-- SQLite Database (data/memorial.db)
       |     * Parameterized queries throughout
       |     * Explicit BEGIN IMMEDIATE transactions for candle wall & content saves
       |
       +-- Local Upload Directory (uploads/)
             * Re-encoded WebP images (EXIF/GPS stripped) & signature-checked MP4/WebM videos
             * Random UUID filenames served through strict regex allow-list

## 2. Threat Analysis

| Threat | Implemented Controls | Known Limitations / Deployment Dependencies |
| :--- | :--- | :--- |
| **Brute-force / Credential stuffing** | Constant-time username comparison, Werkzeug password hashing, optional RFC 6238 TOTP with thread-safe replay lock, atomic per-IP sliding-window lockout (`LOGIN_MAX_FAILURES` / `LOGIN_LOCKOUT_MINUTES`), bounded key eviction (no full-table wipe), 16 KB body limit on login. | Rate-limit and TOTP replay state live in process memory (single-worker architecture) and reset on app restart. Weak user-chosen passwords still depend on operator discipline. |
| **Session hijacking & CSRF** | Random 32-byte session tokens stored only as SHA-256 hashes in SQLite; 30-min idle and 12-hour absolute timeouts; `HttpOnly; SameSite=Strict; Secure; Path=/admin` cookie; per-session CSRF token on every admin `POST`; `Sec-Fetch-Site` + scheme/host `Origin` validation on cookie-free `/api/candles`. | Compromised admin browser/device or stolen `.env` file compromises the admin session. |
| **Cross-Site Scripting (XSS)** | Jinja2 auto-escaping across all templates (`index.html`, `visitors.html`, `login.html`, `dashboard.html`); `textContent` DOM rendering in `admin.js`; strict CSP (`default-src 'none'; script-src 'self'; style-src 'self'`); no static inline scripts or styles. | Runtime CSP enforcement across all interactive views must still be verified in a real browser console. |
| **SQL Injection & Concurrent Write Races** | Parameterized SQL queries across all modules; `BEGIN IMMEDIATE` transactions in `candles.light()` and `content.save_section()` prevent candle cap bypasses and lost section updates. | Single-node SQLite design is intended for low-to-moderate memorial traffic, not high-concurrency multi-server deployments. |
| **Malicious Uploads & Disk Exhaustion** | Allow-listed image formats (JPEG/PNG/WebP), explicit pixel-count check before decoding (decompression-bomb guard), full Pillow re-encoding to WebP (removes EXIF/GPS), atomic temp-file writes with DB-failure rollback, total upload-directory quota (`MAX_UPLOAD_TOTAL_MB`), and orphan-file garbage collection. | Videos are admin-only and validated by MP4/WebM header signature and size cap rather than full server-side transcoding. |
| **IP Spoofing & Log Flooding** | Visitor logger reads only `request.remote_addr` (never raw `X-Forwarded-For` / `X-Real-IP`); 60-second per-(IP, source) deduplication; bot/empty User-Agent filtering; referrer stripped to origin only; time-based retention (`VISITOR_LOG_RETENTION_DAYS`) plus 50,000-row cap. | `ProxyFix` trusts the configured hop count (`TRUSTED_PROXIES`). Flask's port must never be exposed directly to the public internet when `TRUSTED_PROXIES > 0`. |
| **Backup Data Exposure** | Backup downloads require authenticated admin + CSRF, strip `admin_sessions` from the snapshot, spool large ZIPs to disk (`SpooledTemporaryFile`), and delete temporary `.db` snapshots in `finally`. | Backup ZIPs contain visitor logs and family media and must be stored privately off-server. |

## 3. Verification Status

* **Automated (42 pytest tests):** Authentication, TOTP RFC 6238 & concurrent replay, atomic rate limiting & eviction, CSRF, XSS escaping, CSP headers & no inline HTML styles, strict `APP_ENV` and numeric config bounds, request body limits, upload validation, decompression-bomb guard, storage quota & DB rollback, concurrent section saves, candle FIFO & expiry boundaries, `ProxyFix` visitor logging, backup failure cleanup, and accessibility markup.
* **Manual / Runtime Checks (perform before public launch):** Live browser console CSP check (desktop & mobile), keyboard/screen-reader walkthrough, Lighthouse accessibility audit, HTTPS/header check (SSL Labs / SecurityHeaders), and passive OWASP ZAP scan.