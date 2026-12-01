"""Pure helpers to parse, format and validate protocol frames."""

from datetime import datetime
import math


def g(parts, idx, default=""):
    """Safe indexed get from a split frame."""
    try:
        return parts[idx]
    except IndexError:
        return default


def clean_sn(v):
    return v.rstrip("_").strip() if v else ""


def fmt_field(raw, kind, spec=0):
    """Normalise a value into the exact form the controller accepts.

    Evidence from a real capture: writing torque "3.5" was accepted but
    writing "4" was silently rejected and the controller kept its old
    value. So decimal fields must carry a decimal point. Name fields are
    documented as fixed 6-byte strings, so they are padded/truncated.

    A frame appears to be validated as a whole - one malformed field and
    nothing at all changes, which is why a write could look like it
    "partly worked".
    """
    raw = (raw or "").strip()
    if kind == "int":
        try:
            return str(int(round(float(raw))))
        except (ValueError, OverflowError):
            return raw
    if kind == "float":
        dec = 2 if spec is None else spec
        try:
            return f"{float(raw):.{dec}f}"
        except ValueError:
            return raw
    if kind == "text":
        width = spec or 6
        if len(raw) > width:
            return raw[:width]
        return raw + "_" * (width - len(raw))
    return raw


def validate_field(raw, kind, lo, hi):
    """Return an error string, or None when the value is acceptable."""
    if kind in ("choice", "text") or (lo is None and hi is None):
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return "not a number"
    if not math.isfinite(val):
        return "not a finite number"
    if lo is not None and val < lo:
        return f"below minimum {lo:g}"
    if hi is not None and val > hi:
        return f"above maximum {hi:g}"
    return None


def fnum(v, default=0.0):
    try:
        value = float(v)
        return value if math.isfinite(value) else default
    except (TypeError, ValueError):
        return default


def pc_stamp(now=None):
    """Y,M,D,h,m,s,CHK,KEY from the PC clock (CHK = sum, KEY = CHK + 5438).
    The vendor app builds every outgoing frame this way - it never echoes
    the controller's timestamp."""
    n = now or datetime.now()
    chk = n.year + n.month + n.day + n.hour + n.minute + n.second
    return [f"{n.year:04d}", f"{n.month:02d}", f"{n.day:02d}", f"{n.hour:02d}",
            f"{n.minute:02d}", f"{n.second:02d}", str(chk), str(chk + 5438)]


def req101_barcode(body, parts, tool_sn):
    """FIX: the barcode is everything between '<KEY>,' and ',<tool SN>', so
    it may contain commas (e.g. '30439E07-000--00,202108170005'). Reading
    only field 9 cut such barcodes short."""
    key = g(parts, 8)
    if key and tool_sn:
        a = body.find(key + ",")
        if a >= 0:
            a += len(key) + 1
            b = body.find("," + tool_sn, a)
            if b >= 0:
                return body[a:b]
    # tool SN not known yet: drop the last 4 fields (tool SN, dev SN, flag, "")
    return ",".join(parts[9:-4]) if len(parts) > 13 else g(parts, 9)
