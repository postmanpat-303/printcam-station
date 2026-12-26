# PrintCam Station licences

PrintCam Station is copyright 2026 postmanpat-303 and is released under the [MIT licence](LICENSE). The app, assets created for it and synthetic demonstration scenes are independent of printer manufacturers. Brand and theme names identify compatible equipment or colour palettes. No third-party film artwork, soundtrack or manufacturer logos are bundled.

## Icon credits

The controls, launcher artwork and installer graphics use [Lucide](https://lucide.dev/) icons by Lucide Icons and Contributors, including [Feather](https://feathericons.com/) by Cole Bemis. The [full copyright and licence notices](licences/Lucide.txt) are included with the application and its downloads. The original shapes are distributed under the ISC and MIT licences.

The [source manifest](assets/lucide.json) gives the name of every icon used from [lucide-static 1.96.0](https://www.npmjs.com/package/lucide-static/v/1.96.0). PrintCam Station adjusts their colour, fill, size and line weight. The camera lens surrounds Lucide's Layers symbol or the installer arrow. See [the import script](packaging/import_icons.py) to regenerate the manifest from the pinned package.

## Desktop distributions

The desktop downloads include other authors' work under separate licences. The `third-party` folder in the app resources contains dependency versions and available upstream notices from the build. The `licences` directory includes [LGPL v3](licences/LGPL-3.0-only.txt), [GPL v3](licences/GPL-3.0-only.txt), [LGPL v2.1](licences/LGPL-2.1-only.txt) and the [AppImage runtime notice](licences/AppImage-runtime.txt).

The builds dynamically load Qt, its Python bindings and FFmpeg. Users may replace the shared libraries with compatible versions and may reverse engineer the application for debugging modifications to the LGPL components. To rebuild with modified libraries, build a matching Python wheel, install it in the build environment in place of its original and run the [native packaging scripts](packaging). The application source and build instructions accompany this release on GitHub. All corresponding sources below are available without charge.

| Component | Terms and source |
| --- | --- |
| Qt 6.11.3 | Selected Qt modules under LGPL v3. [Full Qt source](https://download.qt.io/archive/qt/6.11/6.11.3/single/qt-everywhere-src-6.11.3.tar.xz) and [third-party credits](https://doc.qt.io/qt-6.11/licenses-used-in-qt.html). |
| PySide6 Essentials and Shiboken 6.11.3 | LGPL v3. [Qt for Python sources](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.11.3-src/pyside-setup-everywhere-src-6.11.3.tar.xz) and [source mirror](https://github.com/qtproject/pyside-pyside-setup/tree/v6.11.3). |
| python-zeroconf 0.154.1 | LGPL v2.1 or later. [Source archive](https://files.pythonhosted.org/packages/66/84/bfbf32f777495ff9d96aff380570cd1b38e05f8787c0d6d4cc6a144c2033/zeroconf-0.154.1.tar.gz). |
| PyAV 19.1.0 | BSD 3-Clause for the [PyAV sources](https://github.com/PyAV-Org/PyAV/tree/v19.1.0). Native libraries in binary wheels have their own terms. See the [upstream licensing discussion](https://github.com/PyAV-Org/PyAV/issues/2270). |
| FFmpeg 9.1 | This software uses shared libraries from the [FFmpeg project](https://ffmpeg.org/) distributed with PyAV. See the library-reported terms in `third-party/versions.txt`, the [FFmpeg source](https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz), [vendor build recipe and patches](https://github.com/PyAV-Org/pyav-ffmpeg/tree/9.1-2), [dependency source URLs and checksums](https://github.com/PyAV-Org/pyav-ffmpeg/blob/9.1-2/scripts/pkg.py) and [platform bundles](https://github.com/PyAV-Org/pyav-ffmpeg/releases/tag/9.1-2). |
| Video codecs | The vendor builds include separate codec libraries. [x264 source at 0480cb0](https://code.videolan.org/videolan/x264/-/archive/0480cb05fa188d37ae87e8f4fd8f1aea3711f7ee/x264-0480cb05fa188d37ae87e8f4fd8f1aea3711f7ee.tar.bz2) and [x265 4.3 source](https://github.com/Multicorewareinc/x265/releases/download/4.3/x265_4.3.tar.gz). See the [GPL v2 text](licences/GPL-2.0-only.txt) and each project's notices. |
| CPython 3.13 | [PSF licence and sources](https://www.python.org/downloads/source/). See the dependency list in each build for the patch version. |
| PyInstaller | [GPL with distribution exception](https://pyinstaller.org/en/stable/license.html). The bootloader is bundled with each application. |
| AppImage type 2 runtime | [MIT and source](https://github.com/AppImage/type2-runtime). Applies to AppImage files only. |

## Other credits

- [Inter](assets/fonts/Inter-OFL.txt) by the Inter Project Authors and [IBM Plex Mono](assets/fonts/IBMPlexMono-OFL.txt) by IBM. Both are distributed under the SIL Open Font License.
- [Anycubic LAN](https://pypi.org/project/anycubic-lan/), [Paho MQTT](https://pypi.org/project/paho-mqtt/), [websocket-client](https://pypi.org/project/websocket-client/), [aiohttp](https://pypi.org/project/aiohttp/), [Requests](https://pypi.org/project/requests/), [Pillow](https://pypi.org/project/pillow/), [keyring](https://pypi.org/project/keyring/) and [cryptography](https://pypi.org/project/cryptography/) retain their respective copyright and licence terms.
- [Printer specifications and sources](docs/printers.json) link to their publishers. Protocol references and testing scope appear in [the compatibility notes](COMPATIBILITY.md).
- The local binary G-code reader follows [Prusa's file specification](https://github.com/prusa3d/libbgcode/blob/main/doc/specifications.md). It supports data encoded with [Heatshrink](https://github.com/atomicobject/heatshrink) by Scott Vokes and [MeatPack](https://github.com/scottmudge/OctoPrint-MeatPack) by Scott Mudge. PrintCam implements its own reader in Python.

For licence questions or unavailable source links, open an [issue](https://github.com/postmanpat-303/printcam-station/issues) with the version and operating system. Please omit private configuration, credentials, serial numbers and workshop images.
