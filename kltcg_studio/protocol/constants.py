"""Protocol tables: units, parameter maps and write templates."""


# ---------------------------------------------------------------------------
# Protocol tables (manual + observed on real hardware)
# ---------------------------------------------------------------------------
TORQUE_UNITS = {"0": "kgf.cm", "1": "N.m", "2": "lbf.in", "3": "kgf.m"}
INCDEC = {"0": "INC", "1": "DEC"}
OPERATION_MODE = {"0": "ADV", "1": "STD", "2": "ALI", "3": "SET"}
TOOL_STOP = {
    "0": "None", "1": "NS", "2": "AS", "3": "E3", "4": "E4", "5": "E5",
    "7": "E7", "8": "E8", "9": "E9", "A": "EPC", "B": "ESC", "C": "ES",
    "D": "Er", "E": "C1", "F": "C2", "G": "C4", "H": "C5", "I": "EOC",
    "J": "BS", "K": "Confirm", "L": "Clear",
}

# DATA100 field indices (verified against real capture + vendor app UI)
D100 = dict(Y=1, M=2, D=3, h=4, m=5, s=6, chk=7, key=8, devtype=9, devid=10,
            toolsn=11, devsn=12, count=13, job=14, seq=15, progunit=16,
            progname=17, seltool=18, torque=19, tqunit=20, ftime=21,
            fthread=22, screw=23, incdec=24, status=25, toolstop=26,
            lifetime=27)

# REQ100 field indices (per manual section 11)
R100 = dict(Y=1, M=2, D=3, h=4, m=5, s=6, chk=7, key=8, devid=11, toolsn=12,
            devsn=13, opmode=14, seqmode=15, job=16, seq=17, seltool=18,
            progunit=19, devtype=20, toolconn=21, devver=22, toolver=23,
            toolen=24, toolstop=25, screw=26, instr=27)

# ---------------------------------------------------------------------------
# Parameter maps decoded from the real vendor-app capture (2026-09-02).
# Each entry: (UI label, payload index, kind, choices/None)
# Payload index counts from 0 AFTER the 8 header fields (Y M D h m s chk key).
# ---------------------------------------------------------------------------
DIR_CHOICES = {"CW  (code 1)": "1", "CCW  (code 0)": "0"}
TARGET_CHOICES = {"Torque  (2)": "2", "Turns  (1)": "1"}
ONOFF = {"OFF": "0", "ON": "1"}
NG_STOP = {"OFF": "0", **{str(i): str(i) for i in range(1, 10)}}

# {CMD121,...} Tightening Step write.
TS_MAP = [
    ("Step",             1,  "int",   None,        0,    1,    250),
    ("Step Name",        2,  "text",  None,        6,    None, None),
    ("RPM",              3,  "int",   None,        0,    1,    99999),
    ("Target",           4,  "choice", TARGET_CHOICES, None, None, None),
    ("Thread condition", 6,  "float", None,        1,    0.0,  999.9),
    ("Torque condition", 7,  "float", None,        2,    0.0,  499.99),
    ("Direction",        8,  "choice", DIR_CHOICES, None, None, None),
    ("Delay Time",       9,  "float", None,        1,    0.0,  9.9),
    ("HI Thread",        10, "float", None,        1,    0.1,  999.9),
    ("LO Thread",        11, "float", None,        1,    0.0,  999.8),
    ("HI Torque",        12, "float", None,        2,    0.01, 499.99),
    ("LO Torque",        13, "float", None,        2,    0.0,  499.98),
]
# step fields that carry torque: kgf.cm on the wire (see protocol/units.py)
TS_TORQUE_FIELDS = ("Torque condition", "HI Torque", "LO Torque")
TS_TEMPLATE = ["1", "1", "******", "980", "2", "0.000", "999.9", "3.06", "1",
               "0.8", "999.9", "0.0", "4.00", "2.00", "10", "10", "0", "0",
               "0", "1", ""]

# {CMD122,...} Tightening Program write.
# FIX (from the decompiled vendor app, CMD122()): slot 3 is the Reverse
# Parameter, the five steps are slots 4-8, slot 11 is OK ALL Stop (0/1) and
# slot 12 is NG Stop (OFF/1-9). The old map was one slot off for the steps
# and had the two stop fields swapped.
#   payload[13..15] = calibration formula slope / intercept / offset - must
#                     come from a {CMD124,..,4,..} read, never a constant.
#   payload[16]     = REC laps bit string, only sent on firmware >= 2.004.
TP_MAP = [
    ("Program",           1,  "int",   None,  0, 1, 99),
    ("Program Name",      2,  "text",  None,  6, None, None),
    ("Reverse Parameter", 3,  "int",   None,  0, 0, 250),
    ("First Step",        4,  "int",   None,  0, 0, 250),
    ("Second Step",       5,  "int",   None,  0, 0, 250),
    ("Third Step",        6,  "int",   None,  0, 0, 250),
    ("Fourth Step",       7,  "int",   None,  0, 0, 250),
    ("Fifth Step",        8,  "int",   None,  0, 0, 250),
    ("OK ALL Alarm Time", 9,  "float", None,  1, 0.0, 9.9),
    ("OK One Alarm Time", 10, "float", None,  1, 0.0, 9.9),
    ("OK ALL Stop",       11, "choice", ONOFF, None, None, None),
    ("NG Stop",           12, "choice", NG_STOP, None, None, None),
]
TP_TEMPLATE = ["1", "2", "******", "1", "1", "0", "0", "0", "0", "1.0", "9.9",
               "0", "0", "164", "-164", "0", "11111", "1", ""]
TP_FORMULA_SLOTS = (13, 14, 15)
TP_REC_SLOT = 16
REC_FIRMWARE = 2.004
# {ANS124} step read-back carries KP/KI/torque-increase/slope one slot later
# than the {CMD121} write (read 15..18 -> write 14..17).
TS_READ_EXTRA = {14: 15, 15: 16, 16: 17, 17: 18}

# {CMD123,...} Job Sequence write.
# FIX (from the decompiled vendor app, CMD123Hi/CMD123Lo): a job is written
# as TWO frames, one second apart:
#   payload[0]      = "1"
#   payload[1]      = job number
#   payload[2]      = half: 0 = sequences 1-25, 1 = sequences 26-50
#   payload[3..52]  = 25 pairs of (program TP, repeat count TR)
#   payload[53]     = RETRACT (reverse-button) direction (0 CCW, 1 CW)
#   payload[54]     = retract force level (0-9)
#   payload[55]     = retract RPM
#   payload[56]     = "1"
# The old single frame put sequence 1's program into the "half" slot and
# had no repeat counts at all.
JS_SEQ_COUNT = 50
JS_HALF = 25
JS_RETRACT_DIR = 53
JS_RETRACT_FORCE = 54
JS_RETRACT_RPM = 55

# {CMD103,...} Controller settings write (16 fields, no trailing comma).
#
# FIX (from the decompiled vendor app, TCG_CMD103): every slot is now known.
# Slot 2 is the torque unit and slot 7 is OUTPUT SELECT (WIFI/LAN/RS232) -
# the old map wrote the unit into slot 7, which could switch the controller
# off RS232. Note the settings unit order (Kgf-m, N-m, Kgf-cm, Lb-in) is
# different from the DATA100 unit order, and Start Signal is inverted
# (MOTOR is sent as 1).
CTRL_MAP = [
    ("Device ID",      1,  "int",    None, 0, 1, 250),
    ("Torque Unit",    2,  "choice", {"Kgf-m": "0", "N-m": "1", "Kgf-cm": "2",
                                      "Lb-in": "3"}, None, None, None),
    ("Gate Mode",      3,  "choice", {"None": "0", "Once": "1", "Twice": "2"},
     None, None, None),
    ("Operation Mode", 4,  "choice", {"ADV": "0", "STD": "1"}, None, None, None),
    ("OKALL Signal",   5,  "choice", {"Once": "0", "Each": "1"}, None, None, None),
    ("Batch Mode",     6,  "choice", {"Decrease": "0", "Increase": "1"},
     None, None, None),
    ("Output Select",  7,  "choice", {"WIFI": "0", "LAN": "1", "RS232": "2"},
     None, None, None),
    ("Buzzer",         8,  "choice", {"ON": "0", "OFF": "1"}, None, None, None),
    ("Language",       9,  "choice", {"English": "0", "Chinese": "1"},
     None, None, None),
    ("Auto Zero",      10, "choice", {"ON": "0", "OFF": "1"}, None, None, None),
    ("LED Mode",       11, "choice", {"OFF": "0", "Start up": "1", "ON": "2"},
     None, None, None),
    ("Start Mode",     12, "choice", {"Both Start": "0", "Lever Start": "1",
                                      "Push Start": "2"}, None, None, None),
    ("Barcode Enable", 13, "choice", {"ON": "0", "OFF": "1"}, None, None, None),
    ("Start Signal",   14, "choice", {"MOTOR": "1", "TRIGGER": "0"},
     None, None, None),
]
CTRL_TEMPLATE = ["1", "1", "2", "0", "1", "0", "0", "2", "0", "0", "0", "0",
                 "1", "1", "1", "1"]
CTRL_SLOT_NAMES = {0: "const", 1: "DevID", 2: "Unit", 3: "Gate", 4: "OpMode",
                   5: "OKALL", 6: "Batch", 7: "Output", 8: "Buzzer", 9: "Lang",
                   10: "AutoZ", 11: "LED", 12: "Start", 13: "Barcode",
                   14: "StartSig", 15: "Feed"}
# {ANS108} read-back index -> {CMD103} write slot (the layouts differ)
ANS108_TO_CMD103 = {1: 11, 2: 12, 3: 13, 4: 14, 5: 19, 6: 10, 7: 22, 8: 23,
                    9: 24, 10: 25, 11: 26, 12: 27, 13: 9}
ANS108_START_SIGNAL = 15          # 0 MOTOR / 1 TRIGGER, inverted on write
OUTPUT_RS232 = "2"
