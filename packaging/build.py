"""Build the native, replaceable-library application in dist/ and run its offline checks."""

import importlib.metadata as md
import os
import platform
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from station import __version__  # noqa: E402

NAME = "PrintCam Station"
OS = platform.system()
ARCH = {"x86_64": "x64", "amd64": "x64", "arm64": "arm64", "aarch64": "arm64"}[platform.machine().lower()]
OUT = ROOT / "dist"
RES = ROOT / "build" / "third-party"
APP = OUT / (NAME + (".app" if OS == "Darwin" else ""))
EXE = APP / ("Contents/MacOS" if OS == "Darwin" else "") / (NAME + (".exe" if OS == "Windows" else ""))
LABEL = {"Darwin": "macOS", "Linux": "Linux", "Windows": "Windows"}[OS]
PREFIX = f"PrintCam-Station-{__version__}-{LABEL}-{ARCH}"
RELEASE = ROOT / "release"


def notices():
    """Copy license files from installed distributions, plus the native components' notices."""
    from av._core import library_meta

    RES.mkdir(parents=True, exist_ok=True)
    records = []
    omit = {"pip", "ruff", "wheel", "imageio-ffmpeg", "opencv-python-headless", "numpy", "torch"}
    for dist in md.distributions():
        name = dist.metadata["Name"]
        if not name or name.lower() in omit:
            continue
        lic = dist.metadata.get("License-Expression") or dist.metadata.get("License") or ""
        records.append(f"{name} {dist.version}    {lic.splitlines()[0][:108] if lic else ''}")
        for f in dist.files or []:
            if not (
                ".dist-info/licenses/" in f.as_posix()
                or (
                    ".dist-info/" in f.as_posix()
                    and f.name.lower().startswith(("copying", "licen", "notice", "authors"))
                )
            ):
                continue
            if ".." in f.parts or f.is_absolute():
                continue
            target = RES / name / Path(*f.parts[1:])
            if not target.resolve().is_relative_to(RES.resolve()):
                raise ValueError(f)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(dist.locate_file(f), target)
    for folder in (Path(sysconfig.get_path("stdlib")), Path(sys.base_prefix)):
        for f in ("LICENSE.txt", "LICENSE", "LICENSE.rst"):
            if (folder / f).is_file():
                shutil.copyfile(folder / f, RES / "Python.txt")
                break
    records.append("CPython " + platform.python_version())
    records.sort()
    records.append("\nShared media libraries as reported by PyAV")
    for lib, spec in sorted(library_meta.items()):
        version = ".".join(map(str, spec["version"]))
        records.append(f"{lib} {version}    {spec['license']}")
    records.append("For the other bundled codecs, notices and source links, see NOTICES.md.")
    (RES / "versions.txt").write_text(
        "Build environment and dependency versions\n\n" + "\n".join(records) + "\n",
        encoding="utf-8",
    )


def smoke(exe=EXE):
    report = ROOT / "build" / "package-test.txt"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("", encoding="utf-8")
    cmd = [str(exe), "--self-test", "--report", str(report)]
    result = subprocess.run(
        cmd,
        cwd=exe.parent,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONNOUSERSITE": "1"},
        timeout=120,
        check=False,
    )
    text = report.read_text(encoding="utf-8")
    print(text, flush=True)
    if result.returncode or not text.startswith("PASS PrintCam Station " + __version__ + " /"):
        raise RuntimeError(f"Application test failed with status {result.returncode}.")


def build():
    os.chdir(ROOT)
    notices()
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        NAME,
        "--noupx",
        "--log-level",
        "WARN",
        "--specpath",
        "build",
        "--workpath",
        str(ROOT / "build" / "work"),
        "--distpath",
        str(OUT),
        "--paths",
        str(ROOT),
        "--collect-binaries",
        "av",
        "--hidden-import",
        "av._bundle",
        "--collect-submodules",
        "zeroconf",
        "--collect-submodules",
        "anycubic_lan",
        "--hidden-import",
        "PIL.JpegImagePlugin",
        "--hidden-import",
        "PIL.PngImagePlugin",
        "--copy-metadata",
        "keyring",
        "--copy-metadata",
        "anycubic-lan",
    ]
    for folder in [
        "assets/demo",
        "assets/fonts",
        "assets/caret-ink.svg",
        "assets/caret.svg",
        "assets/icon.png",
        "assets/lucide.json",
        "docs/printers.json",
        "docs/verification.json",
        "LICENSE",
        "NOTICES.md",
        "licences",
    ]:
        src = ROOT / folder
        dest = folder if src.is_dir() else str(Path(folder).parent)
        cmd += ["--add-data", str(src) + ":" + dest]
    cmd += ["--add-data", str(RES) + ":third-party"]
    for pkg in [
        "PySide6.QtTest",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtNetwork",
        "tkinter",
        "cv2",
        "numpy",
        "imageio_ffmpeg",
        "pytest",
        "matplotlib",
    ]:
        cmd += ["--exclude-module", pkg]
    if OS == "Windows":
        cmd += [
            "--icon",
            str(ROOT / "assets/icon.ico"),
            "--hidden-import",
            "keyring.backends.Windows",
            "--version-file",
            str(ROOT / "packaging/windows-version.txt"),
        ]
    elif OS == "Darwin":
        cmd += [
            "--icon",
            str(ROOT / "assets/icon.icns"),
            "--osx-bundle-identifier",
            "org.printcamstation.desktop",
            "--hidden-import",
            "keyring.backends.macOS",
        ]
    else:
        cmd += [
            "--hidden-import",
            "keyring.backends.SecretService",
            "--collect-submodules",
            "secretstorage",
        ]
    cmd.append(str(ROOT / "printcam.py"))
    subprocess.run(cmd, check=True)
    if OS == "Darwin":
        import plistlib

        from station.discovery import SERVICES

        f = APP / "Contents/Info.plist"
        data = plistlib.loads(f.read_bytes())
        data.update(
            CFBundleShortVersionString=__version__,
            CFBundleVersion=__version__,
            NSHighResolutionCapable=True,
            LSApplicationCategoryType="public.app-category.utilities",
            NSLocalNetworkUsageDescription="Find supported printers and show camera feeds and print progress on your local network.",
            NSBonjourServices=[name.removesuffix(".local.") for name in SERVICES],
        )
        f.write_bytes(plistlib.dumps(data))
        subprocess.run(["codesign", "--force", "--sign", "-", str(APP)], check=True)
        subprocess.run(["codesign", "--verify", "--deep", "--strict", str(APP)], check=True)
    smoke()
    print("Verified", PREFIX, flush=True)


if __name__ == "__main__":
    build()
