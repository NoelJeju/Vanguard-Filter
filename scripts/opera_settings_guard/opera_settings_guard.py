"""Read-only Opera settings inspection and conservative enforcement decisions.

No heartbeat, network request, browser history, or PIN is used. This is specific
to the locally validated Opera settings schema; unknown data cannot trigger a kill.
"""
import json
import time
from pathlib import Path


def inspect_document(document, extension_id):
    if not isinstance(document, dict):
        return 'unknown', 'Invalid settings document'
    extensions = document.get('extensions')
    if not isinstance(extensions, dict):
        return 'unknown', 'Extensions settings missing'
    settings = extensions.get('opsettings')
    if not isinstance(settings, dict) or not settings:
        return 'unknown', 'Opera settings schema unavailable'
    entry = settings.get(extension_id)
    if entry is None:
        return 'unknown', 'Registered extension missing or replaced; enrollment needs checking'
    if not isinstance(entry, dict):
        return 'unknown', 'Invalid extension entry'
    reasons = entry.get('disable_reasons', [])
    if isinstance(reasons, list) and all(type(x) is int for x in reasons):
        user_disabled = 1 in reasons
        other_disabled = any(x != 1 and x != 0 for x in reasons)
    elif type(reasons) is int and reasons >= 0:
        user_disabled = bool(reasons & 1)
        other_disabled = bool(reasons & ~1)
    else:
        return 'unknown', 'Unrecognized disable reasons'
    if user_disabled:
        return 'violation', 'Extension explicitly disabled by user'
    if other_disabled:
        return 'unknown', 'Browser disabled extension for another reason; inspect manually'
    private = entry.get('incognito')
    if private is False:
        return 'violation', 'Private-window permission explicitly disabled'
    if private is not True:
        return 'unknown', 'Private-window permission missing or unrecognized'
    return 'protected', 'Extension enabled with private-window access'


def read_snapshot(path, extension_id):
    try:
        path = Path(path)
        before = path.stat()
        raw = path.read_text(encoding='utf-8')
        after = path.stat()
        if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size):
            return 'unknown', 'Settings changed during read'
        return inspect_document(json.loads(raw), extension_id)
    except (OSError, ValueError, TypeError) as exc:
        return 'unknown', 'Settings unreadable: ' + type(exc).__name__


class Confirmation:
    """Requires a protected baseline, then repeated explicit violation readings.

    Long polling gaps reset confirmation so sleep/resume cannot count as evidence.
    """
    def __init__(self):
        self.armed = False
        self.good = 0
        self.bad = 0
        self.reason = None
        self.since = None
        self.last = None

    def observe(self, state, reason, now=None):
        now = time.monotonic() if now is None else now
        if self.last is not None and (now < self.last or now - self.last > 15):
            self.good = self.bad = 0
            self.reason = self.since = None
        self.last = now
        if state == 'protected':
            self.good += 1
            if self.good >= 3:
                self.armed = True
            self.bad = 0
            self.reason = self.since = None
            return False
        self.good = 0
        if state != 'violation' or not self.armed:
            self.bad = 0
            self.reason = self.since = None
            return False
        if self.reason != reason:
            self.bad = 0
            self.since = now
            self.reason = reason
        self.bad += 1
        return self.bad >= 3 and now - self.since >= 4


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Read-only Opera protection audit')
    parser.add_argument('--preferences', required=True)
    parser.add_argument('--extension-id', required=True)
    args = parser.parse_args()
    state, reason = read_snapshot(args.preferences, args.extension_id)
    print(json.dumps({'state': state, 'reason': reason}))
