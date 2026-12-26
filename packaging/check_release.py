"""Check that each expected build exists and record SHA-256 digests for downloaders."""

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from station import __version__  # noqa: E402

FORMAT = {
    "Windows-x64": ["-Setup.exe", "-Portable.zip"],
    "macOS-x64": [".dmg", ".zip"],
    "macOS-arm64": [".dmg", ".zip"],
    "Linux-x64": [".AppImage", ".tar.gz", ".deb", ".rpm", ".pkg.tar.zst"],
    "Linux-arm64": [".AppImage", ".tar.gz", ".deb", ".rpm", ".pkg.tar.zst"],
}
parser = argparse.ArgumentParser()
parser.add_argument("--target", choices=FORMAT)
options = parser.parse_args()
targets = [options.target] if options.target else list(FORMAT)
files = {
    f"PrintCam-Station-{__version__}-{target}{ending}" for target in targets for ending in FORMAT[target]
}
folder = ROOT / "release"
on_disk = {p.name for p in folder.iterdir()}
if files != on_disk:
    raise RuntimeError(f"Unexpected or missing downloads {files ^ on_disk}")
lines = []
for name in sorted(files):
    p = folder / name
    if p.is_symlink() or not p.is_file() or p.stat().st_size < 10_000_000:
        raise RuntimeError("Unexpected package " + name)
    with p.open("rb") as stream:
        lines.append(hashlib.file_digest(stream, "sha256").hexdigest() + "  " + name)
(ROOT / "build").mkdir(parents=True, exist_ok=True)
(ROOT / "build/hashes.txt").write_text("\n".join(lines) + "\n", encoding="ascii")
print(f"{len(lines)} files checked")
