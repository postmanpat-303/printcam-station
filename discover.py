"""Headless discovery check. Only prints model names unless explicitly requested."""

import argparse
import threading

from station.devices import private
from station.discovery import Discovery, anycubic, bambu

__all__ = ["Discovery", "anycubic", "bambu", "private"]

if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--addresses", action="store_true", help="Include private addresses in the output.")
    args.add_argument("--seconds", type=int, default=15)
    options = args.parse_args()
    found = set()

    def report(d):
        if d.alias not in found:
            found.add(d.alias)
            print(d.model, d.ip if options.addresses else "", flush=True)

    scanner = Discovery(report, lambda msg: print(msg, flush=True))
    scanner.start()
    try:
        threading.Event().wait(min(120, max(2, options.seconds)))
    finally:
        scanner.stop()
    print(len(found), "printer(s) found")
