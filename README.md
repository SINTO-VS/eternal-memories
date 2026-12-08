# Eternal Memories

A quiet, mobile-first memorial website with a shared candle wall, a life timeline, photographs and video,
and an administrator page where **every text, photo, video, label and section is edited without touching code**.
English and Malayalam are built in, with a visible EN / മലയാളം switch.

Stack: Python 3 + Flask, SQLite, plain HTML/CSS/JavaScript. No external services, no analytics, no CDN. Fonts are bundled.

## 1. Run it on your own computer (5 minutes)

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env
```

Open `.env` and fill in at least:

| Setting | What to put |
|---|---|
| `APP_ENV` | `development` on your computer, `production` on the live server |
| `SECRET_KEY` | run `python -c "import secrets; print(secrets.token_hex(32))"` and paste the result |
| `ADMIN_USERNAME` | your login name |
| `ADMIN_PASSWORD` | your password, **at least 12 characters** |

Then start it:

```bash
python run.py
```

Open http://127.0.0.1:5000 for the website and http://127.0.0.1:5000/admin/ for the administrator page.

In `production` mode the app **refuses to start** if the secret key is short, the username is missing or the password is weak or still a placeholder.
To change the username or password later, edit `.env` and restart. The `.env` file is the only place they live.

## 2. The administrator page (`/admin/`)

Sign in with the username and password from `.env`. On a phone it works as a list of folding sections; each has its own **Save** button and saved changes are live immediately.

| Section | What you control |
|---|---|
| Memorial details | name, born / passed, quote, Bible verse and reference (English + Malayalam), portrait |
| Biography and chapters | main biography, tap-to-open chapters (add, reorder, remove) |
| Family | relationship, name, photo, order |
| Life timeline | year, title, description, photo, order |
| Photographs and video | upload several photos at once, captions, order, remove; one video (MP4 or WebM) |
| Visit, remember and contact | resting place and address (adds an **Open in Maps** button), service date / time / place, anniversary, **family email** for the Contact button |
| Candle | optional background photo; remove an inappropriate candle name |
| Sections and order | show / hide and reorder sections |
| Texts and labels | every button, heading and message on the site, in English and Malayalam |
| Backup and activity | download a full backup; see recent admin activity |

Good to know:
- A section with no content is hidden automatically, so a new site stays clean and minimal.
- Fields that have **English and Malayalam** show a warning if Malayalam is empty. Visitors reading Malayalam then see the English text for that item.
- Photos are converted to WebP and all hidden data (camera model, GPS location) is removed. Two sizes are made so phones load fast.
- The Contact button opens the visitor's own email app. It is an ordinary email, not private messaging. Leave the email empty to hide the button.

### Extra login protection (optional)
Run `python scripts/totp_setup.py`, add the printed `ADMIN_TOTP_SECRET=...` to `.env`, and add the secret to an authenticator app
(Google / Microsoft Authenticator). Login then also needs the 6-digit code. SMS codes are not included because they need a paid SMS service.

To keep your password out of `.env` as plain text, run `python scripts/make_hash.py` and use `ADMIN_PASSWORD_HASH=` instead of `ADMIN_PASSWORD=`.

## 3. The candle wall
- Candles are saved on the **server**; every visitor sees the same wall. A candle is shown as lit only after the server has saved it.
- Defaults come from the original project brief: **30 candles at once, each lasting at most 72 hours, oldest retired first**. Change with `MAX_ACTIVE_CANDLES` and `CANDLE_LIFETIME_HOURS` in `.env`.
- One candle per device every 3 minutes (`CANDLE_COOLDOWN_MINUTES`). No IP address is stored; the limiter uses a temporary scrambled value kept in memory.
- Visitor names are optional, plain text only, and deleted a day after the candle ends.

## 4. Putting it online

You need a server (a small VPS is enough) and HTTPS. Example with gunicorn behind Caddy (Caddy gets the HTTPS certificate automatically):

```bash
pip install -r requirements.txt
gunicorn -w 1 --threads 8 -b 127.0.0.1:8000 run:app
```

`Caddyfile`:
```
your-domain.example {
    reverse_proxy 127.0.0.1:8000
    request_body { max_size 70MB }
}
```

In `.env` set `APP_ENV=production` and **`TRUSTED_PROXIES=1`** (otherwise every visitor looks like one person to the rate limiter).
Use **one** gunicorn worker (`-w 1`): the login and candle rate limits live in memory. Threads give plenty of capacity for a memorial page.
Run it as a service (systemd) so it restarts after a reboot, and `chmod 600 .env`.

**QR code:** make the QR from the final `https://` address only after the site is live. Use high error correction ("H") and test-scan the printed result, in daylight, before it goes on the stone.

## 5. Backups
Admin → *Backup and activity* → **Download backup** gives one zip with the database and every upload. Do this after big changes and keep a copy off the server.
To restore: stop the app, put `memorial.db` from the zip into `data/`, put the files in `uploads/` into `uploads/`, start the app.

## 6. Security: what is built in, and what is not

Built in:
- Admin login from `.env`, compared in constant time; same work whether or not the username is right. Lock-out per visitor (5 failures, 15 minutes), so strangers cannot lock *you* out.
- Server-side sessions (30 minutes idle, 12 hours maximum), cookie `HttpOnly`, `SameSite=Strict`, `Secure` in production, limited to `/admin`. Sign-out ends the session on the server.
- CSRF protection on every admin action; the public candle form checks it comes from the site itself (`Sec-Fetch-Site` / `Origin`).
- Strict Content-Security-Policy (no inline scripts or styles, no outside sources), plus nosniff, frame blocking, same-origin referrer policy and HSTS over HTTPS.
- All text is escaped by the template engine; nothing is inserted as HTML. Parameterised SQL only.
- Uploads: allow-list of types, size caps, full image re-encoding, random file names, path-traversal-proof file serving. Videos are checked by file header and size only, and only the signed-in admin can upload them.
- Visitors get **no cookies**. No analytics, no advertising, no third-party scripts, fonts are bundled.
- Errors show a plain page; details stay in the server log.

Not built in (be honest with yourself about these):
- **No website is 100% safe.** This one has a small attack surface, but your server, operating system, HTTPS setup, DNS account and the phone or laptop you sign in from matter just as much.
- A weak or reused admin password defeats everything. Use 16+ random characters and turn on the authenticator code.
- Protection against large floods of traffic (DDoS) must come from your host or a service in front of it.
- Your hosting company and any proxy keep their own access logs (including IP addresses). This app does not store them.
- Rate limits reset when the app restarts.
- This was checked with 27 automated tests and browser tests. It has **not** had a professional penetration test.

Tests: `pip install pytest` then `python -m pytest -q tests`.

## 7. Files
```
app/            the application (config, auth, candles, media, content, routes)
app/templates/  public page, admin login and dashboard
app/static/     css, js, bundled fonts
tests/          automated tests
scripts/        make_hash.py, totp_setup.py
.env.example    copy to .env (never share or upload .env)
```
