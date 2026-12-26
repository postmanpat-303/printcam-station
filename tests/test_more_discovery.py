"""Synthetic printer announcements and review UI. No actual multicast or printer access."""

import os
import struct
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from zeroconf import DNSIncoming, DNSOutgoing, DNSPointer

from station import discovery as dc
from station import telemetry as tm
from station.app import Main, application
from station.devices import Device, Wall, expected_reports, expected_video
from station.dialogs import Edit
from station.settings import Store
from station.state import State

IP = "192.168.3.15"
NEXT = "192.168.3.16"
ID = "MOCKFF000000300"
TYPE = "_Creality-DCBBAA88776601._udp.local."


def flash(pid=0x24, *, vid=0x2B71, family=0x5A02, port=8898, serial=ID):
    result = bytearray(276)
    result[:6] = b"RENAME"
    struct.pack_into("!6H", result, 0x84, 8899, vid, pid, 0, family, port)
    result[0x92 : 0x92 + len(serial)] = serial.encode("ascii")
    return bytes(result)


def service(*types, ttl=40, qname=dc.SERVICES_PTR):
    answer = DNSOutgoing(0x8400, multicast=False)
    for name in types:
        answer.add_answer_at_time(DNSPointer(qname, 12, 1, ttl, name), 0)
    return answer.packets()[0]


class PrinterAnnouncements(unittest.TestCase):
    def test_only_exact_creality_types_for_review(self):
        msg = DNSIncoming(dc.service_question())
        self.assertTrue(msg.is_query())
        self.assertEqual(len(msg.questions), 1)
        self.assertEqual((msg.questions[0].name, msg.questions[0].type), (dc.SERVICES_PTR, 12))
        found = dc.datagram("Creality", service(TYPE, "_unknown._tcp.local."), IP)
        self.assertEqual((found.model, found.port), ("Creality LAN printer", 9999))
        self.assertFalse(found.autorun)
        self.assertNotIn("DCBBAA", repr(found))
        self.assertFalse(Device.found(found).ready(""))
        self.assertEqual(dc.datagram("Creality", service(TYPE.lower()), IP), found)
        for ignored in (
            service(TYPE, ttl=0),
            dc.service_question(),
            service("_creality._udp.local."),
            service(TYPE.replace("_udp", "_tcp")),
            service(TYPE, qname="_other._tcp.local."),
            service(TYPE, TYPE.replace("01.", "02.")),
            service("_camera._tcp.local."),
            b"",
            b"1234",
        ):
            self.assertIsNone(dc.datagram("Creality", ignored, IP))
        self.assertIsNone(dc.datagram("Creality", service(TYPE), "8.8.8.8"))

    def test_discovered_creality_respects_existing_variant_and_removed_alias(self):
        found = dc.datagram("Creality", service(TYPE), IP)
        d = Device("Lab", "Creality LAN printer · alternate camera", IP, "creality2", 9999)
        wall = Wall(devices=[d])
        self.assertEqual(wall.discover(found), ("known", d))
        wall.forget(d)
        self.assertEqual(wall.discover(found)[0], "hidden")

    def test_modern_product_ids_and_no_automatic_status_credentials(self):
        for pid, title in dc.FLASH_MODELS.items():
            for payload in (flash(pid), flash(pid) + b"\x00" * 4):
                record = dc.datagram("Flashforge", payload, IP)
                self.assertEqual(record.model, "Flashforge " + title)
                self.assertEqual(record.flash_serial, ID)
                self.assertNotIn(ID, repr(record))
                device = Device.found(record)
                self.assertEqual(device.serial, "")
                self.assertTrue(device.ready(""))
                self.assertTrue(expected_video(device))
                self.assertFalse(expected_reports(device))
                self.assertNotIn("RENAME", device.name)
                with self.assertRaises(ValueError):
                    replace(record, flash_serial="other1234").validate()

    def test_malformed_wrong_product_and_unknown_records_ignored(self):
        for bad in (
            flash(0x11),
            flash(0x9999),
            flash(vid=8800),
            flash(family=8),
            flash(port=80),
            flash(serial=""),
            flash(serial="some device"),
            flash()[:150],
            flash() + b"x" * 600,
        ):
            self.assertIsNone(dc.datagram("Flashforge", bad, IP))
        self.assertIsNone(dc.datagram("Flashforge", flash(), "127.0.0.1"))
        self.assertIsNone(dc.datagram("unknown", flash(), IP))

    def test_ultimaker_single_printer_and_generic_removed_dedup(self):
        good = {b"type": b"printer", b"cluster_size": b"1", b"machine": b"1234"}
        srv = "_ultimaker._tcp.local."
        self.assertIn(srv, dc.SERVICES)
        record = dc.bonjour(srv, "server", IP, 80, good)
        self.assertEqual(record.model, "UltiMaker LAN printer")
        self.assertTrue(record.autorun)
        self.assertEqual(record.hint, "")
        self.assertIsNone(dc.bonjour(srv, "server", IP, 80, {}))
        self.assertIsNone(dc.bonjour(srv, "server", IP, 80, {**good, b"cluster_size": b"2"}))
        self.assertIsNone(dc.bonjour(srv, "server", IP, 1234, good))
        d = Device("Home", "UltiMaker S5", IP, "ulti", 80)
        wall = Wall(devices=[d])
        self.assertEqual(wall.discover(record)[0], "known")
        wall.forget(d)
        self.assertEqual(wall.discover(record)[0], "hidden")

    def test_discovery_uses_the_expected_local_channels_only(self):
        for kind, body, port, channel in [
            ("Creality", service(TYPE), 5353, dc.MDNS),
            ("Flashforge", flash(), 19000, dc.FLASH),
        ]:
            emit = Mock()
            disc = dc.Discovery(emit, Mock())
            emit.side_effect = lambda _, client=disc: client.stop()
            with patch("station.discovery.socket.socket") as make:
                sock = make.return_value.__enter__.return_value
                sock.recvfrom.side_effect = [(body, (IP, port))]
                disc.listen(kind)
                sock.sendto.assert_called_once()
                self.assertEqual(sock.sendto.call_args.args[1], channel)
                self.assertEqual(emit.call_count, 1)
                sock.connect.assert_not_called()

    def test_detail_and_ultimaker_clocks_use_correct_units(self):
        result = tm.flash(
            {
                "code": 0,
                "detail": {
                    "status": "printing",
                    "estimatedTime": 71.2,
                    "printDuration": 325,
                    "printProgress": 0.72,
                    "printLayer": 101,
                    "targetPrintLayer": 200,
                    "rightTemp": 198,
                    "rightTargetTemp": 200,
                    "platTemp": 54,
                    "platTargetTemp": 55,
                    "printSpeedAdjust": 93,
                    "coolingFanSpeed": 65,
                },
            }
        )
        self.assertEqual(
            (result.nozzle, result.nozzle_target, result.bed, result.bed_target), (198, 200, 54, 55)
        )
        self.assertEqual(
            (result.remaining, result.elapsed, result.pct, result.layer, result.layers),
            (71.2, 325, 72, 101, 200),
        )
        self.assertEqual((result.speed_factor, result.fan), (93, 65))
        self.assertEqual(tm.flash({"status": "pause"}).state, "Paused")
        self.assertEqual(tm.flash({"status": "ready", "printLayer": 5}).layer, None)
        job = tm.ulti({"state": "printing", "time_total": 400, "time_elapsed": 140})
        self.assertEqual((job.elapsed, job.pct, job.remaining), (140, 35, 260))
        self.assertTrue(job.estimated)
        job = tm.ulti(
            {
                "state": "printing",
                "progress": 0.4,
                "time_elapsed": 140,
                "time_remaining": 216,
                "time_total": 400,
            }
        )
        self.assertEqual((job.pct, job.remaining, job.estimated), (40, 216, False))
        self.assertEqual(tm.ulti({"status": "wait_cleanup"}).state, "Awaiting cleanup")


class FlashSetup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def test_serial_only_used_if_chosen_and_only_same_address(self):
        with tempfile.TemporaryDirectory() as tmp, patch("station.monitor.Monitor.start"):
            store = Store(tmp)
            store.save(Wall(scan=False, lookup=False))
            w = Main(store=store)
            w.timer.stop()
            try:
                notice = dc.datagram("Flashforge", flash(), IP)
                w.on_discovery(notice)
                d = w.wall.devices[0]
                self.assertIsInstance(w.states[d.uid], State)
                self.assertEqual(w.flash_ids[d.uid], ID)
                self.assertFalse(store.load().devices[0].serial)
                for f in Path(tmp).glob("*.json"):
                    self.assertNotIn(ID, f.read_text(encoding="utf-8"))
                dialog = Edit(w, d.model, d)
                self.assertFalse(dialog.fill_serial.isHidden())
                self.assertEqual(dialog.collect()[0].serial, "")
                dialog.fill_serial.click()
                self.assertEqual(dialog.serial.text(), ID)
                dialog.key.setText("test1234")
                self.assertEqual(dialog.collect()[0].serial, ID)
                dialog.host.setText(NEXT)
                self.assertEqual(dialog.serial.text(), "")
                self.assertEqual(dialog.key.text(), "")
                self.assertTrue(dialog.fill_serial.isHidden())
                dialog.reject()
                w.on_discovery(replace(notice, ip=NEXT))
                self.assertFalse(w.flash_ids)
                self.assertEqual(w.moves[d.uid], NEXT)
                w.remove(d.uid, confirmed=True)
                w.on_discovery(notice)
                self.assertFalse(w.flash_ids)
            finally:
                w.close()
                self.app.processEvents()
