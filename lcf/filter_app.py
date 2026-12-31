"""Unprivileged media entry point: python -m lcf.filter_app --policy PATH."""
import argparse
import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import classifier, media_policy
from .media_events import EventSender

PORT = 8766
MAX_IMAGE = 8 * 1024 * 1024


def create_app(policy_path, verify_model=False):
    sender = EventSender()
    # Four submissions fit the existing browser-side request window.
    admission = asyncio.Semaphore(4)
    slots = asyncio.Semaphore(max(1, int(os.getenv("LCF_WORKERS", "2"))))

    @asynccontextmanager
    async def lifespan(app):
        if verify_model:
            fixture = Path(__file__).resolve().parents[1] / "extension/icons/icon128.png"
            if classifier.backend_name() != "nudenet" or classifier.decode_image(fixture.read_bytes()) is None:
                raise RuntimeError("Installed model smoke check failed")
            if classifier.classify(fixture.read_bytes(), "standard", 0.55)["label"] != "safe":
                raise RuntimeError("Unexpected packaged fixture verdict")
        if os.name == "nt":
            sender.start()
        try:
            yield
        finally:
            sender.stop()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(CORSMiddleware, allow_origin_regex=r"^(chrome|moz)-extension://.*$",
                       allow_methods=["GET", "POST"], allow_headers=["*"])

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.headers.get("host", "").lower() not in {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}:
            return JSONResponse({"detail": "bad host"}, status_code=421)
        origin = request.headers.get("origin")
        if origin and not origin.startswith(("chrome-extension://", "moz-extension://")):
            return JSONResponse({"detail": "origin not allowed"}, status_code=403)
        return await call_next(request)

    def policy():
        try:
            return media_policy.read(policy_path)
        except (OSError, ValueError):
            raise HTTPException(503, "media policy unavailable")

    @app.get("/health")
    def health():
        policy()
        return {"ok": True, "classifier": classifier.backend_name(), "dropped_events": sender.dropped}

    @app.post("/classify")
    async def classify(request: Request):
        settings = policy()
        if not settings["enabled"]:
            return {"blocked": False, "label": "disabled", "confidence": 0.0}
        if admission.locked():
            raise HTTPException(503, "media worker busy")
        async with admission:
            length = request.headers.get("content-length", "0")
            if not length.isascii() or not length.isdigit() or len(length) > 20:
                raise HTTPException(400, "invalid content length")
            if int(length) > MAX_IMAGE:
                raise HTTPException(413, "image too large")
            data = bytearray()
            async for chunk in request.stream():
                if len(data) + len(chunk) > MAX_IMAGE:
                    raise HTTPException(413, "image too large")
                data.extend(chunk)
            if not data:
                raise HTTPException(400, "empty body")
            async with slots:
                result = await run_in_threadpool(classifier.classify, bytes(data), settings["strictness"], settings["threshold"])
            if result["blocked"]:
                sender.submit(request.headers.get("x-page-host", ""), result["confidence"])
            return result

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--verify-model", action="store_true")
    parser.add_argument("--worker-sid")
    args = parser.parse_args()
    if args.worker_sid:
        import win32api
        import win32security
        import win32con
        token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
        sid, _ = win32security.GetTokenInformation(token, win32security.TokenUser)
        if win32security.ConvertSidToStringSid(sid) != args.worker_sid:
            raise SystemExit("Worker identity differs from the installed task account")
    uvicorn.run(create_app(args.policy, args.verify_model), host="127.0.0.1", port=PORT, log_level="warning")
