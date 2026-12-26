"""Read-only live report tests, including actual loopback WebSocket and TCP peers."""

import asyncio
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from aiohttp import web

from station import kobra, marlin, telemetry
from station.bambu import Reports
from station.devices import Device
from station.monitor import Monitor
from station.socketfeed import PARAMETERS, CrealityReports


class DeltaTests(unittest.TestCase):
    def test_creality_partial_frames_new_job_and_status(self):
        r = CrealityReports()
        self.assertIsNone(
            r.accept(
                {"nozzleTemp": "201.1", "bedTemp0": 59, "targetNozzleTemp": 205, "targetBedTemp0": 60}, 1
            )
        )
        first = r.accept(
            {
                "result": {
                    "state": 1,
                    "printProgress": "12",
                    "printName": "a.gcode",
                    "printTimeLeft": "400",
                    "TotalLayer": 501,
                    "layer": 90,
                }
            },
            2,
        )
        self.assertEqual(
            (first.nozzle, first.nozzle_target, first.bed, first.bed_target), (201.1, 205, 59, 60)
        )
        self.assertEqual((first.name, first.pct, first.remaining, first.layers), ("a.gcode", 12, 400, 501))
        self.assertIsNone(r.accept({"boxTemp": 50, "fileList": ["private item"]}, 4))
        self.assertFalse("fileList" in r.data)
        paused = r.accept({"state": "5", "printLeftTime": 20}, 6)
        self.assertEqual((paused.state, paused.pct, paused.remaining), ("Paused", 12, 20))
        self.assertEqual(r.accept({"state": "1", "layer": 91}, 9).state, "Printing")
        self.assertEqual(r.accept({"state": 2}, 10).state, "Finishing")
        self.assertEqual(r.accept({"printProgress": 100}, 11).state, "Complete")
        second = r.accept({"state": 9, "printFileName": "b.gcode"}, 12)
        self.assertEqual(
            (second.state, second.name, second.pct, second.layer, second.remaining),
            ("Preparing", "b.gcode", None, None, None),
        )
        self.assertEqual(r.accept({"state": 1}, 14).state, "Printing")
        self.assertIsNone(r.accept({"bedTemp0": 60}, 16))
        stopped = r.accept({"state": 4}, 80)
        self.assertEqual(stopped.state, "Stopped")
        self.assertIsNone(stopped.nozzle)
        self.assertIsNone(stopped.bed)

    def test_creality_device_state_is_not_job_state(self):
        self.assertEqual(telemetry.creality({"deviceState": 7}).state, "Busy")
        self.assertEqual(telemetry.creality({"state": 7}).state, "Cancelling")
        self.assertEqual(telemetry.creality({"state": 93}).state, "Connected")
        x = CrealityReports()
        x.accept({"printName": "a", "state": 1, "printJobTime": 120, "layer": 9, "printProgress": 43}, 1)
        restarted = x.accept({"printJobTime": 0, "state": 1}, 7)
        self.assertIsNone(restarted.pct)
        self.assertIsNone(restarted.layer)

    def test_creality_busy_only_and_late_deltas(self):
        r = CrealityReports()
        self.assertEqual(r.accept({"deviceState": 7}, 0).state, "Busy")
        self.assertEqual(r.accept({"deviceState": 0}, 1).state, "Idle")
        self.assertEqual(r.accept({"state": 1, "printName": "a", "layer": 129}, 2).state, "Printing")
        self.assertIsNone(r.accept({"deviceState": 7, "nozzleTemp": 209}, 3))
        self.assertEqual(r.accept({"state": 2, "printProgress": 100}, 4).state, "Complete")
        self.assertIsNone(r.accept({"printName": "b", "printProgress": 1}, 5))
        next_job = r.accept({"state": 1}, 6)
        self.assertEqual((next_job.name, next_job.pct, next_job.layer), ("b", 1, None))

    def test_bambu_filename_before_state_is_not_a_second_finish(self):
        r = Reports(0)
        r.accept({"gcode_state": "RUNNING", "subtask_name": "a", "layer_num": 240}, 1)
        self.assertEqual(r.accept({"gcode_state": "FINISH"}, 3).state, "Complete")
        self.assertIsNone(r.accept({"subtask_name": "b", "mc_percent": 1}, 4))
        self.assertIsNone(r.accept({"gcode_state": None, "bed_temper": 50}, 5))
        result = r.accept({"gcode_state": "RUNNING"}, 6)
        self.assertEqual((result.name, result.pct, result.layer, result.bed), ("b", 1, None, 50))

    def test_bambu_temperature_targets_and_anycubic_minutes(self):
        r = Reports(0)
        self.assertIsNone(
            r.accept({"nozzle_temper": 213, "nozzle_target_temper": 215, "bed_target_temper": 65}, 1)
        )
        j = r.accept({"gcode_state": "RUNNING", "mc_percent": 30}, 2)
        self.assertEqual((j.nozzle_target, j.bed_target), (215, 65))
        self.assertIsNone(r.accept({"nozzle_target_temper": 220}, 30))
        self.assertTrue(r.refresh_due(30))
        info = SimpleNamespace(
            status=SimpleNamespace(value="printing"),
            job=SimpleNamespace(
                progress=4, filename="part", print_time=7, remain_time=10, current_layer=5, total_layers=60
            ),
            fans=SimpleNamespace(fan_speed_pct=76),
            temperatures=SimpleNamespace(nozzle=201, nozzle_target=212, bed=60, bed_target=62),
        )
        j = kobra.snapshot(info)
        self.assertEqual(
            (j.elapsed, j.remaining, j.nozzle_target, j.bed_target, j.fan), (420, 600, 212, 62, 76)
        )

    def test_sdcp_inactive_status_clears_previous_layers(self):
        s = {
            "Status": {
                "CurrentStatus": [0],
                "PrintInfo": {
                    "Status": 6,
                    "Filename": "old.ctb",
                    "CurrentLayer": 4,
                    "TotalLayer": 6,
                    "CurrentTicks": 50000,
                    "TotalTicks": 120000,
                },
            }
        }
        prev = telemetry.sdcp(s)
        self.assertEqual(
            (prev.state, prev.name, prev.layer, prev.remaining, prev.elapsed),
            ("Idle", "", None, None, None),
        )
        s["Status"]["CurrentStatus"] = [1]
        active = telemetry.sdcp(s)
        self.assertEqual((active.state, active.remaining, active.elapsed), ("Paused", 70, 50))
        self.assertTrue(active.estimated)

    def test_marlin_multitool_target_and_freshness(self):
        r = marlin.Reader()
        initial = r.read("ok T:208.8 /210.00 B:61.0/60 T0:115.0 /120 T1:208.8 /210 @:125 B@:0", 0)
        self.assertEqual(
            (initial.nozzle, initial.nozzle_target, initial.bed, initial.bed_target), (208.8, 210, 61, 60)
        )
        self.assertEqual(
            [(h.number, h.actual, h.target) for h in initial.heaters], [(1, 115, 120), (2, 208.8, 210)]
        )
        sd = r.read("SD printing byte 10/40", 2)
        self.assertEqual((sd.pct, sd.nozzle_target), (25, 210))
        self.assertEqual(r.read("M73 P30 R12", 3).remaining, 720)
        self.assertEqual(r.read("echo:M73P50R10", 4).pct, 50)
        self.assertIsNone(r.read("echo:Unknown command: M73 P90", 5))
        self.assertIsNone(r.read("T:10001 /45", 6))
        fresh = r.read("ok T0:208 /204", 31)
        self.assertIsNone(fresh.pct)
        self.assertIsNone(fresh.bed_target)
        self.assertEqual((fresh.nozzle, fresh.nozzle_target, len(fresh.heaters)), (208, 204, 1))
        self.assertFalse(r.read("T:213", 60).heaters)
        self.assertEqual(r.read("Done printing file", 61).state, "Complete")
        self.assertEqual(r.read("Not SD printing", 62).state, "No SD job")


class LoopbackReports(unittest.IsolatedAsyncioTestCase):
    async def serve(self, path, handler):
        app = web.Application()
        app.router.add_get(path, handler)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        server = web.TCPSite(runner, "127.0.0.1", 0)
        await server.start()
        return runner.addresses[0][1]

    async def read_device(self, port, adapter, fn, count=1):
        d = Device("fixture", "Klipper / Moonraker", "127.0.0.1", adapter, port, video=False)
        monitor = Monitor(d)
        received = []

        def accept(job):
            received.append(job)
            if len(received) >= count:
                monitor.stop()

        monitor.job = accept
        try:
            with patch("station.transport.private", side_effect=lambda x: x == "127.0.0.1"):
                await asyncio.wait_for(asyncio.to_thread(fn, monitor), timeout=5)
        finally:
            monitor.stop()
        return received

    async def test_real_websocket_negotiation_heartbeat_delta_and_single_read_only_query(self):
        sent = []

        async def handler(request):
            socket = web.WebSocketResponse(protocols=("wsslicer",))
            await socket.prepare(request)
            sent.append(socket.ws_protocol)
            sent.append((await socket.receive(timeout=2)).data)
            await socket.send_str("ok")
            await socket.send_str("unrelated fragment")
            await socket.send_json({"ModeCode": "heart_beat"})
            sent.append((await socket.receive(timeout=2)).data)
            await socket.send_json({"state": 1, "layer": 6, "printName": "part.gcode", "printProgress": 12})
            await socket.send_json({"nozzleTemp": 203.2, "targetNozzleTemp": 204})
            await socket.send_json({"state": 5, "printProgress": 13})
            await socket.close()
            return socket

        port = await self.serve("/", handler)
        reports = await self.read_device(port, "creality", Monitor.socket_status, 2)
        self.assertEqual(sent, ["wsslicer", PARAMETERS, "ok"])
        self.assertEqual(
            (reports[0].name, reports[1].name, reports[1].pct, reports[1].nozzle_target),
            ("part.gcode", "part.gcode", 13, 204),
        )
        self.assertEqual([j.state for j in reports], ["Printing", "Paused"])

    async def test_sdcp_receives_only_status_without_slicer_messages(self):
        sent = []

        async def handler(request):
            sent.append(request.headers.get("Sec-WebSocket-Protocol"))
            socket = web.WebSocketResponse()
            await socket.prepare(request)
            await socket.send_json({"MachineStatus": "unrelated"})
            await socket.send_json(
                {
                    "Status": {
                        "CurrentStatus": [1],
                        "PrintInfo": {
                            "Status": 3,
                            "CurrentLayer": 4,
                            "TotalLayer": 8,
                            "CurrentTicks": 123000,
                            "TotalTicks": 200000,
                        },
                    }
                }
            )
            async for message in socket:
                sent.append(message.data)
            return socket

        port = await self.serve("/websocket", handler)
        reports = await self.read_device(port, "sdcp", Monitor.socket_status)
        self.assertEqual(sent, [None])
        self.assertEqual(
            (reports[0].state, reports[0].elapsed, reports[0].remaining), ("Printing", 123, 77)
        )

    async def test_marlin_fragmented_receive_only_tcp(self):
        finished = threading.Event()
        sent = []

        async def handler(reader, writer):
            try:
                for part in (b"ok T:20", b"1 /210 B:59.5 /60\r\nSD prin", b"ting byte 35/100\n"):
                    writer.write(part)
                    await writer.drain()
                    await asyncio.sleep(0.01)
                sent.append(await asyncio.wait_for(reader.read(64), timeout=2))
            finally:
                writer.close()
                await writer.wait_closed()
                finished.set()

        async with await asyncio.start_server(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            reports = await self.read_device(port, "marlin", marlin.listen, 2)
            self.assertTrue(await asyncio.to_thread(finished.wait, 3))
        self.assertEqual(sent, [b""])
        self.assertEqual((reports[-1].nozzle, reports[-1].bed_target, reports[-1].pct), (201, 60, 35))
