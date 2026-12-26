# PrintCam Station

**One camera wall for a mixed 3D printing workshop.** See which jobs are printing, check a layer and spot a stalled feed without switching between dashboards. The app is free, open source and built for Windows, macOS and Linux.

[Download PrintCam Station](https://github.com/postmanpat-303/printcam-station/releases/latest) · [Check a printer](https://postmanpat-303.github.io/printcam-station/#printers) · [Setup and compatibility](COMPATIBILITY.md) · [Report a printer or suggest a feature](https://github.com/postmanpat-303/printcam-station/issues/new/choose)

![The offline demo in Standard Dark, showing four labelled example camera feeds with progress and temperatures](docs/preview-0.jpg)

*Offline demo with original rendered scenes and simulated job data. See the [hardware results](COMPATIBILITY.md#hardware-results) for real-world checks.*

## Start in three steps

1. **Open the app on your desktop.** Choose **Stay offline** or **Allow lookups** when asked about new printer profiles. Both choices keep local discovery available. Try the demo if you want to explore first.
2. **Look for your printer.** Compatible services on the same network appear automatically. Select **Connect** if a device needs a code. If nothing appears, try **Add printer → Connect by IP**. Klipper / Moonraker is first. A model number is optional.
3. **Check the connection.** A direct connection can test the service, print data and camera separately before saving. To watch a camera that already works in Anycubic Slicer Next or Bambu Studio on Windows, choose **Slicer window**. Keep the slicer on the correct tab, with video playing.

Click any camera to enlarge it. Use **Esc** to return, **F11** for full screen or **Layout** for four, six or nine tiles per page. The layout adapts to the display. Switch pages with the arrow keys or cycle every 15 seconds.

## What you can see

- **Camera and job status.** Depending on the printer, tiles show a filename, layer count, progress, time left, active nozzle and bed temperature. A missing feed can recover on its own. Direct feeds distinguish stale and unchanged images. Windows slicer views carry their own label because the app cannot determine whether the slicer paused.
- **An unlisted printer.** Select **Add printer → Find a profile**. An on-device nearest-neighbour search ranks similar names. Optional online lookup checks the public PrintCam catalogue and [OrcaSlicer profiles](https://github.com/OrcaSlicer/OrcaSlicer/tree/main/resources/profiles). Exact matches can supply dimensions, nozzle options, G-code flavour or a suggested built-in connection. You review the result. A slicer profile alone cannot establish that the camera is accessible.
- **The sliced part.** Drop a plain-text `.gcode`, `.gco` or `.gc` file onto the app, or select **G-code**. Scrub supported layers and inspect straight XY extrusion moves. If one current printer report matches the filename and layer numbers, you can choose **Follow**. Confirm that it is the same slice. Macros, offsets and arcs are outside the preview. No G-code is transmitted or executed.
- **Your preferred view.** Standard Dark is the default. Choose Synthwave, Star Wars, The Matrix, Deep Sea, Solar Flare, Arctic Lab or High Contrast. The palette changes the interface and leaves the camera images untouched.

A printer can have a catalogue entry without a verified live feed. The app includes 75 printer profiles, general-purpose connections and a separate [test record](docs/verification.json). Anyone can submit a hardware report. We welcome reports about models we have never seen, including failures.

## Download options

| Platform | Packages |
| --- | --- |
| Windows x64 | Per-user setup or portable ZIP. Extract the entire folder for the portable build. |
| macOS | Apple silicon and Intel builds. Drag the app from the DMG to Applications, or use the ZIP. |
| Linux | x64 and ARM64 builds in AppImage, DEB, RPM, Arch and tar.gz formats. For the archive, extract it and run `printcam-station/PrintCam Station`. |

Use [GitHub Releases](https://github.com/postmanpat-303/printcam-station/releases) and compare the file with the published SHA-256 list. The Windows builds have no commercial signing certificate. The Mac app is ad-hoc signed and has no Apple notarisation. Your system may warn or block launch. The [build workflow](.github/workflows/packages.yml) records the environments used. Linux binaries target modern distributions with a desktop session, built on Ubuntu 24.04. A live camera may require manufacturer-specific local access.

## Privacy and limits

PrintCam Station has no account, ads, analytics, printer controls or video recorder. Direct monitoring uses the local network. Slicers can use their own cloud services. When online lookup is enabled, GitHub can see the public IP and requested public files, which may identify a brand or model. The lookup never sends a local printer address, credential, serial, image, job or raw search text. Switch it off under **Discovery**. [Read about local storage, access and privacy](SECURITY.md).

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

The test suite uses fixtures and a temporary loopback server. The demo and self-test need no printers or credentials. The last two commands build native downloads on the current system. See [the workflow](.github/workflows/packages.yml) for Linux tools, Windows Inno Setup and macOS dmgbuild prerequisites. Run `python packaging/site.py` to regenerate the eight website previews from the offline demo.

## Help improve PrintCam Station

[Send a printer result, bug or idea](https://github.com/postmanpat-303/printcam-station/issues/new/choose). Please tell us which model, firmware, operating system and connection method you tried. Leave out personal details, secrets, camera URLs and private network information. Contributions are welcome, especially small tests and first-hand compatibility reports.

Created by [postmanpat-303](https://github.com/postmanpat-303) with AI assistance. [MIT licence](LICENSE). Icons by [Lucide](https://lucide.dev/) and contributors, including Feather by Cole Bemis. [Credits and third-party licences](NOTICES.md).

[Buy me a coffee ☕](https://buymeacoffee.com/postmanpat) if the app saved you a trip to the workshop.
