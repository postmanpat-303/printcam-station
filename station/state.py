"""Latest display state for a single printer. No Qt or network work."""

import time
from dataclasses import dataclass, field

from .devices import Device
from .monitor import Picture
from .telemetry import Job


@dataclass
class State:
    d: Device
    picture: Picture | None = None
    job: Job | None = None
    updated: float = 0
    status_error: str = ""
    camera_error: str = ""
    locked: str = ""
    started: float = field(default_factory=time.monotonic)
    angles: tuple[tuple[str, str], ...] = ()
    active_slot: str = ""
    camera_retry: float = 0
    status_retry: float = 0
    camera_failures: int = 0
    status_failures: int = 0
    print_generation: int = 0

    def update(self, events):
        if current := events.get("job"):
            previous = self.job
            if (
                not previous
                or previous.server_file != current.server_file
                or (
                    previous.elapsed is not None
                    and current.elapsed is not None
                    and previous.elapsed > current.elapsed + 5
                )
            ):
                self.print_generation += 1
        for k in (
            "picture",
            "job",
            "updated",
            "status_error",
            "camera_error",
            "locked",
            "angles",
            "active_slot",
            "camera_retry",
            "status_retry",
            "camera_failures",
            "status_failures",
        ):
            if k in events:
                setattr(self, k, events[k])

    def recent_job(self, now):
        limit = 35 if self.d.adapter.startswith("bambu") else 24
        return self.job if self.job and not self.status_error and now - self.updated < limit else None

    def health(self, now):
        if self.picture:
            return "Stale" if self.camera_error else self.picture.health(now)
        return ""
