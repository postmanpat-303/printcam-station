"""Opt-in local snapshots and time-lapses sourced only from the displayed camera frames.

This module has no network client. Its writer owns an exclusive output file and
a short queue, and never needs to hold a full print's worth of frames in RAM.
"""

import io
import os
import queue
import shutil
import threading
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction
from pathlib import Path

from PIL import Image, ImageOps

from .activity import ACTIVE
from .devices import expected_video

MIN_FREE = 128 * 1024 * 1024
NO_SIGNAL = 10 * 60
# OctoPrint and some bare firmware bridges go straight back to Idle.
# Only count this transition after we saw an active job in this recording.
FINAL = {"Complete", "Cancelled", "Stopped", "Error", "Idle"}


@dataclass(frozen=True)
class Plan:
    interval: int = 10  # zero means one frame per reported layer
    fps: int = 24
    hours: int = 12
    stop_on_end: bool = True

    def __post_init__(self):
        if (
            self.interval not in (0, 1, 2, 5, 10, 15, 30, 60)
            or self.fps not in (12, 24, 30)
            or self.hours not in (1, 2, 4, 8, 12, 24, 48)
        ):
            raise ValueError("Check capture settings.")

    def description(self):
        if not self.interval:
            return f"{self.fps} captured layers make one second of video."
        seconds = round(3600 / self.interval / self.fps, 1)
        return f"One hour makes about {seconds:g} seconds of video at {self.fps} fps."


@dataclass(frozen=True)
class Result:
    path: Path | None
    frames: int
    message: str
    error: bool = False


def fresh(state, now):
    return bool(expected_video(state.d) and state.picture and state.health(now) == "Current")


def can_layer(state, now):
    job = state.recent_job(now)
    return bool(job and job.state in ACTIVE and job.layer is not None)


@contextmanager
def output(folder, number, suffix):
    """Use a unique, local filename. Never replace a user's previous recording."""
    folder = Path(folder)
    if not folder.is_dir() or suffix not in (".jpg", ".mp4"):
        raise ValueError("Choose a folder for captures.")
    label = "Wall" if number is None else f"{number:02}"
    stem = f"PrintCam-{label}-{datetime.now():%Y%m%d-%H%M%S}"
    for i in range(1000):
        name = stem + (f"-{i + 1}" if i else "") + suffix
        target = folder / name
        try:
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        except FileExistsError:
            continue
        identity = None
        try:
            with os.fdopen(fd, "wb") as file:
                identity = os.fstat(file.fileno())
                yield file, target
                file.flush()
                os.fsync(file.fileno())
        except Exception:
            # Remove only a truly empty file created by this request. A
            # partially muxed recording may still contain useful fragments.
            with suppress(OSError):
                stored = target.stat()
                if identity is not None and not stored.st_size and os.path.samestat(identity, stored):
                    target.unlink()
            raise
        return
    raise FileExistsError("Choose a different capture folder.")


def snapshot(jpeg, folder, number):
    """The camera pipeline has already removed source metadata and applied orientation."""
    if not jpeg or not jpeg.startswith(b"\xff\xd8"):
        raise ValueError("No current JPEG image.")
    with output(folder, number, ".jpg") as (file, path):
        file.write(jpeg)
    return path


class Movie:
    def __init__(self, file, fps):
        import av

        self.fps = fps
        self.stream = None
        self.count = 0
        self.container = av.open(
            file,
            mode="w",
            format="mp4",
            options={
                "movflags": "frag_keyframe+empty_moov+default_base_moof",
                "flush_packets": "1",
            },
        )

    def configure(self, size):
        import av

        codec = "libx264" if "libx264" in av.codecs_available else "mpeg4"
        stream = self.container.add_stream(codec, rate=self.fps)
        codec_options = stream.cctx
        codec_options.width, codec_options.height = (max(16, n + n % 2) for n in size)
        codec_options.pix_fmt = "yuv420p"
        codec_options.thread_count = 1
        codec_options.gop_size = self.fps
        codec_options.max_b_frames = 0
        if codec == "libx264":
            codec_options.options = {"preset": "veryfast", "crf": "22", "tune": "zerolatency"}
        else:
            codec_options.bit_rate = 2_000_000
        self.stream = stream

    def append(self, jpeg):
        import av

        with Image.open(io.BytesIO(jpeg), formats=("JPEG",)) as image:
            if max(image.size) > 1280 or image.width * image.height > 1280 * 800:
                raise ValueError("Unsupported recording size.")
            image = image.convert("RGB")
            if self.stream is None:
                self.configure(image.size)
            size = self.stream.cctx.width, self.stream.cctx.height
            if image.size != size:
                image = ImageOps.pad(image, size, method=Image.Resampling.LANCZOS, color=(6, 8, 12))
            frame = av.VideoFrame.from_image(image)
        frame.pts = self.count
        frame.time_base = Fraction(1, self.fps)
        for packet in self.stream.encode(frame):
            self.container.mux(packet)
        self.count += 1

    def close(self):
        try:
            if self.stream is not None:
                for packet in self.stream.encode(None):
                    self.container.mux(packet)
        finally:
            self.container.close()


class Recorder:
    """Sampling runs on the GUI clock. A single worker owns the encoder and disk I/O."""

    def __init__(self, folder, number, plan):
        self.plan = plan
        self.folder = Path(folder)
        self.number = number
        self.pending = queue.Queue(maxsize=3)
        self.stopping = threading.Event()
        self.done = threading.Event()
        self.result = None
        self.frames = 0
        self.skipped = 0
        self.reason = "Stopped"
        self.path = None
        self.started = None
        self.last_good = None
        self.last_changed = None
        self.next = 0
        self.layer = None
        self.angle = None
        self.printing = False
        self.thread = threading.Thread(name="PrintCam MP4", target=self.write, daemon=True)

    def start(self, state, now):
        if self.started is not None or not fresh(state, now):
            raise ValueError("Wait for a live image to start.")
        if self.plan.interval == 0 and not can_layer(state, now):
            raise ValueError("Start a print with live layer numbers first.")
        self.started = self.last_good = now
        self.angle = state.active_slot
        self.sample(state, now)
        self.thread.start()

    def finish(self, reason="Stopped"):
        if not self.stopping.is_set():
            self.reason = reason
            self.stopping.set()

    def sample(self, state, now):
        if self.stopping.is_set() or self.done.is_set() or self.started is None:
            return
        if now - self.started >= 3600 * self.plan.hours:
            self.finish("Time limit reached")
            return
        if fresh(state, now) and self.angle != state.active_slot:
            self.finish("Camera changed")
            return
        job = state.recent_job(now)
        if job and job.state in ACTIVE:
            self.printing = True
        ended = bool(self.plan.stop_on_end and self.printing and job and job.state in FINAL)
        current = fresh(state, now)
        if current:
            self.last_good = now
        elif now - self.last_good >= NO_SIGNAL:
            self.finish("No fresh image for ten minutes")
            return
        # A dropped signal, repeated frame or missing layer must never be
        # replaced with a previous image carrying a newer timestamp.
        layer = job.layer if job and job.state in ACTIVE else None
        due = now >= self.next if self.plan.interval else layer is not None and layer != self.layer
        if current and (due or ended) and state.picture.changed != self.last_changed:
            try:
                self.pending.put_nowait(state.picture.jpeg)
            except queue.Full:
                self.skipped += 1
            else:
                self.layer = layer
                self.last_changed = state.picture.changed
                if self.plan.interval:
                    self.next = self.started + self.plan.interval * (
                        1 + int((now - self.started) / self.plan.interval)
                    )
        if ended:
            self.finish("Print ended")

    def write(self):
        try:
            if shutil.disk_usage(self.folder).free < MIN_FREE:
                self.result = Result(None, 0, "Low disk space. Choose a folder with more free space.", True)
                return
            with output(self.folder, self.number, ".mp4") as (file, path):
                self.path = path
                movie = Movie(file, self.plan.fps)
                try:
                    while True:
                        try:
                            image = self.pending.get(timeout=0.18)
                        except queue.Empty:
                            if self.stopping.is_set() and self.pending.empty():
                                break
                            continue
                        movie.append(image)
                        self.frames = movie.count
                        if self.frames % 12 == 0 and shutil.disk_usage(self.folder).free < MIN_FREE:
                            self.finish("Low disk space")
                            break
                        if self.stopping.is_set() and self.pending.empty():
                            break
                finally:
                    movie.close()
            self.result = Result(path, self.frames, self.reason)
        except Exception:
            self.result = Result(
                self.path,
                self.frames,
                "Could not finish the MP4. Check folder access, disk space and video support.",
                True,
            )
        finally:
            self.done.set()
