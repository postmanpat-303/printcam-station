"""Nine synthetic read-only printer services for tests.workshop.

Every listener binds to a new port on this process's IPv4 loopback interface.
Camera and job channels have deliberately separate outage windows.
"""

import asyncio
import json
import time
from collections import Counter
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass

from aiohttp import web

from station.devices import Device, Wall
from station.settings import Store, Vault

HOST = "127.0.0.1"
CYCLE = 180
MODELS = {
    "moon": "Klipper / Moonraker",
    "octo": "OctoPrint",
    "prusa": "PrusaLink",
    "rrf": "Duet / RepRapFirmware",
    "flash": "Flashforge LAN printer",
    "ulti": "UltiMaker LAN printer",
    "creality": "Creality LAN printer",
    "sdcp": "SDCP 3 printer",
    "marlin": "Marlin report stream",
}


@dataclass(frozen=True)
class Job:
    name: str
    state: str
    seconds: int

    @property
    def progress(self):
        return self.seconds / 120

    @property
    def left(self):
        return 120 - self.seconds


def print_at(seconds):
    """Five seconds idle, 120s of printing with one pause, then completion and idle."""
    phase = int(seconds % CYCLE)
    states = (
        (5, "idle"),
        (33, "printing"),
        (54, "paused"),
        (146, "printing"),
        (163, "complete"),
        (180, "idle"),
    )
    state = next(state for end, state in states if phase < end)
    active = max(0, min(120, phase - 5 - min(max(phase - 33, 0), 21)))
    return Job(f"fixture-{int(seconds // CYCLE)}.gcode", state, active)


def service_response(path, job):
    state, n, name, left = job.state, job.progress, job.name, job.left
    if path == "/printer/objects/query":
        stats = {
            "state": state,
            "filename": name,
            "print_duration": job.seconds,
            "info": {"current_layer": int(n * 545)},
        }
        fields = {
            "print_stats": stats,
            "display_status": {"progress": n},
            "toolhead": {"extruder": "extruder"},
            "extruder": {"temperature": 211, "target": 212},
            "heater_bed": {"temperature": 60},
        }
        return {"result": {"status": fields}}
    if path == "/server/files/metadata":
        return {"result": {"estimated_time": 120, "layer_count": 545}}
    if path == "/api/job":
        return {
            "state": state,
            "job": {"file": {"name": name}},
            "progress": {"completion": n * 100, "printTimeLeft": left},
        }
    if path == "/api/printer":
        return {"temperature": {"tool0": {"actual": 215}, "bed": {"actual": 60}}}
    if path == "/api/v1/status":
        return {
            "printer": {"state": state.upper(), "temp_bed": 60, "temp_nozzle": 210},
            "job": {"progress": int(n * 100), "time_remaining": left, "time_printing": job.seconds},
        }
    if path == "/api/v1/job":
        return {"file": {"display_name": name}}
    if path == "/api/v1/print_job":
        return {"state": state, "progress": n, "name": name, "time_remaining": left}
    if path == "/detail":
        return {
            "code": 0,
            "detail": {
                "status": state,
                "printProgress": n,
                "printFileName": name,
                "estimatedTime": left,
                "currentPrintLayer": int(n * 280),
                "totalPrintLayer": 280,
                "platformTemp": 60,
            },
        }
    if path == "/rr_model":
        return {
            "result": {
                "state": {
                    "status": {"complete": "idle", "printing": "processing"}.get(state, state),
                    "currentTool": 0,
                },
                "job": {
                    "duration": job.seconds,
                    "filePosition": int(n * 15700),
                    "file": {"fileName": name, "size": 15700, "numLayers": 184},
                    "timesLeft": {"file": left},
                    "layer": int(184 * n),
                },
            }
        }
    return None


def socket_response(creality, job):
    if creality:
        return {
            "result": {
                "state": {"idle": 0, "printing": 1, "paused": 5, "complete": 2}[job.state],
                "printProgress": int(100 * job.progress),
                "printFileName": job.name,
                "printJobTime": job.seconds,
                "printLeftTime": job.left,
                "bedTemp0": 59,
                "nozzleTemp": 215,
                "layer": int(510 * job.progress),
                "TotalLayer": 510,
            }
        }
    return {
        "Status": {
            "CurrentStatus": [0] if job.state in ("complete", "idle") else [1],
            "PrintInfo": {
                "Status": {"idle": 0, "printing": 3, "paused": 6, "complete": 9}[job.state],
                "Filename": job.name,
                "CurrentLayer": int(job.progress * 450),
                "TotalLayer": 450,
                "CurrentTicks": job.seconds * 1000,
                "TotalTicks": 120000,
            },
        }
    }


class Lab:
    def __init__(self, images):
        self.images = images
        self.counts = Counter()
        self.errors = []
        self.started = time.monotonic()

    def elapsed(self):
        return time.monotonic() - self.started

    def reject(self, reason):
        self.errors.append(reason)
        return web.Response(status=400)

    async def handle(self, request):
        path = request.path
        self.counts[path] += 1
        if request.method != ("POST" if path == "/detail" else "GET"):
            return self.reject("unexpected method")
        moment = self.elapsed()
        if path.startswith("/snapshot/"):
            if any(k in request.headers for k in ("X-Api-Key", "Authorization", "Cookie")):
                return self.reject("credentials on a camera request")
            adapter = path.removeprefix("/snapshot/").removesuffix(".jpg")
            if adapter not in MODELS:
                return self.reject("unexpected camera")
            if adapter == "flash" and 71 <= moment % CYCLE < 94:
                return web.Response(status=503)
            images = self.images[list(MODELS).index(adapter) % len(self.images)]
            return web.Response(body=images[int(moment * 2) % len(images)], content_type="image/jpeg")
        if path in ("/", "/websocket"):
            return await self.websocket(request)
        if path in {"/api/v1/status", "/api/v1/job"}:
            if request.headers.get("X-Api-Key") != "fixture":
                return self.reject("missing PrusaLink test key")
            if path == "/api/v1/status" and 75 <= moment % CYCLE < 114:
                return web.Response(status=503)
        elif request.headers.get("X-Api-Key"):
            return self.reject("API key sent to an unrelated service")
        if path == "/detail" and await request.json() != {"serialNumber": "demo", "checkCode": "fixture"}:
            return self.reject("unexpected Flashforge query")
        reply = service_response(path, print_at(moment))
        if reply is None:
            return self.reject("unexpected HTTP path")
        return web.json_response(reply)

    async def websocket(self, request):
        creality = request.path == "/"
        ws = web.WebSocketResponse(protocols=("wsslicer",) if creality else ())
        await ws.prepare(request)
        if creality and ws.ws_protocol != "wsslicer":
            self.errors.append("missing slicer protocol")
        # Force a reconnect even on a healthy video feed.
        end = self.elapsed() + 91
        while not ws.closed and self.elapsed() < end:
            await ws.send_json(socket_response(creality, print_at(self.elapsed())))
            if creality:
                await ws.send_json({"ModeCode": "heart_beat"})
            try:
                async with asyncio.timeout(2.1):
                    async for msg in ws:
                        if not creality:
                            self.errors.append("unexpected SDCP traffic")
                        elif msg.data == "ok":
                            self.counts["heartbeat"] += 1
                        elif json.loads(msg.data) == {"method": "get", "params": {"ReqPrinterPara": 1}}:
                            self.counts["report request"] += 1
                        else:
                            self.errors.append("unexpected WebSocket message")
            except TimeoutError:
                continue
        return ws

    async def bridge(self, reader, writer):
        self.counts["Marlin"] += 1
        end = self.elapsed() + 70
        try:
            while self.elapsed() < end:
                job = print_at(self.elapsed())
                progress = f"M73 P{int(job.progress * 100)} R{job.left // 60}"
                text = {"complete": "Done printing file", "idle": "Not SD printing"}.get(
                    job.state, progress
                )
                writer.write(("T:213/215 T0:213/215 T1:32/0 B:60/60\n" + text + "\r\n").encode())
                await writer.drain()
                try:
                    if await asyncio.wait_for(reader.read(200), 1.85):
                        self.errors.append("unexpected Marlin write")
                    break
                except TimeoutError:
                    pass
        except ConnectionError:
            pass
        finally:
            writer.close()
            with suppress(ConnectionError):
                await writer.wait_closed()


@asynccontextmanager
async def serving(lab):
    site = web.Application()
    site.router.add_route("*", "/{path:.*}", lab.handle)
    runner = web.AppRunner(site, access_log=None, shutdown_timeout=2)
    await runner.setup()
    try:
        await web.TCPSite(runner, HOST, 0).start()
        async with await asyncio.start_server(lab.bridge, HOST, 0) as bridge:
            yield runner.addresses[0][1], bridge.sockets[0].getsockname()[1]
    finally:
        await runner.cleanup()


def temporary_wall(folder, port, marlin_port):
    def no_vault():
        raise AssertionError("The simulation must not access the system keychain.")

    store = Store(folder, vault=Vault(provider=no_vault))
    devices = []
    for adapter, model in MODELS.items():
        d = Device(
            model,
            model,
            HOST,
            adapter,
            marlin_port if adapter == "marlin" else port,
            camera=f"http://{HOST}:{port}/snapshot/{adapter}.jpg",
            serial="demo" if adapter == "flash" else "",
        )
        d.validation()
        if adapter in ("prusa", "flash"):
            store.vault.keep(d, "fixture", False)
        devices.append(d)
    store.save(Wall(devices=devices, scan=False, lookup=False, capacity=9))
    return store
