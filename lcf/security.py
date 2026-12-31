"""PIN handling and request origin checks."""
import hashlib
import hmac
import json
import os
import threading
import time

from . import config

MAX_FAILS = 5
WINDOW_SECONDS = 300
_lock = threading.Lock()
_fails: list = []


def _pin_file():
    return config.data_dir() / "pin.json"


def pin_is_set() -> bool:
    return _pin_file().exists()


def _hash(pin: str, salt: bytes) -> bytes:
    return hashlib.scrypt(pin.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)


def set_pin(pin: str) -> None:
    salt = os.urandom(16)
    _pin_file().write_text(json.dumps({"salt": salt.hex(), "hash": _hash(pin, salt).hex()}), "utf-8")


def verify_pin(pin: str) -> str:
    """Returns 'ok', 'bad', 'locked' or 'unset'."""
    if not pin_is_set():
        return "unset"
    now = time.time()
    with _lock:
        _fails[:] = [t for t in _fails if now - t < WINDOW_SECONDS]
        if len(_fails) >= MAX_FAILS:
            return "locked"
    try:
        rec = json.loads(_pin_file().read_text("utf-8"))
        good = hmac.compare_digest(_hash(pin or "", bytes.fromhex(rec["salt"])).hex(), rec["hash"])
    except Exception:
        good = False
    with _lock:
        if good:
            _fails.clear()
            return "ok"
        _fails.append(now)
        return "bad"


def recent_fail_count() -> int:
    now = time.time()
    with _lock:
        return len([t for t in _fails if now - t < WINDOW_SECONDS])


def reset_lockout():
    with _lock:
        _fails.clear()


def origin_allowed(origin: str) -> bool:
    if not origin:
        return True
    if origin.startswith(("chrome-extension://", "moz-extension://")):
        return True
    return origin in {f"http://{h}" for h in config.ALLOWED_HOSTS}


if __name__ == "__main__":
    import getpass
    if not pin_is_set():
        pin = getpass.getpass("Choose the Vanguard owner PIN (at least 4 characters): ")
        if len(pin) < 4 or pin != getpass.getpass("Confirm owner PIN: "):
            raise SystemExit("PIN confirmation failed")
        set_pin(pin)
