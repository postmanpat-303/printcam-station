"""Opt-in desktop notices. In-app activity is always local and independent of these preferences."""

from dataclasses import dataclass

# Only controlled strings reach the desktop. Filenames, device labels, print
# server messages, network addresses, thumbnails and access codes stay out.
CATEGORIES = {
    "complete": "finish",
    "paused": "attention",
    "error": "attention",
    "attention": "attention",
    "cancelled": "attention",
    "camera_lost": "connection",
    "status_lost": "connection",
    "unchanged": "connection",
}
SUBJECTS = {
    "complete": "Print complete",
    "paused": "Print paused",
    "error": "Printer reported an error",
    "attention": "Printer requests attention",
    "cancelled": "Print cancelled",
    "camera_lost": "Camera stopped updating",
    "status_lost": "Print status unavailable",
    "unchanged": "Camera image unchanged during a print",
}


@dataclass(frozen=True)
class AlertOptions:
    enabled: bool = False
    finish: bool = True
    attention: bool = True
    connection: bool = False
    quiet: bool = False
    start: int = 22 * 60
    end: int = 7 * 60

    @classmethod
    def load(cls, values):
        """Malformed preferences fail closed without losing the wall."""
        if not isinstance(values, dict):
            return cls()
        opts = cls()
        parsed = {}
        for key in ("enabled", "finish", "attention", "connection", "quiet"):
            value = values.get(key, getattr(opts, key))
            if type(value) is not bool:
                return cls()
            parsed[key] = value
        for key in ("start", "end"):
            value = values.get(key, getattr(opts, key))
            if type(value) is not int or not 0 <= value < 1440 or value % 15:
                return cls()
            parsed[key] = value
        return cls(**parsed)

    def is_quiet(self, wall_time):
        if not self.quiet:
            return False
        minute = wall_time.hour * 60 + wall_time.minute
        if self.start < self.end:
            return self.start <= minute < self.end
        return minute >= self.start or minute < self.end

    def allows(self, kind, wall_time):
        return (
            self.enabled and getattr(self, CATEGORIES.get(kind, ""), False) and not self.is_quiet(wall_time)
        )


class Notices:
    """Group brief outages. A flapping connection cannot monopolise the desktop."""

    def __init__(self):
        self.queue = {}
        self.sent = {}
        self.due = None
        self.last = None

    def add(self, event, options):
        if event.notify and options.allows(event.kind, event.when):
            key = event.uid, event.kind
            before = self.sent.get(key)
            if before is not None and event.at - before < (
                300 if CATEGORIES[event.kind] == "connection" else 30
            ):
                return
            self.queue[key] = event
            if self.due is None:
                self.due = max(event.at + 1.5, self.last + 7 if self.last is not None else 0)

    def remove(self, uid):
        for store in (self.queue, self.sent):
            for key in tuple(store):
                if key[0] == uid:
                    del store[key]
        if not self.queue:
            self.due = None

    def take(self, now, clock, options, numbers, issues):
        if self.due is None or now < self.due:
            return None
        self.due = None
        events = []
        for (uid, kind), event in self.queue.items():
            # Never deliver stale or resolved warnings after sleep or quiet hours.
            if uid not in numbers or now - event.at > 45 or not options.allows(kind, clock):
                continue
            if kind not in ("complete", "cancelled") and kind not in issues.get(uid, ()):
                continue
            events.append(event)
            self.sent[uid, kind] = now
        self.queue.clear()
        if not events:
            return None
        self.last = now
        if len(events) == 1:
            event = events[0]
            text = f"Printer {numbers[event.uid]:02}  ·  {SUBJECTS[event.kind]}"
        else:
            count = len({e.uid for e in events})
            text = f"{len(events)} updates for {count} printer" + ("s" if count != 1 else "")
        return text + ". Open Activity for details."
