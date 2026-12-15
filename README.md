# Sabarimala Ticket Push Alerts (Android + iPhone)

This is a starter web app. It is **not deployed or running yet**. Once hosted over HTTPS and configured with VAPID keys, open its URL on each phone and subscribe each device separately.

## What it does
- Monitors the official Virtual-Q portal and official press-release page every 30 minutes.
- Sends Web Push notifications to every subscribed device when monitored page content changes.
- A notification opens the official booking portal.

**Accuracy limitation:** this first version detects page changes, not confirmed slot/date availability. A page change can be unrelated to ticket release, and a release that does not change the monitored page text may be missed. It does not log in, reserve tickets, bypass queues, or guarantee alerts.

## Deploy
1. Create a Python 3.11+ web service from this folder on a host that supports persistent storage and a continuously running process.
2. Set the start command to `uvicorn app:app --host 0.0.0.0 --port $PORT`.
3. Configure environment variables:
   - `VAPID_PUBLIC_KEY`
   - `VAPID_PRIVATE_KEY`
   - `VAPID_SUBJECT` (e.g. `mailto:you@example.com`)
   - `ADMIN_KEY` (a long random secret)
   - `DATABASE_PATH` (optional; use persistent disk, e.g. `/data/alerts.db`)
4. Generate a VAPID key pair. One option locally:
   `python -c "from pywebpush import Vapid; v=Vapid(); v.generate_keys(); print('PUBLIC:',v.public_key); print('PRIVATE:',v.private_key)"`
   Keep the private key secret. Never publish it or paste it into a public issue/chat.
5. The service must use HTTPS. Confirm `/health` responds with `{"ok":true,...}`.

## Add both phones
- Android: open the deployed HTTPS URL in Chrome, tap **Enable notifications**, and allow notifications. You can optionally install it from Chrome's menu.
- iPhone: on iOS 16.4 or later, open the HTTPS URL in Safari, use Share → Add to Home Screen, launch the installed Home Screen app, tap **Enable notifications**, and allow notifications.
- Repeat on the other phone. Both subscriptions are stored on the same server and can be in different places.
- Keep device notification permissions enabled. Focus modes / battery restrictions may affect delivery.

## Test
Call `POST /admin/test` with header `x-admin-key: YOUR_ADMIN_KEY` after subscribing a device. This sends a test push to all subscribed devices.

## Important operations
- Use a host with persistent disk or a managed database; ephemeral storage can lose subscriptions after restart.
- Free hosting may sleep or delay scheduled checks. Use an always-on host for reliable 30-minute checks.
- Respect the official site's terms and rate limits. This app checks at 30-minute intervals.
