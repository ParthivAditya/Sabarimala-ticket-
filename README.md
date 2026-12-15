# Sabarimala Push Alerts — Render project

## Included files
- `app.py` — FastAPI app, device subscriptions, push sender, 30-minute page-change monitor.
- `static/index.html` — install/subscribe page.
- `static/sw.js` — service worker to display push notifications.
- `requirements.txt` — Python dependencies.
- `render.yaml` — Render Blueprint.
- `Procfile` — web start command.
- `generate_vapid.py` — generate browser push keys locally.

## Upload to GitHub
Upload the contents of this folder to the repository root, preserving `static/`.

## Render deployment
Create a Render Web Service from the GitHub repository, or use Blueprint with `render.yaml`.
Build command: `pip install -r requirements.txt`
Start command: `uvicorn app:app --host 0.0.0.0 --port $PORT`

Set these Environment variables in Render:
- `VAPID_PUBLIC_KEY` — public key printed by `generate_vapid.py`.
- `VAPID_PRIVATE_KEY_PEM` — full PEM text printed by `generate_vapid.py`, including BEGIN/END lines.
- `VAPID_SUBJECT` — e.g. `mailto:you@example.com`.
- `ADMIN_KEY` — a long random secret. Do not commit it or send it in chat.
- Optional `DATABASE_PATH` — defaults to `./data/alerts.db`.

## Generate VAPID keys
On your computer, install Python then run:
```bash
pip install cryptography
python generate_vapid.py
```
Copy the public key into `VAPID_PUBLIC_KEY`. Copy the entire private PEM block into `VAPID_PRIVATE_KEY_PEM`. Keep the private key secret. If you regenerate keys, replace both values together.

## Verify deployment
Open:
- `/health` — should return JSON with `ok: true`.
- `/` — should show the Sabarimala Alerts page.
- `/config` — should return the public key after configuration.
- `/status` — shows saved subscription count.

## Subscribe both phones
Android: open the Render HTTPS URL in Chrome, tap Enable push notifications, and allow permission.
iPhone: open the URL in Safari, use Share → Add to Home Screen, launch the installed web app, then enable notifications. iOS web push requires a Home Screen web app on supported iOS versions.

## Send a test notification
After subscribing at least one phone, send an HTTP POST to `/admin/test` with header:
`x-admin-key: YOUR_ADMIN_KEY`
This endpoint is intended for testing. Keep ADMIN_KEY private.

## Critical limitations
1. The monitor detects text changes on official pages. It does NOT parse or verify actual available booking slots. A page change is not proof tickets are released.
2. The 30-minute scheduler runs inside the web process. Render Free services can spin down when idle; they may not check every 30 minutes.
3. The SQLite database is stored on the service filesystem by default. On Render Free, filesystem data may be lost on redeploy/restart. Subscriptions may need to be re-added. Reliable operation needs persistent storage/database and an always-on or external scheduled worker.
4. This is an alerting starter only. It does not book tickets, log in, or bypass queues.
