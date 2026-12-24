"""Adult-domain blocklist: bundled seed + optional auto-update + your own additions."""
import hashlib
import re
import threading
import time
import urllib.request
from pathlib import Path

from . import config

SEED = Path(__file__).with_name("seed_blocklist.txt")
DEFAULT_URL = "https://raw.githubusercontent.com/StevenBlack/hosts/master/alternates/porn-only/hosts"
MAX_AGE = 7 * 86400

_DOMAIN = re.compile(r"^(?=.{4,253}$)([a-z0-9-]{1,63}\.)+[a-z0-9-]{2,63}$")
_lock = threading.Lock()
_base: set = set()
_base_loaded_from = None


def parse(text: str) -> set:
    out = set()
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip().lower()
        if not line:
            continue
        d = line.split()[-1]
        if _DOMAIN.match(d) and not re.match(r"^[\d.]+$", d):
            out.add(d)
    return out


def normalize(s: str) -> str:
    """User input -> bare domain (no scheme, path, port, leading www.). Returns '' if invalid."""
    s = (s or "").strip().lower()
    s = re.sub(r"^[a-z]+://", "", s)
    s = re.split(r"[/?#]", s, 1)[0].split(":")[0].lstrip("*.").rstrip(".")
    if s.startswith("www."):
        s = s[4:]
    return s if _DOMAIN.match(s) else ""


def match_host(host: str, domains) -> str:
    parts = (host or "").lower().rstrip(".").split(".")
    for i in range(len(parts) - 1):
        cand = ".".join(parts[i:])
        if cand in domains:
            return cand
    return ""


def _user_file() -> Path:
    return config.data_dir() / "blocklist.txt"


def base_domains() -> set:
    global _base, _base_loaded_from
    with _lock:
        src = _user_file() if _user_file().exists() else SEED
        key = (str(src), src.stat().st_mtime if src.exists() else 0)
        if key != _base_loaded_from:
            _base = parse(src.read_text("utf-8", errors="ignore")) if src.exists() else set()
            _base_loaded_from = key
        return _base


def effective(settings: dict) -> list:
    domains = set(settings["custom_blocklist"])
    if settings["enabled"] and settings["block_adult_sites"]:
        domains |= base_domains()
    return sorted(domains)


def version(settings: dict) -> str:
    h = hashlib.sha1()
    h.update(str(len(base_domains())).encode())
    h.update(str(settings["enabled"] and settings["block_adult_sites"]).encode())
    h.update("|".join(sorted(settings["custom_blocklist"])).encode())
    return h.hexdigest()[:12]


def update_from_url(url: str = DEFAULT_URL, timeout: int = 40) -> int:
    with urllib.request.urlopen(url, timeout=timeout) as r:  # noqa: S310 (fixed https URL)
        text = r.read().decode("utf-8", errors="ignore")
    domains = parse(text)
    if len(domains) < 1000:
        raise ValueError("downloaded list looks too small; keeping the existing one")
    tmp = _user_file().with_suffix(".tmp")
    tmp.write_text("\n".join(sorted(domains)), "utf-8")
    tmp.replace(_user_file())
    return len(base_domains())


def is_stale() -> bool:
    f = _user_file()
    return (not f.exists()) or (time.time() - f.stat().st_mtime > MAX_AGE)
