# PrintCam Station

**CCTV for 3D printers. Every printer. One screen.**

A free Windows desktop dashboard for up to six 3D printers. See camera images, filenames and print progress in a single window. Click a camera to enlarge it, then press Esc to return. The app has no motion, heating or print controls.

## Get started

1. Install 64-bit Python 3.13 on Windows 11 with Python on PATH. The build uses the .NET Framework 4.8 compiler included on the test PC.
2. [Download the source](https://github.com/postmanpat-303/printcam-station/archive/refs/heads/main.zip) and extract it to a writable folder.
3. Double-click **Setup.cmd**. It creates a private Python environment, downloads dependencies and compiles the desktop app. For later launches open **PrintCamStation.exe** in that same folder.
4. On first launch, allow about 15 seconds for discovery. Select printers you recognise, choose **Set up selected**, then check the name and IP of each printer. Use **Add manually** for devices that do not advertise themselves.
5. Click a card heading to reconnect or update its settings. Use **Scan network** after adding new devices.

## What works in this preview

| Printer | Discovery | Camera and progress |
| --- | --- | --- |
| Snapmaker U1 | Tested with two machines via mDNS | Tested with local Moonraker access. The camera refreshes about once a second. Progress reflects the fraction of the print file processed. |
| Bambu Lab P2S | Detected via LAN announcements | Slicer view tested. Direct monitoring is experimental and needs the local access code and a reachable LAN live view service. |
| Bambu Lab A1 mini | Detected via LAN announcements | Slicer view tested. Direct monitoring requires the local access code and remains unverified. |
| Anycubic Kobra X | Experimental SSDP discovery. Some printers return no identifying data. | Slicer view tested. Direct mode uses anycubic-lan and requires a printer in LAN mode. Untested on hardware. |

**Automatic camera calibration** fits incoming images to the card without stretching. The dashboard learns the interval between incoming frames and flags stale direct feeds. It does not adjust physical printer calibration or detect print defects.

**Slicer fallback** is optional. For a Bambu printer without a saved code, or a Kobra X without an address, select an open slicer window from the bottom box in setup. Confirm its Device tab shows the intended printer. Keep it open, unminimized and on that tab. The crops assume a roughly 16:9 window and may vary by layout or app version. A title change may require selecting the window again. Idle cameras can sleep. Slicer mirrors do not detect stale frames.

## Local data and trust

Use only on a trusted private network. Discovery listens for advertisements and asks for compatible devices. It does not try addresses in sequence. Check discovered addresses before connecting. No PrintCam account is needed. A slicer may use its own cloud service.

Settings are stored in %LOCALAPPDATA%\PrintCamStation. Windows DPAPI protects saved Bambu codes for the current Windows user. Enter a dash to clear a code. Do not share that folder. Snapmaker uses local HTTP. Bambu status uses certificate trust on first use by address. The experimental P2S video decoder does not independently verify the camera certificate. Avoid port forwarding. Verify conditions at the machine before handling parts.

## Contribute

Run `.venv\Scripts\python.exe -m unittest -v` for discovery tests. Pull requests with additional printer adapters and anonymised discovery fixtures are welcome. When reporting problems, include model, firmware and Windows version. Omit access codes, serials, private URLs and camera images.

Protocol references include [SimplyPrint's Snapmaker guide](https://help.simplyprint.io/en/article/how-to-enable-webcam-streaming-on-the-snapmaker-u1-ia9os7/), [OpenBambu camera documentation](https://wiki.openbambu.org/guides/camera-access) and [anycubic-lan](https://github.com/Nino6689/anycubic-lan). Independent community project. See the [MIT licence](LICENSE) for reuse terms. Dependencies have their own licences.
