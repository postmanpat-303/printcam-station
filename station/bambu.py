"""Bambu LAN using the owner's code and trust on first use at a confirmed address."""

import hashlib
import json
import re
import socket
import ssl
import struct

from .telemetry import bambu
from .transport import MAX_JPEG, MAX_JSON, AccessRequired


def identity(host, port, pin):
    from cryptography import x509
    from cryptography.x509.oid import NameOID

    # Public certificate only. Do not send username or code on this connection.
    probe = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    probe.check_hostname = False
    probe.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, port), timeout=4) as tcp:
        with probe.wrap_socket(tcp, server_hostname=host) as s:
            der = s.getpeercert(binary_form=True)
    fp = hashlib.sha256(der).hexdigest()
    if pin and pin != fp:
        raise AccessRequired("Certificate changed. Verify the printer before reconnecting.")
    names = x509.load_der_x509_certificate(der).subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    if not names or not re.fullmatch(r"[a-zA-Z0-9]{15}", names[0].value):
        raise AccessRequired("Printer identity could not be verified.")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.load_verify_locations(cadata=ssl.DER_cert_to_PEM_cert(der))
    context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    return names[0].value, fp, context


class Reports:
    """A temperature delta cannot renew an old progress report."""

    fields = (
        "mc_percent",
        "subtask_name",
        "gcode_file",
        "mc_remaining_time",
        "layer_num",
        "total_layer_num",
    )

    def __init__(self, now):
        self.data = {}
        self.last = now
        self.last_request = now

    def accept(self, p, now):
        previous = self.data
        # A file change may be announced before the next status packet.
        # Don't label the incoming job with the last one's finish state.
        state = p.get("gcode_state")
        if not isinstance(state, str) or not state.strip():
            state = None
        changed = any(
            p.get(k) and p[k] != previous.get(k) and k in previous for k in ("subtask_name", "gcode_file")
        )
        terminal = previous.get("gcode_state") in ("IDLE", "FINISH", "FAILED")
        if changed and terminal and not state:
            previous.pop("gcode_state", None)
        if changed or (terminal and state in ("PREPARE", "RUNNING")) or state == "IDLE":
            for key in self.fields:
                previous.pop(key, None)
        if state:
            previous["gcode_state"] = state[:48]
        previous.update(
            {
                k: p[k][:512] if isinstance(p[k], str) else p[k]
                for k in (
                    "nozzle_temper",
                    "bed_temper",
                    "nozzle_target_temper",
                    "bed_target_temper",
                    *self.fields,
                )
                if k in p and (p[k] is None or type(p[k]) in (str, float, int))
            }
        )
        if "gcode_state" in previous and (
            state or any(k in p for k in ("mc_percent", "mc_remaining_time", "layer_num"))
        ):
            report = bambu(previous)
            self.last = now
            return report

    def refresh_due(self, now):
        if now - self.last >= 25 and now - self.last_request >= 25:
            self.last_request = now
            return True
        return False


def start(worker):
    import paho.mqtt.client as mqtt

    d = worker.d
    serial, fp, context = identity(d.ip, d.port, worker.fingerprint)
    worker.fingerprint = fp
    worker.post(pin=fp)
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, reconnect_on_failure=False)
    client.username_pw_set("bblp", worker.key)
    client.tls_set_context(context)
    # Certificate CNs are serial numbers. The trust store contains only the pinned leaf.
    client.tls_insecure_set(True)
    client.connect_timeout = 5
    failed = False
    reports = Reports(worker.now())

    def request_status():
        client.publish(
            f"device/{serial}/request", json.dumps({"pushing": {"sequence_id": "0", "command": "pushall"}})
        )

    def connect(client, userdata, flags, reason, properties):
        nonlocal failed
        if reason.is_failure:
            failed = True
            return
        if hashlib.sha256(client.socket().getpeercert(binary_form=True)).hexdigest() != fp:
            failed = True
            return
        client.subscribe(f"device/{serial}/report")
        request_status()
        worker.context = context
        worker.bambu_ready.set()

    def received(client, userdata, msg):
        if len(msg.payload) > MAX_JSON:
            return
        try:
            p = json.loads(msg.payload).get("print", {})
            if not isinstance(p, dict) or not p:
                return
            result = reports.accept(p, worker.now())
            if result is not None:
                worker.job(result)
        except (ValueError, TypeError, AttributeError, RecursionError):
            return

    client.on_connect = connect
    client.on_message = received
    try:
        client.connect(d.ip, d.port, 45)
        while not worker.done.is_set():
            rc = client.loop(timeout=1)
            if failed:
                raise AccessRequired("Check the LAN access code and printer address.")
            now = worker.now()
            if rc != mqtt.MQTT_ERR_SUCCESS or now - reports.last > 65:
                raise ConnectionError()
            if worker.bambu_ready.is_set() and reports.refresh_due(now):
                request_status()
    except ssl.SSLCertVerificationError:
        raise AccessRequired("Printer certificate check failed.") from None
    finally:
        client.disconnect()


def camera(worker):
    d = worker.d
    if not worker.bambu_ready.is_set() or not worker.context:
        return
    port = 6000 if d.adapter == "bambu-jpeg" else 322
    try:
        with socket.create_connection((d.ip, port), 5) as conn:
            with worker.context.wrap_socket(conn, server_hostname=d.ip) as cam:
                cam.settimeout(13)
                if hashlib.sha256(cam.getpeercert(binary_form=True)).hexdigest() != worker.fingerprint:
                    raise AccessRequired("Camera certificate differs from this printer.")
                if not worker.bambu_ready.is_set():
                    return
                if port == 6000:
                    read_stills(cam, worker)
                else:
                    from .rtsp import stream

                    stream(cam, worker)
    except ssl.SSLCertVerificationError:
        raise AccessRequired("Camera certificate check failed. Review LAN live view.") from None


def read_stills(cam, worker):
    cam.sendall(struct.pack("<IIII32s32s", 64, 12288, 0, 0, b"bblp", worker.key.encode("ascii")))
    with cam.makefile("rb") as f:
        while worker.bambu_ready.is_set() and not worker.done.is_set():
            header = f.read(16)
            if len(header) != 16:
                raise ConnectionError()
            size = struct.unpack_from("<I", header)[0]
            if not 0 < size <= MAX_JPEG:
                raise ValueError()
            worker.frame(f.read(size))
