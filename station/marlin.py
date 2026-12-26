"""Receive-only bridge for existing Marlin report feeds. Never open a serial port or send G-code."""

import re
import socket
from dataclasses import replace

from .telemetry import Heater, job, number
from .transport import Unsupported

SD_POSITION = re.compile(r"\bSD printing byte\s+(\d{1,15})\s*/\s*(\d{1,15})\b", re.I)
TEMP = r"(-?\d{1,4}(?:\.\d+)?)(?![\d.])"
TEMPERATURE = re.compile(r"(?:^|\s)(T\d{0,2}|B):\s*" + TEMP + r"(?:\s*/\s*" + TEMP + r")?", re.I)
PROGRESS = re.compile(r"^(?:(?:echo|recv):\s*)?(?:N\d{1,9}\s+)?M73(?=\s|[PR])", re.I)
VALUE = re.compile(r"([PR])\s*(\d+(?:\.\d+)?)", re.I)


def progress_values(line):
    code = line.partition(";")[0].strip()
    if not PROGRESS.match(code):
        return None, None
    values = {k.upper(): v for k, v in VALUE.findall(code)}
    return number(values.get("P"), ceiling=100), number(values.get("R"), 60, 31536000)


class Reader:
    """A fresh temperature line never keeps an old job or time estimate alive."""

    def __init__(self):
        self.pct = self.remaining = None
        self.nozzle = self.bed = None
        self.nozzle_target = self.bed_target = None
        self.tools = {}
        self.last_job = self.last_nozzle = self.last_bed = self.last_time = float("-inf")
        self.state = "Reports only"

    def read(self, line, now):
        if len(line) > 2048:
            return None
        if now - self.last_job > 24:
            self.pct = self.remaining = None
            self.state = "Reports only"
        if now - self.last_time > 24:
            self.remaining = None
        if now - self.last_nozzle > 24:
            self.nozzle = self.nozzle_target = None
        if now - self.last_bed > 24:
            self.bed = self.bed_target = None
        self.tools = {n: pair for n, pair in self.tools.items() if now - pair[0] <= 24}
        changed = False
        readings = TEMPERATURE.findall(line)
        active = any(field.upper() == "T" for field, _, _ in readings)
        for field, value, target in readings:
            field = field.upper()
            maximum = 600 if field == "B" else 1000
            val = number(value, ceiling=maximum)
            desired = number(target, ceiling=maximum)
            if val is None:
                continue
            if field in ("T", "T0") and not (field == "T0" and active):
                self.nozzle, self.last_nozzle = val, now
                self.nozzle_target = desired
            elif field == "B":
                self.bed, self.last_bed = val, now
                self.bed_target = desired
            if field.startswith("T") and field[1:]:
                index = int(field[1:]) + 1
                self.tools[index] = (now, Heater(index, val, desired))
            changed = True
        lower = line.casefold()
        position = SD_POSITION.search(line)
        pct, seconds = progress_values(line)
        if "not sd printing" in lower:
            # Printing from a host can still be active when the SD card is idle.
            self.state, self.pct, self.remaining = "No SD job", None, None
        elif "done printing file" in lower:
            self.state, self.pct, self.remaining = "Complete", 100, None
        elif position and 0 <= int(position[1]) <= int(position[2]) and int(position[2]):
            value = 100 * int(position[1]) / int(position[2])
            if self.pct is not None and value < self.pct - 1:
                self.remaining = None
            self.state, self.pct = "Printing", value
        elif pct is not None or seconds is not None:
            if pct is not None and self.pct is not None and pct < self.pct:
                self.remaining = None
            if pct is not None:
                self.pct = pct
            if seconds is not None:
                self.remaining, self.last_time = seconds, now
            self.state = "Printing"
        elif not changed:
            return None
        else:
            return self.report()
        self.last_job = now
        return self.report()

    def report(self):
        result = job(self.state, self.pct, "", self.nozzle, self.bed, self.remaining)
        return replace(
            result,
            nozzle_target=self.nozzle_target,
            bed_target=self.bed_target,
            heaters=tuple(self.tools[n][1] for n in sorted(self.tools)[:12]),
        )


def listen(worker):
    d = worker.d
    parser = Reader()
    with socket.create_connection((d.ip, d.port), timeout=4) as stream:
        stream.settimeout(1)
        pending = b""
        last = worker.now()
        while not worker.done.is_set():
            if worker.now() - last > 30:
                raise Unsupported("No Marlin reports. Check the bridge or try OctoPrint.")
            try:
                raw = stream.recv(4096)
            except TimeoutError:
                continue
            if not raw:
                return
            batch = (pending + raw.replace(b"\r", b"\n")).split(b"\n")
            pending = batch.pop()
            if len(pending) > 2048:
                raise Unsupported("Expected plain text Marlin reports.")
            for line in batch:
                message = parser.read(line.decode("ascii", "replace"), worker.now())
                if message:
                    worker.job(message)
                    last = worker.now()
