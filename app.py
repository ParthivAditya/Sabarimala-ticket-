import os, json, sqlite3, hashlib, logging
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from pywebpush import webpush, WebPushException
from apscheduler.schedulers.background import BackgroundScheduler

logging.basicConfig(level=logging.INFO)
DB = os.getenv("DATABASE_PATH", "alerts.db")
VAPID_PRIVATE_KEY = os.getenv("VAPID_PRIVATE_KEY", "")
VAPID_PUBLIC_KEY = os.getenv("VAPID_PUBLIC_KEY", "")
VAPID_CLAIMS = {"sub": os.getenv("VAPID_SUBJECT", "mailto:admin@example.com")}
OFFICIAL_URLS = [
    "https://sabarimalaonline.org/",
    "https://www.sabarimala.kerala.gov.in/press-release.php?lang=en",
]
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; SabarimalaAvailabilityMonitor/1.0)"}

app = FastAPI(title="Sabarimala Ticket Push Alerts")

def db():
    conn = sqlite3.connect(DB)
    conn.execute("""CREATE TABLE IF NOT EXISTS subscriptions
                    (endpoint TEXT PRIMARY KEY, subscription TEXT NOT NULL, created_at TEXT NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS page_state
                    (url TEXT PRIMARY KEY, digest TEXT NOT NULL, checked_at TEXT NOT NULL)""")
    return conn

def extract_text(url):
    r = requests.get(url, headers=HEADERS, timeout=25)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    for node in soup(["script", "style", "noscript"]):
        node.decompose()
    return " ".join(soup.get_text(" ", strip=True).split())

def notify_all(title, body, url):
    if not VAPID_PRIVATE_KEY:
        logging.warning("VAPID_PRIVATE_KEY is not configured; push skipped.")
        return
    conn = db()
    rows = conn.execute("SELECT endpoint, subscription FROM subscriptions").fetchall()
    dead = []
    payload = json.dumps({"title": title, "body": body, "url": url})
    for endpoint, raw in rows:
        try:
            webpush(
                subscription_info=json.loads(raw),
                data=payload,
                vapid_private_key=VAPID_PRIVATE_KEY,
                vapid_claims=VAPID_CLAIMS,
            )
        except WebPushException as exc:
            logging.warning("Push failed: %s", exc)
            if getattr(exc, "response", None) is not None and exc.response.status_code in (404, 410):
                dead.append(endpoint)
    for endpoint in dead:
        conn.execute("DELETE FROM subscriptions WHERE endpoint=?", (endpoint,))
    conn.commit()
    conn.close()

def monitor():
    conn = db()
    for url in OFFICIAL_URLS:
        try:
            content = extract_text(url)
            digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
            old = conn.execute("SELECT digest FROM page_state WHERE url=?", (url,)).fetchone()
            now = datetime.now(timezone.utc).isoformat()
            if old and old[0] != digest:
                # A page change is only a signal to check the official portal.
                # It does NOT prove that booking slots are open.
                notify_all(
                    "Sabarimala booking page changed",
                    "The official Sabarimala page has changed. Please check Virtual-Q availability.",
                    "https://sabarimalaonline.org/"
                )
            conn.execute(
                "INSERT INTO page_state(url,digest,checked_at) VALUES(?,?,?) "
                "ON CONFLICT(url) DO UPDATE SET digest=excluded.digest, checked_at=excluded.checked_at",
                (url, digest, now)
            )
        except Exception:
            logging.exception("Could not check %s", url)
    conn.commit()
    conn.close()

@app.get("/", response_class=HTMLResponse)
def home():
    return Path("static/index.html").read_text(encoding="utf-8")

@app.get("/config")
def config():
    if not VAPID_PUBLIC_KEY:
        raise HTTPException(503, "Push notifications are not configured yet.")
    return {"publicKey": VAPID_PUBLIC_KEY}

@app.post("/subscribe")
async def subscribe(request: Request):
    data = await request.json()
    if not data.get("endpoint") or not data.get("keys"):
        raise HTTPException(400, "Invalid push subscription")
    conn = db()
    conn.execute(
        "INSERT OR REPLACE INTO subscriptions(endpoint,subscription,created_at) VALUES(?,?,?)",
        (data["endpoint"], json.dumps(data), datetime.now(timezone.utc).isoformat())
    )
    conn.commit()
    conn.close()
    return {"ok": True, "message": "This device is subscribed."}

@app.get("/health")
def health():
    return {"ok": True, "service": "Sabarimala push alerts"}

@app.post("/admin/test")
def test_push(request: Request):
    # Protect this endpoint with ADMIN_KEY before public deployment.
    key = request.headers.get("x-admin-key")
    if not os.getenv("ADMIN_KEY") or key != os.getenv("ADMIN_KEY"):
        raise HTTPException(403, "Forbidden")
    notify_all("Test notification", "Push notifications are connected on this device.", "https://sabarimalaonline.org/")
    return {"ok": True}

scheduler = BackgroundScheduler(daemon=True)
scheduler.add_job(monitor, "interval", minutes=30, id="official-page-monitor", max_instances=1)
scheduler.start()

@app.on_event("startup")
def startup():
    # Establish a baseline on first run; do not send a false alert.
    conn = db()
    count = conn.execute("SELECT COUNT(*) FROM page_state").fetchone()[0]
    conn.close()
    if count == 0:
        monitor()
