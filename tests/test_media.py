import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
from PIL import Image

from lcf import classifier, filter_app, media_policy
from lcf.media_events import parse_message


class MediaTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "policy.json"
        self.settings = dict(enabled=True, strictness="standard", threshold=0.55)
        media_policy.publish(self.path, self.settings)
        transport = httpx.ASGITransport(app=filter_app.create_app(self.path))
        self.client = httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8766")
        self.addAsyncCleanup(self.client.aclose)

    async def test_raw_cache_reuses_inference_and_applies_new_policy(self):
        buf = BytesIO()
        Image.new("RGBA", (20, 20), (1, 2, 3, 0)).save(buf, "PNG")
        data = buf.getvalue()
        self.assertEqual(classifier.decode_image(data)[0, 0].tolist(), [255, 255, 255, 255])
        detector = Mock()
        detector.detect.return_value = [{"class": "FEMALE_BREAST_COVERED", "score": 0.91}]
        with patch.object(classifier, "_get_detector", return_value=detector), patch.object(classifier, "_cache", classifier.OrderedDict()), patch.object(classifier, "backend_name", return_value="nudenet"):
            first = await self.client.post("/classify", content=data)
            self.assertEqual(first.json()["label"], "suggestive")
            media_policy.publish(self.path, dict(self.settings, strictness="strict"))
            second = await self.client.post("/classify", content=data)
            self.assertEqual(second.json(), dict(blocked=True, label="explicit", confidence=0.91))
            detector.detect.assert_called_once()

    async def test_admission(self):
        self.assertEqual((await self.client.post("/classify", content=b"")).status_code, 400)
        async def chunks():
            yield b"123"
            yield b"456"
        with patch.object(filter_app, "MAX_IMAGE", 4):
            response = await self.client.post("/classify", content=chunks())
            self.assertEqual(response.status_code, 413)
        self.assertEqual((await self.client.get("/health", headers={"Host": "other"})).status_code, 421)
        self.assertEqual((await self.client.post("/classify", headers={"Origin": "https://other.test"})).status_code, 403)

    async def test_policy_states(self):
        media_policy.publish(self.path, dict(self.settings, enabled=False, secret="private"))
        self.assertNotIn("secret", json.loads(self.path.read_text()))
        self.assertEqual((await self.client.post("/classify")).json()["label"], "disabled")
        self.path.write_text("{}")
        self.assertEqual((await self.client.post("/classify")).status_code, 503)
        self.path.unlink()
        self.assertEqual((await self.client.get("/health")).status_code, 503)

    def test_audit_schema(self):
        self.assertEqual(parse_message(b'["example.test",0.75]'), ("example.test", 0.75))
        for invalid in (b'["x",NaN]', b'["path/x",1]', b'["x",true]', b'["x",0,"command"]', b'x'*513):
            with self.assertRaises(ValueError):
                parse_message(invalid)
