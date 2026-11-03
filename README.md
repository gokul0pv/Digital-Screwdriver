# KL-TCG Studio (Digital Screwdriver)

A desktop data logger and programming tool for **Kilews KL-TCG torque controllers** (electric screwdrivers).
It talks to the controller over RS-232 / USB-serial (or a serial-over-TCP bridge), shows every tightening result
live on an operator dashboard, and records each result against the part's barcode.

I wrote it for a production line where each screw's torque, time and OK/NG result has to be traced to a part
serial number, and where operators and engineers need to change the controller's settings without
using the controller's small front panel.

![Dashboard](docs/screenshots/dashboard-light.png)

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
- **Connects by itself** - finds the controller's serial port at start-up, shows a Connecting screen until it
  is connected, and reconnects when the cable is pulled and plugged back in.
- **UI** - Windows' own font (Segoe UI Variable on Windows 11, Segoe UI on Windows 10), light and dark themes, collapsible sidebar, scales from small panel PCs to 4K, text colours checked against
  WCAG contrast.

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

Python 3.9+ (tested on 3.11, Windows 10).

```bash
git clone https://github.com/gokul0pv/Digital-Screwdriver.git
cd Digital-Screwdriver
pip install -r requirements.txt
```

## How to use

1. **Connect the controller** with an RS-232 / USB-serial cable.
2. Start the app with `python main.py`. A **Connecting** screen appears while the app tries each serial port
   (the last one that worked first) and connects to the one the screwdriver answers on. The screen closes by
   itself once connected. If no controller answers, it keeps trying every few seconds;
   *Continue without controller* opens the app anyway.
3. The status pill at the top right always shows the link: *Searching*, *Connected · COM10*,
   *Controller not found* or *Connection lost*. A dropped link reconnects by itself. Click the pill to open
   **Settings > Connection** (engineer), where the port, baud rate or an Ethernet (TCP) link can be set by hand.
   ```bash
   python main.py --port COM6 --connect                # skip the search, use this port
   python main.py --tcp 192.168.1.50:4001 --connect    # serial-over-TCP bridge
   ```
4. **Operator**: on the *Dashboard* scan the part's barcode (the field is always ready) and tighten. Each result
   appears on the big card, in the counters and in *Data Log*. Results are saved automatically.
5. **Sign in** with the button at the bottom of the sidebar. Choose *Operator* or *Engineer* and enter that
   password. First passwords: operator `1234`, engineer `admin`. The engineer changes both under
   *Settings > Security*.
6. **Operator - Torque Setup**: press **Load from controller**. The page shows the program and step the
   controller is running, with its set torque, HI / LO torque, unit and RPM. Change them and press
   **Write to controller**. Changing the unit converts the numbers so the torque stays the same.
7. **Engineer - Settings**: read the controller's current settings, step, program or job sequence, edit them
   and press **Write to controller**. Step torque is shown in the controller's unit.
8. **Export**: *Data Log* has *Export CSV* / *Export XML*. Auto-saved files go in `logs/` and `XMLFiles/`
   next to the app.

### Try it without a controller

A simulator that behaves like a KL-TCG controller is included:

```bash
python simulator.py                      # listens on 127.0.0.1:7001
python main.py --tcp 127.0.0.1:7001 --connect
```

## Project layout

```
main.py                    entry point
simulator.py               fake controller for testing without hardware
kltcg_studio/
  app.py                   KLTCGStudio class (assembled from the mixins below) and main()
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
python -m unittest tests.test_studio -v     # 52 tests: protocol frames, unit conversion, roles, port search,
                                            # operator torque setup end-to-end, every button A-Z / Z-A,
                                            # screen sizes 760x520 -> 3840x2160, CSV/XML output
python tests/contrast_audit.py              # text contrast, light and dark
python tests/shoot_screenshots.py out_dir 1250x700   # regenerate the screenshots (Windows)
```

The UI tests run against the simulator, so no hardware is needed. They open real windows and take a few minutes.

## Tech

Python, CustomTkinter / Tkinter, pyserial, threading + queues for the I/O thread, Pillow for icons.

## License

MIT (c) 2026 Gokul PV.
