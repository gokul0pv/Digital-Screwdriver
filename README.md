# Smart Screw Driver 2.0

By Gokul PV, for Flex. (Formerly KL-TCG Studio 2.0.)

The 2.0 station app: the controller service rewritten in Rust and a control-room interface,
shipped as one `SmartScrewDriver.exe` (about 12.6 MB). It needs nothing else on the PC: no Python, no
.NET, no WebView2, no graphics driver. Copy the exe to a station and run it.

The window is native: [Slint](https://slint.dev) with its software renderer, so every pixel is
drawn by the CPU into a plain Windows window. It works on any Windows 10/11 PC, including ones
without the Edge WebView2 runtime, with a basic display adapter, or over Remote Desktop.

| | 1.x | 2.0 |
|---|---|---|
| Install size | 232 MB (embedded Python + .NET WinUI) | 12.6 MB, one exe |
| Needs on the PC | nothing (bundled) | nothing |
| Controller service | Python, about 13 MB RAM | Rust, about 5 MB RAM |
| Whole app RAM | about 195 MB | about 48 MB |

CPU while the simulator tightens every 4 s, Live screen open: about 2.7 % of one core with
animations off. With them on, about 15 % on a 2× scaled 1380×900 window, which is four times the
pixels of a 1366×768 station screen. Settings › Appearance › Animations turns them off on very
slow PCs.

## Screenshots

| Live, dark | Live, light |
|---|---|
| ![Live dark](docs/screenshots/live-dark.png) | ![Live light](docs/screenshots/live-light.png) |
| **Results** | **Torque** |
| ![Results](docs/screenshots/log.png) | ![Torque](docs/screenshots/torque.png) |
| **Controller** | **Link** |
| ![Controller](docs/screenshots/engineering.png) | ![Link](docs/screenshots/connection.png) |
| **Frames** | **Settings** |
| ![Frames](docs/screenshots/console.png) | ![Settings](docs/screenshots/preferences.png) |

Taken at 1366×768 against `simulator.py`.

## What is the same

- The JSON contract between window and service is the 1.x `kltcg_studio.desktop` contract (the
  1.x Python/WinUI app is removed; it is in the git history). The service tests run against the Rust exe
  (`tests/test_service_parity.py`).
- Settings live in the same `~/.kltcg_studio.json`, so 2.0 starts with the station's saved link,
  passwords and barcode rules. Data goes next to `SmartScrewDriver.exe` (`logs\` with the raw controller
  log and CSV files, `XMLFiles\`); if that folder cannot be written, to `%LOCALAPPDATA%\KltcgStudio`.
- Vendor part XML is byte-for-byte the 1.x format (`<serial>.xml`, CRLF, one count cycle).
- Only the saved default link (RS-232 or LAN) is tried, and nothing changes that default silently.

## The interface

A control-room layout:
- **Header:** job, sequence, program, device, the link LED, theme, sign-in and the clock.
- **Live screen:** the last result, with a screwdriver that turns while the controller tightens and
  stops with the verdict. Also the part (scan box, numbered screw boxes, counters), the torque trace
  with the LO–HI window and target, and the result log.
- **Tabs along the bottom:** Live, Results, Torque, Controller, Link, Frames and Settings
  (Alt+1…7; Esc returns to Live).
- **Controller screen:** the KL-TCG front as it is now beside the parameter tabs: red TORQUE
  digits, the OK / NG / OKALL and Start / Rev / Dis lamps and the 4-line LCM status page, drawn
  from what the controller sends. Clicking a key (or the lamps, TORQUE, LCM) shows how it is used
  on the controller, from its manual.

The layout fits any window from phone width to 4K; 1366×768 and 1024×600 fit without scrolling.
Settings › Appearance has the theme, an Animations switch for very slow PCs, the display size,
and a **Screen edge margin**. Raise the margin if a TV-style panel crops the window's edges when
it is maximized (overscan).

## Run

```bat
dist\SmartScrewDriver.exe                         rem saved default link
dist\SmartScrewDriver.exe --tcp 192.168.1.50:4001 rem LAN endpoint for this launch only
dist\SmartScrewDriver.exe --port COM6             rem serial port for this launch only
dist\SmartScrewDriver.exe --stdio                 rem service only, JSON lines on stdin/stdout
```

Without a controller: `python simulator.py` and then `SmartScrewDriver.exe --tcp 127.0.0.1:7001`.

## Build

`build.bat` builds `dist\SmartScrewDriver.exe` (Rust, GNU toolchain; the `.slint` files are compiled
into the exe by `build.rs`).

`package.bat` (needs Inno Setup 6) builds `dist\SmartScrewDriver-2.0.0-Setup.exe`, a few MB, with
Start menu and desktop shortcuts and an uninstaller. It is optional: the exe runs on its own.
`package.bat nobuild` reuses the built exe. Setup runs as admin by default; "Only for me" installs
without admin.

## License note

Slint is used under its Royalty-free Desktop License 2.0, which asks for an attribution: the
Settings screen shows "interface made with Slint". Keep it there.

The TORQUE digits use DSEG7 Classic by keshikan under the SIL Open Font License 1.1
(`assets/DSEG-LICENSE.txt`).

## Layout

```
src/protocol.rs   frames, parameter maps, torque units (port of kltcg_studio/protocol)
src/engine.rs     serial / TCP / socket:// transport, framing, auto-ack, raw log
src/service.rs    the station service: state, reads/writes, set point, recording, requests
src/record.rs     vendor part XML, CSV auto-save, exports
src/config.rs     settings file shared with 1.x
src/gui.rs        the window: service events -> screen state, callbacks -> service requests,
                  screwdriver replay, torque chart, file pickers, toasts
slint/            the interface (app, live, datalog, torque, controller, connection, console,
                  prefs; theme, widgets, icons, driver, chart)
tests/            service tests (service_tests.py) run against the Rust exe
simulator.py      KL-TCG controller simulator (LAN or socket:// serial) for testing without hardware
docs/PROTOCOL.md  the controller's frame protocol
```

## Tests

```bat
cargo test                                  rem protocol, XML bytes, scan rules, job halves
python tests\test_service_parity.py         rem service tests against the exe (simulator)
```
