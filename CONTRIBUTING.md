# Help more printers work with PrintCam Station

If you have a printer, a short first-hand result can help the next owner. You can also work on the software without owning any of the hardware.

## Report what you saw

1. Start with your usual printer settings. The [interactive connection guide](https://postmanpat-303.github.io/printcam-station/connect.html) shows options for an existing local service, manufacturer application or network camera.
2. Note the printer model, firmware if known, operating system, PrintCam version and connection method. Indicate the point where setup worked or stopped.
3. [Send a printer report](https://github.com/postmanpat-303/printcam-station/issues/new?template=printer.yml). A partial result is useful. For example, discovery may find the model before a local access code is available.

**GitHub issues are public.** Leave out names, serial numbers, addresses, local hostnames, login details, pairing codes, URLs to your cameras and private jobs. Avoid uploading settings, raw logs or workshop photos. *Printer details → Copy diagnostics* provides a short summary you can review first. The [privacy notes](SECURITY.md) explain what stays on your computer.

| Check | What to report |
| --- | --- |
| Discovery | Did the printer appear on its own, ask to connect, or need a manual address? |
| Direct camera | Does the image update? With a direct connection, the slicer may stay closed. |
| Direct print data | Does the job match the printer? Check a layer, temperature or progress change during ordinary use. |
| Windows slicer | Does the correct printer appear in the mirrored view? Which tab was open? |
| Reopening | Does the right printer, camera and angle return after restarting PrintCam? |

There is no need to change printer modes, issue print commands or interrupt a job for a test. Use the synthetic workshop below to simulate a dropped connection.

## Suggest a model or improve a connection

The [model list](docs/printers.json) holds specifications and a suggested connection. The [hardware record](docs/verification.json) tracks what owners actually tried. A printer profile can be useful before anyone has tested the camera.

- Link the manufacturer’s specification or manual. Specify build volume as X, Y and Z in millimetres. Note any model, toolhead or configuration differences. Describe whether the camera is built in, optional or external.
- Reuse an existing connection from [the catalogue](station/catalog.py) only if the printer or a print server actually provides it. A G-code flavour alone cannot establish that the camera or API is available.
- Include a model identifier only if it is common to that model and publicly documented. Never add an individual printer serial number. A new protocol belongs in reviewed application code with simulated responses and a test.
- For a connection change, include a small synthetic example. Keep the camera and job checks independent. A failing camera should leave the last valid progress report available, and a working camera alone cannot prove a print finished.

Maintainers review reports before changing the shared record. Distinguish firmware and platform differences and preserve conflicting observations in the [compatibility notes](COMPATIBILITY.md). Please keep simulation results separate from physical evidence.

## Exercise a whole workshop locally

Follow [the source setup](README.md#run-or-build-from-source) first. Use the project’s Python environment from the repository root.

```sh
python -m unittest discover
python -m tests.workshop --quick --video
python -m tests.workshop --cycles 1 --video
```

The short run takes about 26 seconds. The full exercise takes three minutes per cycle and accepts 1 to 20 cycles. It opens the real Qt dashboard offscreen with nine simulated printers. It uses only temporary settings and loopback ports. Local discovery, online profiles and desktop notifications are disabled. The fixture accepts loopback addresses only inside the test process.

| Simulation | What it exercises |
| --- | --- |
| Moonraker, OctoPrint, PrusaLink, Duet, Flashforge, UltiMaker | HTTP camera and job reads, temperature and progress fields, service-specific authentication |
| Creality and SDCP 3 | WebSocket reports, connection recovery and permitted messages |
| Marlin | Receive-only TCP reporting and reconnection |
| One full cycle | Start, pause, resume, finish, and independent video and status outages on two different tiles |
| Optional `--video` | Four temporary MP4s using layer, 2 s, 5 s and 10 s capture intervals. Every file is decoded before cleanup. |

[The connection test](tests/test_connect_flow.py) opens the real desktop forms, previews two services sharing one address, changes camera angle, reconnects after restart and checks that cancelling a preview leaves no saved printer. [Brand-specific tests](tests/test_brand_clients.py) use simulated Bambu and Anycubic sessions. Those checks cannot confirm a particular printer’s firmware.

## Check the model finder

```sh
python -m tests.profile_check
```

The default command checks that offline searches make no requests. To exercise the live public sources, explicitly use `python -m tests.profile_check --online`. That option reads the public PrintCam catalogue and selected [OrcaSlicer profiles](https://github.com/OrcaSlicer/OrcaSlicer/tree/main/resources/profiles) for four fixed example model names. GitHub can see the public IP and requested files. The check uses a temporary folder, then repeats the lookups offline after reopening the cache.

## Before submitting changes

Run the Python tests and `python printcam.py --self-test`. If you change setup instructions, a printer profile or the website, run `node --test tests/site.cjs` with Node.js 22 or later. Include what you tested and any hardware or system limitations in the pull request. The manual [desktop workflow](.github/workflows/packages.yml) has a tests-only option for maintainers. It checks all five build targets without creating downloads.

The project is [MIT licensed](LICENSE). Please preserve credit for any third-party resources and include their licences in [the notices](NOTICES.md).
