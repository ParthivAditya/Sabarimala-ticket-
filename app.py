import os
import json
import sqlite3
import hashlib
import logging
import tempfile
from pathlib import Path
from datetime import datetime, timezone

import requests
from bs4 import BeautifulSoup
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, FileResponse
from pywebpush import webpush, WebPushException
from py_vapid import Vapid
from apscheduler.schedulers.background import BackgroundScheduler

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
log = logging.getLogger("sabarimala-alerts")

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DB_PATH = os.getenv("DATABASE_PATH", str(BASE_DIR / "data" / "alerts.db"))

VAPID_PUBLIC_KEY = os.getenv("VAPID_PUBLIC_KEY", "")
VAPID_PRIVATE_KEY_PEM = os.getenv("VAPID_PRIVATE_KEY_PEM", "")
VAPID_SUBJECT = os.getenv("VAPID_SUBJECT", "mailto:admin@example.com")
ADMIN_KEY = os.getenv("ADMIN_KEY", "")

WATCH_URLS = [
    "https://sabarimalaonline.org/",
    "https://www.sabarimala.kerala.gov.in/press-release.php?lang=en",
]
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; SabarimalaAlertMonitor/1.0)"}

app = FastAPI(title="Sabarimala Ticket Push Alerts")
scheduler = BackgroundScheduler(daemon=True)
_private_key_file = None


def get_private_key_path():
    """Write the private PEM from Render's environment into a temporary file."""
    global _private_key_file
    if not VAPID_PRIVATE_KEY_PEM:
        return None
    if _private_key_file and Path(_private_key_file).exists():
        return _private_key_file
    handle = tempfile.NamedTemporaryFile(mode="w", suffix=".pem", delete=False)
    handle.write(VAPID_PRIVATE_KEY_PEM.replace("\\n", "\n"))
    handle.flush()
    handle.close()
    _private_key_file = handle.name
    return _private_key_file


def connect_db():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.execute("""CREATE TABLE IF NOT EXISTS subscriptions (
        endpoint TEXT PRIMARY KEY, payload TEXT NOT NULL, created_at TEXT NOT NULL
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS page_state (
        url TEXT PRIMARY KEY, digest TEXT NOT NULL, checked_at TEXT NOT NULL
    )""")
    conn.commit()
    return conn



def fetch_page_text(url):
    import requests
    from bs4 import BeautifulSoup

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": (
            "text/html,application/xhtml+xml,"
            "application/xml;q=0.9,*/*;q=0.8"
        ),
        "Accept-Language": "en-US,en;q=0.9",
    }

    response = requests.get(
        url,
        headers=headers,
        timeout=30
    )

    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")

    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    return soup.get_text(" ", strip=True)



def send_push_to_all(title: str, body: str, target_url: str):
    private_path = get_private_key_path()
    if not VAPID_PUBLIC_KEY or not private_path:
        log.warning("VAPID keys missing; push notification skipped.")
        return {"sent": 0, "reason": "VAPID keys are not configured"}

    conn = connect_db()
    rows = conn.execute("SELECT endpoint, payload FROM subscriptions").fetchall()
    expired = []
    sent = 0
    payload = json.dumps({"title": title, "body": body, "url": target_url})

    for endpoint, raw_subscription in rows:
        try:
            webpush(
                subscription_info=json.loads(raw_subscription),
                data=payload,
                vapid_private_key=private_path,
                vapid_claims={"sub": VAPID_SUBJECT},
            )
            sent += 1
        except WebPushException as exc:
            log.warning("Push delivery failed: %s", exc)
            response = getattr(exc, "response", None)
            if response is not None and response.status_code in (404, 410):
                expired.append(endpoint)

    for endpoint in expired:
        conn.execute("DELETE FROM subscriptions WHERE endpoint = ?", (endpoint,))
    conn.commit()
    conn.close()
    return {"sent": sent, "subscriptions": len(rows)}


def check_official_pages():
    conn = connect_db()
    checked = 0
    changed = []
    now = datetime.now(timezone.utc).isoformat()

    for url in WATCH_URLS:
        try:
            page_text = fetch_page_text(url)
            digest = hashlib.sha256(page_text.encode("utf-8")).hexdigest()
            previous = conn.execute(
                "SELECT digest FROM page_state WHERE url = ?", (url,)
            ).fetchone()
            if previous and previous[0] != digest:
                changed.append(url)

            conn.execute(
                """INSERT INTO page_state(url, digest, checked_at) VALUES (?, ?, ?)
                ON CONFLICT(url) DO UPDATE SET
                digest=excluded.digest, checked_at=excluded.checked_at""",
                (url, digest, now),
            )
            checked += 1
        except Exception:
            log.exception("Could not check %s", url)

    conn.commit()
    conn.close()

    if changed:
        send_push_to_all(
            "Sabarimala official page changed",
            "A monitored official page changed. Check the Virtual-Q portal. This does not confirm that ticket slots are available.",
            "https://sabarimalaonline.org/",
        )
    return {"checked": checked, "changed_pages": changed, "checked_at": now}


@app.get("/", response_class=HTMLResponse)
def homepage():
    page = STATIC_DIR / "index.html"
    if not page.exists():
        raise HTTPException(500, "Missing static/index.html")
    return page.read_text(encoding="utf-8")


@app.get("/sw.js")
def service_worker():
    path = STATIC_DIR / "sw.js"
    if not path.exists():
        raise HTTPException(500, "Missing static/sw.js")
    return FileResponse(
        path,
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/"},
    )


@app.get("/health")
def health():
    return {"ok": True, "service": "sabarimala-push-alerts"}


@app.get("/config")
def config():
    if not VAPID_PUBLIC_KEY:
        raise HTTPException(503, "Set VAPID_PUBLIC_KEY in Render Environment")
    return {"publicKey": VAPID_PUBLIC_KEY}


@app.get("/status")
def status():
    conn = connect_db()
    count = conn.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0]
    conn.close()
    return {
        "ok": True,
        "subscribed_devices": count,
        "monitor_interval_minutes": 30,
        "monitor_type": "official webpage text-change detection only",
    }


@app.post("/subscribe")
async def subscribe(request: Request):
    subscription = await request.json()
    if not subscription.get("endpoint") or not subscription.get("keys"):
        raise HTTPException(400, "Invalid browser subscription")
    conn = connect_db()
    conn.execute(
        "INSERT OR REPLACE INTO subscriptions(endpoint,payload,created_at) VALUES(?,?,?)",
        (
            subscription["endpoint"],
            json.dumps(subscription),
            datetime.now(timezone.utc).isoformat(),
        ),
    )
    conn.commit()
    conn.close()
    return {"ok": True, "message": "This device is subscribed"}


@app.post("/admin/test")
async def admin_test(request: Request):
    if not ADMIN_KEY or request.headers.get("x-admin-key") != ADMIN_KEY:
        raise HTTPException(403, "Invalid admin key")
    result = send_push_to_all(
        "Sabarimala push test",
        "Success! This phone is connected to Sabarimala alerts.",
        "https://sabarimalaonline.org/",
    )
    return {"ok": True, **result}


@app.post("/admin/check")
async def admin_check(request: Request):
    if not ADMIN_KEY or request.headers.get("x-admin-key") != ADMIN_KEY:
        raise HTTPException(403, "Invalid admin key")
    return check_official_pages()


@app.on_event("startup")
def startup():
    # First run stores a baseline; it does not send a false first alert.
    try:
        conn = connect_db()
        rows = conn.execute("SELECT COUNT(*) FROM page_state").fetchone()[0]
        conn.close()
        if rows == 0:
            check_official_pages()
    except Exception:
        log.exception("Initial page baseline failed.")

    if not scheduler.running:
        scheduler.add_job(
            check_official_pages,
            "interval",
            minutes=30,
            id="official-page-monitor",
            max_instances=1,
            replace_existing=True,
        )
        scheduler.start()


@app.on_event("shutdown")
def shutdown():
    if scheduler.running:
        scheduler.shutdown(wait=False)
