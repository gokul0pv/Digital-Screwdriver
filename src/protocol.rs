//! Protocol tables, frame helpers and torque units (port of kltcg_studio/protocol).

use chrono::{Datelike, Local, NaiveDateTime, Timelike};

// ---------------------------------------------------------------------------
// Tables (manual + observed on real hardware)
// ---------------------------------------------------------------------------
pub fn torque_unit_name(code: &str) -> Option<&'static str> {
    match code {
        "0" => Some("kgf.cm"),
        "1" => Some("N.m"),
        "2" => Some("lbf.in"),
        "3" => Some("kgf.m"),
        _ => None,
    }
}

pub fn incdec(code: &str) -> Option<&'static str> {
    match code {
        "0" => Some("INC"),
        "1" => Some("DEC"),
        _ => None,
    }
}

pub fn operation_mode(code: &str) -> Option<&'static str> {
    match code {
        "0" => Some("ADV"),
        "1" => Some("STD"),
        "2" => Some("ALI"),
        "3" => Some("SET"),
        _ => None,
    }
}

pub fn tool_stop(code: &str) -> Option<&'static str> {
    Some(match code {
        "0" => "None", "1" => "NS", "2" => "AS", "3" => "E3", "4" => "E4", "5" => "E5",
        "7" => "E7", "8" => "E8", "9" => "E9", "A" => "EPC", "B" => "ESC", "C" => "ES",
        "D" => "Er", "E" => "C1", "F" => "C2", "G" => "C4", "H" => "C5", "I" => "EOC",
        "J" => "BS", "K" => "Confirm", "L" => "Clear",
        _ => return None,
    })
}

/// DATA100 field indices (verified against real capture + vendor app UI)
pub mod d100 {
    pub const Y: usize = 1;
    pub const M: usize = 2;
    pub const D: usize = 3;
    pub const H: usize = 4;
    pub const MI: usize = 5;
    pub const S: usize = 6;
    pub const DEVTYPE: usize = 9;
    pub const DEVID: usize = 10;
    pub const TOOLSN: usize = 11;
    pub const DEVSN: usize = 12;
    pub const COUNT: usize = 13;
    pub const JOB: usize = 14;
    pub const SEQ: usize = 15;
    pub const PROGUNIT: usize = 16;
    pub const TORQUE: usize = 19;
    pub const TQUNIT: usize = 20;
    pub const FTIME: usize = 21;
    pub const FTHREAD: usize = 22;
    pub const SCREW: usize = 23;
    pub const INCDEC: usize = 24;
    pub const STATUS: usize = 25;
    pub const TOOLSTOP: usize = 26;
}

/// REQ100 field indices (per manual section 11)
pub mod r100 {
    pub const Y: usize = 1;
    pub const M: usize = 2;
    pub const D: usize = 3;
    pub const H: usize = 4;
    pub const MI: usize = 5;
    pub const S: usize = 6;
    pub const DEVID: usize = 11;
    pub const TOOLSN: usize = 12;
    pub const DEVSN: usize = 13;
    pub const OPMODE: usize = 14;
    pub const JOB: usize = 16;
    pub const SEQ: usize = 17;
    pub const PROGUNIT: usize = 19;
    pub const DEVVER: usize = 22;
    pub const TOOLVER: usize = 23;
    pub const TOOLEN: usize = 24;
    pub const TOOLSTOP: usize = 25;
    /// "remaining/total", every second (seen on the real controller)
    pub const SCREW: usize = 26;
}

/// What the controller's I/O state means for the operator, from the REQ100 heartbeat:
/// (text, tone). Tone is "ok", "wait" or "bad".
pub fn signal_text(enabled: bool, stop: &str) -> (&'static str, &'static str) {
    match stop {
        "E" => ("Waiting for the sensor (GATE once)", "wait"),
        "F" => ("Waiting for the sensor (GATE twice)", "wait"),
        "G" => ("Part done · waiting for GATE", "wait"),
        "H" => ("Part done · waiting for GATE + Confirm", "wait"),
        "K" => ("Waiting for Confirm", "wait"),
        "L" => ("Sequence cleared", "wait"),
        "J" => ("Scan the barcode on the controller", "wait"),
        "1" => ("Stopped · press Confirm", "bad"),
        "2" => ("Stopped (AS)", "bad"),
        "3" => ("Low voltage (E3)", "bad"),
        "4" => ("Over temperature (E4)", "bad"),
        "5" => ("Motor stall (E5)", "bad"),
        "7" => ("Torque sensor fault (E7)", "bad"),
        "8" | "9" => ("Tool error", "bad"),
        "A" => ("Network mode error (EPC)", "bad"),
        "B" | "C" => ("Tool communication error", "bad"),
        "D" => ("Controller error (Er)", "bad"),
        "I" => ("Calibration due (EOC)", "wait"),
        _ if !enabled => ("Tool disabled (DISABLE input or lock)", "wait"),
        _ => ("Ready", "ok"),
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Kind {
    Int,
    Float,
    Text,
    Choice,
}

/// (UI label, payload index, kind, choices (name, code), spec, lo, hi)
#[derive(Clone, Copy, Debug)]
pub struct Param {
    pub label: &'static str,
    pub index: usize,
    pub kind: Kind,
    pub choices: &'static [(&'static str, &'static str)],
    pub spec: Option<usize>,
    pub lo: Option<f64>,
    pub hi: Option<f64>,
}

const fn p(label: &'static str, index: usize, kind: Kind, spec: Option<usize>, lo: Option<f64>,
           hi: Option<f64>) -> Param {
    Param { label, index, kind, choices: &[], spec, lo, hi }
}

const fn c(label: &'static str, index: usize, choices: &'static [(&'static str, &'static str)]) -> Param {
    Param { label, index, kind: Kind::Choice, choices, spec: None, lo: None, hi: None }
}

impl Param {
    pub fn code_for(&self, name: &str) -> Option<&'static str> {
        self.choices.iter().find(|(n, _)| *n == name).map(|(_, code)| *code)
    }
    /// code -> name (the last name wins, like a Python dict inversion)
    pub fn name_for(&self, code: &str) -> Option<&'static str> {
        self.choices.iter().rev().find(|(_, c)| *c == code).map(|(n, _)| *n)
    }
}

pub const DIR_CHOICES: &[(&str, &str)] = &[("CW  (code 1)", "1"), ("CCW  (code 0)", "0")];
pub const TARGET_CHOICES: &[(&str, &str)] = &[("Torque  (2)", "2"), ("Turns  (1)", "1")];
pub const ONOFF: &[(&str, &str)] = &[("OFF", "0"), ("ON", "1")];
pub const NG_STOP: &[(&str, &str)] = &[
    ("OFF", "0"), ("1", "1"), ("2", "2"), ("3", "3"), ("4", "4"), ("5", "5"), ("6", "6"),
    ("7", "7"), ("8", "8"), ("9", "9"),
];

pub fn dir_code(name: &str) -> Option<&'static str> {
    DIR_CHOICES.iter().find(|(n, _)| *n == name).map(|(_, c)| *c)
}

pub fn dir_name(code: &str) -> Option<&'static str> {
    DIR_CHOICES.iter().find(|(_, c)| *c == code).map(|(n, _)| *n)
}

/// {CMD121,...} Tightening Step write.
pub const TS_MAP: &[Param] = &[
    p("Step", 1, Kind::Int, Some(0), Some(1.0), Some(250.0)),
    p("Step Name", 2, Kind::Text, Some(6), None, None),
    p("RPM", 3, Kind::Int, Some(0), Some(1.0), Some(99999.0)),
    c("Target", 4, TARGET_CHOICES),
    p("Thread condition", 6, Kind::Float, Some(1), Some(0.0), Some(999.9)),
    p("Torque condition", 7, Kind::Float, Some(2), Some(0.0), Some(499.99)),
    c("Direction", 8, DIR_CHOICES),
    p("Delay Time", 9, Kind::Float, Some(1), Some(0.0), Some(9.9)),
    p("HI Thread", 10, Kind::Float, Some(1), Some(0.1), Some(999.9)),
    p("LO Thread", 11, Kind::Float, Some(1), Some(0.0), Some(999.8)),
    p("HI Torque", 12, Kind::Float, Some(2), Some(0.01), Some(499.99)),
    p("LO Torque", 13, Kind::Float, Some(2), Some(0.0), Some(499.98)),
];
/// step fields that carry torque: kgf.cm on the wire
pub const TS_TORQUE_FIELDS: &[&str] = &["Torque condition", "HI Torque", "LO Torque"];
pub const TS_TEMPLATE: &[&str] = &["1", "1", "******", "980", "2", "0.000", "999.9", "3.06", "1",
    "0.8", "999.9", "0.0", "4.00", "2.00", "10", "10", "0", "0", "0", "1", ""];

/// {CMD122,...} Tightening Program write (slot layout from the decompiled vendor app).
pub const TP_MAP: &[Param] = &[
    p("Program", 1, Kind::Int, Some(0), Some(1.0), Some(99.0)),
    p("Program Name", 2, Kind::Text, Some(6), None, None),
    p("Reverse Parameter", 3, Kind::Int, Some(0), Some(0.0), Some(250.0)),
    p("First Step", 4, Kind::Int, Some(0), Some(0.0), Some(250.0)),
    p("Second Step", 5, Kind::Int, Some(0), Some(0.0), Some(250.0)),
    p("Third Step", 6, Kind::Int, Some(0), Some(0.0), Some(250.0)),
    p("Fourth Step", 7, Kind::Int, Some(0), Some(0.0), Some(250.0)),
    p("Fifth Step", 8, Kind::Int, Some(0), Some(0.0), Some(250.0)),
    p("OK ALL Alarm Time", 9, Kind::Float, Some(1), Some(0.0), Some(9.9)),
    p("OK One Alarm Time", 10, Kind::Float, Some(1), Some(0.0), Some(9.9)),
    c("OK ALL Stop", 11, ONOFF),
    c("NG Stop", 12, NG_STOP),
];
pub const TP_TEMPLATE: &[&str] = &["1", "2", "******", "1", "1", "0", "0", "0", "0", "1.0", "9.9",
    "0", "0", "164", "-164", "0", "11111", "1", ""];
pub const TP_FORMULA_SLOTS: [usize; 3] = [13, 14, 15];
pub const TP_REC_SLOT: usize = 16;
pub const REC_FIRMWARE: f64 = 2.004;
/// {ANS124} step read-back carries KP/KI/torque-increase/slope one slot later than {CMD121}.
pub const TS_READ_EXTRA: [(usize, usize); 4] = [(14, 15), (15, 16), (16, 17), (17, 18)];

pub const JS_SEQ_COUNT: usize = 50;
pub const JS_HALF: usize = 25;
pub const JS_RETRACT_DIR: usize = 53;

/// {CMD103,...} Controller settings write (16 fields, no trailing comma).
pub const CTRL_MAP: &[Param] = &[
    p("Device ID", 1, Kind::Int, Some(0), Some(1.0), Some(250.0)),
    c("Torque Unit", 2, &[("Kgf-m", "0"), ("N-m", "1"), ("Kgf-cm", "2"), ("Lb-in", "3")]),
    c("Gate Mode", 3, &[("None", "0"), ("Once", "1"), ("Twice", "2")]),
    c("Operation Mode", 4, &[("ADV", "0"), ("STD", "1")]),
    c("OKALL Signal", 5, &[("Once", "0"), ("Each", "1")]),
    c("Batch Mode", 6, &[("Decrease", "0"), ("Increase", "1")]),
    c("Output Select", 7, &[("WIFI", "0"), ("LAN", "1"), ("RS232", "2")]),
    c("Buzzer", 8, &[("ON", "0"), ("OFF", "1")]),
    c("Language", 9, &[("English", "0"), ("Chinese", "1")]),
    c("Auto Zero", 10, &[("ON", "0"), ("OFF", "1")]),
    c("LED Mode", 11, &[("OFF", "0"), ("Start up", "1"), ("ON", "2")]),
    c("Start Mode", 12, &[("Both Start", "0"), ("Lever Start", "1"), ("Push Start", "2")]),
    c("Barcode Enable", 13, &[("ON", "0"), ("OFF", "1")]),
    c("Start Signal", 14, &[("MOTOR", "1"), ("TRIGGER", "0")]),
];
pub const CTRL_TEMPLATE: &[&str] = &["1", "1", "2", "0", "1", "0", "0", "2", "0", "0", "0", "0",
    "1", "1", "1", "1"];
pub const CTRL_SLOT_NAMES: [&str; 16] = ["const", "DevID", "Unit", "Gate", "OpMode", "OKALL", "Batch",
    "Output", "Buzzer", "Lang", "AutoZ", "LED", "Start", "Barcode", "StartSig", "Feed"];
/// (CMD103 write slot, ANS108 frame index): the two layouts differ.
pub const ANS108_TO_CMD103: [(usize, usize); 13] = [(1, 11), (2, 12), (3, 13), (4, 14), (5, 19),
    (6, 10), (7, 22), (8, 23), (9, 24), (10, 25), (11, 26), (12, 27), (13, 9)];
pub const ANS108_START_SIGNAL: usize = 15;

// ---------------------------------------------------------------------------
// Frame helpers
// ---------------------------------------------------------------------------
pub fn g<'a>(parts: &'a [String], idx: usize) -> &'a str {
    parts.get(idx).map(String::as_str).unwrap_or("")
}

/// Negative index like Python's parts[-n].
pub fn g_back(parts: &[String], from_end: usize) -> &str {
    if from_end == 0 || from_end > parts.len() {
        return "";
    }
    &parts[parts.len() - from_end]
}

pub fn clean_sn(v: &str) -> String {
    v.trim_end_matches('_').trim().to_string()
}

/// Python float(): accepts surrounding whitespace, inf/nan, exponent and underscores between digits.
pub fn py_float(raw: &str) -> Option<f64> {
    let t = raw.trim();
    if t.is_empty() {
        return None;
    }
    let lower = t.to_ascii_lowercase();
    let body = lower.trim_start_matches(['+', '-']);
    if matches!(body, "inf" | "infinity" | "nan") {
        let neg = lower.starts_with('-');
        return Some(match (body, neg) {
            ("nan", _) => f64::NAN,
            (_, true) => f64::NEG_INFINITY,
            _ => f64::INFINITY,
        });
    }
    let bytes = t.as_bytes();
    for (i, &b) in bytes.iter().enumerate() {
        if b == b'_' {
            let ok = i > 0 && i + 1 < bytes.len() && bytes[i - 1].is_ascii_digit()
                && bytes[i + 1].is_ascii_digit();
            if !ok {
                return None;
            }
        } else if !(b.is_ascii_digit() || matches!(b, b'.' | b'e' | b'E' | b'+' | b'-')) {
            return None;
        }
    }
    t.replace('_', "").parse::<f64>().ok()
}

pub fn fnum(v: &str, default: f64) -> f64 {
    match py_float(v) {
        Some(x) if x.is_finite() => x,
        _ => default,
    }
}

/// Python str.isdigit() for the ASCII text the protocol uses.
pub fn is_digits(v: &str) -> bool {
    !v.is_empty() && v.bytes().all(|b| b.is_ascii_digit())
}

/// Python `f"{x:.{dec}f}"` (both use exact decimal rounding of the binary value).
pub fn fixed(x: f64, dec: usize) -> String {
    if x.is_nan() {
        return "nan".into();
    }
    if x.is_infinite() {
        return if x > 0.0 { "inf".into() } else { "-inf".into() };
    }
    let s = format!("{:.*}", dec, x);
    if s.starts_with('-') && s[1..].bytes().all(|b| b == b'0' || b == b'.') {
        // Python keeps "-0.00" for negative values that round to zero, so does Rust.
        return s;
    }
    s
}

/// Python `f"{x:g}"`.
pub fn fmt_g(x: f64) -> String {
    if x.is_nan() {
        return "nan".into();
    }
    if x.is_infinite() {
        return if x > 0.0 { "inf".into() } else { "-inf".into() };
    }
    if x == 0.0 {
        return if x.is_sign_negative() { "-0".into() } else { "0".into() };
    }
    let sci = format!("{:.5e}", x);
    let (mant, exp) = sci.split_once('e').unwrap_or((&sci, "0"));
    let exp: i32 = exp.parse().unwrap_or(0);
    if (-4..6).contains(&exp) {
        let dec = (5 - exp).max(0) as usize;
        let s = format!("{:.*}", dec, x);
        trim_zeros(&s)
    } else {
        let m = trim_zeros(mant);
        format!("{}e{}{:02}", m, if exp < 0 { '-' } else { '+' }, exp.abs())
    }
}

fn trim_zeros(s: &str) -> String {
    if s.contains('.') {
        s.trim_end_matches('0').trim_end_matches('.').to_string()
    } else {
        s.to_string()
    }
}

/// Normalise a value into the exact form the controller accepts. Decimal fields carry a
/// decimal point (writing "4" was silently rejected), name fields are 6 characters.
pub fn fmt_field(raw: &str, kind: Kind, spec: Option<usize>) -> String {
    let raw = raw.trim();
    match kind {
        Kind::Int => match py_float(raw) {
            Some(x) if x.is_finite() => format!("{}", x.round_ties_even() as i128),
            _ => raw.to_string(),
        },
        Kind::Float => match py_float(raw) {
            Some(x) => fixed(x, spec.unwrap_or(2)),
            None => raw.to_string(),
        },
        Kind::Text => {
            let width = match spec {
                Some(w) if w > 0 => w,
                _ => 6,
            };
            let count = raw.chars().count();
            if count > width {
                raw.chars().take(width).collect()
            } else {
                format!("{}{}", raw, "_".repeat(width - count))
            }
        }
        Kind::Choice => raw.to_string(),
    }
}

pub fn fmt_int(raw: &str) -> String {
    fmt_field(raw, Kind::Int, Some(0))
}

/// An error text, or None when the value is acceptable.
pub fn validate_field(raw: &str, kind: Kind, lo: Option<f64>, hi: Option<f64>) -> Option<String> {
    if matches!(kind, Kind::Choice | Kind::Text) || (lo.is_none() && hi.is_none()) {
        return None;
    }
    let val = match py_float(raw) {
        Some(v) => v,
        None => return Some("not a number".into()),
    };
    if !val.is_finite() {
        return Some("not a finite number".into());
    }
    if let Some(lo) = lo {
        if val < lo {
            return Some(format!("below minimum {}", fmt_g(lo)));
        }
    }
    if let Some(hi) = hi {
        if val > hi {
            return Some(format!("above maximum {}", fmt_g(hi)));
        }
    }
    None
}

/// Y,M,D,h,m,s,CHK,KEY from the PC clock (CHK = sum, KEY = CHK + 5438).
pub fn pc_stamp_at(n: NaiveDateTime) -> Vec<String> {
    let chk = n.year() as i64 + n.month() as i64 + n.day() as i64 + n.hour() as i64
        + n.minute() as i64 + n.second() as i64;
    vec![
        format!("{:04}", n.year()), format!("{:02}", n.month()), format!("{:02}", n.day()),
        format!("{:02}", n.hour()), format!("{:02}", n.minute()), format!("{:02}", n.second()),
        chk.to_string(), (chk + 5438).to_string(),
    ]
}

pub fn pc_stamp() -> Vec<String> {
    pc_stamp_at(Local::now().naive_local())
}

pub fn stamped(extra: &[&str]) -> Vec<String> {
    let mut v = pc_stamp();
    v.extend(extra.iter().map(|s| s.to_string()));
    v
}

pub fn build(cmd: &str, fields: &[String], trailing_comma: bool) -> String {
    let mut body = cmd.to_string();
    if !fields.is_empty() {
        body.push(',');
        body.push_str(&fields.join(","));
    }
    if trailing_comma && !body.ends_with(',') {
        body.push(',');
    }
    format!("{{{}}}", body)
}

/// The barcode is everything between '<KEY>,' and ',<tool SN>', so it may contain commas.
pub fn req101_barcode(body: &str, parts: &[String], tool_sn: &str) -> String {
    let key = g(parts, 8);
    if !key.is_empty() && !tool_sn.is_empty() {
        let needle = format!("{},", key);
        if let Some(a) = body.find(&needle) {
            let a = a + needle.len();
            if let Some(b) = body[a..].find(&format!(",{}", tool_sn)) {
                return body[a..a + b].to_string();
            }
        }
    }
    if parts.len() > 13 {
        parts[9..parts.len() - 4].join(",")
    } else {
        g(parts, 9).to_string()
    }
}

// ---------------------------------------------------------------------------
// Torque units: the controller always sends and receives step torque in kgf.cm.
// ---------------------------------------------------------------------------
pub const WIRE_UNIT: &str = "kgf.cm";
pub const SETTING_UNITS: [(&str, &str); 4] = [("0", "kgf.m"), ("1", "N.m"), ("2", "kgf.cm"), ("3", "lbf.in")];

pub fn setting_unit(code: &str) -> Option<&'static str> {
    SETTING_UNITS.iter().find(|(c, _)| *c == code).map(|(_, u)| *u)
}

pub fn setting_code(unit: &str) -> Option<&'static str> {
    SETTING_UNITS.iter().find(|(_, u)| *u == unit).map(|(c, _)| *c)
}

/// {DATA100} [20] order: 0 kgf.cm, 1 N.m, 2 lbf.in, 3 kgf.m -> settings code
pub fn data100_to_setting(code: &str) -> Option<&'static str> {
    match code {
        "0" => Some("2"),
        "1" => Some("1"),
        "2" => Some("3"),
        "3" => Some("0"),
        _ => None,
    }
}

fn factor_from_wire(unit: &str) -> f64 {
    match unit {
        "kgf.m" => 0.01,
        "N.m" => 0.0980392156,
        "lbf.in" => 0.86805,
        _ => 1.0,
    }
}

fn factor_to_wire(unit: &str) -> f64 {
    match unit {
        "kgf.m" => 100.0,
        "N.m" => 10.2,
        "lbf.in" => 1.152,
        _ => 1.0,
    }
}

pub fn decimals(unit: &str) -> usize {
    match unit {
        "kgf.m" => 4,
        "N.m" => 3,
        _ => 2,
    }
}

pub fn from_wire(kgfcm: f64, unit: &str) -> f64 {
    kgfcm * factor_from_wire(unit)
}

pub fn to_wire(value: f64, unit: &str) -> f64 {
    value * factor_to_wire(unit)
}

/// '3.06' (kgf.cm) -> '2.66' in lbf.in. Text that is not a number is kept.
pub fn wire_to_display(raw: &str, unit: &str) -> String {
    match py_float(raw) {
        Some(x) => fixed(from_wire(x, unit), decimals(unit)),
        None => raw.to_string(),
    }
}

pub fn wire_value_to_display(x: f64, unit: &str) -> String {
    fixed(from_wire(x, unit), decimals(unit))
}

/// '2.66' (lbf.in) -> '3.06' kgf.cm, formatted the way the controller wants.
pub fn display_to_wire(raw: &str, unit: &str) -> String {
    match py_float(raw) {
        Some(x) => fixed(to_wire(x, unit), 2),
        None => raw.to_string(),
    }
}

pub fn convert_display(raw: &str, old: &str, new: &str) -> String {
    if old == new {
        return raw.to_string();
    }
    match py_float(raw) {
        Some(x) => wire_value_to_display(to_wire(x, old), new),
        None => raw.to_string(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn v(items: &[&str]) -> Vec<String> {
        items.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn field_formatting_matches_python() {
        assert_eq!(fmt_field("4", Kind::Float, Some(2)), "4.00");
        assert_eq!(fmt_field(" 2.5 ", Kind::Int, Some(0)), "2");
        assert_eq!(fmt_field("3.5", Kind::Int, Some(0)), "4");
        assert_eq!(fmt_field("abc", Kind::Int, Some(0)), "abc");
        assert_eq!(fmt_field("Ab", Kind::Text, Some(6)), "Ab____");
        assert_eq!(fmt_field("ABCDEFGH", Kind::Text, Some(6)), "ABCDEF");
        assert_eq!(fmt_field("nan", Kind::Float, Some(2)), "nan");
        assert_eq!(fmt_field("1_0", Kind::Int, Some(0)), "10");
    }

    #[test]
    fn g_format_matches_python() {
        assert_eq!(fmt_g(200.0), "200");
        assert_eq!(fmt_g(0.5), "0.5");
        assert_eq!(fmt_g(499.99), "499.99");
        assert_eq!(fmt_g(1234567.0), "1.23457e+06");
        assert_eq!(fmt_g(0.0001), "0.0001");
        assert_eq!(fmt_g(0.00001), "1e-05");
        assert_eq!(fmt_g(99999.0), "99999");
    }

    #[test]
    fn validation() {
        assert_eq!(validate_field("x", Kind::Int, Some(1.0), Some(5.0)).unwrap(), "not a number");
        assert_eq!(validate_field("0", Kind::Int, Some(1.0), Some(5.0)).unwrap(), "below minimum 1");
        assert_eq!(validate_field("inf", Kind::Float, Some(1.0), None).unwrap(), "not a finite number");
        assert!(validate_field("3", Kind::Int, Some(1.0), Some(5.0)).is_none());
    }

    #[test]
    fn frames_and_barcodes() {
        assert_eq!(build("CMD100", &v(&["1", "1"]), true), "{CMD100,1,1,}");
        assert_eq!(build("CMD103", &v(&["1", "2"]), false), "{CMD103,1,2}");
        assert_eq!(build("CMD", &[], true), "{CMD,}");
        let body = "REQ101,2026,12,01,10,00,00,2049,7487,30439E07-000--00,202108170005,T01,D01,1,";
        let parts: Vec<String> = body.split(',').map(String::from).collect();
        assert_eq!(req101_barcode(body, &parts, "T01"), "30439E07-000--00,202108170005");
        assert_eq!(req101_barcode(body, &parts, ""), "30439E07-000--00,202108170005");
        let stamp = pc_stamp_at(NaiveDateTime::parse_from_str("2026-12-01 17:47:53", "%Y-%m-%d %H:%M:%S").unwrap());
        assert_eq!(stamp, v(&["2026", "12", "01", "17", "47", "53", "2156", "7594"]));
    }

    #[test]
    fn units() {
        assert_eq!(wire_to_display("3.06", "lbf.in"), "2.66");
        assert_eq!(display_to_wire("2.83", "lbf.in"), "3.26");
        assert_eq!(convert_display("3.06", "kgf.cm", "N.m"), "0.300");
        assert_eq!(wire_to_display("abc", "N.m"), "abc");
    }
}
