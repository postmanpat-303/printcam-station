"""Human-readable connection checks and explicitly redacted diagnostic summaries."""

import math
import sys
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import urlsplit

from . import __version__
from .catalog import ADAPTERS, PROFILES
from .devices import expected_reports, expected_video


def duration(seconds):
    if seconds is None:
        return "—"
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60:02}s"
    return f"{seconds // 3600}h {seconds // 60 % 60:02}m"


def eta(job, now, clock, updated):
    if not job or job.state != "Printing" or not job.remaining:
        return ""
    left = job.remaining - max(0, now - updated)
    if left <= 0:
        return ""
    finish = clock + timedelta(seconds=left)
    delta = (finish.date() - clock.date()).days
    return finish.strftime("%H:%M" if delta == 0 else "Tomorrow %H:%M" if delta == 1 else "%d %b %H:%M")


def temp(actual, target=None):
    if actual is None:
        return "—"
    desired = f" / {target:g}" if target else ""
    return f"{actual:g}{desired} °C"


def retry(state, now, channel):
    due = getattr(state, channel + "_retry")
    count = getattr(state, channel + "_failures")
    if due > now:
        return f"Retry in {math.ceil(due - now)}s"
    return "Reconnecting" if count else ""


@dataclass(frozen=True)
class Channel:
    status: str
    caption: str
    tone: str = "muted"


def checks(state, now):
    """Describe each independent channel without inferring the health of its neighbour."""
    d = state.d
    if d.adapter == "mirror":
        return Channel("Slicer window", "Check the live view in your slicer"), Channel(
            "View only", "No data stream"
        )
    if d.adapter == "identify":
        waiting = Channel("Not set up", "Choose a connection", "warn")
        return waiting, waiting
    job = state.recent_job(now)
    picture = state.picture
    health = state.health(now)
    age = duration(now - picture.received) + " ago" if picture else "No image yet"
    last = duration(now - state.updated) + " ago" if state.job else "No report yet"
    v_retry, s_retry = (retry(state, now, k) for k in ("camera", "status"))
    startup = now - state.started < 16
    if not expected_video(d):
        video = Channel(
            "Off" if not d.video else "No feed",
            "Video disabled" if not d.video else "Add a camera URL for video",
        )
    elif health == "Current":
        video = Channel("Live", f"Last image {age}", "good")
    elif health == "Unchanged":
        video = Channel("Unchanged", "Same image for " + duration(now - picture.changed), "warn")
    elif state.locked and not d.camera:
        video = Channel("Check setup", "Waiting for access", "warn")
    elif picture:
        video = Channel("Stale", f"{age}" + (f"  ·  {v_retry}" if v_retry else ""), "warn")
    elif not state.camera_error and startup:
        video = Channel("Connecting", "Waiting for first image")
    else:
        video = Channel("Unavailable", v_retry or "Check camera access", "warn")
    if not expected_reports(d):
        status = Channel("No reports", "Camera only" if d.adapter == "camera" else "Set up print status")
    elif state.locked:
        status = Channel("Check setup", "Waiting for access", "warn")
    elif job:
        status = Channel("Receiving", f"Last report {last}", "good")
    elif startup and not state.status_error and not state.job:
        status = Channel("Connecting", "Waiting for first report")
    else:
        status = Channel("Unavailable", f"{last}" + (f"  ·  {s_retry}" if s_retry else ""), "warn")
    return video, status


def advice(state, now, moved=False):
    """Suggest the smallest useful next action using local observations."""
    d = state.d
    if moved:
        return "Review the new network address in Settings before reconnecting."
    if d.adapter == "mirror":
        return "Select your printer in the slicer, keep that window open and start its live view. A window crop cannot verify progress or send job alerts."
    if d.adapter == "identify":
        return "Choose the service running on your printer or print server. An external camera also works on its own."
    if state.locked:
        if d.adapter == "prusa":
            return "Choose your PrusaLink login method in Settings. Use the local username and password for HTTP Digest, or select API key if already configured."
        if d.adapter.startswith("bambu"):
            return "Check the printer address and LAN access code in Settings. A working Studio window is another option on Windows."
        return "Review the address and access permissions in Settings. Use a read-only key if the print service offers one."
    if d.camera_slot and state.camera_error:
        return (
            "Your saved camera is unavailable. Use Camera angle to try another view or switch to Automatic."
        )
    if state.health(now) == "Unchanged":
        return "The camera is sending identical frames. A stationary scene can look like this. Check the image before relying on it."
    video, status = checks(state, now)
    if video.status in ("Unavailable", "Stale") and status.status == "Unavailable":
        return "Both feeds are unavailable. Check that the printer is powered on and reachable at its saved address."
    if status.status == "Unavailable":
        if d.adapter == "marlin":
            return (
                "Check that the bridge sends plain text reports. PrintCam only listens and sends no G-code."
            )
        if d.adapter in {"moon", "octo", "qidi", "snap"}:
            return "Check the print server address, port and path. If access is restricted, review the API key in Settings."
        if d.adapter == "kobra":
            return "Direct access requires Anycubic LAN mode. For the default cloud setup on Windows, select Slicer window."
        return "Check local status permissions and confirm the printer service in Settings."
    if video.status in ("Unavailable", "Stale"):
        if d.camera:
            return "Check the separate camera URL and local video permissions. The app never sends printer credentials to this camera."
        if d.adapter in {"moon", "qidi", "octo"}:
            return "Check the print server’s webcam list or add a separate camera URL. Protected or external feeds need individual setup."
        return "Check video access on the printer. For a separate local camera, add its URL in Settings."
    if state.recent_job(now) and state.job.state in ("Disconnected", "Offline"):
        return "The print server is responding but reports an offline printer. Check the connection between them."
    if video.status == "No feed":
        return (
            "This service provides print reports. Add a separate network camera in Settings to see video."
        )
    return ""


def sanitized_report(state, now):
    """Use a fixed allowlist. Never serialize any of the device or report objects."""
    d = state.d
    camera, status = checks(state, now)
    service = ADAPTERS.get(d.adapter)
    source = (
        "off"
        if not expected_video(d)
        else "manual"
        if d.camera
        else "selected"
        if d.camera_slot
        else "automatic"
    )
    if d.adapter == "mirror":
        source = "slicer"
    elif d.camera and urlsplit(d.camera).scheme == "rtsp":
        source = "local RTSP"
    platform = {"win32": "Windows", "linux": "Linux", "darwin": "macOS"}.get(sys.platform, "other")
    lines = [
        f"PrintCam Station {__version__} / {platform}",
        f"Profile  {d.model if d.model in PROFILES else 'Other'}",
        f"Service  {service.label if service else 'Other'}",
        "Setup  " + ("discovered" if d.automatic else "manual") + (", path prefix" if d.prefix else ""),
        f"Camera  {camera.status} ({source})",
        f"Reported camera choices  {len(state.angles)}",
        f"Print status  {status.status}",
        *(
            ["PrusaLink login  " + ("HTTP Digest" if d.prusa_user else "API key")]
            if d.adapter == "prusa" and d.confirmed
            else []
        ),
        "Access review  " + ("required" if state.locked else "none indicated"),
        f"Consecutive retries  video {state.camera_failures}, status {state.status_failures}",
    ]
    return "\n".join(lines)
