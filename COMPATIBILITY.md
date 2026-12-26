# Can I watch my printer?

Start with the connection the printer already provides. **Klipper / Moonraker** is the first general-purpose option. An older model with a working local service can be easier to monitor than a recently launched printer with a closed camera.

[Find a model and its dimensions](https://postmanpat-303.github.io/printcam-station/#printers) · [See the source for every profile](docs/printers.json) · [Tell us what worked](https://github.com/postmanpat-303/printcam-station/issues/new/choose)

## Hardware results

Recorded on Windows on 26 December 2026. We tested the Snapmaker connections and Bambu discovery again on 1.1.0. Slicer views and the Kobra X observation are from 1.0.0. A check applies to that particular setup. A firmware or slicer update can change the result.

| Model | Discovery | Direct camera | Direct print data | Windows slicer view |
| --- | --- | --- | --- | --- |
| Snapmaker U1, two units, 2.2.0 series | Verified | Verified snapshots | Verified | — |
| Bambu Lab P2S, firmware unrecorded | Verified | Unverified | Unverified | Verified camera and job panel |
| Bambu Lab A1 mini, firmware unrecorded | Verified | Unverified | Unverified | Unverified |
| Anycubic Kobra X, 2.0.3.0, Cloud Printer | No LAN announcement seen | Unverified | Unverified | Verified camera and temperatures |

On a fresh 1.1.0 setup, two Snapmakers appeared automatically. Both supplied snapshots and status, including all four nozzle readings. We simulated an outage in one monitoring client for 35 seconds. The wall showed the interruption, the other feed continued and the affected camera and status recovered automatically. Both devices returned after an app restart. Bambu discovery stopped at the pairing prompt. The Kobra stayed in cloud mode.

The [verification record](docs/verification.json) tracks the date, platform, method, firmware if known and separate feature results. Other entries are setup profiles. Automated tests, renders and vendor specifications cannot establish that a live camera works on a specific machine.

**Who decides?** Anyone can [submit a printer report](https://github.com/postmanpat-303/printcam-station/issues/new/choose). Project maintainers review the setup, version, method and results before updating the shared record. A working connection on one platform or firmware does not promote the entire brand. Conflicting reports should retain the differences in setup. We use dates and results instead of “new” or “old” labels.

## Setup

[Find your connection](https://postmanpat-303.github.io/printcam-station/connect.html) · [Unlisted printers](https://postmanpat-303.github.io/printcam-station/connect.html#missing) · [Troubleshoot a tile](https://postmanpat-303.github.io/printcam-station/connect.html#problem)

1. **Start on your trusted local network.** Choose whether PrintCam may look up new profiles online. Select **Discovery** to rescan or change either preference. The app listens for supported announcements without walking through your network address range.
2. **Look for a tile.** Open, compatible services may start immediately. A protected printer appears with a connection prompt. The app waits for you to verify the address and supply the required information.
3. **If a tile is missing**, open **Add printer**. Search by model or enter a private IPv4 address. Choose **Connect by IP** to use an existing service. For a known port, enter it after the address, such as `192.168.1.50:7125`. A server may run on a different device from the printer. You can also enter a local network name such as `octopi.local`. Select **Find local IP** and review the private IPv4 result before connecting.
4. **Try Check and preview.** It tests the service, print data and camera separately for up to 15 seconds. A printer with no available video may still report status. A camera on another host does not count as evidence that the printer responded.
5. **Fine-tune a tile** using its menu. Change orientation and camera URL, reconnect, review a newly advertised address or remove a tile. An IP change does not transfer a stored credential automatically. The [illustrated guide](GUIDE.md) covers camera angles, diagnostics, time-lapses and shortcuts.

### When your model is missing

Select **Add printer → Find a profile**. Similar names are ranked locally with a nearest-neighbour search over letter pairs, triples and model numbers. An exact identity is handled separately. A list of similar names always needs a choice.

If online checks are allowed, an unfamiliar advertised model can trigger a background search. PrintCam checks [the public catalogue](docs/printers.json) and can read a matching manufacturer index and machine data from [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer/tree/main/resources/profiles). The [profile format](https://github.com/OrcaSlicer/OrcaSlicer/wiki/how_to_create_profiles) can split settings between a nozzle preset and parent profiles. Measurements are the slicer’s printable bounds, which may differ from nominal dimensions. Connection guidance is restricted to readers already in the app.

A printer can announce its service without a model name. In that case the general-purpose reader can still work. Some printers only announce a short product code. If a code cannot be resolved, enter the manufacturer and model manually. PrintCam does not upload your job, raw search terms or printer identity. See [what is sent and saved](SECURITY.md#public-profile-lookup).

### General connections

| Service | Starting point | Camera and limitations |
| --- | --- | --- |
| [Klipper](https://www.klipper3d.org/Status_Reference.html) / [Moonraker](https://moonraker.readthedocs.io/en/latest/external_api/printer/) | Private IP, normally port 7125. A pasted HTTP root uses its own port. Supply an API key if required. | Reads available [webcams and orientation](https://moonraker.readthedocs.io/en/latest/external_api/webcams/), including relative frontend paths, then tries common webcam paths. [File metadata](https://moonraker.readthedocs.io/en/latest/external_api/file_manager/) can supply layer totals and estimated time. |
| [OctoPrint](https://docs.octoprint.org/en/main/api/job.html) | Server IP, often port 80 or 5000. Use a key with permission to view the job. | Works with a Marlin machine behind OctoPrint. Reads permitted [webcam settings](https://docs.octoprint.org/en/main/api/settings.html), [temperatures](https://docs.octoprint.org/en/main/api/printer.html) and job reports. [Discovery](https://docs.octoprint.org/en/1.11.8/bundledplugins/discovery.html) depends on the network setup. |
| Marlin report stream | Private IP and port of an existing TCP feed. | Receive-only. Reads [SD progress](https://marlinfw.org/docs/gcode/M027.html), [M73](https://marlinfw.org/docs/gcode/M073.html) and [temperature reports](https://marlinfw.org/docs/gcode/M105.html). The viewer does not claim the USB port, enable reporting or send G-code. Provide a separate camera URL. |
| [PrusaLink](https://github.com/prusa3d/Prusa-Link-Web/blob/master/spec/openapi.yaml) | A [Bonjour announcement](https://github.com/prusa3d/Prusa-Firmware-Buddy/blob/cf37f497cc034886fbd0d87f95111f624ae99c1c/lib/WUI/mdns/mdns.c#L2463-L2467) or a known local address. Choose HTTP Digest with the printer’s local credentials or use an existing API key. | Reads job and status. Add a private camera URL for pictures. See [PrusaLink troubleshooting](https://help.prusa3d.com/article/prusalink-troubleshooting_304411). |
| [Duet / RepRapFirmware 3](https://github.com/Duet3D/RepRapFirmware/wiki/HTTP-requests) | Enter the IP of a standalone controller with an open local [object model](https://github.com/Duet3D/RepRapFirmware/wiki/Object-Model-Documentation). | Status only. No password or SBC login support. Use an external camera. |
| [SDCP 3](https://github.com/cbd-tech/SDCP-Smart-Device-Control-Protocol-V3.0.0/blob/main/SDCP%28Smart%20Device%20Control%20Protocol%29_V3.0.0_EN.md) | Compatible announced printer or known address, WebSocket port 3030. | Needs status broadcasts and an available MJPEG stream. PrintCam does not change camera settings. |
| Creality LAN | Review a [DNS-SD announcement](https://github.com/OrcaSlicer/OrcaSlicer/blob/main/src/slic3r/Utils/CrealityHostDiscovery.hpp) or enter the known address. The [local WebSocket](https://github.com/3dg1luk43/ha_creality_ws/blob/main/docs/internal/reference/01-protocol-and-core.md) commonly uses 9999. | Camera availability varies. See [firmware reports about K2 feeds](https://forum.creality.com/t/k2-plus-camera-feed-no-longer-on-port-8000/51384). |
| JPEG / MJPEG only | Private HTTP or trusted HTTPS URL, such as `http://192.168.1.50:8080/?action=stream`. | Independent of printer model. Use a URL without login information. A standalone camera provides no print progress. |
| [RTSP](https://www.rfc-editor.org/rfc/rfc2326) camera | Enter an existing private `rtsp://` URL with no login. | Requires [H.264](https://www.rfc-editor.org/rfc/rfc6184) over interleaved TCP. No audio, UDP-only feeds or H.265. Do not remove camera protection to enable this feature. |

For multiple Moonraker or OctoPrint instances on one computer, enter the complete service root including its port or path prefix. For instance, two servers may be available at `http://192.168.1.50:7125` and `http://192.168.1.50:7126`. Each gets its own tile. Use **Camera angle** to select a named webcam where available. PrintCam accepts compatible same-host webcam paths. Enter the address of an independent camera yourself to use one on another host.

### Specific setups

- **[Snapmaker U1](https://wiki.snapmaker.com/en/FAQ/u1)** uses a dedicated local snapshot path and monitoring session with Klipper-style status. The dashboard reads the active tool, available temperatures and targets for all four nozzles, the bed, speed, flow and fan readings when present. A U1 may expose no general webcam entries even while its own snapshot service works. Start with **Snapmaker LAN**.
- **Bambu Lab** uses model-specific status and video routes. The [community camera reference](https://wiki.openbambu.org/guides/camera-access) describes low-rate JPEG and RTSPS variants. A direct connection needs the correct LAN access code, compatible firmware and available services. Local access can change with [manufacturer policy](https://blog.bambulab.com/updates-and-third-party-integration-with-bambu-connect/). First verify the address. If you already watch the camera in Bambu Studio on Windows, use **Slicer window**.
- **Anycubic Kobra X** defaults to **Slicer window** on Windows. The separate [Anycubic LAN reader](https://pypi.org/project/anycubic-lan/) is experimental for devices already in LAN mode. [Anycubic’s guide](https://help.anycubic.com/en/fdm-3d-printer/anycubic-kobra-x/lan-connection-guide) explains why switching modes interrupts cloud service. The app leaves your settings alone. A Klipper G-code flavour alone does not establish that Moonraker or a direct camera is available.
- **QIDI** profiles use the Moonraker reader with a model-specific starting port.
- **Flashforge** uses [local discovery](https://github.com/Parallel-7/flashforge-api-docs/wiki/Discovery-Protocol) and a [model identifier](https://github.com/Parallel-7/flashforge-api-docs/wiki/Printer-PIDs) to recognise supported Adventurer, AD5X and Creator models. A camera may work separately. The experimental [status reader](https://github.com/Parallel-7/flashforge-api-docs/wiki/HTTP-REST-API) needs a serial number and check code. Verify a detected serial before using it.
- **UltiMaker** can appear via [Bonjour](https://github.com/Ultimaker/Cura/blob/main/plugins/UM3NetworkPrinting/src/Network/ZeroConfClient.py) on supported standalone printers. Reads local [job reports](https://github.com/Ultimaker/Cura/blob/main/cura/PrinterOutput/Models/PrintJobOutputModel.py) on compatible firmware. Check for an available camera separately.

### Windows slicer views

Open **Anycubic Slicer Next → Workbench → Cloud Printer** or **Bambu Studio → Device → Status**. Select the printer and play its video. Leave the window open and unminimised behind PrintCam. Choose **Slicer window**, select that window and use **Adjust areas** if necessary. Drag over the camera, switch to **Status strip**, then select temperatures or job progress. Bambu Studio’s detached camera can be paired with the main window from the same slicer process.

These are views of a selected window. The dashboard cannot control it, verify which printer the slicer is showing or determine whether the video is stale. Keep the correct tab selected. If Studio pauses an idle stream, press Play inside Studio. You can also use an independent local camera on any supported OS.

## Understanding the G-code viewer

Open a local file or drag it onto the app. No commands are sent. The [illustrated guide](GUIDE.md#compare-the-print-with-its-slice) shows the controls.

| Input | What is read |
| --- | --- |
| `.gcode`, `.gco`, `.gc` and their `.gz` versions | Text instructions and recognised comments. |
| Sliced `.3mf` | Select one `Metadata/plate_N.gcode` member from a compatible [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer/blob/main/src/libslic3r/Format/bbs_3mf.cpp) or [Bambu Studio](https://github.com/bambulab/BambuStudio/blob/master/src/libslic3r/Format/bbs_3mf.cpp) export. A geometry-only project has no layers to show. |
| [Prusa binary G-code](https://github.com/prusa3d/libbgcode/blob/main/doc/specifications.md) | Local `.bgcode` version 1. Supports raw, Deflate and Heatshrink 11/4 and 12/4 blocks. Recognises both MeatPack encodings and checks block CRCs when present. Thumbnails are ignored. |
| Active server file | **Printer details → Load G-code** appears for eligible, confirmed local [Moonraker](https://moonraker.readthedocs.io/en/latest/external_api/file_manager/) or [OctoPrint](https://docs.octoprint.org/en/main/api/files.html) jobs. A fresh report must identify a supported plain text file on that same service. You need permission to read it. The download stays in memory and is limited to 128 MiB and three minutes. |

Local input and expanded data are each limited to 512 MiB. Additional limits include 128 plates per project, 4 MiB per binary block and 50,000 layers. A detailed slice can reach the drawing budget of 75,000 segments per layer or 2.5 million overall. A partial preview is labelled.

The viewer draws supported XY extrusions, including common [G2 and G3 arcs](https://marlinfw.org/docs/gcode/G002-G003.html). It cannot predict the physical result, execute printer macros or reproduce every firmware offset. Klipper’s [SET_PRINT_STATS_INFO](https://www.klipper3d.org/G-Codes.html#set_print_stats_info) can give current and total layers. [Marlin M73](https://marlinfw.org/docs/gcode/M073.html) can give percentage and remaining minutes. Orca, Bambu Studio, PrusaSlicer and Cura comments can add details. When markers are absent, the viewer can estimate layers from extrusion heights.

**Follow** requires one matching, current report with the right filename, a compatible layer count when supplied and a known layer. Two same-name jobs are ambiguous. Check the slice yourself before following. Estimated layers and project plates do not offer live follow. For an explicitly loaded server file only, a matching file size and [file position](https://www.klipper3d.org/Status_Reference.html#virtual_sdcard) can give an approximate layer marked `~`. Buffered printer moves can lag the file position. If the job changes, a loaded preview can become a static view.

## How we chose the first models

No public source counts every active printer. The catalogue draws on several different measures.

- [CONTEXT’s entry-level shipment analysis](https://www.contextworld.com/web/guest/quarterly-global-3d-printer-revenues-rise-31-yoy-on-sustained-industrial-rebound-and-unabated-entry-level-momentum) highlighted Bambu Lab, Creality, Elegoo and Anycubic.
- [3D Prima’s 2025 retail report](https://www.3dprima.com/3dprima/blog/3d-prima-wrapped-2025) includes P1S, A1, A1 mini, Ender-3 V3 and Kobra S1.
- [PrintLab’s 2026 classroom survey](https://weareprintlab.com/blog/what-3d-printers-are-schools-using-in-2026/) highlights P1S, A1 mini and Flashforge Adventurer 5M. [Filamentive’s UK survey](https://www.filamentive.com/what-are-the-most-popular-3d-printers-in-the-uk-2025-guide/) also makes the case for Prusa and UltiMaker coverage.

Sales, shipments and survey responses describe different populations. The catalogue is a starting point for community testing, with source links attached to each model.
