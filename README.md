# KL-TCG Studio (Digital Screwdriver)

A desktop data logger and programming tool for **Kilews KL-TCG torque controllers** (electric screwdrivers).
It connects over RS-232 / USB-serial or a LAN TCP endpoint carrying KL-TCG frames, shows tightening results
live on an operator dashboard, and records each result against the part's barcode.

I wrote it for a production line where each screw's torque, time and OK/NG result has to be traced to a part
serial number, and where operators and engineers need to change the controller's settings without
using the controller's small front panel.

The Windows app uses native WinUI 3 controls, Desktop Acrylic and the existing KL-TCG protocol engine.

## KL-TCG Studio 2.0

2.0 (in [`v2/`](v2/README.md)) is one `KltcgStudio.exe` of about 1.5 MB: the controller service rewritten in
Rust and a new control-room interface. Build, setup and details: [v2/README.md](v2/README.md).

![Live screen: the screwdriver turns while the controller tightens](v2/docs/concepts/real-app.gif)

| Live, dark | Live, light |
|---|---|
| ![Live dark](v2/docs/screenshots/live-dark.png) | ![Live light](v2/docs/screenshots/live-light.png) |
| **Results** | **Torque** |
| ![Results](v2/docs/screenshots/log.png) | ![Torque](v2/docs/screenshots/torque.png) |
| **Controller** | **Link** |
| ![Controller](v2/docs/screenshots/engineering.png) | ![Link](v2/docs/screenshots/connection.png) |
| **Frames** | **Settings** |
| ![Frames](v2/docs/screenshots/console.png) | ![Settings](v2/docs/screenshots/preferences.png) |

The sections below describe the 1.x app (WinUI and classic interfaces).

## Features

- **Operator dashboard** - big OK / NG / OK ALL result card, counters, the **set torque** and **torque unit** the
  tool is running with, the last torque, screw count, time and thread, live torque curve and recent results. A barcode scanner works with no click and no Enter key: a scan is taken as soon
  as the scanner stops typing.
- **Traceability** - every result is logged to a CSV file and to one XML file per scanned part
  (`<barcode>_<timestamp>.xml`). Barcode format (length, prefix, upper-case) is checked before a part is accepted.
- **Two user levels, two passwords**
  - *Operator*: the **Torque Setup** page only - set torque, HI / LO torque, torque unit and RPM of the step the
    controller is running. Load reads them from the controller, Write sends them back, and profiles save and load.
  - *Engineer*: everything, including controller settings, tightening step, program, job sequence (50 sequences)
    and the raw console. Value-range validation means a bad value is never sent. Profiles save and load as JSON.
- **Torque units done right** - the controller keeps step torque in kgf.cm internally whatever unit it shows.
  The app reads the controller's unit (kgf.cm, kgf.m, N.m, lbf.in) and converts every torque value on the way in
  and out, so what you type and read matches the controller's own screen.
- **Raw console** - send and inspect protocol frames for diagnosis.
- **Robust link** - duplicate results are filtered (the controller repeats a result until the PC acknowledges it) and every frame sent carries a valid checksum and key.
- **Connects by itself** - starts with the saved RS-232 or LAN preference and reconnects after a link drop.
- **Native Windows UI** - adaptive navigation, system/light/dark themes, optional Desktop Acrylic and virtualized
  data-log rows. Connection attempts, controller I/O and file logging run outside the window process.

### Classic interface screenshots

| Start-up: connecting | Settings > Connection |
|---|---|
| ![Connecting](docs/screenshots/connecting.png) | ![Connection](docs/screenshots/settings-connection.png) |

| Torque Setup (operator) | Dashboard (dark) |
|---|---|
| ![Torque Setup](docs/screenshots/torque-setup.png) | ![Dashboard dark](docs/screenshots/dashboard-dark.png) |

| Data log | Settings (dark) |
|---|---|
| ![Data log](docs/screenshots/data-log.png) | ![Settings](docs/screenshots/settings-device-dark.png) |

| Job sequence | Advanced console |
|---|---|
| ![Job sequence](docs/screenshots/settings-job-sequence.png) | ![Console](docs/screenshots/advanced-console.png) |

## Install

The WinUI app requires Windows 10 build 19041 or newer on x64, Python 3.9+ and `pyserial`.
The app uses the x64 .NET 8 Runtime. Install the x64 .NET 8 SDK to build from source. The build includes the Windows App SDK runtime.

```bash
git clone https://github.com/gokul0pv/Digital-Screwdriver.git
cd Digital-Screwdriver
python -m pip install -r winui/backend-requirements.txt
run.bat
```

Use `dotnet build winui/KltcgStudio.csproj -c Release` after editing source files. Use
`python main.py --classic` for the original interface after installing `requirements.txt`.

## How to use

1. Start the app with `run.bat` or `python main.py`. The dashboard opens immediately and the status button shows the connection attempt.
2. Sign in as Engineer, open **Connection** and choose **RS-232** or **LAN** under **Default connection**.
   For RS-232, enter the COM port or leave it blank to detect the controller. For LAN, enter the address and TCP port.
3. Select **Save and connect**. With automatic connection enabled, the app uses the saved selection on startup and retries a dropped link.
   **Disconnect** stops retries for the current session. These commands can override the saved endpoint for one launch.
   ```bash
   python main.py --port COM6
   python main.py --tcp 192.168.1.50:4001
   ```
   The LAN endpoint must carry the bidirectional KL-TCG protocol. The simulator verifies TCP writes and read-back.
   A transparent serial-to-LAN bridge forwards the same frames and keeps RS-232 as the controller’s output setting.
   Direct controller LAN behavior depends on its model, firmware and configured endpoint. Setting the app’s default
   connection never changes the controller’s **Output Select** parameter.

   **Preferences > Appearance** includes a **Native window blur** toggle for stations that use a solid background.
4. **Operator**: on the *Dashboard* scan the part's barcode (the field is always ready) and tighten. Each result
   appears on the big card, in the counters and in *Data Log*. Results are saved automatically.
5. **Sign in** with the button at the bottom of the sidebar. Choose *Operator* or *Engineer* and enter that
   password. First passwords: operator `1234`, engineer `admin`. The engineer changes both under
   **Preferences > Change password**.
6. **Operator - Torque Setup**: press **Load from controller**. The page shows the program and step the
   controller is running, with its set torque, HI / LO torque, unit and RPM. Change them and press
   **Write to controller**. Changing the unit converts the numbers so the torque stays the same.
7. **Engineer - Controller**: read the controller's current settings, step, program or job sequence, edit them
   and press **Write to controller**. Step torque is shown in the controller's unit.
8. **Export**: *Data Log* has *Export CSV* / *Export XML*. Auto-saved files go in `logs/` and `XMLFiles/`
   next to the source checkout when running through `run.bat`. Direct executable launches use
   `%LOCALAPPDATA%/KltcgStudio` as the default data directory.

### Try it without a controller

A simulator that behaves like a KL-TCG controller is included:

```bash
python simulator.py                      # listens on 127.0.0.1:7001
python main.py --tcp 127.0.0.1:7001
```

## Project layout

```
main.py                    Windows launcher (use --classic for Tk)
winui/                     WinUI 3 window and private controller-service client
simulator.py               fake controller for testing without hardware
kltcg_studio/
  desktop.py               controller service for WinUI
  app.py                   classic KLTCGStudio window
  config.py                saved settings (password hash, barcode rules, folders)
  protocol/
    constants.py           parameter maps, write templates
    units.py               torque unit codes and kgf.cm conversions
    frames.py              parse / format / validate frames (pure functions)
    transport.py           serial and TCP behind one interface
    detect.py              find the controller's serial port
    engine.py              receive thread, acknowledgements, command sending
  logic/
    connection.py          automatic port search, connect / disconnect, reconnect
    torque.py              torque unit, dashboard set point, operator torque setup
    receiver.py            incoming frame -> UI and log updates
    commands.py            build and send controller write/read commands
    recording.py           CSV auto-save, XML per barcode, exports
    session.py             counters, barcode, table actions
  ui/
    theme.py               colours, fonts, icons
    widgets.py             tiles, status banner, torque chart, form rows, auto-scale
    connecting.py          start-up "Connecting" screen
    connection_tab.py      Settings > Connection
    shell.py topbar.py dashboard.py datalog.py operator.py settings.py advanced.py
    scanning.py auth.py    (auth.py: operator / engineer sign-in)
tests/                     unit + UI tests, contrast audit, screenshot driver
docs/                      PROTOCOL.md, CHANGELOG.md, screenshots
```

The command set follows the Kilews KL-TCG hardware manual and was verified on a real controller. It is documented in [docs/PROTOCOL.md](docs/PROTOCOL.md).

## Tests

```bash
python -m unittest tests.test_desktop -v    # saved transport, LAN write/read-back and reconnect
python -m unittest tests.test_studio -v     # 52 tests: protocol frames, unit conversion, roles, port search,
                                            # operator torque setup end-to-end, every button A-Z / Z-A,
                                            # screen sizes 760x520 -> 3840x2160, CSV/XML output
python tests/contrast_audit.py              # text contrast, light and dark
python tests/shoot_screenshots.py out_dir 1250x700   # regenerate the screenshots (Windows)
```

The UI tests run against the simulator, so no hardware is needed. They open real windows and take a few minutes.

## Tech

WinUI 3 with .NET 8 and Windows App SDK, Python with pyserial for the controller service.
The classic interface uses CustomTkinter and Pillow.

## License

MIT (c) 2026 Gokul PV.
