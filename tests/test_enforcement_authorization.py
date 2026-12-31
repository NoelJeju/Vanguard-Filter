import os
import tempfile
import unittest
from unittest.mock import patch

import httpx

from lcf import app, config, monitor, security


class AuthorizationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        env = patch.dict(os.environ, LCF_DATA_DIR=directory.name)
        env.start()
        self.addCleanup(env.stop)
        config.reset_cache()
        security.reset_lockout()
        self.addCleanup(config.reset_cache)
        self.addCleanup(security.reset_lockout)
        log = patch.object(app.events, "log")
        log.start()
        self.addCleanup(log.stop)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app), base_url="http://127.0.0.1:8765")
        self.addAsyncCleanup(self.client.aclose)

    async def test_admin_routes_require_owner(self):
        security.set_pin("test-owner")
        routes = [r for r in app.app.routes if r.path.startswith("/admin/")]
        self.assertTrue(routes)
        for route in routes:
            with self.subTest(route=route.path):
                security.reset_lockout()
                response = await self.client.request(next(iter(route.methods)), route.path)
                self.assertEqual(response.status_code, 401)

    async def test_pin_change_and_authorized_removal_dispatch(self):
        security.set_pin("old-owner")
        response = await self.client.post("/admin/pin", headers={"x-pin": "old-owner"}, json={"new_pin": "new-owner"})
        self.assertEqual(response.status_code, 200)
        with patch.object(app.selfremove, "run") as remove:
            for pin, confirm, status in (("old-owner", "REMOVE", 401), ("new-owner", "remove", 400),
                                         ("new-owner", "REMOVE", 200)):
                response = await self.client.post("/admin/uninstall", headers={"x-pin": pin}, json={"confirm": confirm})
                self.assertEqual(response.status_code, status)
                self.assertEqual(remove.call_count, int(status == 200))

    def test_tamper_decisions_respect_owner_setting(self):
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                config.update({"tamper": {"enabled": True, "kill_on_detect": enabled, "grace_seconds": 50}})
                with patch.object(monitor, "_active", set()), patch.object(monitor, "_started", 0), \
                        patch.object(monitor, "heartbeats", {}), patch.object(monitor, "recovery_pending", return_value=False), \
                        patch.object(monitor, "running_browsers", return_value={"edge": 1, "opera": 1}), \
                        patch.object(monitor, "kill_group", return_value=[]) as close, patch.object(monitor.alerts, "notify"):
                    monitor.tick()
                    if enabled:
                        close.assert_called_once_with("edge")
                    else:
                        close.assert_not_called()
