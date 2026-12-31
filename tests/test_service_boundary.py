import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import httpx

from lcf import app as control, config, filter_app


class BoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_control_does_not_read_media(self):
        async def observe_body():
            self.fail("Control consumed the media upload")
            yield b""

        transport = httpx.ASGITransport(app=control.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost:8765") as client:
            self.assertEqual((await client.post("/classify", content=observe_body())).status_code, 503)
            self.assertEqual((await client.post("/admin/setup")).status_code, 404)

    def test_entry_point_imports(self):
        for module, forbidden in (
            ("lcf.app", ["lcf.classifier", "PIL", "numpy", "nudenet", "onnxruntime"]),
            ("lcf.filter_app", ["lcf.config", "lcf.security", "lcf.monitor", "lcf.selfremove", "lcf.events"]),
        ):
            script = f"import sys, {module}; assert set({forbidden!r}).isdisjoint(sys.modules)"
            subprocess.run([sys.executable, "-B", "-c", script], check=True)

    def test_settings_snapshot_after_commit(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, LCF_DATA_DIR=directory):
            config.reset_cache()
            self.addCleanup(config.reset_cache)
            config.update({"strictness": "strict", "alerts": {"smtp_password": "private"}})
            from lcf.media_policy import read
            policy = read(Path(directory) / "media-policy/settings.json")
            self.assertEqual(policy["strictness"], "strict")
            self.assertEqual(set(policy), {"enabled", "strictness", "threshold", "schema_version", "revision"})

    def test_snapshot_publication_retry(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, LCF_DATA_DIR=directory):
            config.reset_cache()
            self.addCleanup(config.reset_cache)
            config.publish_media_policy()
            path = Path(directory) / "media-policy/settings.json"
            previous = path.read_bytes()
            with patch.object(config.media_policy, "publish", side_effect=OSError("busy")):
                with self.assertRaises(OSError):
                    config.update({"enabled": False})
            self.assertEqual(path.read_bytes(), previous)
            config.retry_media_policy()
            self.assertFalse(config.media_policy.read(path)["enabled"])

    async def test_installed_worker_model_probe(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            from lcf.media_policy import publish
            publish(path, config.DEFAULTS)
            worker = filter_app.create_app(path, verify_model=True)
            fixture = Path(__file__).resolve().parents[1] / "extension/icons/icon128.png"
            async with worker.router.lifespan_context(worker):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=worker), base_url="http://localhost:8766") as client:
                    result = await client.post("/classify", content=fixture.read_bytes())
                    self.assertEqual(result.json()["label"], "safe")
                    self.assertFalse(result.json()["blocked"])
