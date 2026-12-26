"""On-demand preview of the current text job on a local print server.

The selection comes from a fresh report. Only a fixed GET below the same
configured service is possible. Ignore download links, server-supplied URLs,
redirects and suggested local filenames. Nothing is written to disk.
"""

import io
import time
from bisect import bisect_right
from contextlib import closing
from dataclasses import dataclass, field
from urllib.parse import quote

from . import telemetry as tm
from .gcode import inspect_stream
from .printfile import Document, printer_path
from .transport import AccessRequired, Local, Unsupported, live_chunks

MAX_DOWNLOAD = 128 * 1024 * 1024
MAX_SECONDS = 180
ROOTS = {
    "moon": "/server/files/gcodes/",
    "snap": "/server/files/gcodes/",
    "qidi": "/server/files/gcodes/",
    "octo": "/downloads/files/local/",
}
UNAVAILABLE = "This server did not share the job. Open a local G-code file instead."
CHANGED = "The active print changed. Reopen Printer details to select the new job."
LIMIT = "Live preview supports text G-code up to 128 MiB. Open a local file instead."


class PreviewError(Exception):
    """Only these short, application-generated messages can go to the preview."""


@dataclass(frozen=True)
class Selection:
    uid: str
    started: float
    generation: int
    path: str = field(repr=False)
    size: int | None = None

    @property
    def name(self):
        return self.path.rsplit("/", 1)[-1]


def selection(state, now):
    if not state or state.locked or state.d.adapter not in ROOTS or not state.d.confirmed:
        return
    job = state.recent_job(now)
    if not job or job.state not in ("Printing", "Paused"):
        return
    path = printer_path(job.server_file)
    if path and path.rsplit("/", 1)[-1] == job.name:
        return Selection(state.d.uid, state.started, state.print_generation, path, job.file_size or None)


def layer_at_position(report, job):
    """Approximate the layer being read. Firmware motion can lag its file cursor."""
    if (
        report.inferred
        or not report.layers
        or not report.document
        or report.document.plates
        or report.document.binary
        or report.document.size != job.file_size
        or not job.file_size
        or job.file_position is None
        or not 0 < job.file_position <= job.file_size
        or not report.layers[0].marker_end
    ):
        return None
    pos = bisect_right(report.layers, job.file_position, key=lambda layer: layer.marker_end)
    return report.layers[pos - 1].number if pos else None


def verify(api, pick):
    if (
        api.d.uid != pick.uid
        or api.d.adapter not in ROOTS
        or not api.d.confirmed
        or not printer_path(pick.path)
    ):
        raise PreviewError(UNAVAILABLE)
    if api.d.adapter == "octo":
        report = tm.octo(api.json("/api/job"))
    else:
        report = tm.moon(api.json("/printer/objects/query?print_stats=filename,state"))
    if (
        report.server_file != pick.path
        or report.name != pick.name
        or (pick.size and report.file_size and pick.size != report.file_size)
    ):
        raise PreviewError(CHANGED)


class Transfer(io.RawIOBase):
    """Give the line reader a bounded stream, including for chunked HTTP responses."""

    def __init__(self, response, cancelled):
        super().__init__()
        self.chunks = live_chunks(response)
        self.cancelled = cancelled
        self.pending = b""
        self.total = 0
        self.deadline = time.monotonic() + MAX_SECONDS

    def readable(self):
        return True

    def readinto(self, dst):
        if self.cancelled():
            raise InterruptedError()
        if not self.pending:
            self.pending = next(self.chunks, b"")
            self.total += len(self.pending)
            if self.total > MAX_DOWNLOAD:
                raise PreviewError(LIMIT)
            if time.monotonic() > self.deadline:
                raise PreviewError("This transfer took too long. Open a local print file instead.")
        size = min(len(dst), len(self.pending))
        dst[:size] = self.pending[:size]
        self.pending = self.pending[size:]
        return size


def inspect_current(api, pick, cancelled, progress):
    if cancelled():
        raise InterruptedError()
    if pick.size and pick.size > MAX_DOWNLOAD:
        raise PreviewError(LIMIT)
    verify(api, pick)
    if cancelled():
        raise InterruptedError()
    path = ROOTS[api.d.adapter] + quote(pick.path, safe="/")
    with api.open(api.base + path, api=True) as response:
        if response.status_code != 200:
            raise PreviewError(UNAVAILABLE)
        length = response.headers.get("Content-Length")
        size = int(length) if length is not None else None
        if size is not None and not 0 < size <= MAX_DOWNLOAD:
            raise PreviewError(LIMIT)
        if size and pick.size and size != pick.size:
            raise PreviewError(CHANGED)
        if response.headers.get("Content-Type", "").lower().startswith(("text/html", "application/json")):
            raise PreviewError(UNAVAILABLE)
        source = Transfer(response, cancelled)
        with io.BufferedReader(source, 65536) as stream:
            report = inspect_stream(
                pick.name, stream, Document(size or 0), cancelled, progress if size else None
            )
            if (size or pick.size) and (size or pick.size) != source.total:
                raise PreviewError("The server returned an incomplete file. Try again.")
            report.document = Document(source.total)
            return report


def read_task(device, key, pick, out, stop):
    try:
        with closing(Local(device, key)) as api:
            result = inspect_current(api, pick, stop.is_set, out.put)
    except InterruptedError:
        return
    except AccessRequired:
        result = "This account cannot download the current job. Open a local file instead."
    except PreviewError as ex:
        result = str(ex)
    except Unsupported:
        result = UNAVAILABLE
    except (ValueError, OverflowError):
        result = "Could not read the print as text G-code. Try a local export."
    except Exception:
        result = "The local job could not be read. Check the connection or open a local file."
    if not stop.is_set():
        out.put(result)
