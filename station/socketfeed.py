"""Print-status WebSockets for Creality and the SDCP 3 status topic."""

import json

from . import telemetry as tm
from .transport import MAX_JSON, Unsupported, websocket

# A read of the current printer parameters. No file list or control messages.
PARAMETERS = '{"method":"get","params":{"ReqPrinterPara":1}}'
SIGNAL = {"state", "printProgress", "printLeftTime", "printTimeLeft", "printJobTime", "layer"}
JOB = SIGNAL | {"printFileName", "printName", "TotalLayer"}
THERMAL = {"nozzleTemp", "bedTemp0", "targetNozzleTemp", "targetBedTemp0"}
ALLOWED = JOB | THERMAL | {"deviceState"}


class CrealityReports:
    """Merge delta frames while keeping job boundaries and stale readings separate."""

    def __init__(self):
        self.data = {}
        self.times = {}

    def accept(self, message, now):
        data = message.get("result")
        if not isinstance(data, dict):
            data = message
        fields = {}
        for key in ALLOWED.intersection(data):
            value = data[key]
            if key in {"state", "deviceState"} and (value is None or value == ""):
                continue
            if type(value) in (float, int, str) or value is None:
                fields[key] = value[:512] if isinstance(value, str) else value
        if not fields:
            return
        previous = self.data
        name = fields.get("printFileName") or fields.get("printName")
        old_name = previous.get("printFileName") or previous.get("printName")
        elapsed = tm.number(fields.get("printJobTime"))
        last = tm.number(previous.get("printJobTime"))
        fresh = (
            (name and old_name and name != old_name)
            or (last is not None and elapsed is not None and last > elapsed + 2)
            or (str(previous.get("state")) in {"0", "2", "4"} and str(fields.get("state")) in {"1", "9"})
        )
        if fresh and "state" not in fields and str(previous.get("state")) in {"0", "2", "4", "7"}:
            # A filename can arrive one delta before the new job state.
            previous.pop("state", None)
            previous.pop("deviceState", None)
        if (
            fresh
            or str(fields.get("state")) == "0"
            or ("state" not in previous and str(fields.get("deviceState")) == "0")
        ):
            for key in JOB - {"state"}:
                previous.pop(key, None)
        if "printName" in fields and "printFileName" not in fields:
            previous.pop("printFileName", None)
        if "printTimeLeft" in fields and "printLeftTime" not in fields:
            previous.pop("printLeftTime", None)
        previous.update(fields)
        for key in THERMAL:
            if key in fields:
                self.times[key] = now
            elif now - self.times.get(key, now) > 60:
                previous.pop(key, None)
        # A machine-only firmware can still say it is busy. A move or a
        # temperature delta alone must never keep a separate job report live.
        if "state" in previous:
            if not SIGNAL.intersection(fields):
                return
        elif "deviceState" not in previous or not (SIGNAL | {"deviceState"}).intersection(fields):
            return
        return tm.creality(previous)


def listen(worker):
    from websocket import WebSocketTimeoutException

    d = worker.d
    sdcp = d.adapter == "sdcp"
    reports = CrealityReports()
    path = "/websocket" if sdcp else "/"
    with websocket(d.ip, d.port, path, timeout=5, slicer=not sdcp) as ws:
        ws.settimeout(1.0)
        last = worker.now()
        next_read = last
        while not worker.done.is_set():
            now = worker.now()
            if now - last > 40:
                raise Unsupported("No fresh status reports from this printer.")
            if not sdcp and now >= next_read:
                ws.send(PARAMETERS)
                next_read = now + 9
            try:
                raw = ws.recv()
            except (TimeoutError, WebSocketTimeoutException):
                continue
            if not raw or len(raw) > MAX_JSON:
                raise ValueError()
            if raw in ("ok", b"ok"):
                continue
            try:
                data = json.loads(raw)
            except (ValueError, RecursionError):
                continue
            if not isinstance(data, dict):
                continue
            if sdcp:
                if not isinstance(data.get("Status"), dict) or not isinstance(
                    data["Status"].get("PrintInfo"), dict
                ):
                    continue
                report = tm.sdcp(data)
            elif data.get("ModeCode") == "heart_beat":
                ws.send("ok")
                continue
            else:
                report = reports.accept(data, worker.now())
            if report is not None:
                worker.job(report)
                last = worker.now()
