# PrintCam Station

**Watch a workshop full of 3D printers from one screen.** See which jobs are running, check a layer up close and find the camera that stopped updating. PrintCam Station is a free, open-source desktop app for Windows, macOS and Linux.

[Download the app](https://github.com/postmanpat-303/printcam-station/releases/latest) · [Check your printer](https://postmanpat-303.github.io/printcam-station/#printers) · [Connection guide](COMPATIBILITY.md) · [Report a printer or suggest a feature](https://github.com/postmanpat-303/printcam-station/issues/new/choose)

![The offline demo in Standard Dark, showing four labelled example camera feeds with progress and temperatures](docs/preview-0.jpg)

*These images show the offline demo, with original rendered scenes and simulated jobs. [See the hardware test results](COMPATIBILITY.md#hardware-results).*

## Your first camera

[Watch the 48-second desktop tour](https://postmanpat-303.github.io/printcam-station/walkthrough.html) or open the [illustrated guide](GUIDE.md). The tour uses simulated prints, on-screen instructions and optional German subtitles.

The [interactive connection guide](https://postmanpat-303.github.io/printcam-station/connect.html) starts with what you can already open. Choose a dashboard, slicer or camera to see the matching desktop controls. You can print your steps and share a link without entering any private details.

1. **Open the app.** Choose **Stay offline** or **Allow lookups** when asked about new printer profiles. Local discovery works either way. **Try the demo** shows the controls without pairing hardware.
2. **Look for a tile.** Compatible services can appear automatically. Select **Connect** if a device needs a code. If nothing appears, try **Add printer → Connect by IP**. Start with Klipper / Moonraker if your printer runs it. You can also enter a local hostname such as `octopi.local`.
3. **Check the connection.** Use **Check and preview** to test status and camera separately. A camera-only setup is fine. If you already watch a printer through Anycubic Slicer Next or Bambu Studio on Windows, try **Slicer window**. Keep the correct tab open with video playing.

The catalogue includes 77 printer profiles. Each profile links to its specifications. Direct video, print data, discovery and Windows slicer views each have [their own test result](docs/verification.json). A model can be listed before anyone has tried it in a workshop.

## What you can do

| Mini wall | Printer details |
| --- | --- |
| [![Four simulated printers in the compact mini wall](docs/mini-wall.jpg)](docs/mini-wall.jpg) | [![Demo with all four U1 nozzles, bed temperature history and separate connection readings](docs/details.jpg)](docs/details.jpg) |
| Keep up to four feeds above a slicer. Choose a tile to focus, or open a full wall of four, six or nine. | Check remaining time, current layer, tool temperatures and the last picture and status report. Readings vary by printer. |
| **Activity** | **Layer viewer** |
| [![Activity showing a paused print and a recovered camera in the simulated workshop](docs/activity.jpg)](docs/activity.jpg) | [![Simulated cross-section of three printed gears](docs/layers.jpg)](docs/layers.jpg) |
| See which printer needs attention. Review the current session or turn on desktop alerts with quiet hours. | Drop in a sliced file, zoom in, isolate a tool and play through the layers. When one live job matches, you can follow it. |

- **Check a first layer.** Click a direct camera, use the wheel to zoom, drag to pan and press **0** to fit. On supported Moonraker and OctoPrint setups you can select a named camera angle.
- **Save a print.** Open a tile’s **Photo and time-lapse** menu to save a JPEG or start a local MP4. Pick a time interval or capture by reported layer. **Layout → Save wall photo** lets you review and choose the cameras in a single image. These features exclude slicer windows.
- **Read your slicer output.** Open text G-code, gzip-compressed G-code, sliced multi-plate 3MF projects and Prusa binary G-code. For eligible prints, **Printer details → Load G-code** reads the active text slice from a local Moonraker or OctoPrint server. The viewer never runs the file. [Formats and limits](COMPATIBILITY.md#understanding-the-g-code-viewer)
- **Try an unfamiliar printer.** Use a connection it already supports or choose **Find a profile**. Similar names are ranked locally. With permission, PrintCam also consults public profiles for printable dimensions, nozzles and G-code details. You review the match.
- **Make it yours.** Arrange the tiles, choose Standard Dark, Synthwave, Star Wars, The Matrix, Deep Sea, Solar Flare, Arctic Lab or High Contrast, and press **F1** for shortcuts. Your camera colours stay the same.

[See the illustrated controls, recording tips and troubleshooting guide](GUIDE.md)

## Download options

| Platform | Packages |
| --- | --- |
| Windows x64 | Per-user setup or portable ZIP. Extract the entire folder for the portable build. |
| macOS | Apple silicon and Intel builds. Drag the app from the DMG to Applications, or use the ZIP. |
| Linux | x64 and ARM64 builds in AppImage, DEB, RPM, Arch and tar.gz formats. For the archive, extract it and run `printcam-station/PrintCam Station`. |

Use [GitHub Releases](https://github.com/postmanpat-303/printcam-station/releases) and compare the file with the published SHA-256 list. The Windows builds have no commercial signing certificate. The Mac app is ad-hoc signed and has no Apple notarisation. Your system may warn or block launch. The [build workflow](.github/workflows/packages.yml) records the environments used. Linux binaries target modern distributions with a desktop session, built on Ubuntu 24.04. A live camera may require manufacturer-specific local access.

## Privacy and limits

PrintCam Station has no account, ads, analytics or printer controls. Direct monitoring runs locally. Desktop alerts and recording are off by default. Camera photos and time-lapses are saved only when requested, in the folder you choose. Windows slicer views can show other parts of a window if you change tabs. Slicers can use their own cloud services.

Optional profile lookup requests public catalogue files from GitHub. GitHub can see the public IP and requested files, which can identify a brand or model. PrintCam does not upload local printer addresses, keys, serial numbers, pictures, job files or raw searches. Switch this feature off under **Discovery**. [What stays on this computer](SECURITY.md)

Use the dashboard as a convenience. It cannot certify a safe print, guarantee detection of a failure or replace appropriate printer supervision.

## Run or build from source

Use Python 3.13 in a virtual environment. From a clean checkout, run these commands on Linux or macOS.

```sh
python3.13 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python printcam.py --demo
```

On Windows, run `Setup.cmd` from the checkout with Python 3.13 available. For manual setup, create the same environment with `py -3.13 -m venv .venv` and use `.venv\Scripts\python.exe` for the commands below.

```sh
python printcam.py
python -m unittest discover
python printcam.py --self-test
python -m pip install pyinstaller==6.22.3
python packaging/build.py
python packaging/package.py
```

The test suite uses small fixtures, isolated settings and local loopback services. The demo and self-test need no printers or credentials. The last two commands build native downloads on the current system. See [the workflow](.github/workflows/packages.yml) for Linux tools, Windows Inno Setup and macOS dmgbuild prerequisites. Run `python packaging/site.py` to regenerate the theme and feature previews from the offline demo.

The [download page](https://postmanpat-303.github.io/printcam-station/#downloads) can compare a file with the published SHA-256 list locally in your browser. The file stays on your device. A matching checksum confirms the bytes match the listed package. It does not provide a publisher signature.

To check the website offline, use `node --test tests/site.cjs` with Node.js 22 or later. No npm dependencies are required. For a release, keep the current Pages files in place until the new binaries are public. Then run `python packaging/site.py` and `python packaging/website_release.py` and repeat the website tests. The latter script checks the public release metadata, asset digests and checksum list before updating `docs/downloads.json`.

To take the interactive guide to an offline workshop, run `python packaging/offline_guide.py` from the checkout. Open `build/Connection guide.html` in a browser. The illustrations, paths through setup and print layout work from this single file. Links to the website and GitHub still need the internet. Developers can refresh the simulated form screenshots with `python packaging/guide.py`.

## Help improve PrintCam Station

You can [test a simulated nine-printer workshop](CONTRIBUTING.md#exercise-a-whole-workshop-locally), suggest a new model or share a result from your own machine. The [contributor guide](CONTRIBUTING.md) explains how to check both video and progress, including connection recovery.

[Send a printer result, bug or idea](https://github.com/postmanpat-303/printcam-station/issues/new/choose). Please tell us which model, firmware, operating system and connection method you tried. Leave out personal details, secrets, camera URLs and private network information. Contributions are welcome, especially small tests and first-hand compatibility reports.

Created by [postmanpat-303](https://github.com/postmanpat-303) with AI assistance. [MIT licence](LICENSE). Icons by [Lucide](https://lucide.dev/) and contributors, including Feather by Cole Bemis. [Credits and third-party licences](NOTICES.md).

[Buy me a coffee ☕](https://buymeacoffee.com/postmanpat) if the app saved you a trip to the workshop.
