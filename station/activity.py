"""Session-only printer activity, independent of Qt and the displayed page.

Track an interrupted channel separately from a print transition. Only an
explicit status report can finish a job. Initial states and old reports from
a disconnected printer never trigger a desktop completion.
"""

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime

from .devices import expected_reports, expected_video

HISTORY_LIMIT = 200
SAMPLE_STEP = 10
TREND_WINDOW = 30 * 60
UNCHANGED_AFTER = 120
CAMERA_GRACE = 18
STATUS_GRACE = 25
ACTIVE = {"Printing", "Preparing", "Pausing", "Paused", "Resuming", "Finishing", "Stopping", "Cancelling"}
OFFLINE = {"Disconnected", "Offline", "Connecting", "Unknown"}
MODES = ACTIVE | {"Idle", "Complete", "Cancelled", "Stopped", "Error", "Busy", "Attention"}
# Text in this table is controlled by the app. A server never supplies event copy.
TITLES = {
    "found": "Discovered on your network",
    "identified": "Printer identified",
    "connected": "Monitoring started",
    "started": "Print started",
    "resumed": "Print resumed",
    "complete": "Print complete",
    "paused": "Print paused",
    "error": "Printer reported an error",
    "attention": "Printer requests attention",
    "cancelled": "Print cancelled",
    "inactive": "Printer returned to idle",
    "camera_lost": "Camera stopped updating",
    "camera_missing": "Waiting for a camera",
    "camera_back": "Camera connected",
    "status_lost": "Print status unavailable",
    "status_missing": "Waiting for print status",
    "status_back": "Print status connected",
    "unchanged": "Same image for two minutes",
    "changed": "Camera image changed",
    "access": "Check printer access",
    "moved": "New address to review",
    "identify": "Choose a connection",
    "angle": "Camera angle changed",
    "photo": "Photo saved",
    "recording": "Time-lapse started",
    "recorded": "Time-lapse saved",
    "capture_error": "Check recording folder and disk space",
}
HINTS = {
    "error": "Check the printer display for the reported fault.",
    "attention": "Check for a prompt on the printer display.",
    "paused": "Check the printer for a filament change or another prompt.",
    "camera_lost": "The last image may be out of date. Check video and camera access.",
    "camera_missing": "Check the feed address and camera permissions in printer settings.",
    "status_lost": "Progress is unavailable. Check the print server connection.",
    "status_missing": "Check the printer service, address and local access settings.",
    "unchanged": "Frames are arriving during a print, but the picture is identical. Check the view.",
    "access": "Review the connection and permissions in printer settings.",
    "moved": "Open settings to review the address before moving this connection.",
    "identify": "Choose a compatible print server or camera to start monitoring.",
}
SEVERITY = {
    "error": ("bad", "warning"),
    "attention": ("warn", "warning"),
    "paused": ("warn", "pause"),
    "complete": ("good", "success"),
    "cancelled": ("warn", "cancel"),
    "started": ("good", "play"),
    "resumed": ("good", "play"),
    "camera_lost": ("warn", "off"),
    "camera_missing": ("warn", "cam"),
    "camera_back": ("good", "cam"),
    "status_lost": ("warn", "lost"),
    "status_missing": ("warn", "lan"),
    "status_back": ("good", "wifi"),
    "unchanged": ("warn", "eye"),
    "changed": ("good", "eye"),
    "access": ("warn", "lock"),
    "moved": ("warn", "lan"),
    "identify": ("secondary", "search"),
    "angle": ("secondary", "cam"),
    "photo": ("good", "picture"),
    "recording": ("secondary", "video"),
    "recorded": ("good", "reel"),
    "capture_error": ("bad", "warning"),
}


@dataclass(frozen=True)
class Event:
    seq: int
    uid: str
    kind: str
    at: float
    when: datetime
    notify: bool = False


@dataclass(frozen=True)
class Sample:
    at: float
    nozzle: float | None = None
    bed: float | None = None
    progress: float | None = None
    tool: int | None = None


@dataclass
class Signal:
    seen: bool = False
    missing: float | None = None
    problem: str = ""

    def check(self, channel, good, now, grace, record):
        if good:
            if self.problem:
                record(channel + "_back")
            self.seen = True
            self.missing = None
            self.problem = ""
        elif self.missing is None:
            self.missing = now
        elif not self.problem and now - self.missing >= grace:
            self.problem = channel + ("_lost" if self.seen else "_missing")
            record(self.problem, self.seen)
        return self.problem


@dataclass
class Watch:
    status: Signal = field(default_factory=Signal)
    camera: Signal = field(default_factory=Signal)
    previous: str | None = None
    phase: str | None = None
    fixed: bool = False
    watched_since: float | None = None
    last: float | None = None
    started: bool = False
    samples: deque = field(default_factory=lambda: deque(maxlen=TREND_WINDOW // SAMPLE_STEP + 1))

    def observe_job(self, job, record):
        mode = job.state if job.state in MODES else "Other"
        # The first valid state after opening the app or a prolonged gap sets
        # a baseline. Never announce an old finish or pause at startup.
        if self.previous is not None and mode != self.previous:
            if mode == "Printing":
                if self.phase == "Paused":
                    record("resumed")
                elif self.phase != "Printing":
                    record("started")
            elif mode == "Complete" and self.previous in ACTIVE:
                record("complete", True)
            elif mode in ("Cancelled", "Stopped") and self.previous in ACTIVE:
                record("cancelled", True)
            elif mode in ("Error", "Attention"):
                record(mode.lower(), True)
            elif mode == "Paused" and self.phase != "Paused":
                record("paused", True)
            elif mode == "Idle" and self.previous in ACTIVE:
                # A switch to idle is ambiguous on many firmwares.
                record("inactive")
        if mode not in {"Pausing", "Resuming", "Finishing", "Stopping", "Cancelling"}:
            self.phase = mode
        self.previous = mode

    def sample(self, job, now):
        while self.samples and self.samples[0].at < now - TREND_WINDOW:
            self.samples.popleft()
        value = Sample(now, job.nozzle, job.bed, job.pct, job.tool) if job else Sample(now)
        if (
            not self.samples
            or now - self.samples[-1].at >= SAMPLE_STEP
            or (
                job
                and self.samples[-1].nozzle is None
                and self.samples[-1].bed is None
                and self.samples[-1].progress is None
                and any(v is not None for v in (job.nozzle, job.bed, job.pct))
            )
        ):
            self.samples.append(value)

    def observe(self, state, now, moved, record):
        issues = []
        d = state.d
        reports, video = expected_reports(d), expected_video(d)
        if moved:
            issues.append("moved")
        if state.locked:
            issues.append("identify" if d.adapter == "identify" else "access")
        job = state.recent_job(now) if reports else None
        if job and job.state in OFFLINE:
            job = None
        health = state.health(now) if video else ""
        responding = health in ("Current", "Unchanged")
        if not self.started and (job or responding):
            self.started = True
            record("connected")
        # A long application sleep is a discontinuity, even if a fresh reply
        # is already queued by the reader when the UI resumes.
        slept = self.last is not None and now - self.last > 45
        if slept or state.locked or not reports:
            self.previous = self.phase = None
        if slept:
            self.watched_since = None
        self.last = now
        if reports:
            self.sample(job, now)
            if not state.locked:
                problem = self.status.check("status", bool(job), now, STATUS_GRACE, record)
                if problem:
                    issues.append(problem)
                    self.previous = self.phase = None
                if job:
                    self.observe_job(job, record)
                    if job.state in ("Paused", "Error", "Attention"):
                        issues.insert(0, job.state.lower())
        if video and (not state.locked or d.camera or responding):
            problem = self.camera.check("camera", responding, now, CAMERA_GRACE, record)
            if problem:
                issues.append(problem)
        if job and job.state == "Printing" and responding:
            if self.watched_since is None:
                self.watched_since = now
        else:
            self.watched_since = None
        unchanged = (
            health == "Unchanged"
            and self.watched_since is not None
            and now - max(self.watched_since, state.picture.changed) >= UNCHANGED_AFTER
        )
        if unchanged:
            if not self.fixed:
                record("unchanged", True)
            issues.append("unchanged")
        elif self.fixed and health == "Current":
            record("changed")
        self.fixed = unchanged
        return tuple(issues)


class Activity:
    """One bounded, in-memory session. It holds no images, addresses, names or credentials."""

    def __init__(self):
        self.events = deque(maxlen=HISTORY_LIMIT)
        self.watches = {}
        self.issues = {}
        self.sequence = 0
        self.seen = 0

    def record(self, uid, kind, now, when, notify=False):
        self.sequence += 1
        event = Event(self.sequence, uid, kind, now, when, notify)
        self.events.appendleft(event)
        return event

    def observe(self, state, now, when, moved=False):
        uid = state.d.uid
        if uid not in self.watches:
            self.watches[uid] = Watch()
        changes = []

        def report(kind, notify=False):
            changes.append(self.record(uid, kind, now, when, notify))

        problems = self.watches[uid].observe(state, now, moved, report)
        if problems:
            self.issues[uid] = problems
        else:
            self.issues.pop(uid, None)
        return changes

    def count(self):
        return sum(1 for event in self.events if event.notify and event.seq > self.seen)

    def acknowledge(self):
        self.seen = self.sequence

    def clear(self):
        self.events.clear()
        self.acknowledge()

    def forget(self, uid):
        self.watches.pop(uid, None)
        self.issues.pop(uid, None)
        self.events = deque((e for e in self.events if e.uid != uid), maxlen=HISTORY_LIMIT)

    def new_angle(self, uid):
        if uid in self.watches:
            watch = self.watches[uid]
            watch.camera = Signal()
            watch.fixed = False
            watch.watched_since = None
