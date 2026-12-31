"""Background monitor: tamper detection, browser allowlist enforcement, blocklist refresh."""
import threading
import time

import psutil

from . import alerts, blocklist, config, events

# Which heartbeat "family" each browser process belongs to. The extension can only tell
# Firefox / Edge / Opera apart by user agent; Chrome, Brave and Vivaldi all report as "chromium".
GROUPS = {
    "chrome": "chromium",
    "brave": "chromium",
    "vivaldi": "chromium",
    "msedge": "edge",
    "opera": "opera",
    "firefox": "firefox",
}

heartbeats: dict = {}          # group -> last heartbeat time
_active: set = set()           # groups with an open tamper incident
_started = time.time()
_stop = threading.Event()
_last_tick = time.time()
_recovery_until = 0.0


def recovery_pending(now):
    """Bounded heartbeat reacquisition after startup, resume or a monitor stall.

    This only delays missing-heartbeat enforcement; content filtering and the
    allowed-browser policy remain active. A missing extension is still detected
    when the window expires, even if it never sends a heartbeat.
    """
    global _last_tick, _recovery_until
    gap = now - _last_tick
    if gap > 15 or gap < 0:
        _recovery_until = now + 60
    _last_tick = now
    return now < _recovery_until


def _norm(name: str) -> str:
    n = (name or "").lower()
    return n[:-4] if n.endswith(".exe") else n


def record_heartbeat(browser: str) -> None:
    heartbeats[browser] = time.time()


def running_browsers() -> dict:
    """group -> earliest process start time, plus per-exe pids for enforcement."""
    groups: dict = {}
    for p in psutil.process_iter(["name", "create_time"]):
        try:
            n = _norm(p.info["name"])
            if n in GROUPS:
                g = GROUPS[n]
                t = p.info["create_time"] or time.time()
                groups[g] = min(groups.get(g, t), t)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return groups


def evaluate_tamper(now: float, running_since: dict, beats: dict, active: set, grace: float, started: float):
    """Pure function (easy to test). Returns (new_incidents, resolved)."""
    new, resolved = [], []
    for group, since in running_since.items():
        if now - max(since, started) < grace:
            continue
        missing = (now - beats.get(group, 0)) > grace
        if missing and group not in active:
            new.append(group)
        elif not missing and group in active:
            resolved.append(group)
    for group in list(active):
        if group not in running_since:
            resolved.append(group)  # browser closed; incident is over
    return new, resolved


def enforce_allowed(allowed_exes: list) -> list:
    from .browser_catalog import enforce
    return enforce(allowed_exes)



def kill_group(group: str) -> list:
    """Kill every running process belonging to one heartbeat group (e.g. closing every
    Opera process the instant its extension stops checking in)."""
    killed = []
    for p in psutil.process_iter(["name"]):
        try:
            n = _norm(p.info["name"])
            if GROUPS.get(n) == group:
                p.kill()
                killed.append(n)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return sorted(set(killed))


def tick():
    recovering = recovery_pending(time.time())
    s = config.load()
    if not s["enabled"]:
        return
    if s["tamper"]["enabled"] and not recovering:
        running = running_browsers()
        new, resolved = evaluate_tamper(
            time.time(), running, heartbeats, _active, s["tamper"]["grace_seconds"], _started
        )
        for g in new:
            _active.add(g)
            events.log("tamper", label=g, detail="Browser is running but the filter extension is not reporting")
            alerts.notify(
                f"Filter alert: extension not active in {g}",
                f"A {g} browser is running on this computer but the content filter extension has not "
                f"checked in for over {s['tamper']['grace_seconds']} seconds. It may have been disabled or removed.",
            )
            if g != "opera" and s["tamper"].get("kill_on_detect"):
                closed = kill_group(g)
                if closed:
                    events.log("tamper_closed", label=g, detail=f"Closed: {', '.join(closed)}")
        for g in resolved:
            _active.discard(g)
            if g in running:
                events.log("tamper_resolved", label=g, detail="Extension is reporting again")
    if s["browsers"]["enforce_allowed"]:
        for n in enforce_allowed(s["browsers"]["allowed"]):
            events.log("browser_closed", label=n, detail="Browser is not on the allowed list")


def _loop():
    last_update_check = 0.0
    while not _stop.wait(5):  # tight poll; the real latency ceiling is the browser's own heartbeat interval
        try:
            tick()
            config.retry_media_policy()
            s = config.load()
            if s["blocklist_auto_update"] and time.time() - last_update_check > 3600:
                last_update_check = time.time()
                if blocklist.is_stale():
                    blocklist.update_from_url()
                    events.log("blocklist_updated", detail="Adult-site list refreshed")
        except Exception as e:  # keep the monitor alive no matter what
            print(f"[monitor] {e}")


def start():
    global _started, _last_tick, _recovery_until
    _started = _last_tick = time.time()
    _recovery_until = _started + 60
    _stop.clear()
    threading.Thread(target=_loop, name="lcf-monitor", daemon=True).start()


def stop():
    _stop.set()
