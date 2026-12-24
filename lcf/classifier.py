"""Local image classification. Nothing leaves this machine.

Backend: NudeNet (ONNX, CPU). Set LCF_CLASSIFIER=stub to run without a model (nothing is ever flagged).
"""
import hashlib
import os
import threading
from collections import OrderedDict
from io import BytesIO

import numpy as np
from PIL import Image, ImageFile

Image.MAX_IMAGE_PIXELS = 40_000_000
ImageFile.LOAD_TRUNCATED_IMAGES = True

RELAXED = {"FEMALE_GENITALIA_EXPOSED", "MALE_GENITALIA_EXPOSED", "ANUS_EXPOSED"}
STANDARD = RELAXED | {"FEMALE_BREAST_EXPOSED", "BUTTOCKS_EXPOSED"}
COVERED = {"FEMALE_GENITALIA_COVERED", "FEMALE_BREAST_COVERED", "BUTTOCKS_COVERED", "ANUS_COVERED"}
BLOCKING = {"relaxed": RELAXED, "standard": STANDARD, "strict": STANDARD | COVERED}
WATCHED = STANDARD | COVERED

_detector = None
_load_lock = threading.Lock()
_slots = threading.Semaphore(int(os.environ.get("LCF_WORKERS", "2")))
_cache: "OrderedDict[str, list]" = OrderedDict()
_cache_lock = threading.Lock()
_CACHE_MAX = 2048


def backend_name() -> str:
    return "stub" if os.environ.get("LCF_CLASSIFIER") == "stub" else "nudenet"


def decode_image(data: bytes, max_side: int = 1024):
    """Decode any PIL-readable image (first frame) to an RGBA ndarray composited on white, or None."""
    try:
        img = Image.open(BytesIO(data))
        img.load()
    except Exception:
        return None
    try:
        img = img.convert("RGBA")
        if max(img.size) > max_side:
            img.thumbnail((max_side, max_side))
        bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
        bg.alpha_composite(img)
        return np.asarray(bg, dtype=np.uint8).copy()
    except Exception:
        return None


def _get_detector():
    global _detector
    with _load_lock:
        if _detector is None:
            from nudenet import NudeDetector

            _detector = NudeDetector()
        return _detector


def detect(data: bytes) -> list:
    """Return [{'class': str, 'score': float}, ...] for sensitive classes. Empty if undecodable."""
    key = hashlib.sha1(data).hexdigest()
    with _cache_lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    if backend_name() == "stub":
        dets: list = []
    else:
        arr = decode_image(data)
        if arr is None:
            return []
        with _slots:
            raw = _get_detector().detect(arr)
        dets = [{"class": d["class"], "score": float(d["score"])} for d in raw if d["class"] in WATCHED]
    with _cache_lock:
        _cache[key] = dets
        if len(_cache) > _CACHE_MAX:
            _cache.popitem(last=False)
    return dets


def evaluate(detections: list, strictness: str = "standard", threshold: float = 0.55) -> dict:
    """Turn raw detections into {label, confidence, blocked}."""
    blocking = BLOCKING.get(strictness, STANDARD)
    hits = [d for d in detections if d["score"] >= threshold]
    top_all = max((d["score"] for d in detections), default=0.0)
    blocked_hits = [d for d in hits if d["class"] in blocking]
    if blocked_hits:
        return {"label": "explicit", "confidence": round(max(d["score"] for d in blocked_hits), 3), "blocked": True}
    if hits:
        return {"label": "suggestive", "confidence": round(max(d["score"] for d in hits), 3), "blocked": False}
    return {"label": "safe", "confidence": round(top_all, 3), "blocked": False}


def classify(data: bytes, strictness: str, threshold: float) -> dict:
    return evaluate(detect(data), strictness, threshold)
