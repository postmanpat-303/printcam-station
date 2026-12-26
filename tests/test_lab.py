"""Verify the synthetic workshop against production readers at known print times."""

import asyncio
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from aiohttp import ClientSession

from station import devices, monitor, transport
from station.marlin import Reader
from station.monitor import polling
from station.socketfeed import CrealityReports
from station.telemetry import sdcp
from station.transport import Local

from .lab import CYCLE, HOST, MODELS, Lab, print_at, serving, socket_response, temporary_wall


class CycleTests(unittest.TestCase):
    def test_pause_resume_and_next_job(self):
        before = print_at(32)
        pause = print_at(33)
        self.assertEqual(pause.state, "paused")
        self.assertEqual(before.state, "printing")
        self.assertEqual(print_at(53), pause)
        self.assertEqual(print_at(54).progress, pause.progress)
        self.assertEqual(print_at(86).progress, 0.5)
        self.assertEqual(print_at(146).state, "complete")
        self.assertNotEqual(print_at(CYCLE + 6).name, before.name)

    def test_protocol_progress_agrees_at_halfway(self):
        job = print_at(86)
        creality = CrealityReports().accept(socket_response(True, job), 86)
        resin = sdcp(socket_response(False, job))
        marlin = Reader().read(f"M73 P{int(job.progress * 100)} R{job.left // 60}", 86)
        for report in (creality, resin, marlin):
            self.assertEqual(report.pct, 50)
            self.assertEqual(report.state, "Printing")


class WorkshopTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.lab = Lab([[b"fixture"]])
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.ports = await self.enterAsyncContext(serving(self.lab))
        for module in (devices, monitor, transport):
            self.enterContext(patch.object(module, "private", lambda h: h == HOST))
        self.store = temporary_wall(self.folder, *self.ports)

    def read(self, device):
        with closing(Local(device, self.store.vault.get(device))) as api:
            return polling(api)

    async def test_real_http_clients_see_the_same_job(self):
        wall = self.store.load()
        self.assertFalse(wall.scan)
        self.assertFalse(wall.lookup)
        self.assertNotIn('"fixture"', self.store.path.read_text(encoding="utf-8"))
        self.assertEqual({d.adapter for d in wall.devices}, set(MODELS))
        self.assertTrue(all(d.ip == HOST and not d.saved for d in wall.devices))
        clients = [d for d in wall.devices if d.adapter not in ("marlin", "sdcp", "creality")]
        with patch.object(self.lab, "elapsed", return_value=CYCLE + 26):
            reports = await asyncio.wait_for(
                asyncio.gather(*(asyncio.to_thread(self.read, d) for d in clients)),
                timeout=10,
            )
        self.assertFalse(self.lab.errors)
        for device, report in zip(clients, reports, strict=True):
            with self.subTest(adapter=device.adapter):
                self.assertEqual(report.state, "Printing")
                self.assertIn(report.pct, (17, 17.5, 18))
                self.assertEqual(report.name, "fixture-1.gcode")

    async def test_video_and_job_faults_are_independent(self):
        base = f"http://{HOST}:{self.ports[0]}"
        async with ClientSession(trust_env=False) as session:
            for t, video, job in (
                (70, 200, 200),
                (72, 503, 200),
                (80, 503, 503),
                (100, 200, 503),
                (116, 200, 200),
            ):
                with patch.object(self.lab, "elapsed", return_value=t):
                    async with session.get(base + "/snapshot/flash.jpg") as response:
                        self.assertEqual(response.status, video)
                    async with session.get(base + "/snapshot/prusa.jpg") as response:
                        self.assertEqual(response.status, 200)
                    async with session.get(
                        base + "/api/v1/status", headers={"X-Api-Key": "fixture"}
                    ) as response:
                        self.assertEqual(response.status, job)
        self.assertFalse(self.lab.errors)

    async def test_fixture_reports_unexpected_methods_and_camera_credentials(self):
        base = f"http://{HOST}:{self.ports[0]}"
        async with ClientSession(trust_env=False) as session:
            async with session.post(base + "/api/job") as response:
                self.assertEqual(response.status, 400)
            async with session.get(
                base + "/snapshot/flash.jpg", headers={"X-Api-Key": "fixture"}
            ) as response:
                self.assertEqual(response.status, 400)
        self.assertEqual(self.lab.errors, ["unexpected method", "credentials on a camera request"])
