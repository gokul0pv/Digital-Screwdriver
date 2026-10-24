# KL-TCG serial protocol (as implemented in KL-TCG Studio)

Commands follow the Kilews KL-TCG hardware manual; frame details were checked against captured traffic from a real KL-TCG controller.
Source of truth for the code is `kltcg_studio.py` (`ProtocolEngine`).

## Transport
RS-232 / USB-serial, 115200 baud, 8N1, ASCII, one `\n`-terminated line per read. The controller can also be
reached through a serial-over-TCP bridge (the app's "Ethernet (TCP)" mode). Several frames can share one line.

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

## Result status
`OK`, `OKALL` (counts as OK too), `NG...` (counts as NG), `REV...` (reverse, not counted).

## Testing without hardware
`simulator.py` is a fake controller that speaks this protocol over TCP (see the README).
