# KL-TCG Studio (Digital Screwdriver)

A desktop data logger and programming tool for **Kilews KL-TCG torque controllers** (electric screwdrivers).
It talks to the controller over RS-232 / USB-serial (or a serial-over-TCP bridge), shows every tightening result
live on an operator dashboard, and records each result against the part's barcode.

I wrote it for a production line where each screw's torque, time and OK/NG result has to be traced to a part
serial number, and where supervisors need to change the controller's tool, program and job settings without
using the controller's small front panel.

![Dashboard](docs/screenshots/dashboard-light.png)

## Features

- **Operator dashboard** - big OK / NG / OK ALL result card, counters, torque, screw count, time and thread, live
  torque curve and recent results. A barcode scanner works with no click and no Enter key: a scan is taken as soon
  as the scanner stops typing.
- **Traceability** - every result is logged to a CSV file and to one XML file per scanned part
  (`<barcode>_<timestamp>.xml`). Barcode format (length, prefix, upper-case) is checked before a part is accepted.
- **Controller programming** (supervisor password) - controller settings, tightening step, program, job sequence
  (50 sequences), with value-range validation so a bad value is never sent. Profiles can be saved and loaded as JSON.
- **Raw console** - send and inspect protocol frames for diagnosis.
- **Robust link** - duplicate results are filtered (the controller repeats a result until the PC acknowledges it) and every frame sent carries a valid checksum and key.
- **UI** - light and dark themes, collapsible sidebar, scales from small panel PCs to 4K, text colours checked against
  WCAG contrast.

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
2. Start the app:
   ```bash
   python main.py                      # then pick the port in the top bar
   python main.py --port COM6 --connect
   python main.py --tcp 192.168.1.50:4001 --connect   # serial-over-TCP bridge
   ```
3. In the top bar choose **Serial** (port + baud, default 115200) or **Ethernet (TCP)**, then press **Connect**.
   The status pill turns green when the controller answers.
4. **Operator**: on the *Dashboard* scan the part's barcode (the field is always ready) and tighten. Each result
   appears on the big card, in the counters and in *Data Log*. Results are saved automatically.
5. **Supervisor**: press the lock button and enter the password to open *Settings* and *Advanced*.
   The first password is `admin` - change it under *Settings > Security*. There you can read the controller's
   current settings, edit them and press **Write to controller**.
6. **Export**: *Data Log* has *Export CSV* / *Export XML*. Auto-saved files go in `logs/` and `XMLFiles/`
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
    constants.py           unit tables, parameter maps, write templates
    frames.py              parse / format / validate frames (pure functions)
    transport.py           serial and TCP behind one interface
    engine.py              receive thread, acknowledgements, command sending
  logic/
    connection.py          connect / disconnect
    receiver.py            incoming frame -> UI and log updates
    commands.py            build and send controller write/read commands
    recording.py           CSV auto-save, XML per barcode, exports
    session.py             counters, barcode, table actions
  ui/
    theme.py               colours, fonts, icons
    widgets.py             tiles, status banner, torque chart, form rows, auto-scale
    shell.py topbar.py dashboard.py datalog.py settings.py advanced.py scanning.py auth.py
tests/                     unit + UI tests, contrast audit, screenshot driver
docs/                      PROTOCOL.md, CHANGELOG.md, screenshots
```

The command set follows the Kilews KL-TCG hardware manual and was verified on a real controller. It is documented in [docs/PROTOCOL.md](docs/PROTOCOL.md).

## Tests

```bash
python -m unittest tests.test_studio -v     # 34 tests: protocol frames, every button A-Z / Z-A,
                                            # screen sizes 760x520 -> 3840x2160, CSV/XML output
python tests/contrast_audit.py              # text contrast, light and dark
python tests/shoot_screenshots.py out_dir 1250x700   # regenerate the screenshots (Windows)
```

The UI tests run against the simulator, so no hardware is needed. They open real windows and take a few minutes.

## Tech

Python, CustomTkinter / Tkinter, pyserial, threading + queues for the I/O thread, Pillow for icons.

## License

MIT (c) 2026 Gokul PV. The bundled Inter font is under the SIL Open Font License (`fonts/Inter-LICENSE.txt`).
