"""Launch the desktop app. The demonstration and package checks never contact printers."""

import argparse
import os
import sys
import traceback
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="PrintCam Station")
    parser.add_argument("--demo", action="store_true", help="Open a simulated, offline workshop.")
    parser.add_argument("--self-test", action="store_true", help="Check a built application offline.")
    parser.add_argument("--report", type=Path, help="Write the self-test result to this file.")
    parser.add_argument("--screenshot", type=Path, help="Export a simulated wall during self-test.")
    args = parser.parse_args()
    if args.self_test:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from station.app import Main, application

    app = application()
    window = Main(offline=args.self_test or args.demo, show_demo=args.self_test or args.demo)
    window.show()
    if not args.self_test:
        window.ask_lookup()
        return app.exec()

    def report(message):
        if args.report:
            args.report.write_text(message, encoding="utf-8")
        if sys.stdout:
            print(message, flush=True)

    try:
        import aiohttp
        import anycubic_lan
        import av
        import cryptography.x509
        import paho.mqtt.client
        import websocket
        import zeroconf
        from PIL import Image
        from PySide6.QtGui import QFontMetrics

        from station import __version__, bambu, demo, kobra, rtsp
        from station.catalog import MODEL_COUNT
        from station.dialogs import About, Appearance, Edit, Models, Scan
        from station.gcode import Parser
        from station.inspector import Inspector
        from station.settings import backend
        from station.themes import DEFAULT_THEME, THEMES

        if not QFontMetrics(app.font()).inFont("P"):
            raise RuntimeError("Dashboard font unavailable")
        if not (
            bambu.identity
            and kobra.start
            and rtsp.stream
            and anycubic_lan.handshake
            and aiohttp.ClientSession
            and websocket.create_connection
            and paho.mqtt.client.Client
            and zeroconf.ServiceBrowser
            and cryptography.x509.load_der_x509_certificate
            and Image.open
            and backend()
        ):
            raise RuntimeError("Incomplete package")
        av.CodecContext.create("h264", "r")
        window.resize(1360, 932)
        app.processEvents()
        demo.update(window.samples, 0)
        window.layout_wall(force=True)
        app.processEvents()
        if len(window.tiles) != 4 or not all(tile.view.pix for tile in window.tiles):
            raise RuntimeError("Missing or unreadable demo assets")
        parser = Parser("test.gcode")
        for line in (
            "SET_PRINT_STATS_INFO TOTAL_LAYER=1 CURRENT_LAYER=1",
            "M83",
            "G0 X1 Y2",
            "G1 X3 Y4 E.03",
        ):
            parser.line(line)
        viewer = Inspector(window)
        viewer.display(parser.result())
        viewer.show()
        app.processEvents()
        if viewer.view.path.isEmpty() or viewer.grab().isNull():
            raise RuntimeError("Missing G-code view")
        viewer.close()
        if args.screenshot and not window.grab().save(str(args.screenshot)):
            raise RuntimeError("Could not save screenshot")
        for create in (Models, About, Scan, Appearance, lambda w: Edit(w, "Bambu Lab P2S")):
            dlg = create(window)
            dlg.show()
            app.processEvents()
            dlg.reject()
        for theme in THEMES.values():
            window.apply_theme(theme)
        window.apply_theme(DEFAULT_THEME)
        window.toggle(window.samples[1].d.uid)
        if len(window.tiles) != 1:
            raise RuntimeError("Could not focus camera")
        window.leave()
        window.close()
        report(
            f"PASS PrintCam Station {__version__} / {MODEL_COUNT} models / {len(THEMES)} themes / 4 demo cameras"
        )
        return 0
    except Exception:
        report(traceback.format_exc())
        return 1


if __name__ == "__main__":
    sys.exit(main())
