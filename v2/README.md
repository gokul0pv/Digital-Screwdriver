# KL-TCG Studio 2.0

The 2.0 station app: the controller service rewritten in Rust and a new control-room interface,
shipped as one `KltcgStudio.exe` (about 1.5 MB). It needs no Python and no .NET.

| | 1.x | 2.0 |
|---|---|---|
| Install size | 232 MB (embedded Python + .NET WinUI) | 1.5 MB, one exe |
| Window up after start | 0.5 s | 0.5 s |
| Controller service | Python, about 13 MB RAM | Rust, about 5 MB RAM |
| Whole app RAM (1366×728 window) | about 195 MB | about 400 MB (WebView2 engine) |

2.0 renders through the Microsoft Edge WebView2 runtime, which is part of Windows 10/11. That
engine is where the extra RAM goes. The interface was chosen with that known.

## Screenshots

![Live screen: the screwdriver turns while the controller tightens](docs/concepts/real-app.gif)

| Live, dark | Live, light |
|---|---|
| ![Live dark](docs/screenshots/live-dark.png) | ![Live light](docs/screenshots/live-light.png) |
| **Results** | **Torque** |
| ![Results](docs/screenshots/log.png) | ![Torque](docs/screenshots/torque.png) |
| **Controller** | **Link** |
| ![Controller](docs/screenshots/engineering.png) | ![Link](docs/screenshots/connection.png) |
| **Frames** | **Settings** |
| ![Frames](docs/screenshots/console.png) | ![Settings](docs/screenshots/preferences.png) |

Taken at 1380×900 from the built-in demo controller (`ui\dist\index.html`).

## What is the same

- The JSON contract between window and service is the 1.x `kltcg_studio.desktop` contract. The
  1.x service tests run unchanged against the Rust exe (`tests/test_service_parity.py`).
- Settings live in the same `~/.kltcg_studio.json`, so 2.0 starts with the station's saved link,
  passwords and barcode rules. Data goes to `%LOCALAPPDATA%\KltcgStudio` (`logs\`, `XMLFiles\`).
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

The layout fits any window from phone width to 4K; 1366×768 and 1024×600 fit without scrolling.
Settings › Appearance has the theme, an Animations switch for very slow PCs, the display size,
and a **Screen edge margin**. Raise the margin if a TV-style panel crops the window's edges when
it is maximized (overscan).

## Run

```bat
dist\KltcgStudio.exe                         rem saved default link
dist\KltcgStudio.exe --tcp 192.168.1.50:4001 rem LAN endpoint for this launch only
dist\KltcgStudio.exe --port COM6             rem serial port for this launch only
dist\KltcgStudio.exe --stdio                 rem service only, JSON lines on stdin/stdout
```

Without a controller: `python ..\simulator.py` and then `KltcgStudio.exe --tcp 127.0.0.1:7001`.
Opening `ui\dist\index.html` in a browser plays a built-in demo controller
(`?theme=dark&role=engineer&page=log`).

`KLTCG_BROWSER_ARGS=--disable-gpu` works around a broken graphics driver.

## Build

`build.bat` builds the interface (Svelte 5 + Vite, embedded into the exe as one page) and then
the Rust exe. The result is `dist\KltcgStudio.exe`.

`package.bat` (needs Inno Setup 6) builds `dist\KltcgStudio-2.0.0-Setup.exe`, about 300 MB. It
carries Microsoft's offline WebView2 Runtime installer (cached in
`%LOCALAPPDATA%\KltcgDownloads`, signature checked) and installs it only on PCs that lack the
runtime, so stations without internet work too. `package.bat nobuild` reuses the built exe.
Setup runs as admin by default; "Only for me" installs without admin. `/ForceWebView2=1` runs the
bundled runtime installer even when the runtime is present (for testing setup).

## Layout

```
src/protocol.rs   frames, parameter maps, torque units (port of kltcg_studio/protocol)
src/engine.rs     serial / TCP / socket:// transport, framing, auto-ack, raw log
src/service.rs    the station service: state, reads/writes, set point, recording, requests
src/record.rs     vendor part XML, CSV auto-save, exports
src/config.rs     settings file shared with 1.x
src/window.rs     WebView2 window, file pickers, theme, page served from inside the exe
ui/               Svelte interface (pages/, components/, lib/)
tests/            1.x service tests run against the Rust exe
```

## Tests

```bat
cargo test                                  rem protocol, XML bytes, scan rules, job halves
python tests\test_service_parity.py         rem 1.x service tests against the exe (simulator)
cd ui && npx svelte-check                   rem types
```
