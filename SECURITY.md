# Security and privacy

## Reporting a concern

Use [GitHub private vulnerability reporting](https://github.com/postmanpat-303/printcam-station/security/advisories/new) when available. If this repository does not yet offer that form, open a minimal issue asking for a private reporting channel. Do not post exploit details, raw logs, access codes, serial numbers, IP addresses, private photos or configuration files in public. Include the affected app version and platform.

## Network access

- Use PrintCam on a trusted local network. Automatic discovery uses service announcements and manufacturer discovery messages. It does not enumerate addresses. The app accepts private IPv4 addresses for printers and cameras. **Find local IP** looks up one name ending in `.local` over multicast DNS, then asks you to review the resulting address. No printer credential is used to resolve it. Local APIs can use unencrypted HTTP, WebSocket or report streams. They should stay on a network you trust.
- Verify the displayed address before entering any access code. Discovery can be spoofed. Credentials do not move automatically to a newly advertised address. A changed certificate or address should be checked against the printer before reconnecting. Bambu access uses a first-use certificate check and retains a fingerprint for future connections.
- **Discovery** controls the background search. Turning discovery off leaves previously saved monitors running. Select **Remove** on a tile to stop it and suppress automatic re-addition. **Show removed printers again** resets this choice.
- A camera can operate without telemetry and vice versa. A user-provided camera URL must point to a trusted private JPEG, MJPEG or H.264 RTSP source. User-entered RTSP uses TCP without a login. Avoid exposing a camera or disabling its access controls. Use URLs that do not contain passwords, tokens or private identifiers, including in the path. Custom camera requests do not receive printer API keys. Named webcam choices from a print server are restricted to compatible sources on that host. PrusaLink HTTP Digest uses the supplied local login only for the chosen printer service.
- Local monitoring can request status, camera frames or a monitoring session. Some printers only produce frames after a camera wake request. The app contains no print, motion, homing, heating or calibration actions. When you select **Load G-code** it can also read the current job file on the same local Moonraker or OctoPrint server. The app checks a fresh job report first. Redirects and unrelated file paths are rejected. Only use this option on a trusted service.
- Windows slicer views use Desktop Window Manager to display part of the selected window and, when matched, its separate camera panel. Keep that window on the correct tab and printer. Switching tabs or choosing another printer can change what the tile shows. A slicer can contact its own cloud service. The app cannot detect a paused or frozen slicer view. Consider this before sharing your screen.

## Public profile lookup

The first-run choice is optional. Before consent, PrintCam makes no online model requests. **Stay offline** keeps this feature off. You can change your choice in **Discovery**. Opening an external link is a separate action that opens your browser.

With permission, PrintCam may download public JSON from `raw.githubusercontent.com` in [this repository](docs/printers.json) and the [OrcaSlicer profiles directory](https://github.com/OrcaSlicer/OrcaSlicer/tree/main/resources/profiles). GitHub receives the public IP address, the requested paths and normal HTTP metadata. A path can identify a manufacturer or model. The adapter compares names locally and follows only constrained profile paths from a public vendor list. No raw search string, local IP, camera URL, access key, serial, job or image is uploaded. You do not need an AI account. If you turn lookup off, the current request can finish transferring, and further requests stop.

Matching uses a local character-based nearest-neighbour index. Similarity does not prove a model or service. Retrieved details are informational. The app never installs an executable, runs profile G-code, follows a new network address or contacts a printer on the strength of a downloaded profile alone. An existing service announcement can independently start a compatible local monitor.

## Local data

Settings are stored under the signed-in desktop account.

| System | Configuration folder |
| --- | --- |
| Windows | `%LOCALAPPDATA%\PrintCamStation` |
| macOS | `~/Library/Application Support/PrintCamStation` |
| Linux | `$XDG_CONFIG_HOME/printcam-station` or `~/.config/printcam-station` |

`station-v2.json` contains preferences, alert choices, printer names, addresses, user-supplied camera URLs, model and service details, window titles, crop positions, certificate fingerprints and discovery identifiers where applicable. PrusaLink usernames and supplied or discovered Flashforge serial numbers are configuration data. Treat this file as private. If no v2 file exists, PrintCam can import `station-v1.json` or earlier Windows preview settings. It leaves the original files in place. If you remove a camera or clear your settings, remember that older configuration copies may still exist.

Choose **Remember** only on a trusted computer. The supported native stores are Windows Credential Manager, macOS Keychain and Linux Secret Service. If secure storage is unavailable, the credential is kept in memory for the session. Use **Forget saved key** or remove the device before uninstalling to remove saved keys. If the OS vault is unavailable, check it manually.

`model-facts.json` can hold up to 250 public model summaries. Recent results are reused for seven days and remain available offline. To clear that cache, close PrintCam and remove only that file. The viewer reads supported slices in memory. It never writes a downloaded G-code file or expands a project to disk. A recognised model field can offer a local profile. Merely opening a slice does not start an online lookup.

## Activity, alerts and recordings

- Activity stores up to 200 events in memory until you clear it or exit. The temperature graph uses an in-memory sample history. The app does not upload this information.
- **Copy diagnostics** places a short, filtered support summary on the system clipboard. It omits network addresses, keys, serial numbers, printer nicknames, file names and images. Clipboard managers can retain copied text.
- Desktop notifications are off by default. When enabled, messages identify printers by number and use controlled status text. The operating system may retain those messages or display them on a lock screen.
- Photos and time-lapses are off by default. Saving a JPEG or starting an MP4 requires an explicit action and a destination. Recordings use direct camera images. They exclude mirrored windows and audio. The file names contain numbers and timestamps. A wall photo can optionally show progress and status.
- Captures can reveal details of your workshop or printed object. A synced folder may send them to a cloud provider. Choose a suitable location, review images before sharing and remove files manually when they are no longer needed. Removing a tile or uninstalling the app leaves exported media in place.

## Downloads

Use the [official repository releases](https://github.com/postmanpat-303/printcam-station/releases). Compare the published SHA-256 digest with the downloaded file. A checksum detects accidental file changes and is separate from publisher signing. The Windows builds are unsigned. The macOS builds use ad-hoc signing and have not been notarised. If you cannot verify a download or your system blocks it, review and build the source or consult your administrator. Do not turn off system-wide protection.
