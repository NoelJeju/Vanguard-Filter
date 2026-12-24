"""Opera permission attestation, separate from the content-filtering switch.

This is not authentication against a hostile local process. Unknown profiles
that never report cannot be individually identified by this protocol.
"""
import threading
import time

_lock = threading.Lock()
_profiles = {}


def record(profile, allowed, now=None):
    if not isinstance(profile, str) or not 1 <= len(profile) <= 64:
        profile = 'legacy-or-unknown'
        allowed = False
    with _lock:
        _profiles[profile] = (time.monotonic() if now is None else now, allowed is True)


def status(now=None):
    now = time.monotonic() if now is None else now
    with _lock:
        # A denial cannot be erased by a different profile's healthy report.
        denied = any(not allowed for _, allowed in _profiles.values())
        fresh = any(0 <= now - stamp <= 75 and allowed for stamp, allowed in _profiles.values())
        return {'protocol': 1, 'allowed': fresh and not denied}
