"""Package and exercise the native application with standard platform tools."""

import hashlib
import os
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path

from build import APP, ARCH, NAME, OS, PREFIX, RELEASE, ROOT, __version__, smoke

DESCRIPTION = "Local camera wall and print progress for 3D printers"
PROJECT = "https://github.com/postmanpat-303/printcam-station"
SHORT = "printcam-station"
META = "io.github.postmanpat_303.PrintCamStation.metainfo.xml"
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)


def run(*args, **kwargs):
    subprocess.run([str(s) for s in args], check=True, **kwargs)


def windows():
    portable = RELEASE / (PREFIX + "-Portable.zip")
    with zipfile.ZipFile(portable, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in APP.rglob("*"):
            if p.is_file():
                z.write(p, p.relative_to(APP.parent))
    with tempfile.TemporaryDirectory() as work, zipfile.ZipFile(portable) as z:
        # This archive was created directly above from our own build tree.
        for item in z.infolist():
            if not (Path(work) / item.filename).resolve().is_relative_to(Path(work).resolve()):
                raise ValueError(item.filename)
            z.extract(item, work)
        smoke(Path(work) / NAME / (NAME + ".exe"))
    compiler = shutil.which("iscc") or Path(os.environ["PROGRAMFILES(X86)"]) / "Inno Setup 6" / "ISCC.exe"
    run(compiler, "/Qp", "/DMyVersion=" + __version__, ROOT / "packaging/installer.iss")
    if not (RELEASE / (PREFIX + "-Setup.exe")).is_file():
        raise FileNotFoundError("No Windows installer")


def mac():
    from dmgbuild import build_dmg

    archive = RELEASE / (PREFIX + ".zip")
    run("ditto", "-c", "-k", "--keepParent", "--sequesterRsrc", APP, archive)
    with tempfile.TemporaryDirectory() as work:
        run("ditto", "-x", "-k", archive, work)
        unpacked = Path(work) / APP.name
        smoke(unpacked / "Contents/MacOS" / NAME)
        run("codesign", "--verify", "--deep", "--strict", unpacked)
        dst = RELEASE / (PREFIX + ".dmg")
        build_dmg(
            str(dst),
            NAME,
            settings={
                "format": "UDZO",
                "files": [str(unpacked)],
                "symlinks": {"Applications": "/Applications"},
                # Hiding the extension writes FinderInfo onto the signed app.
                # Keep the bundle unchanged between the ZIP and mounted disk.
                "hide_extensions": [],
                "icon": str(ROOT / "assets/icon.icns"),
                "window_rect": ((130, 130), (680, 380)),
                "icon_locations": {APP.name: (162, 205), "Applications": (518, 205)},
                "background": str(ROOT / "packaging/media/install.png"),
                "icon_size": 116,
                "text_size": 13,
                "show_icon_preview": False,
                "default_view": "icon-view",
            },
        )
        run("hdiutil", "verify", dst)
        volume = Path(work) / "mounted-image"
        volume.mkdir()
        run("hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", volume, dst)
        try:
            if (
                not (volume / ".DS_Store").is_file()
                or os.readlink(volume / "Applications") != "/Applications"
            ):
                raise RuntimeError("Missing Finder layout or Applications link.")
            run("codesign", "--verify", "--deep", "--strict", volume / APP.name)
            smoke(volume / APP.name / "Contents/MacOS" / NAME)
        finally:
            run("hdiutil", "detach", volume)


def script(file, content):
    file.parent.mkdir(exist_ok=True, parents=True)
    file.write_text("#!/bin/sh\nset -eu\n" + content + "\n", encoding="utf-8")
    file.chmod(0o755)


def root_user(item):
    item.uid = item.gid = 0
    item.uname = item.gname = "root"
    return item


def desktop(appdir, path):
    appdir.mkdir(parents=True, exist_ok=True)
    (appdir / (SHORT + ".desktop")).write_text(
        f"[Desktop Entry]\nType=Application\nName={NAME}\nComment={DESCRIPTION}\n"
        f"Exec={path}\nIcon={SHORT}\nTerminal=false\nCategories=Utility;Monitor;\n"
        f"Keywords=camera;3D;printer;local;monitor;\nStartupWMClass={NAME}\n"
        f"Actions=Demo;\n\n[Desktop Action Demo]\nName=Try the offline demo\nExec={path} --demo\n",
        encoding="utf-8",
    )


def appimage(tmp):
    # Official AppImage type-2 runtime. Refuse an updated runtime until its digest is reviewed.
    machine, digest = {
        "x64": ("x86_64", "617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46"),
        "arm64": ("aarch64", "9a72a744d221576c9347ec074243acc5c3c7568896b12714e0e82e9f0bf47900"),
    }[ARCH]
    appdir = tmp / "AppDir"
    shutil.copytree(APP, appdir / "usr/lib" / SHORT, symlinks=True)
    script(
        appdir / "AppRun",
        'base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\nexec "$base/usr/lib/printcam-station/PrintCam Station" "$@"',
    )
    desktop(appdir, SHORT)
    meta = appdir / "usr/share/metainfo"
    meta.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(ROOT / "packaging" / META, meta / META)
    shutil.copyfile(ROOT / "assets/icon.png", appdir / (SHORT + ".png"))
    (appdir / ".DirIcon").symlink_to(SHORT + ".png")
    runtime = tmp / "runtime"
    run(
        "curl",
        "--proto",
        "=https",
        "-fsSL",
        "--retry",
        "3",
        "-o",
        runtime,
        "https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-" + machine,
    )
    if hashlib.sha256(runtime.read_bytes()).hexdigest() != digest:
        raise RuntimeError("The AppImage runtime changed. Verify its origin and digest.")
    target = RELEASE / (PREFIX + ".AppImage")
    payload = tmp / "payload.sfs"
    run("mksquashfs", appdir, payload, "-all-root", "-noappend", "-comp", "zstd", "-no-progress")
    with target.open("wb") as stream:
        stream.write(runtime.read_bytes())
        with payload.open("rb") as source:
            shutil.copyfileobj(source, stream)
    target.chmod(0o755)
    run(target, "--appimage-extract", cwd=tmp, stdout=subprocess.DEVNULL)
    smoke(tmp / "squashfs-root/AppRun")


def rpm(tmp, tree):
    arch = "x86_64" if ARCH == "x64" else "aarch64"
    for folder in ("BUILD", "RPMS", "SOURCES", "SPECS", "SRPMS", "BUILDROOT"):
        (tmp / "rpm" / folder).mkdir(parents=True)
    spec = tmp / "printcam.spec"
    rpm_icons = "\n".join(f"/usr/share/icons/hicolor/{n}x{n}/apps/{SHORT}.png" for n in ICON_SIZES)
    # Preserve the frozen Qt shared objects and their original relative library paths.
    spec.write_text(
        f"""%global debug_package %{{nil}}
%global __os_install_post %{{nil}}
%global _build_id_links none
Name: {SHORT}
Version: {__version__}
Release: 1
Summary: {DESCRIPTION}
License: MIT AND LGPL-3.0-only AND LGPL-2.1-or-later AND BSD-3-Clause
URL: {PROJECT}
BuildArch: {arch}
AutoReqProv: no
Requires: glibc >= 2.39, libX11, libXext, libxcb, libxkbcommon, libxkbcommon-x11, xcb-util-cursor, libglvnd-glx, fontconfig, dbus-libs

%description
{DESCRIPTION}. Includes an offline demo and eight colour themes.

%install
mkdir -p "%{{buildroot}}"
cp -a "{tree}/usr" "%{{buildroot}}/"

%files
/usr/lib/{SHORT}
/usr/bin/{SHORT}
/usr/share/applications/{SHORT}.desktop
/usr/share/metainfo/{META}
{rpm_icons}
""",
        encoding="utf8",
    )
    run("rpmbuild", "--define", f"_topdir {tmp}/rpm", "-bb", spec)
    (pkg,) = list((tmp / "rpm/RPMS").rglob("*.rpm"))
    dst = RELEASE / (PREFIX + ".rpm")
    shutil.copyfile(pkg, dst)
    run("rpm", "-K", dst)


def linux():
    tgz = RELEASE / (PREFIX + ".tar.gz")
    with tarfile.open(tgz, "w:gz", compresslevel=6) as tar:
        tar.add(APP, arcname=SHORT, filter=root_user)
    with tempfile.TemporaryDirectory() as t:
        temp = Path(t)
        run("tar", "-xzf", tgz, "-C", temp)
        smoke(temp / SHORT / NAME)
        tree = temp / "stage"
        target = tree / "usr/lib" / SHORT
        target.parent.mkdir(parents=True)
        shutil.copytree(APP, target, symlinks=True)
        script(tree / "usr/bin" / SHORT, 'exec "/usr/lib/printcam-station/PrintCam Station" "$@"')
        desktop(tree / "usr/share/applications", SHORT)
        meta = tree / "usr/share/metainfo"
        meta.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(ROOT / "packaging" / META, meta / META)
        run("appstreamcli", "validate", "--no-net", meta / META)
        from PIL import Image

        with Image.open(ROOT / "assets/icon.png") as im, Image.open(ROOT / "assets/icon.ico") as mini:
            for n in ICON_SIZES:
                icon = tree / f"usr/share/icons/hicolor/{n}x{n}/apps"
                icon.mkdir(parents=True)
                frame = (
                    mini.ico.getimage((n, n)) if n <= 256 else im.resize((n, n), Image.Resampling.LANCZOS)
                )
                frame.save(icon / (SHORT + ".png"))
        run("desktop-file-validate", tree / ("usr/share/applications/" + SHORT + ".desktop"))
        size = sum(p.stat().st_size for p in tree.rglob("*") if p.is_file() and not p.is_symlink())
        rpm(temp, tree)
        archpkg(temp, tree, size)
        deb(temp, tree, size)
        appimage(temp)


def archpkg(tmp, tree, size):
    machine = "x86_64" if ARCH == "x64" else "aarch64"
    info = tmp / ".PKGINFO"
    info.write_text(
        f"""pkgname = {SHORT}
pkgbase = {SHORT}
pkgver = {__version__}-1
pkgdesc = {DESCRIPTION}
url = {PROJECT}
size = {size}
arch = {machine}
license = MIT
license = LGPL-3.0-only
license = LGPL-2.1-or-later
depend = glibc>=2.39
depend = libglvnd
depend = libx11
depend = libxcb
depend = libxkbcommon-x11
depend = xcb-util-cursor
depend = fontconfig
depend = dbus
optdepend = gnome-keyring: remember credentials via Secret Service
""",
        encoding="utf-8",
    )
    tarpath = tmp / "arch.tar"
    with tarfile.open(tarpath, "w") as tf:
        tf.add(info, ".PKGINFO", filter=root_user)
        tf.add(tree / "usr", "usr", filter=root_user)
    dest = RELEASE / (PREFIX + ".pkg.tar.zst")
    run("zstd", "-q", "-T2", "-8", tarpath, "-o", dest)
    run("zstd", "-q", "-t", dest)


def deb(tmp, tree, size):
    dpkg = tree / "DEBIAN"
    dpkg.mkdir()
    machine = "amd64" if ARCH == "x64" else "arm64"
    (dpkg / "control").write_text(
        f"""Package: {SHORT}
Version: {__version__}
Architecture: {machine}
Section: utils
Priority: optional
Installed-Size: {size // 1024}
Maintainer: postmanpat-303 <326151156+postmanpat-303@users.noreply.github.com>
Homepage: {PROJECT}
Depends: libc6 (>= 2.39), libgl1, libegl1, libdbus-1-3, libfontconfig1, libx11-6, libxext6, libxcb1, libxcb-cursor0, libxkbcommon-x11-0, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-render-util0, libxcb-xinerama0, libxcb-xkb1
Recommends: gnome-keyring
Description: {DESCRIPTION}
 View print progress and compatible LAN cameras in one desktop window.
""",
        encoding="utf-8",
    )
    dst = RELEASE / (PREFIX + ".deb")
    run("dpkg-deb", "--root-owner-group", "-Zzstd", "--build", tree, dst)
    run("dpkg-deb", "--extract", dst, tmp / "unpacked")
    smoke(tmp / "unpacked/usr/lib" / SHORT / NAME)


if __name__ == "__main__":
    os.chdir(ROOT)
    RELEASE.mkdir(exist_ok=True)
    {"Darwin": mac, "Windows": windows, "Linux": linux}[OS]()
    for output in sorted(RELEASE.iterdir()):
        print(output.name, output.stat().st_size)
