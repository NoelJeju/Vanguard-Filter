"""Activity log. Stores hostnames and labels only — never image data or full URLs."""
import sqlite3
import threading
import time

from . import config

_lock = threading.Lock()
_conn = None
_conn_path = None


def _db():
    global _conn, _conn_path
    path = str(config.data_dir() / "events.db")
    if _conn is None or _conn_path != path:
        _conn = sqlite3.connect(path, check_same_thread=False)
        _conn_path = path
        _conn.execute(
            "CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, ts REAL, kind TEXT, host TEXT, label TEXT, confidence REAL, detail TEXT)"
        )
        _conn.execute("CREATE INDEX IF NOT EXISTS idx_ts ON events(ts)")
        _conn.execute("DELETE FROM events WHERE ts < ?", (time.time() - 90 * 86400,))
        _conn.commit()
    return _conn


def log(kind: str, host: str = "", label: str = "", confidence: float = 0.0, detail: str = "") -> None:
    with _lock:
        c = _db()
        c.execute(
            "INSERT INTO events (ts, kind, host, label, confidence, detail) VALUES (?,?,?,?,?,?)",
            (time.time(), kind, host[:253], label[:40], float(confidence), detail[:300]),
        )
        c.commit()


def recent(limit: int = 100):
    with _lock:
        rows = _db().execute(
            "SELECT ts, kind, host, label, confidence, detail FROM events ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [
        {"ts": r[0], "kind": r[1], "host": r[2], "label": r[3], "confidence": r[4], "detail": r[5]} for r in rows
    ]


def counts_today():
    midnight = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    with _lock:
        rows = _db().execute(
            "SELECT kind, COUNT(*) FROM events WHERE ts >= ? GROUP BY kind", (midnight,)
        ).fetchall()
    return {k: n for k, n in rows}
