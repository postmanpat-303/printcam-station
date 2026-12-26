"""Check discovery of profiles outside the built-in list.

No network unless --online is given. Online mode requests public catalogue
data using the desktop code path with a disposable cache and fixed test names.
"""

import argparse
import tempfile

from station.smart import Library, norm, public_json

SAMPLES = ("Creality CR-10 SE", "Snapmaker Artisan", "Anycubic Kobra 2 Neo", "Sovol SV06 Plus")


def offline(*_):
    raise AssertionError("Unexpected network request with online checks disabled")


def exercise(folder, online=False, source=public_json):
    requests = 0

    def counted(path, allowed):
        nonlocal requests
        if not online or not allowed():
            raise AssertionError("Unexpected profile lookup before opt-in")
        requests += 1
        return source(path, allowed)

    library = Library(folder, counted)
    for name in SAMPLES:
        library.search(name, lambda: False)
    print(f"Offline check passed for {len(SAMPLES)} model names, {requests} requests.")
    if not online:
        return True

    matched = 0
    for name in SAMPLES:
        if name in library.database:
            print(f"{name} | now included. Pick a different unlisted model for this test.")
            continue
        result = library.search(name, lambda: True)
        item = result.facts
        if not item:
            print(f"{name} | {result.note}")
            continue
        if not item.valid() or norm(name) != norm(item.name):
            raise AssertionError(f"Unconfirmed match for {name}")
        restored = Library(folder, offline).search(name, lambda: False)
        if restored.facts != item:
            raise AssertionError(f"Could not reload {name} offline.")
        matched += 1
        details = item.description.replace("×", "x").replace("  ·  ", " | ")
        print(f"{name} | {item.source} | {details}")
    print(
        f"Reloaded {matched}/{len(SAMPLES)} exact profiles offline after {requests} public file requests."
    )
    return matched == len(SAMPLES)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--online",
        action="store_true",
        help="allow GitHub to see public profile requests for four examples",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        if not exercise(folder, args.online):
            raise SystemExit(
                "Check public source availability and model names before changing the matcher."
            )


if __name__ == "__main__":
    main()
