"""Settings storage. Everything that can be changed lives here, behind the PIN."""
from . import media_policy

import copy
import json
import os
import threading
from pathlib import Path

APP_VERSION = "0.4.0"
PORT = int(os.environ.get("LCF_PORT", "8765"))
ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}


def data_dir() -> Path:
    d = Path(os.environ.get("LCF_DATA_DIR") or Path(__file__).resolve().parent.parent / "data")
    d.mkdir(parents=True, exist_ok=True)
    return d


DEFAULTS = {
    "enabled": True,
    "strictness": "standard",      # relaxed | standard | strict
    "threshold": 0.55,             # detector confidence needed to block
    "fail_mode": "closed",         # closed: hide images if the service is unreachable
    "safesearch": True,
    "scan_video": True,
    "block_adult_sites": True,
    "allowlist": [],
    "custom_blocklist": [],
    "browsers": {
        "allowed": ["chrome.exe", "msedge.exe", "firefox.exe"],
        "enforce_allowed": False,  # if True, other known browsers are closed
    },
    "tamper": {"enabled": True, "grace_seconds": 50, "kill_on_detect": False},
    "blocklist_auto_update": True,
    "alerts": {
        "email_to": "",
        "smtp_host": "",
        "smtp_port": 587,
        "smtp_user": "",
        "smtp_password": "",
        "smtp_from": "",
    },
}

_lock = threading.RLock()
_cache = None
_media_policy_pending = True


def _merge(base, over):
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def reset_cache():
    global _cache
    with _lock:
        _cache = None


def load() -> dict:
    global _cache
    with _lock:
        if _cache is None:
            stored = {}
            f = data_dir() / "settings.json"
            if f.exists():
                try:
                    stored = json.loads(f.read_text("utf-8"))
                except Exception:
                    stored = {}
            _cache = _merge(copy.deepcopy(DEFAULTS), stored)
        return copy.deepcopy(_cache)


def update(patch: dict) -> dict:
    global _cache
    with _lock:
        merged = _merge(load(), patch)
        f = data_dir() / "settings.json"
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(merged, indent=2), "utf-8")
        os.replace(tmp, f)
        _cache = merged
        publish_media_policy()
        return copy.deepcopy(merged)


def publish_media_policy():
    global _media_policy_pending
    with _lock:
        _media_policy_pending = True
        media_policy.publish(data_dir() / "media-policy" / "settings.json", load())
        _media_policy_pending = False


def retry_media_policy():
    with _lock:
        if _media_policy_pending:
            publish_media_policy()


def redacted(s: dict) -> dict:
    """Settings safe to show in the dashboard (no SMTP password)."""
    s = copy.deepcopy(s)
    s["alerts"]["smtp_password_set"] = bool(s["alerts"].get("smtp_password"))
    s["alerts"]["smtp_password"] = ""
    return s
