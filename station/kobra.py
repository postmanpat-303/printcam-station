"""Anycubic LAN via the optional printer's supported local mode. No cloud requests."""

import asyncio
from contextlib import closing, suppress
from dataclasses import replace
from urllib.parse import urlsplit

from .telemetry import job, number
from .transport import MAX_PIXELS, AccessRequired, Local, Unsupported, to_jpeg


def allowed(url, host):
    try:
        p = urlsplit(url)
        return (
            p.scheme in ("http", "https")
            and p.hostname == host
            and p.username is None
            and not p.fragment
            and p.port != 0
            and len(url) < 1024
            and "\\" not in url
            and all(ord(ch) > 32 for ch in url)
        )
    except (ValueError, TypeError):
        return False


def snapshot(state):
    j = state.job
    temps = state.temperatures
    label = state.status.value
    result = job(
        label,
        j.progress if j else None,
        j.filename if j else "",
        temps.nozzle,
        temps.bed,
        number(j.remain_time, 60) if j else None,
        j.current_layer if j else None,
        j.total_layers if j else None,
    )
    return replace(
        result,
        nozzle_target=number(getattr(temps, "nozzle_target", None), ceiling=1000),
        bed_target=number(getattr(temps, "bed_target", None), ceiling=600),
        elapsed=number(getattr(j, "print_time", None), 60, 31_536_000)
        if result.state in ("Printing", "Paused")
        else None,
        fan=number(getattr(getattr(state, "fans", None), "fan_speed_pct", None), ceiling=100),
    )


async def start(worker):
    import aiohttp
    from anycubic_lan import AnycubicLanClient, LanModeDisabledError, UnsupportedPrinterError, handshake

    d = worker.d

    async def restrict(session, trace, params):
        if not allowed(str(params.url), d.ip):
            raise ValueError()

    async def deny(*args):
        raise ValueError()

    hook = aiohttp.TraceConfig()
    hook.on_request_start.append(restrict)
    hook.on_request_redirect.append(deny)
    try:
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=7), trace_configs=[hook], trust_env=False
        ) as session:
            info = await handshake(session, d.ip)
    except LanModeDisabledError:
        raise AccessRequired("LAN mode is unavailable. Use another camera source.") from None
    except UnsupportedPrinterError:
        raise AccessRequired("Check this printer model and firmware.") from None
    if info.host != d.ip or str(info.discovery.model_id) not in d.profile.codes:
        raise AccessRequired("The printer model does not match this address.")

    def changed(state):
        worker.job(snapshot(state))
        worker.set_stream(
            state.camera_url if state.camera_url and allowed(state.camera_url, d.ip) else None
        )

    client = AnycubicLanClient(info)
    client.add_state_listener(changed)
    try:
        await asyncio.wait_for(client.connect(), 10)
        while client.is_connected and not worker.done.is_set():
            await asyncio.wait_for(client.query_all(), 6)
            for _ in range(20):
                if worker.done.is_set():
                    break
                await asyncio.sleep(0.5)
    finally:
        with suppress(Exception):
            await asyncio.wait_for(client.disconnect(), 3)


def video(worker):
    import av

    d = worker.d
    v = worker.url_version
    url = worker.stream
    if not url or not allowed(url, d.ip):
        raise Unsupported("No local camera stream advertised.")
    with closing(Local(d)) as api, api.open(url) as r:
        # Give the decoder bytes, never a printer-supplied URL.
        with av.open(r.raw, mode="r", format="flv", options={"protocol_whitelist": "pipe"}) as capture:
            last = 0
            for frame in capture.decode(video=0):
                if worker.done.is_set() or v != worker.url_version:
                    break
                if frame.width * frame.height > MAX_PIXELS:
                    raise ValueError()
                if worker.now() - last > 0.4:
                    last = worker.now()
                    worker.frame(to_jpeg(frame.to_image(), d.rotate, d.flip), converted=True)
