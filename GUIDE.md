# A quick tour of PrintCam Station

[Download](https://github.com/postmanpat-303/printcam-station/releases/latest) · [Printer connections](COMPATIBILITY.md) · [Privacy and storage](SECURITY.md) · [Report a printer](https://github.com/postmanpat-303/printcam-station/issues/new?template=printer.yml)

## Try it in a minute

Choose **Try the demo** on the empty wall, or **Demo** below an existing wall. Four simulated prints open in Standard Dark on a fresh install. If you already have printers running in the app, they keep monitoring in the background. Launching with `--demo` starts a separate offline session.

1. Press **1** to enlarge the first camera. Zoom with the wheel, drag to move around the picture and press **0** to fit it again.
2. Press **D** to open **Printer details**. Move along the temperature plot with the pointer or arrow keys. **Demo layers** opens the simulated print at its current layer. Try **Play**, then select **Follow**.
3. Return to the wall with **Esc**. Open **Activity** to find the paused printer. Select **View** to bring it up. Press **F1** on the main wall for all shortcuts.

The pictures below come from that demo. Its example cross-sections illustrate the controls. They cannot be printed.

## Get the right picture

The [connection guide](https://postmanpat-303.github.io/printcam-station/connect.html) shows setup screens for the method you already use. Try [Klipper and Moonraker](https://postmanpat-303.github.io/printcam-station/connect.html#moonraker), [a slicer or manufacturer app](https://postmanpat-303.github.io/printcam-station/connect.html#brand) or [a separate network camera](https://postmanpat-303.github.io/printcam-station/connect.html#camera). Choose **Print these steps** to take the instructions to the workshop.

For a new printer, start with **Discovery**. Select a printer to see what the app has received. If it asks for access, verify the address against the printer before pairing. If it never appears, see the [manual setup guide](COMPATIBILITY.md#setup).

- **Choose a camera.** If the print server offers several compatible cameras, open **Camera angle** on its tile. A selected angle is remembered. Choose **Automatic** to return to the server’s available options.
- **Turn the image.** Open the tile’s **Settings** for orientation or to use an independent local camera. A manual URL replaces the automatic choice. Avoid embedding login details in the address.
- **Arrange printers.** Open **Layout → Arrange cameras**. Drag rows into order or use the move controls. Choose four, six or nine tiles per page. The left and right arrows change pages or move through enlarged views.
- **Rotate through a big workshop.** If the wall has several pages, choose **Layout → Cycle pages** and pick 15, 30 or 60 seconds. PrintCam remembers this choice, pauses rotation when you enlarge a feed and gives you a full interval after you return. The demo has its own layout.

### Watch while slicing

![The mini wall using demo cameras](docs/mini-wall.jpg)

Press **Ctrl+Shift+M** on the full wall to open a compact window. When a camera is enlarged, the mini wall opens on that printer. Select a tile to focus, click again to return, or use the arrows. **On top** asks your desktop to keep this window visible. Window managers vary.

The mini wall reuses existing frames and reports. Opening it does not start four more printer connections. The compact view leaves out job filenames, but your printer labels and camera images remain visible. Windows slicer mirrors stay in the main window.

## Investigate a change

![Simulated activity for a printer waiting for attention and a camera that has reconnected](docs/activity.jpg)

Open **Activity** for current issues, or **History** to filter the latest 200 updates by printer. Clearing history leaves current issues and temperature trends visible. The session ends when PrintCam closes.

For optional notifications, use **Activity → Alerts → Show desktop notifications**. Choose completion, pauses and errors, or connection problems. Set quiet hours and choose **Save alerts**. Messages use the printer’s number. They depend on the app being open and the desktop allowing notifications. A printer that goes straight to idle may never report a completed print.

### Read camera and job status separately

![Simulated Snapmaker U1 job with nozzle and bed history and separate readings for camera and print status](docs/details.jpg)

Open **Printer details** from a tile. A printer can still be sending job information while its picture is stale. The last image time, last status report and suggested next step help you decide what to check.

| What you see | First thing to try |
| --- | --- |
| The tile asks you to connect | Verify the address. Check the local login method, key or pairing code for that printer. |
| Progress works, video doesn’t | Check that the selected camera provides a picture. Try **Automatic** or a different angle. Some setups need an independent camera. |
| Video works, progress doesn’t | A camera alone cannot report a job. Verify the printer service, its port and read permissions. |
| The picture hasn’t changed | Check whether the scene is really still. An identical image is different from receiving no images. |
| A printer changed address | Open **Settings**, review the suggested address and confirm it before reconnecting. |
| A slicer tile shows a different printer | Restore the correct printer and tab in the slicer, restart video there and leave its window open. |
| A removed printer never comes back | **Discovery → Show removed printers again** makes it eligible for discovery again. |

**Copy diagnostics** puts a short summary on your clipboard. Review it before sharing. Add the firmware version and what you expected to see when [reporting a problem](https://github.com/postmanpat-303/printcam-station/issues/new/choose). Keep network addresses, camera URLs, job names, serials and keys private.

## Save a picture or time-lapse

Captures need a fresh, direct camera feed. They exclude desktop and slicer windows. The demo cannot save recordings.

- **One picture** — Open **Photo and time-lapse → Save photo**. Choose a folder. The JPEG uses the oriented camera frame without the on-screen zoom or job labels.
- **Several cameras** — Open **Layout → Save wall photo**. Review the frozen preview, choose which numbered cameras to include and decide whether to show progress. Save one group of up to nine per JPEG. Check the actual images for anything private.
- **A video** — Choose the capture interval, playback speed and time limit, then **Start time-lapse**. Pick a folder for the MP4. For a one-hour print, one new picture every ten seconds makes about 15 seconds at 24 fps. **Each layer** requires a printer reporting its current layer.

Close the panel to keep recording. Select the red **REC** indicator to see elapsed time, frames and any skips, or choose **Stop and save**. Keep the computer awake with free space on the selected drive. The recorder skips duplicate and stale pictures. It finishes at the time limit, after ten minutes without a fresh feed, when changing the camera or closing the app, or at a reported print end if that option is selected. It never parks the print head or pauses the printer for a picture.

## Compare the print with its slice

![Example layer 90 of a simulated gear print](docs/layers.jpg)

Drop a supported file onto PrintCam or press **Ctrl+O**. Choose a plate for a sliced 3MF, then drag the slider or type a layer position. Use **Previous layer** to compare outlines. Scroll to zoom, drag to pan and double-click to fit. Colour by tool or use the slicer’s colours if available.

If the job is on a compatible local print server, open **Printer details → Load G-code** to read its current file on demand. Check that the print and slice match before enabling **Follow**. A tilde marks an estimate. Moving manually or starting playback releases live follow. Read the [format and matching limits](COMPATIBILITY.md#understanding-the-g-code-viewer).

On a Mac, use the shortcuts shown in the app’s **F1** panel. Standard Control shortcuts on other platforms typically use Command on macOS.
