"""Torque units.

The controller always sends and receives step torque in kgf.cm ({CMD121},
{ANS124} and the {ANS116} tool range), whatever unit it is set to. The unit
setting ({CMD103} slot 2 / {ANS108} [12]) only changes what the controller's
screen and the {DATA100} results show. So every torque value typed or shown
in the app has to be converted to and from kgf.cm.
"""

WIRE_UNIT = "kgf.cm"
WIRE_DECIMALS = 2

# {CMD103} / {ANS108} unit codes (settings order)
SETTING_UNITS = {"0": "kgf.m", "1": "N.m", "2": "kgf.cm", "3": "lbf.in"}
SETTING_CODES = {name: code for code, name in SETTING_UNITS.items()}
# {DATA100} [20] uses a different order: 0 kgf.cm, 1 N.m, 2 lbf.in, 3 kgf.m
DATA100_TO_SETTING = {"0": "2", "1": "1", "2": "3", "3": "0"}

# the factors the controller's own PC software uses, so both show the same
_FROM_WIRE = {"kgf.m": 0.01, "N.m": 0.0980392156, "kgf.cm": 1.0, "lbf.in": 0.86805}
_TO_WIRE = {"kgf.m": 100.0, "N.m": 10.2, "kgf.cm": 1.0, "lbf.in": 1.152}
# enough decimals to show one wire step (0.01 kgf.cm) in each unit
DECIMALS = {"kgf.m": 4, "N.m": 3, "kgf.cm": 2, "lbf.in": 2}


def decimals(unit):
    return DECIMALS.get(unit, WIRE_DECIMALS)


def from_wire(kgfcm, unit):
    return float(kgfcm) * _FROM_WIRE.get(unit, 1.0)


def to_wire(value, unit):
    return float(value) * _TO_WIRE.get(unit, 1.0)


def wire_to_display(raw, unit):
    """'3.06' (kgf.cm) -> '2.66' in lbf.in. Text that is not a number is kept."""
    try:
        return f"{from_wire(raw, unit):.{decimals(unit)}f}"
    except (TypeError, ValueError):
        return raw


def display_to_wire(raw, unit):
    """'2.66' (lbf.in) -> '3.06' kgf.cm, formatted the way the controller wants."""
    try:
        return f"{to_wire(raw, unit):.{WIRE_DECIMALS}f}"
    except (TypeError, ValueError):
        return raw


def convert_display(raw, old, new):
    """Re-express a shown value in another unit (same physical torque)."""
    if old == new:
        return raw
    try:
        return wire_to_display(to_wire(raw, old), new)
    except (TypeError, ValueError):
        return raw
