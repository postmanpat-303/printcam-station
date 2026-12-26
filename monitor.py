from contextlib import closing
import sys, os, io, threading, time, base64, json, re, socket, ssl, struct, asyncio
from pathlib import Path
from urllib.parse import urlsplit, quote

from PIL import Image

cfg = json.loads(sys.stdin.readline())
ip = cfg["ip"]
model = cfg["kind"]
lock = threading.Lock()


def send(**kw):
    with lock:
        print(json.dumps(kw), flush=True)


def frame(b):
    im = Image.open(io.BytesIO(b))
    if im.width * im.height > 12000000:
        return
    im.thumbnail((1000, 600))
    out = io.BytesIO()
    im.convert("RGB").save(out, "JPEG", quality=84)
    send(image=base64.b64encode(out.getvalue()).decode())


def run(fn):
    threading.Thread(target=fn, daemon=True).start()


def snapshot():
    import requests, websocket

    s = requests.Session()
    s.trust_env = False
    wake = 0
    prev = None
    root = "http://" + ip
    while True:
        try:
            if time.monotonic() > wake:
                wake = time.monotonic() + 9
                try:
                    with closing(
                        websocket.create_connection(
                            "ws://" + ip + "/websocket", timeout=2, http_no_proxy=[ip]
                        )
                    ) as w:
                        w.send(
                            json.dumps(
                                dict(
                                    id=1,
                                    jsonrpc="2.0",
                                    method="camera.start_monitor",
                                    params={"domain": "lan", "interval": 0},
                                )
                            )
                        )
                        w.recv()
                except Exception:
                    pass
            r = s.get(
                root + "/server/files/camera/monitor.jpg",
                timeout=3,
                allow_redirects=False,
            )
            if r.ok and r.content != prev:
                frame(r.content)
                prev = r.content
        except Exception:
            send(camera="Camera unavailable")
        time.sleep(1)


def snap():
    import requests

    s = requests.Session()
    s.trust_env = False
    run(snapshot)
    while True:
        try:
            d = s.get(
                "http://"
                + ip
                + "/printer/objects/query?print_stats&virtual_sdcard&display_status",
                timeout=3,
                allow_redirects=False,
            ).json()["result"]["status"]
            p = d["print_stats"]
            v = d["virtual_sdcard"]["progress"]
            send(job=p.get("filename", ""), state=p["state"], pct=round(v * 100, 1))
        except Exception:
            send(state="Waiting for printer", job="", pct=-1)
        time.sleep(3)


def video(url):
    os.environ["OPENCV_LOG_LEVEL"] = "SILENT"
    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = (
        "rtsp_transport;tcp|protocol_whitelist;http,https,tcp,tls,rtsp,rtp,udp"
    )
    import cv2

    while True:
        cap = cv2.VideoCapture(
            url,
            cv2.CAP_FFMPEG,
            [
                cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,
                5000,
                cv2.CAP_PROP_READ_TIMEOUT_MSEC,
                7000,
            ],
        )
        last = 0
        while cap.isOpened():
            ok, img = cap.read()
            if not ok:
                break
            if time.monotonic() - last > 0.6:
                last = time.monotonic()
                frame(cv2.imencode(".jpg", img)[1].tobytes())
        cap.release()
        send(camera="Waiting for video")
        time.sleep(12)


async def kobra():
    import aiohttp
    from anycubic_lan import AnycubicLanClient, handshake

    started = False

    def changed(d):
        nonlocal started
        j = d.job
        send(
            job=(j.filename or "") if j else "",
            state=(j.state if j else None) or d.printer_state or "Connected",
            pct=j.progress if j and j.progress is not None else -1,
        )
        if d.camera_url and not started:
            u = urlsplit(d.camera_url)
            if u.hostname == ip and u.scheme in ("http", "https", "rtsp"):
                started = True
                run(lambda: video(d.camera_url))

    while True:
        c = None
        try:
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=6)
            ) as s:
                info = await handshake(s, ip)
            c = AnycubicLanClient(info)
            c.add_state_listener(changed)
            await c.connect()
            while c.is_connected:
                await asyncio.sleep(10)
                await c.query_all()
        except Exception:
            send(state="Check LAN mode and IP", pct=-1, job="")
        finally:
            if c:
                try:
                    await c.disconnect()
                except Exception:
                    pass
        await asyncio.sleep(15)


def bambu():
    import paho.mqtt.client as mqtt
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    import hashlib

    # Trust on first use at the local address selected by the owner.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with ctx.wrap_socket(
        socket.create_connection((ip, 8883), 5), server_hostname=ip
    ) as conn:
        der = conn.getpeercert(True)
    serial = (
        x509.load_der_x509_certificate(der)
        .subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0]
        .value
    )
    if not re.fullmatch("[A-Za-z0-9]{15}", serial):
        raise ValueError()
    pins = Path(os.environ["LOCALAPPDATA"]) / "PrintCamStation" / ("pin-" + ip)
    fp = hashlib.sha256(der).hexdigest()
    if pins.exists() and pins.read_text() != fp:
        send(state="Certificate changed", pct=-1)
        return
    pins.write_text(fp)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.load_verify_locations(cadata=ssl.DER_cert_to_PEM_cert(der))
    ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    code = cfg["code"]

    def mini():
        while True:
            try:
                with ctx.wrap_socket(
                    socket.create_connection((ip, 6000), 5), server_hostname=ip
                ) as cam:
                    cam.settimeout(15)
                    cam.sendall(
                        struct.pack(
                            "<IIII32s32s", 64, 12288, 0, 0, b"bblp", code.encode()
                        )
                    )
                    with cam.makefile("rb") as f:
                        while True:
                            n = struct.unpack("<I", f.read(16)[:4])[0]
                            if not 0 < n < 4000000:
                                break
                            frame(f.read(n))
            except Exception:
                send(camera="Check camera access")
            time.sleep(18)

    data = {}

    def receive(client, userdata, msg):
        p = json.loads(msg.payload).get("print", {})
        data.update(p)
        if "gcode_state" in data:
            send(
                state=data["gcode_state"],
                pct=data.get("mc_percent", -1),
                job=data.get("subtask_name", ""),
            )

    def connect(client, userdata, flags, reason, props):
        if reason.is_failure:
            send(state="Check LAN access code", pct=-1)
            client.disconnect()
            return
        client.subscribe("device/" + serial + "/report")
        client.publish(
            "device/" + serial + "/request",
            json.dumps({"pushing": {"sequence_id": "0", "command": "pushall"}}),
        )

    m = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    m.username_pw_set("bblp", code)
    m.tls_set_context(ctx)
    m.tls_insecure_set(True)  # match pinned certificate, no DNS name on LAN
    m.on_connect = connect
    m.on_message = receive
    m.connect(ip, 8883, 45)
    if model == "A1 mini":
        run(mini)
    else:
        run(
            lambda: video(
                "rtsps://bblp:"
                + quote(code, safe="")
                + "@"
                + ip
                + ":322/streaming/live/1"
            )
        )
    m.loop_forever()


if __name__ == "__main__":
    run(lambda: (sys.stdin.read(), os._exit(0)))
    try:
        if model == "Snapmaker":
            snap()
        elif model == "Kobra X":
            asyncio.run(kobra())
        else:
            bambu()
    except Exception:
        send(state="Check connection", pct=-1)
