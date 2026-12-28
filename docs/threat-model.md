# Threat Model & Security Architecture — Eternal Memories

## 1. System Architecture & Trust Boundaries

```text
[Public Visitor / Administrator Browser]
             | HTTPS (TLS terminated at reverse proxy)
             v
[Reverse Proxy (Caddy / Nginx / hosting provider)]
  - Only public entry point
  - Must strip untrusted forwarding headers
  - Supplies the configured trusted-proxy hop information
             | HTTP over loopback / private network
             v
[Flask Application — single Gunicorn worker, threaded]
  |-- Public routes
  |     Homepage, candle API, media, robots, health check
  |     Public candle endpoint uses same-origin checks
  |
  |-- Administrator routes
  |     Login/TOTP, content editor, uploads, backups, visitor activity
  |     Server-side sessions and CSRF protection
  |
  |-- SQLite database
  |     Parameterized queries and explicit transactions
  |
  `-- Local upload directory
        Re-encoded WebP images and signature-checked MP4/WebM videos
```

The application is designed for one host and one Gunicorn worker. It is not a distributed or multi-instance deployment. The reverse proxy is the public network boundary; the Flask/Gunicorn port should remain private.

## 2. Threat analysis

| Threat | Implemented controls | Known limitations / deployment dependencies |
| :--- | :--- | :--- |
| **Brute-force, credential stuffing, and OTP abuse** | Constant-time username comparison (`hmac.compare_digest`), Werkzeug password hashing, production secret validation, optional RFC 6238 TOTP with replay counter persisted in SQLite, OTP consumption deferred until username/password checks succeed, atomic per-IP login lockout with bounded key eviction, and a small login request-body limit. | Login lockout counters are in process memory and reset on process restart. The current deployment model therefore uses one worker. The strength of an operator-supplied administrator password or password hash remains the operator's responsibility. |
| **Session theft and CSRF** | Random 32-byte session tokens stored only as SHA-256 hashes in SQLite; 30-minute idle and 12-hour absolute timeouts; `HttpOnly`, `SameSite=Strict`, `Secure`, and `/admin` cookie scope; signed time-limited login form token; per-session CSRF token on authenticated administrator POST actions. The public candle endpoint checks `Sec-Fetch-Site` when present and otherwise validates the scheme and host using `Origin` or `Referer`. | A compromised administrator device/browser or exposed `.env` file can compromise the administrator account or active application. |
| **Cross-site scripting (XSS)** | Jinja auto-escaping in templates; safe DOM text rendering in administrator JavaScript; restrictive Content Security Policy; no third-party frontend scripts or CDN dependencies. | Content Security Policy behaviour across all real browser interactions should still be checked in a browser console during deployment testing. |
| **Request flooding and chunked-body bypass** | Global and route-specific request-body limits. The application enforces limits against declared content length and reads unknown-length/chunked WSGI streams only up to the permitted limit plus one byte before rejecting oversized requests. | The reverse proxy should also enforce request-body limits, connection timeouts, and upstream timeouts to reduce slow-request abuse. |
| **SQL injection and concurrent write races** | Parameterized SQL throughout the application. Explicit `BEGIN IMMEDIATE` transactions protect candle creation, content saves, and TOTP replay-state consumption from relevant concurrent-write races. | SQLite is scoped to a single host and a single Gunicorn worker. It is not intended as a horizontally scaled multi-instance database. |
| **Malicious image uploads and storage exhaustion** | JPEG/PNG/WebP allow-list; image pixel-count checks; full Pillow re-encoding to WebP; EXIF/GPS metadata removal through re-encoding; upload-size and total-storage quotas; temporary-file writes; cleanup after failed database operations; orphan cleanup; storage coordination across quota checks, garbage collection, and backups. | The application does not provide general-purpose antivirus scanning. Video uploads are administrator-only and checked by signature and size, not fully transcoded or decoded server-side. The Pillow advisory described in Section 5 must also be considered. |
| **IP spoofing and visitor-log flooding** | Visitor logging uses `request.remote_addr`, not raw `X-Forwarded-For` or `X-Real-IP`; short-window deduplication; bounded deduplication state; bot/empty User-Agent filtering; referrer origin only; retention pruning and a 50,000-row cap. The visitor notice explains the categories of information recorded. | `ProxyFix` trusts the configured `TRUSTED_PROXIES` hop count. The reverse proxy must strip untrusted forwarding headers, and Flask must not be directly internet-accessible when proxy trust is enabled. |
| **Backup and repository data exposure** | Backup download requires administrator authentication and CSRF protection; active `admin_sessions` are removed from the backup database; temporary database snapshots are cleaned up; `.gitignore` excludes `.env`, SQLite database/journal files, and uploaded media. | Backup ZIPs still contain visitor logs and family media. Store them privately and restrict filesystem and cloud-storage permissions. |

## 3. Intentional non-goals

The project intentionally avoids components that are not required by its single-host memorial-site scope:

- **No external database or cache service:** SQLite with explicit transactions is used for the current single-worker deployment model.
- **No distributed task queue or multi-worker orchestration:** The application does not claim to support horizontally scaled workers.
- **No server-side video transcoding or antivirus daemon:** Video uploads are administrator-only and validated by format signature and size; this is a documented limitation, not equivalent to transcoding or malware scanning.
- **No frontend framework, build chain, or third-party CDN:** Vanilla JavaScript/CSS and locally hosted assets keep the frontend small and compatible with a restrictive same-origin policy.

## 4. Verification status

### Automated checks

The current repository test suite contains 59 pytest cases. GitHub Actions runs Ruff, Bandit, `pip-audit`, and pytest coverage checks.

The test suite covers authentication, durable TOTP replay protection, configuration validation, atomic rate limiting, CSRF, XSS escaping, security headers, request-body limits including chunked/unknown-length bodies, upload validation and rollback, temporary-file cleanup, quota accounting, concurrent content saves, candle FIFO retirement and expiry, visitor-log migration and pruning, backup consistency and restoration, and progressive-enhancement behaviour.

Static checks and automated tests reduce regression risk; they do not prove the absence of vulnerabilities.

### Manual checks before a public deployment

- Check browser-console output for Content Security Policy violations on desktop and mobile.
- Complete keyboard-only and screen-reader walkthroughs of public and administrator views.
- Verify the no-JavaScript fallback for content that claims progressive enhancement.
- Check reverse-proxy forwarding-header behaviour and the configured `TRUSTED_PROXIES` value.
- Verify HTTPS and response headers in the deployed environment.
- Perform a backup restore test using a copy of the production data, not the only backup.

## 5. Known dependency advisory: Pillow / CVE-2026-137940

The current dependency pin is `Pillow==13.0.0`. The GitHub advisory **GHSA-rr9w-vmjp-9cg9 / CVE-2026-137940** identifies Pillow versions through 13.0.0 as affected and currently lists no patched version. The issue is in `ImageMath` integer division/modulo when a mode-`I` image contains a specific value and the operation uses a divisor of `-1`. See the [GitHub security advisory](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9).

The current application's image-upload path accepts JPEG, PNG, and WebP, rejects TIFF uploads, and does not call `ImageMath`. This means the advisory's described trigger is not exposed through the normal application image-upload flow as currently implemented. It does **not** make the installed Pillow package unaffected or remove the need to upgrade when an official patched release is available.

The CI workflow temporarily ignores only `CVE-2026-137940` during `pip-audit`. The ignore must be removed after an officially patched Pillow release is available, the dependency is upgraded, and the advisory is rechecked. Other dependency findings must remain visible and must not be suppressed with a broad ignore.
