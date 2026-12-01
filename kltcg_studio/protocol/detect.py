"""Find the controller: try each serial port and wait for a KL-TCG frame."""

import time
from .engine import ProtocolEngine
from .frames import pc_stamp
from .transport import serial

# frames a KL-TCG controller sends; anything else on a port is not ours
KNOWN = (b"{REQ100", b"{REQ101", b"{DATA100", b"{DATA101", b"{ANS")


def candidate_ports(preferred=""):
    """Serial ports to try: the last good one first, then USB adapters."""
    if serial is None:
        return []
    ports = list(serial.tools.list_ports.comports())
    ports.sort(key=lambda p: (p.device != preferred,
                              "USB" not in (p.hwid or "").upper(), p.device))
    return [p.device for p in ports]


def _heard(port, seconds):
    end, buf = time.monotonic() + seconds, b""
    while time.monotonic() < end:
        buf = (buf + port.read(256))[-512:]
        if any(k in buf for k in KNOWN):
            return True
    return False


def probe(url, baud, listen=1.2, answer=1.8):
    """True when a KL-TCG controller is on this port.

    Listens first. A quiet controller is sent one CMD100 acknowledge, the
    frame the controller's own software opens with (it answers with its
    REQ100 status), then listened to again."""
    if serial is None:
        return False
    try:
        port = serial.serial_for_url(url, baudrate=baud, timeout=0.2, write_timeout=0.5)
    except (serial.SerialException, OSError, ValueError):
        return False
    try:
        if _heard(port, listen):
            return True
        ack = ProtocolEngine.build("CMD100", pc_stamp() + ["1", "1"])
        port.write((ack + "\r\n").encode("ascii"))
        return _heard(port, answer)
    except (serial.SerialException, OSError):
        return False
    finally:
        try:
            port.close()
        except Exception:
            pass


def find_controller(ports, baud, on_try=None):
    """The first port in `ports` with a controller on it, or None."""
    for url in ports:
        if on_try:
            on_try(url)
        if probe(url, baud):
            return url
    return None
