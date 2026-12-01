# KL-TCG serial protocol (as implemented in KL-TCG Studio)

Commands follow the Kilews KL-TCG hardware manual; frame details were checked against captured traffic from a real KL-TCG controller.
The shared engine is `kltcg_studio/protocol/engine.py`.

## Transport
RS-232 / USB-serial, 115200 baud, 8N1, ASCII, one `\n`-terminated line per read. The controller can also be
reached through a transparent serial-over-TCP bridge using the app’s LAN mode. The LAN connection sends the
same commands and requires a KL-TCG reply before it enables writes. The controller's native Ethernet port
must expose a compatible bidirectional endpoint. Several frames can share one line.

## Frame
```
{HDR,YYYY,MM,DD,hh,mm,ss,CHK,KEY,<payload...>}
```
`CHK` = YYYY+MM+DD+hh+mm+ss, `KEY` = `CHK + 5438`. Outbound frames carry the PC clock.

## Controller -> PC
| Frame | Meaning | Reply |
|---|---|---|
| `DATA100` | tightening result (torque, time, thread, screw count, OK/NG status, device count) | `CMD100` ack |
| `DATA101` | torque curve points | none |
| `REQ100` | periodic status (mode, firmware, enabled, error code) | `CMD100` |
| `REQ101` | barcode scanned on the controller | `CMD100` |
| `ANS108` / `ANS116` / `ANS124` | controller settings / tool info / parameter read-back | `CMD100` |
| `ANS103/121/122/123/126` | write acknowledged | none |

The controller repeats a `DATA100` until it is acknowledged, so a result is recorded only when its device
count differs from the last one logged.

## PC -> controller
| Frame | Purpose |
|---|---|
| `CMD100` | acknowledge |
| `CMD103` | write controller settings (16 slots) |
| `CMD108` / `CMD116` / `CMD124` | read settings / tool info / parameters |
| `CMD121` | write tightening step |
| `CMD122` | write program |
| `CMD123` | write job sequence (two frames: sequences 1-25 and 26-50) |
| `CMD151` | enable / disable tool, clear, confirm error, reset |

## Torque units
The controller keeps step torque in **kgf.cm on the wire** (`CMD121`, `ANS124` step, `ANS116` tool range),
whatever unit it is set to. The unit setting only changes the controller's screen and the `DATA100` result.

| Unit | `CMD103` / `ANS108` code | `DATA100` code | kgf.cm -> unit | unit -> kgf.cm |
|---|---|---|---|---|
| kgf.m | 0 | 3 | x 0.01 | x 100 |
| N.m | 1 | 1 | x 0.0980392156 | x 10.2 |
| kgf.cm | 2 | 0 | x 1 | x 1 |
| lbf.in | 3 | 2 | x 0.86805 | x 1.152 |

Sending a value typed in lbf.in without converting it sets the wrong torque (e.g. 5.00 lbf.in sent as-is is
5.00 kgf.cm = 4.34 lbf.in).

## Result status
`OK`, `OKALL` (counts as OK too), `NG...` (counts as NG), `REV...` (reverse, not counted).

## Testing without hardware
`simulator.py` is a fake controller that speaks this protocol over TCP (see the README).
