import json
import logging
import re
import time
from contextlib import asynccontextmanager
from http.client import HTTPConnection, HTTPException as HTTPProtocolError
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse

from . import alerts, blocklist, config, events, monitor, security, selfremove

from . import opera_guard, guard_status, browser_catalog
from .media_events import start_receiver

BROWSER_FAMILIES = {"chromium", "edge", "opera", "firefox"}
DASHBOARD = Path(__file__).with_name("dashboard.html")


@asynccontextmanager
async def lifespan(app):
    try:
        config.publish_media_policy()
    except OSError:
        logging.exception("Media policy publication pending")
    sid_file = config.data_dir() / "worker.sid"
    receiver = None
    if sid_file.exists():
        try:
            receiver = start_receiver(sid_file.read_text("ascii").strip(), events.log)
        except Exception:
            logging.exception("Media audit channel unavailable")
    monitor.start()
    events.log("service_started", detail=f"v{config.APP_VERSION}")
    yield
    monitor.stop()
    if receiver:
        receiver.set()


app = FastAPI(title="Vanguard Filter", version=config.APP_VERSION, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^(chrome|moz)-extension://.*$",
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.middleware("http")
async def guard(request: Request, call_next):
    # Blocks DNS-rebinding (Host check) and web pages writing to the service (Origin check).
    if request.headers.get("host", "").lower() not in config.ALLOWED_HOSTS:
        return JSONResponse({"detail": "bad host"}, status_code=421)
    if request.method not in ("GET", "HEAD", "OPTIONS") and not security.origin_allowed(
        request.headers.get("origin", "")
    ):
        return JSONResponse({"detail": "origin not allowed"}, status_code=403)
    if request.method == "POST" and request.url.path == "/classify":
        # Old extensions treat 4xx as unscannable, but apply fail_mode to 5xx.
        return JSONResponse({"detail": "update the extension to 0.4.0 or later"},
                            status_code=503, headers={"Connection": "close"})
    return await call_next(request)


def clean_host(h: str) -> str:
    return re.sub(r"[^a-z0-9.\-]", "", (h or "").lower())[:253]


def admin(request: Request):
    result = security.verify_pin(request.headers.get("x-pin", ""))
    if result == "ok":
        return
    if result == "unset":
        raise HTTPException(428, "pin_not_set")
    if result == "locked":
        raise HTTPException(429, "too_many_attempts")
    events.log("pin_fail", detail="Incorrect PIN entered")
    if security.recent_fail_count() >= security.MAX_FAILS:
        alerts.notify(
            "Filter alert: repeated wrong PIN",
            "Someone entered the wrong filter PIN several times in a row on this computer.",
        )
    raise HTTPException(401, "bad_pin")


# ---------- public (used by the browser extension) ----------

@app.get("/health")
async def health():
    return {"ok": True, "version": config.APP_VERSION, "classifier": "separate-worker"}


@app.get("/policy")
def policy():
    s = config.load()
    return {
        "enabled": s["enabled"],
        "strictness": s["strictness"],
        "fail_mode": s["fail_mode"],
        "safesearch": s["safesearch"],
        "scan_video": s["scan_video"],
        "block_adult_sites": s["block_adult_sites"],
        "allowlist": s["allowlist"],
        "blocklist_version": blocklist.version(s),
        "rules_version": f"{s['strictness']}-{s['threshold']}",
        "pin_set": security.pin_is_set(),
    }


@app.get("/blocklist")
def get_blocklist():
    s = config.load()
    return {"version": blocklist.version(s), "domains": blocklist.effective(s)}


@app.get("/stats")
def stats():
    c = events.counts_today()
    return {
        "enabled": config.load()["enabled"],
        "blocked_images": c.get("blocked_image", 0),
        "blocked_sites": c.get("blocked_site", 0),
    }


@app.get("/browser-protection")
def browser_protection():
    return guard_status.read_status(config.data_dir())


@app.get("/opera-protection")
def opera_protection():
    return opera_guard.status()


@app.post("/heartbeat")
async def heartbeat(request: Request):
    body = await request.json()
    browser = body.get("browser")
    if browser in BROWSER_FAMILIES:
        monitor.record_heartbeat(browser)
        if browser == "opera":
            opera_guard.record(body.get("guard_profile"), body.get("private_allowed"))
    return {"ok": True, "enabled": config.load()["enabled"]}


@app.post("/report")
async def report(request: Request):
    body = await request.json()
    if body.get("kind") == "blocked_site":
        events.log("blocked_site", clean_host(body.get("host", "")))
    return {"ok": True}


# ---------- setup + admin (PIN required) ----------

def worker_backend():
    connection = HTTPConnection("127.0.0.1", 8766, timeout=0.5)
    try:
        connection.request("GET", "/health")
        response = connection.getresponse()
        if response.status == 200:
            state = json.loads(response.read(512))
            if isinstance(state, dict) and state.get("ok") is True and state.get("classifier") in ("nudenet", "stub"):
                return state["classifier"]
    except (OSError, HTTPProtocolError, ValueError):
        pass
    finally:
        connection.close()
    return "unavailable"


@app.get("/admin/state", dependencies=[Depends(admin)])
def admin_state():
    s = config.load()
    now = time.time()
    return {
        "settings": config.redacted(s),
        "browser_catalog_update": browser_catalog.update_status(),
        "supplemental_browsers": browser_catalog.supplemental_browsers(),
        "events": events.recent(150),
        "today": events.counts_today(),
        "heartbeat_age": {k: round(now - v) for k, v in monitor.heartbeats.items()},
        "running_browsers": sorted(monitor.running_browsers().keys()),
        "open_tamper": sorted(monitor._active),
        "classifier": worker_backend(),
        "blocklist_size": len(blocklist.base_domains()),
        "alerts_configured": alerts.configured(s),
        "version": config.APP_VERSION,
    }


def clean_patch(p: dict) -> dict:
    out: dict = {}
    for k in ("enabled", "safesearch", "scan_video", "block_adult_sites", "blocklist_auto_update"):
        if k in p:
            out[k] = bool(p[k])
    if p.get("strictness") in ("relaxed", "standard", "strict"):
        out["strictness"] = p["strictness"]
    if p.get("fail_mode") in ("closed", "open"):
        out["fail_mode"] = p["fail_mode"]
    if "threshold" in p:
        out["threshold"] = min(0.95, max(0.2, float(p["threshold"])))
    if isinstance(p.get("browsers"), dict):
        b = {}
        if "enforce_allowed" in p["browsers"]:
            b["enforce_allowed"] = bool(p["browsers"]["enforce_allowed"])
        if isinstance(p["browsers"].get("allowed"), list):
            b["allowed"] = [x.lower() for x in p["browsers"]["allowed"] if re.fullmatch(r"[a-z0-9_.-]{2,40}", str(x).lower())]
        out["browsers"] = b
    if isinstance(p.get("tamper"), dict):
        t = {}
        if "enabled" in p["tamper"]:
            t["enabled"] = bool(p["tamper"]["enabled"])
        if "kill_on_detect" in p["tamper"]:
            t["kill_on_detect"] = bool(p["tamper"]["kill_on_detect"])
        if "grace_seconds" in p["tamper"]:
            # Must stay safely above the extension's ~30s heartbeat interval, or normal
            # heartbeat jitter gets mistaken for tampering and triggers false kills.
            t["grace_seconds"] = min(300, max(40, int(p["tamper"]["grace_seconds"])))
        out["tamper"] = t
    if isinstance(p.get("alerts"), dict):
        a = {}
        for k in ("email_to", "smtp_host", "smtp_user", "smtp_from"):
            if k in p["alerts"]:
                a[k] = str(p["alerts"][k]).strip()[:200]
        if "smtp_port" in p["alerts"]:
            a["smtp_port"] = int(p["alerts"]["smtp_port"])
        if p["alerts"].get("smtp_password"):
            a["smtp_password"] = str(p["alerts"]["smtp_password"])
        out["alerts"] = a
    return out


@app.post("/admin/settings", dependencies=[Depends(admin)])
async def admin_settings(request: Request):
    patch = clean_patch(await request.json())
    new = config.update(patch)
    changed = [k for k in patch if k != "alerts"] + (["alerts"] if "alerts" in patch else [])
    events.log("settings_changed", detail=", ".join(changed))
    return config.redacted(new)


@app.post("/admin/list", dependencies=[Depends(admin)])
async def admin_list(request: Request):
    body = await request.json()
    name, action = body.get("list"), body.get("action")
    if name not in ("allowlist", "custom_blocklist") or action not in ("add", "remove"):
        raise HTTPException(400, "bad request")
    domain = blocklist.normalize(body.get("domain", ""))
    if not domain:
        raise HTTPException(400, "That doesn't look like a domain name")
    items = set(config.load()[name])
    items.add(domain) if action == "add" else items.discard(domain)
    config.update({name: sorted(items)})
    events.log(f"{name}_{action}", domain)
    return {"ok": True, name: sorted(items)}


@app.post("/admin/pin", dependencies=[Depends(admin)])
async def admin_pin(request: Request):
    new = str((await request.json()).get("new_pin", ""))
    if len(new) < 4:
        raise HTTPException(400, "PIN must be at least 4 characters")
    security.set_pin(new)
    security.reset_lockout()
    events.log("pin_changed")
    return {"ok": True}


@app.post("/admin/blocklist/update", dependencies=[Depends(admin)])
async def admin_blocklist_update():
    try:
        n = await run_in_threadpool(blocklist.update_from_url)
    except Exception as e:
        raise HTTPException(502, f"Could not update: {e}")
    events.log("blocklist_updated", detail=f"{n} domains")
    return {"ok": True, "domains": n}


@app.post("/admin/test-alert", dependencies=[Depends(admin)])
def admin_test_alert():
    return {"sent": alerts.notify("Filter test alert", "Alerts from the content filter are working.", force=True)}


@app.post("/admin/uninstall", dependencies=[Depends(admin)])
async def admin_uninstall(request: Request):
    body = await request.json()
    if body.get("confirm") != "REMOVE":
        raise HTTPException(400, "Type REMOVE exactly to confirm")
    events.log("self_uninstall", detail="Full removal requested from the dashboard")
    selfremove.run()
    return {
        "ok": True,
        "message": "Removing now. This window will stop responding in a couple of "
        "seconds. Restart your browsers afterward to finish removing the extension.",
    }


@app.get("/", response_class=HTMLResponse)
def dashboard():
    headers = {
        "Cache-Control": "no-store",
        "X-Frame-Options": "DENY",
        "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
        "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'",
    }
    return HTMLResponse(DASHBOARD.read_text("utf-8"), headers=headers)
