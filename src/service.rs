//! The controller service: one thread owns all station state and talks to the window with
//! JSON events (the same contract as KL-TCG Studio 1.x `kltcg_studio.desktop`).

use std::cmp::Reverse;
use std::collections::{BTreeSet, BinaryHeap, HashMap, HashSet, VecDeque};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{self, Receiver, RecvTimeoutError, Sender};
use std::sync::Arc;
use std::thread;
use std::time::{Duration, Instant};

use serde_json::{json, Map, Value};

use crate::config;
use crate::engine::{candidate_ports, reason, Engine, EngineEvent};
use crate::protocol::*;
use crate::record::{self, CsvLog, PartXml, COLUMNS};

pub const SERIAL: &str = "Serial (RS-232)";
pub const LAN: &str = "Ethernet (TCP)";
const CONNECTION_KEYS: [&str; 6] = ["conn_mode", "conn_port", "conn_baud", "conn_host", "conn_tcpport", "auto_connect"];
const PREFERENCES: [&str; 16] = ["barcode_len", "barcode_prefix", "barcode_enforce", "barcode_upper", "barcode_required", "scan_reset_screws",
    "xml_dir", "xml_enabled", "xml_unassigned", "xml_hide_ng", "csv_autosave", "theme", "window_blur",
    "ui_motion", "ui_scale", "ui_margin"];
const DEVICE_FIELDS: [&str; 16] = ["Device Time", "Device SN", "Tool SN", "Device ID", "Device Type",
    "Operation Mode", "Tool Connected", "Tool Enabled", "Firmware", "Tool Firmware",
    "Tool Stop Status", "Screw Count", "Job", "Sequence", "Program Unit", "Torque Unit"];
const STEP_NO: usize = 1;
const STEP_RPM: usize = 3;
const STEP_TORQUE: usize = 7;
const STEP_HI: usize = 12;
const STEP_LO: usize = 13;
const WIRE_MIN: f64 = 0.01;
const WIRE_MAX: f64 = 499.99;
const CURVE_MAX: usize = 800;

pub type Outbox = Box<dyn FnMut(Value) + Send>;

pub enum Inbox {
    Request(Value),
    Invalid(String),
    Opened(Box<Opened>),
    Stop,
}

pub struct Opened {
    generation: u64,
    engine: Option<Engine>,
    endpoint: String,
    initial: Vec<EngineEvent>,
    error: String,
    retry: bool,
}

#[derive(Clone)]
enum Timer {
    Connect,
    /// a scan asked for the running step; no answer yet: write the step read last
    ScanWrite,
    SendLater { key: &'static str, engine: u64, session: u64, cmd: &'static str, extra: Vec<String>,
                tc: bool, source: &'static str },
    /// the screw count write waited too long at one stage (the chain's token)
    Screws(u64),
}

/// Where a Torque setup screw count write is. The controller answers one frame at a time and
/// drops a query that arrives while it is still sending (line log 2026-12-18 11:26), so each
/// frame goes out only after the controller answered the one before.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum ScrewStage {
    /// the step write and its read-back are still going
    Step,
    /// CMD124 sel 3: the job is read fresh, so every other sequence is written back as it is
    ReadJob,
    /// CMD123 first half sent, waiting for ANS123
    FirstHalf,
    /// CMD123 second half sent, waiting for ANS123
    SecondHalf,
    /// both halves in: waiting for the heartbeat to show the new total
    Confirm,
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct ScrewWrite {
    job: i64,
    seq: i64,
    from: i64,
    to: i64,
    stage: ScrewStage,
    token: u64,
}

enum Action {
    Frame { frame: String, source: &'static str },
    JobWrite { first: Vec<String>, second: Vec<String> },
    /// `screws`: (job, sequence, from, to) when the screw count changed
    OpWrite { prog: i64, step: i64, new_unit: bool, settings: Vec<String>, payload: Vec<String>, tc: bool,
              screws: Option<(i64, i64, i64, i64)> },
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Form {
    Step,
    Program,
}

struct ParamForm {
    key: &'static str,
    title: &'static str,
    map: &'static [Param],
    template: &'static [&'static str],
    rtype: &'static str,
    wcmd: &'static str,
    readback: Option<Vec<String>>,
    read_safe: (usize, usize),
    requested_index: Option<i64>,
}

#[derive(Clone)]
struct Setpoint {
    prog: i64,
    step: i64,
    rpm: String,
    torque: String,
    hi: String,
    lo: String,
    readback: Vec<String>,
}

fn s(v: &str) -> Value {
    Value::String(v.to_string())
}

fn strings(items: &[&str]) -> Vec<String> {
    items.iter().map(|x| x.to_string()).collect()
}

/// Python int() on text: whitespace, a sign and digits (underscores between digits).
pub fn py_int(v: &str) -> Option<i64> {
    let t = v.trim();
    let digits = t.strip_prefix(['+', '-']).unwrap_or(t);
    if digits.is_empty() || digits.starts_with('_') || digits.ends_with('_') || digits.contains("__")
        || !digits.bytes().all(|b| b.is_ascii_digit() || b == b'_') {
        return None;
    }
    t.replace('_', "").parse().ok()
}

fn tag(field: &Param) -> String {
    field.label.to_string()
}

const LAST_RESULT_FILE: &str = "last_result.txt";

pub struct Studio {
    out: Outbox,
    cfg: Map<String, Value>,
    cfg_path: PathBuf,
    data_dir: PathBuf,
    log_dir: PathBuf,
    inbox: Receiver<Inbox>,
    inbox_tx: Sender<Inbox>,
    timers: BinaryHeap<Reverse<(Instant, u64)>>,
    timer_actions: HashMap<u64, Timer>,
    cancelled: HashSet<u64>,
    jobs: HashMap<&'static str, u64>,
    counter: u64,
    link_id: u64,
    opening: bool,
    link_cancel: Arc<AtomicBool>,
    engine: Engine,
    link_prefs: Map<String, Value>,
    last_serial_port: String,
    confirmation: Option<(u64, u64, String, Action)>,
    role: String,
    records: Vec<Vec<Value>>,
    counts: [u64; 3],
    last_device_count: Option<(String, String, String)>,
    /// the last result saved by any run (logs/last_result.txt): the controller re-sends its last
    /// result when it missed the ack, e.g. right after the app or the link restarted
    saved_result: String,
    /// the part file as it was before this barcode's operation (None: there was no file),
    /// so Live > Reset part can take back exactly what this operation wrote
    xml_before: Option<Vec<u8>>,
    /// the part file could not be read when the part started (share offline): Reset part
    /// must leave it alone, its old content is unknown
    xml_before_unknown: bool,
    /// the part's not-yet-sent file in XMLFiles_unsent as it was before this part (None: none)
    unsent_before: Option<Vec<u8>>,
    /// next time the results kept on this PC are offered to the share again
    unsent_next: Option<Instant>,
    /// the controller's job / sequence: last seen, and the one the open part's total belongs to
    last_jobseq: Option<(String, String)>,
    part_seq: Option<(String, String)>,
    /// screws of the open part counted before the controller's running sequence started: the
    /// part's total is this plus the sequence's own total (0 unless a job moved sequence mid-part)
    part_base: i64,
    /// the heartbeat being handled moved to another sequence (its count going back is not a clear)
    seq_just_moved: bool,
    /// the step values written back to the controller on each scan, by step number (cfg
    /// "scan_program"): first the controller's own, then whatever the app last wrote
    scan_program: Map<String, Value>,
    /// the app has just written a step: the next read-back becomes the saved step
    app_wrote_step: bool,
    /// a scan wrote the step back; the first heartbeat after this time shows whether the
    /// controller's count went back to the start (checked before any screw is driven)
    restart_check: Option<Instant>,
    /// a scan write is out: its ANS121 is not news for the operator
    scan_write_sent: bool,
    /// a part was scanned before the running step was read: write it once it is
    scan_write_due: bool,
    barcode: String,
    curve: VecDeque<[f64; 2]>,
    curve_active: bool,
    curve_dirty: bool,
    /// The part scanned last, counted here: (OK screws so far, screws in the part once known).
    /// The KL-TCG protocol has no command to restart the controller's own count, so the
    /// window and the part file follow this count instead (Settings > Barcodes).
    part_count: Option<(i64, Option<i64>)>,
    /// how the controller shows its count: "remaining" (DEC) or "done" (INC)
    screw_style: String,
    /// the controller's I/O state from its heartbeat: (tool enabled, stop code, screw count)
    signals: Option<(bool, String, String, String)>,
    /// newest first: "hh:mm:ss  what changed"
    signal_log: VecDeque<String>,
    /// an OKALL result came since the last heartbeat (its count going back to full is normal)
    okall_seen: bool,
    /// the part's count before a heartbeat showed the controller's count back at the start: the
    /// last screw's OKALL can arrive after that heartbeat, and then the reset is taken back
    restart_undo: Option<i64>,
    /// counts curves: the window tells a new tightening's curve from more samples of the same
    /// one by this, never by its first point (a real controller starts every curve the same way)
    curve_id: u64,
    xml: Option<PartXml>,
    xml_file_path: String,
    csv_autosave: bool,
    csv: Option<CsvLog>,
    last_message_at: Option<Instant>,
    ack_none: bool,
    pause: bool,
    hide_hb: bool,
    state: Map<String, Value>,
    dirty: Map<String, Value>,
    frames: Vec<String>,
    headers: Map<String, Value>,
    forms: Map<String, Value>,
    // controller knowledge
    pending_read: Option<Form>,
    sp_wait: Option<(&'static str, i64)>,
    sp_asked: Option<Instant>,
    /// program reads in a row the controller has not answered (line log 12-09: none for minutes)
    sp_tries: u32,
    formula: Option<[String; 3]>,
    tool_limits: Option<[f64; 4]>,
    dev_fw: f64,
    tool_name: String,
    ctrl_unit: Option<&'static str>,
    controller_output: Option<String>,
    shown_unit: String,
    op_shown_unit: String,
    ctrl_loaded: bool,
    op_loading: bool,
    op_loaded: bool,
    active_prog: Option<i64>,
    active_step: Option<i64>,
    setpoint: Option<Setpoint>,
    read_job: Option<i64>,
    job_loaded: BTreeSet<u8>,
    /// Torque setup's screw count as loaded: (job, sequence, total) from the heartbeat
    op_screws: Option<(i64, i64, i64)>,
    /// a screw count write in progress
    screw_write: Option<ScrewWrite>,
    /// Load came before a heartbeat (e.g. just after a reconnect): show the count from the next one
    op_screws_due: bool,
    ts: ParamForm,
    tp: ParamForm,
}

impl Studio {
    pub fn new(out: Outbox, overrides: Map<String, Value>, cfg_path: PathBuf, data_dir: PathBuf) -> Studio {
        let cfg = config::load_config(&cfg_path, &data_dir);
        let (inbox_tx, inbox) = mpsc::channel();
        let log_dir = data_dir.join("logs");
        let saved_result = std::fs::read_to_string(log_dir.join(LAST_RESULT_FILE))
            .map(|t| t.trim().to_string()).unwrap_or_default();
        let defaults = json!({"conn_mode": SERIAL, "conn_port": "", "conn_baud": "115200",
                              "conn_host": config::DEFAULT_HOST, "conn_tcpport": config::DEFAULT_TCP_PORT, "auto_connect": true});
        let mut link_prefs = Map::new();
        for key in CONNECTION_KEYS {
            link_prefs.insert(key.into(), cfg.get(key).cloned().unwrap_or_else(|| defaults[key].clone()));
        }
        for (k, v) in overrides {
            link_prefs.insert(k, v);
        }
        let scan_program = cfg.get("scan_program").and_then(Value::as_object).cloned().unwrap_or_default();
        let mut st = Studio {
            out,
            last_serial_port: config::text(&cfg, "last_serial_port"),
            csv_autosave: config::flag(&cfg, "csv_autosave", true),
            cfg,
            cfg_path,
            engine: Engine::new(&log_dir),
            data_dir,
            log_dir,
            inbox,
            inbox_tx,
            timers: BinaryHeap::new(),
            timer_actions: HashMap::new(),
            cancelled: HashSet::new(),
            jobs: HashMap::new(),
            counter: 0,
            link_id: 0,
            opening: false,
            link_cancel: Arc::new(AtomicBool::new(false)),
            link_prefs,
            confirmation: None,
            role: String::new(),
            records: Vec::new(),
            counts: [0; 3],
            last_device_count: None,
            saved_result,
            xml_before: None,
            xml_before_unknown: false,
            unsent_before: None,
            unsent_next: Some(Instant::now()),
            last_jobseq: None,
            part_seq: None,
            part_base: 0,
            seq_just_moved: false,
            scan_program,
            app_wrote_step: false,
            restart_check: None,
            scan_write_sent: false,
            scan_write_due: false,
            barcode: String::new(),
            curve: VecDeque::new(),
            curve_active: false,
            curve_dirty: false,
            part_count: None,
            signals: None,
            signal_log: VecDeque::new(),
            okall_seen: false,
            restart_undo: None,
            screw_style: "remaining".into(),
            curve_id: 0,
            xml: None,
            xml_file_path: String::new(),
            csv: None,
            last_message_at: None,
            ack_none: false,
            pause: false,
            hide_hb: true,
            state: Map::new(),
            dirty: Map::new(),
            frames: Vec::new(),
            headers: Map::new(),
            forms: Map::new(),
            pending_read: None,
            sp_wait: None,
            sp_asked: None,
            sp_tries: 0,
            formula: None,
            tool_limits: None,
            dev_fw: 0.0,
            tool_name: String::new(),
            ctrl_unit: None,
            controller_output: None,
            shown_unit: WIRE_UNIT.into(),
            op_shown_unit: WIRE_UNIT.into(),
            ctrl_loaded: false,
            op_loading: false,
            op_loaded: false,
            active_prog: None,
            active_step: None,
            setpoint: None,
            read_job: None,
            job_loaded: BTreeSet::new(),
            op_screws: None,
            screw_write: None,
            op_screws_due: false,
            ts: ParamForm { key: "step", title: "Tightening step", map: TS_MAP, template: TS_TEMPLATE,
                            rtype: "1", wcmd: "CMD121", readback: None, read_safe: (1, 13), requested_index: None },
            tp: ParamForm { key: "program", title: "Program", map: TP_MAP, template: TP_TEMPLATE,
                            rtype: "2", wcmd: "CMD122", readback: None, read_safe: (1, 12), requested_index: None },
        };
        st.build_forms();
        st.reset_controller();
        st.refresh_counts();
        st.update("csv_autosave", Value::Bool(st.csv_autosave));
        st.refresh_barcode_rule();
        st
    }

    pub fn sender(&self) -> Sender<Inbox> {
        self.inbox_tx.clone()
    }

    // ---- state and fields ------------------------------------------------
    fn update(&mut self, key: &str, value: Value) {
        if self.state.get(key) != Some(&value) {
            self.state.insert(key.to_string(), value.clone());
            self.dirty.insert(key.to_string(), value);
        }
    }

    fn get(&self, key: &str) -> String {
        self.state.get(key).map(config::value_text).unwrap_or_default()
    }

    fn set(&mut self, key: &str, value: &str) {
        self.update(key, s(value));
    }

    /// Value.set(value, detail): "value  ·  detail"
    fn set_detail(&mut self, key: &str, value: &str, detail: &str) {
        let v = if value.is_empty() { detail.to_string() } else { format!("{}  ·  {}", value, detail) };
        self.set(key, &v);
    }

    fn add_field(&mut self, form: &str, label: &str, value: &str, choices: &[&str]) {
        let entry = json!({"label": label, "value": value, "choices": choices});
        match self.forms.get_mut(form) {
            Some(Value::Array(list)) => list.push(entry),
            _ => {
                self.forms.insert(form.to_string(), Value::Array(vec![entry]));
            }
        }
        self.set(&format!("{}/{}", form, label), value);
    }

    fn fields_for(&mut self, form: &str, map: &[Param], template: &[&str]) {
        for f in map {
            let mut value = template[f.index].to_string();
            let names: Vec<&str> = f.choices.iter().map(|(n, _)| *n).collect();
            if f.kind == Kind::Choice {
                value = f.choices.iter().find(|(_, c)| *c == value).map(|(n, _)| n.to_string())
                    .unwrap_or_else(|| names[0].to_string());
            }
            self.add_field(form, f.label, &value, &names);
        }
    }

    fn build_forms(&mut self) {
        let units: Vec<&str> = SETTING_UNITS.iter().map(|(_, u)| *u).collect();
        self.add_field("torque", "Unit", WIRE_UNIT, &units);
        for name in ["Set Torque", "HI Torque", "LO Torque", "RPM", "Screws"] {
            self.add_field("torque", name, "", &[]);
        }
        for name in DEVICE_FIELDS {
            self.set(&format!("device/{}", name), "—");
        }
        self.fields_for("controller", CTRL_MAP, CTRL_TEMPLATE);
        for (i, val) in CTRL_TEMPLATE.iter().enumerate() {
            self.add_field("controller", &slot_label(i), val, &[]);
        }
        for form in [Form::Step, Form::Program] {
            let (key, map, template) = {
                let f = self.form(form);
                (f.key, f.map, f.template)
            };
            self.add_field(key, "Read index", "1", &[]);
            self.fields_for(key, map, template);
            self.set(&format!("{}/note", key), "");
        }
        let dirs: Vec<&str> = DIR_CHOICES.iter().map(|(n, _)| *n).collect();
        self.add_field("job", "Job number", "1", &[]);
        self.add_field("job", "Retract direction", DIR_CHOICES[DIR_CHOICES.len() - 1].0, &dirs);
        self.add_field("job", "Retract force (0–9)", "5", &[]);
        self.add_field("job", "Retract RPM", "500", &[]);
        for i in 1..=JS_SEQ_COUNT {
            self.add_field("job", &format!("Seq {:02} · Program", i), "0", &[]);
            self.add_field("job", &format!("Seq {:02} · Repeat", i), "0", &[]);
        }
        for key in ["unit", "setpoint", "torque", "time", "thread", "program", "device_id", "jobseq",
                    "screw", "torque/unit_note", "torque/target", "torque/note", "controller/note",
                    "job/note", "tool_limits", "scan_note", "step/unit_note"] {
            self.set(key, "");
        }
    }

    fn form(&self, form: Form) -> &ParamForm {
        match form {
            Form::Step => &self.ts,
            Form::Program => &self.tp,
        }
    }

    fn form_mut(&mut self, form: Form) -> &mut ParamForm {
        match form {
            Form::Step => &mut self.ts,
            Form::Program => &mut self.tp,
        }
    }

    fn reset_controller(&mut self) {
        self.pending_read = None;
        self.sp_wait = None;
        self.formula = None;
        self.tool_limits = None;
        self.dev_fw = 0.0;
        self.tool_name.clear();
        self.ctrl_unit = None;
        self.controller_output = None;
        self.shown_unit = WIRE_UNIT.into();
        self.op_shown_unit = WIRE_UNIT.into();
        self.ctrl_loaded = false;
        self.op_loading = false;
        self.op_loaded = false;
        self.active_prog = None;
        self.active_step = None;
        self.setpoint = None;
        self.read_job = None;
        self.ts.readback = None;
        self.tp.readback = None;
        self.job_loaded.clear();
        self.op_screws = None;
        self.screw_write = None;
        self.op_screws_due = false;
        for key in ["setpoint", "unit", "program", "device_id", "jobseq", "tool_limits", "torque/target",
                    "torque/note", "controller/note", "step/note", "program/note", "job/note", "step/unit_note"] {
            self.set(key, "");
        }
        for name in DEVICE_FIELDS {
            self.set(&format!("device/{}", name), "—");
        }
    }

    fn emit(&mut self, event: &str, data: Value) {
        let mut obj = Map::new();
        obj.insert("event".into(), s(event));
        if let Value::Object(fields) = data {
            obj.extend(fields);
        }
        (self.out)(Value::Object(obj));
    }

    fn notice(&mut self, title: &str, text: &str, level: &str) {
        self.emit("notice", json!({"title": title, "text": text, "level": level}));
    }

    fn write_error(&mut self, title: &str, text: &str) {
        self.notice(title, text, "error");
    }

    fn cons(&mut self, text: &str) {
        let line = format!("{}  {}", chrono::Local::now().format("%H:%M:%S"), text);
        self.frames.push(line);
    }

    fn link(&mut self, status: &str, text: &str) {
        self.update("link", json!({"status": status, "text": text}));
        self.cons(text);
    }

    // ---- timers ----------------------------------------------------------
    fn next_id(&mut self) -> u64 {
        self.counter += 1;
        self.counter
    }

    fn after(&mut self, ms: u64, timer: Timer) -> u64 {
        let key = self.next_id();
        self.timers.push(Reverse((Instant::now() + Duration::from_millis(ms), key)));
        self.timer_actions.insert(key, timer);
        key
    }

    fn cancel(&mut self, name: &str) {
        if let Some(key) = self.jobs.remove(name) {
            self.cancelled.insert(key);
        }
    }

    fn clear_timers(&mut self) {
        self.timers.clear();
        self.timer_actions.clear();
        self.cancelled.clear();
        self.jobs.clear();
    }

    /// Space commands out and keep each command on its original link.
    fn send_later(&mut self, ms: u64, key: &'static str, cmd: &'static str, extra: Vec<String>, tc: bool,
                  source: &'static str) {
        self.cancel(key);
        let timer = Timer::SendLater { key, engine: self.engine.id, session: self.engine.session_id, cmd,
                                       extra, tc, source };
        let id = self.after(ms, timer);
        self.jobs.insert(key, id);
    }

    fn run_timer(&mut self, timer: Timer) {
        match timer {
            Timer::Connect => self.connect(),
            Timer::Screws(token) => self.screws_timeout(token),
            Timer::ScanWrite => {
                if self.scan_write_due && !self.barcode.is_empty() && matches!(self.part_count, Some((0, _)) | None) {
                    self.signal_event("Scan: the controller did not answer the step read; the step read last is written back");
                    self.write_scan_step();
                }
            }
            Timer::SendLater { key, engine, session, cmd, extra, tc, source } => {
                self.jobs.remove(key);
                if engine == self.engine.id && self.engine.is_open() && session == self.engine.session_id {
                    let mut fields = pc_stamp();
                    fields.extend(extra);
                    self.engine.send_frame(&build(cmd, &fields, tc), source);
                }
            }
        }
    }

    fn send_simple(&mut self, cmd: &str, extra: &[&str], tc: bool) {
        self.engine.send_frame(&build(cmd, &stamped(extra), tc), "query");
    }

    // ---- start / connect -------------------------------------------------
    pub fn start(&mut self) {
        let mut units = Map::new();
        for (_, unit) in SETTING_UNITS {
            units.insert(unit.into(), json!({"to_wire": to_wire(1.0, unit), "from_wire": from_wire(1.0, unit),
                                             "decimals": decimals(unit)}));
        }
        let mut prefs = Map::new();
        for key in PREFERENCES {
            let default = match key {
                "csv_autosave" | "window_blur" | "ui_motion" | "scan_reset_screws" | "barcode_required" | "xml_hide_ng" => Value::Bool(true),
                "ui_scale" => s("auto"),
                "ui_margin" => s("0"),
                _ => s("system"),
            };
            prefs.insert(key.into(), self.cfg.get(key).cloned().unwrap_or(default));
        }
        let data = json!({"connection": self.link_prefs, "forms": self.forms, "units": units,
                          "preferences": prefs, "version": env!("CARGO_PKG_VERSION"),
                          "columns": COLUMNS});
        self.emit("init", data);
        if config::flag(&self.link_prefs, "auto_connect", true) {
            self.connect();
        } else {
            self.link("off", "Disconnected");
        }
    }

    fn lan(&self) -> bool {
        config::text(&self.link_prefs, "conn_mode") == LAN
    }

    pub fn disconnect(&mut self) {
        self.link_id += 1;
        self.link_cancel.store(true, Ordering::SeqCst);
        self.confirmation = None;
        self.last_message_at = None;
        // the first heartbeat after a reconnect is not compared with one from before the drop
        // (a count that moved on meanwhile looked like a cleared sequence and reset the part)
        self.signals = None;
        self.clear_timers();
        self.engine.disconnect();
        self.csv = None;
        while self.engine.try_event().is_some() {}
        self.reset_controller();
        self.link("off", "Disconnected");
    }

    fn connect(&mut self) {
        if self.opening || self.engine.running() {
            return;
        }
        let settings = self.link_prefs.clone();
        let cancel = Arc::new(AtomicBool::new(false));
        self.link_cancel = Arc::clone(&cancel);
        let generation = self.link_id;
        self.opening = true;
        let text = if self.lan() { "Connecting to LAN…" } else { "Looking for the RS-232 controller…" };
        self.link("searching", text);
        let tx = self.inbox_tx.clone();
        let log_dir = self.log_dir.clone();
        let last_port = self.last_serial_port.clone();
        let spawned = thread::Builder::new().name("kltcg-open".into()).spawn(move || {
            let opened = open_controller(&settings, &cancel, &log_dir, &last_port, generation);
            let _ = tx.send(Inbox::Opened(Box::new(opened)));
        });
        if let Err(error) = spawned {
            self.opening = false;
            self.link("error", &format!("Could not start the connection · {}", error));
        }
    }

    fn on_opened(&mut self, opened: Opened) {
        let Opened { generation, engine, endpoint, initial, error, retry } = opened;
        self.opening = false;
        if generation != self.link_id {
            if let Some(mut engine) = engine {
                engine.disconnect();
            }
            if self.state.get("link").and_then(|l| l.get("status")).and_then(Value::as_str) == Some("searching") {
                self.connect();
            }
            return;
        }
        if let Some(mut engine) = engine {
            if engine.running() {
                engine.set_ack(!self.ack_none);
                let mut old = std::mem::replace(&mut self.engine, engine);
                old.disconnect();
                if !self.lan() {
                    self.last_serial_port = endpoint.clone();
                    if config::text(&self.link_prefs, "conn_port").is_empty()
                        && config::text(&self.cfg, "last_serial_port") != endpoint {
                        let mut change = Map::new();
                        change.insert("last_serial_port".into(), s(&endpoint));
                        if let Err(e) = self.save_preferences(change) {
                            self.cons(&format!("Could not remember serial port: {}", e));
                        }
                    }
                }
                self.last_message_at = Some(Instant::now());
                self.link("online", &format!("Connected · {}", endpoint));
                for item in initial {
                    self.on_engine_event(item);
                }
                self.send_later(650, "tool_limits", "CMD116", strings(&["1", "1"]), false, "query");
                if self.ctrl_unit.is_none() && self.active_prog.is_none() {
                    self.send_later(350, "load_settings", "CMD108", strings(&["1", "1"]), false, "query");
                }
                return;
            }
            engine.disconnect();
        }
        let text = if error.is_empty() { "Controller disconnected.".to_string() } else { error };
        self.link("error", &text);
        if config::flag(&self.link_prefs, "auto_connect", true) && retry {
            self.after(3000, Timer::Connect);
        }
    }

    fn on_engine_event(&mut self, item: EngineEvent) {
        match item {
            EngineEvent::Rx { body, hdr, truncated } => {
                if !truncated {
                    self.last_message_at = Some(Instant::now());
                    let n = self.headers.get(&hdr).and_then(Value::as_u64).unwrap_or(0) + 1;
                    self.headers.insert(hdr.clone(), json!(n));
                }
                let scan_ack = hdr == "ANS121" && std::mem::take(&mut self.scan_write_sent);
                self.on_rx(&body, &hdr, truncated);
                if scan_ack {
                    self.set("write_status", "Scan write acknowledged");
                } else if !truncated && matches!(hdr.as_str(), "ANS103" | "ANS121" | "ANS122" | "ANS123") {
                    self.set("write_status", &format!("{} acknowledged", hdr));
                    if hdr == "ANS121" && self.op_loaded {
                        self.op_loading = true;
                        self.set("torque/note", "Step acknowledged. Reading settings back…");
                    }
                    self.notice("Controller acknowledged", &hdr, "success");
                }
            }
            EngineEvent::Tx { frame, source } => {
                if !self.pause && !(self.hide_hb && source == "auto-ack") {
                    self.cons(&format!("TX [{}] {}", source, frame));
                }
            }
            EngineEvent::Err(text) => {
                self.cons(&text);
                self.notice("Controller service", &text, "error");
            }
            EngineEvent::Lost(why) => {
                self.disconnect();
                self.link("error", &format!("Connection lost · {}", why));
                if config::flag(&self.link_prefs, "auto_connect", true) {
                    self.after(2000, Timer::Connect);
                }
            }
        }
    }

    // ---- frame handling (receiver) ------------------------------------------
    /// result_key plus the controller's own time stamp, so a simulator or a replaced controller
    /// that starts its count again is never taken for a re-send
    fn saved_key(p: &[String]) -> String {
        use d100::*;
        let (sn, id, count) = Self::result_key(p);
        format!("{}|{}|{}|{}{}{}{}{}{}", sn, id, count, g(p, Y), g(p, M), g(p, D), g(p, H), g(p, MI), g(p, S))
    }

    fn result_key(parts: &[String]) -> (String, String, String) {
        (clean_sn(g(parts, d100::DEVSN)), g(parts, d100::DEVID).to_string(), g(parts, d100::COUNT).to_string())
    }

    fn on_rx(&mut self, body: &str, hdr: &str, truncated: bool) {
        let parts: Vec<String> = body.split(',').map(String::from).collect();
        if !self.pause {
            let hb = hdr == "REQ100"
                || (hdr == "DATA100" && Some(Self::result_key(&parts)) == self.last_device_count);
            if !(self.hide_hb && hb) {
                let suffix = if truncated { "   <TRUNCATED FRAME>" } else { "" };
                self.cons(&format!("RX {{{}}}{}", body, suffix));
            }
        }
        if truncated {
            return;
        }
        let minimum = match hdr {
            "REQ100" => 25,
            "DATA100" => 26,
            "DATA101" => 3,
            _ => 1,
        };
        if parts.len() < minimum {
            return;
        }
        match hdr {
            "REQ100" => self.on_req100(&parts),
            "DATA100" => self.on_data100(&parts),
            "DATA101" => self.on_data101(&parts),
            "REQ101" => self.on_req101(&parts, body),
            "ANS151" => self.on_ans151(&parts),
            "ANS124" => {
                let payload = parts.get(9..).map(<[String]>::to_vec).unwrap_or_default();
                self.apply_readback(payload);
            }
            "ANS116" => self.on_ans116(&parts),
            "ANS108" => self.on_ans108(&parts),
            // not in the manual; seen once (line log 12-09 13:18:24) while the program was
            // changed on the front panel: take it as "settings changed" and read them again
            _ if hdr.starts_with("REQ") => {
                self.signal_event(&format!("Controller sent {{{}}} (settings changed on the controller?)", hdr));
                self.reread_setpoint(hdr);
            }
            _ if hdr.starts_with("ANS") => {
                self.cons(&format!("{} acknowledged", hdr));
                self.after_write_ack(hdr);
            }
            _ => {}
        }
    }

    fn dev(&mut self, name: &str, value: &str) {
        self.set(&format!("device/{}", name), value);
    }

    fn or_dash(v: &str) -> &str {
        if v.is_empty() { "--" } else { v }
    }

    fn on_req100(&mut self, p: &[String]) {
        use r100::*;
        let time = format!("{}/{}/{} {}:{}:{}", g(p, Y), g(p, M), g(p, D), g(p, H), g(p, MI), g(p, S));
        self.dev("Device Time", &time);
        self.dev("Device SN", Self::or_dash(&clean_sn(g(p, DEVSN))));
        self.dev("Tool SN", Self::or_dash(&clean_sn(g(p, TOOLSN))));
        self.dev("Device ID", Self::or_dash(g(p, DEVID)));
        let op = operation_mode(g(p, OPMODE)).unwrap_or(g(p, OPMODE)).to_string();
        self.dev("Operation Mode", Self::or_dash(&op));
        // a tool serial number in the heartbeat means a tool is attached
        let connected = if clean_sn(g(p, TOOLSN)).is_empty() { "No" } else { "Yes" };
        self.dev("Tool Connected", connected);
        self.dev("Tool Enabled", if g(p, TOOLEN) == "1" { "Enabled" } else { "Disabled" });
        let stop = tool_stop(g(p, TOOLSTOP)).unwrap_or(g(p, TOOLSTOP)).to_string();
        self.dev("Tool Stop Status", Self::or_dash(&stop));
        self.dev("Job", Self::or_dash(g(p, JOB)));
        self.dev("Sequence", Self::or_dash(g(p, SEQ)));
        self.dev("Program Unit", Self::or_dash(g(p, PROGUNIT)));
        self.note_program(g(p, PROGUNIT));
        let fw = g(p, DEVVER);
        if !fw.is_empty() {
            self.dev("Firmware", fw);
            self.dev_fw = fnum(fw, 0.0);
        }
        if !g(p, TOOLVER).is_empty() {
            self.dev("Tool Firmware", g(p, TOOLVER));
        }
        self.set("device_id", g(p, DEVID));
        self.set("jobseq", &format!("{} / {}", g(p, JOB), g(p, SEQ)));
        self.seq_just_moved = self.seq_moved(g(p, JOB), g(p, SEQ), g(p, r100::SCREW), false);
        self.jobseq_seen(g(p, JOB), g(p, SEQ));
        self.watch_signals(g(p, TOOLEN) == "1", g(p, TOOLSTOP), g(p, r100::SCREW), g(p, OPMODE));
        self.screws_confirm();
        if self.op_screws_due && self.heartbeat_screws().is_some() {
            self.op_show_screws();
        }
        if self.restart_check.map(|t| Instant::now() >= t).unwrap_or(false) {
            self.restart_check = None;
            let screw = g(p, r100::SCREW).to_string();
            let at_start = screw.split_once('/').and_then(|(a, b)| Some((a.trim().parse::<i64>().ok()?, b.trim().parse::<i64>().ok()?)))
                .map(|(r, t)| if self.screw_style == "done" { r == 0 } else { r == t });
            self.signal_event(&match at_start {
                Some(true) => format!("Controller count is at the start after the scan write ({})", screw),
                Some(false) => format!("Controller count did NOT restart after the scan write ({})", screw),
                None => format!("Controller count after the scan write: not reported ({})", screw),
            });
        }
    }

    /// Settings-free I/O monitor: the controller reports what its inputs are doing (DISABLE,
    /// GATE sensor, CONFIRM, CLEAR) through its heartbeat once a second. Every change is shown
    /// on Live and written to the frame log, so a station's behaviour can be seen and checked.
    fn watch_signals(&mut self, enabled: bool, stop: &str, screw: &str, mode: &str) {
        let now = (enabled, stop.to_string(), screw.to_string(), mode.to_string());
        let before = self.signals.replace(now.clone());
        // operation mode 3: someone is in the controller's SET menu (line log 12-09 13:16 and
        // 13:18: heartbeats 10 s apart, then the program came back with 1 screw instead of 5)
        let (text, tone) = if mode == "3" { ("Controller in its SET menu", "wait") } else { signal_text(enabled, stop) };
        self.set("io_state", text);
        self.set("io_tone", tone);
        let parse = |s: &str| -> Option<(i64, i64)> {
            let (a, b) = s.split_once('/')?;
            Some((a.trim().parse().ok()?, b.trim().parse().ok()?))
        };
        let Some((was_enabled, was_stop, was_screw, was_mode)) = before else {
            self.signal_event(&format!("Controller: {}", text));
            if let Some((_, t)) = parse(screw) {
                self.follow_part_total(t);
            }
            return;
        };
        if was_enabled != enabled || was_stop != stop || (was_mode == "3") != (mode == "3") {
            self.signal_event(text);
        }
        if was_mode == "3" && mode != "3" {
            // settings may have changed in the menu: read the running step again
            self.reread_setpoint("left the SET menu");
        }
        if was_screw != screw && !screw.is_empty() {
            if let (Some((r0, t0)), Some((r1, t1))) = (parse(&was_screw), parse(screw)) {
                if t0 != t1 {
                    self.signal_event(&format!("Screws per part changed on the controller ({} -> {})", t0, t1));
                    self.follow_part_total(t1);
                } else {
                    // the count went back to the start without an OKALL: the sequence was cleared
                    // on the controller (CLEAR input, Left key or the PLC); the part starts over here too
                    let restarted = if self.screw_style == "done" { r1 == 0 && r0 > 0 } else { r1 == t1 && r0 < t0 };
                    if restarted && !self.okall_seen && !self.seq_just_moved {
                        self.signal_event(&format!("Screw count restarted on the controller ({} -> {})", was_screw, screw));
                        if let Some((done, total)) = self.part_count.as_mut() {
                            self.restart_undo = Some(*done);
                            *done = 0;
                            *total = Some(t1);
                            self.part_base = 0;
                            self.show_part_count();
                            self.set("scan_note", "Controller sequence cleared · part count restarted");
                        }
                    }
                }
            }
        }
        if stop == "L" && was_stop != "L" {
            if let Some((done, _)) = self.part_count.as_mut() {
                *done = 0;
                self.show_part_count();
            }
        }
        self.okall_seen = false;
        self.seq_just_moved = false;
    }

    /// Job mode: the controller went on to another sequence while a part is open. The part goes on
    /// with that sequence (its total = screws counted so far + what the sequence still needs),
    /// instead of taking the new sequence's smaller total as its own and finishing early.
    /// `counted`: this frame is an OK result that is about to be counted. True when it moved.
    fn seq_moved(&mut self, job: &str, seq: &str, screw: &str, counted: bool) -> bool {
        let now = (job.trim().to_string(), seq.trim().to_string());
        if now.0.is_empty() && now.1.is_empty() {
            return false;
        }
        self.last_jobseq = Some(now.clone());
        let Some((done, _)) = self.part_count else { return false };
        if self.barcode.is_empty() {
            return false;
        }
        let before = self.part_seq.replace(now.clone());
        let Some(before) = before.filter(|b| *b != now) else { return false };
        let Some((a, b)) = screw.split_once('/').and_then(|(a, b)| Some((a.trim().parse::<i64>().ok()?, b.trim().parse::<i64>().ok()?)))
        else {
            return false;
        };
        let left = if self.screw_style == "done" { (b - a).max(0) } else { a.max(0) };
        let done_after = done + counted as i64;
        self.part_base = done_after + left - b;
        if let Some((_, total)) = self.part_count.as_mut() {
            *total = Some(self.part_base + b);
        }
        self.show_part_count();
        self.signal_event(&format!("Sequence changed on the controller (job/seq {}/{} -> {}/{}) · part {} goes on: {} screws left",
                                   before.0, before.1, now.0, now.1, self.barcode, left));
        true
    }

    /// The open part has as many screws as the controller's program: when the program changes
    /// mid-part the part follows it, or it could never finish and every next scan is refused.
    fn follow_part_total(&mut self, total: i64) {
        if total <= 0 {
            return;
        }
        let total = self.part_base + total;
        let Some((done, t)) = self.part_count.as_mut() else { return };
        if *t == Some(total) {
            return;
        }
        let done = *done;
        *t = Some(total);
        self.show_part_count();
        if done >= total && !self.barcode.is_empty() {
            self.signal_event(&format!("Part {} has its {} screws", self.barcode, total));
            self.part_complete();
        }
    }

    /// Forget the running program/step so the next heartbeat reads it again.
    fn reread_setpoint(&mut self, why: &str) {
        self.cons(&format!("Reading the running step again: {}", why));
        self.active_prog = None;
        self.active_step = None;
        self.setpoint = None;
        self.sp_tries = 0;
    }

    fn signal_event(&mut self, what: &str) {
        let line = format!("{}  {}", chrono::Local::now().format("%H:%M:%S"), what);
        self.cons(&format!("SIGNAL  {}", what));
        self.engine.note(&format!("SIGNAL {}", what));
        self.signal_log.push_front(line);
        self.signal_log.truncate(6);
        let list: Vec<Value> = self.signal_log.iter().map(|l| s(l)).collect();
        self.update("io_events", Value::Array(list));
    }

    fn on_data100(&mut self, p: &[String]) {
        use d100::*;
        // a result an earlier run already saved, sent again because the controller never got
        // its ack (line log 2026-12-07: No. 483 came first on connect, 2 h older than the clock)
        let stamp = Self::saved_key(p);
        if stamp == self.saved_result && self.last_device_count.is_none() {
            self.last_device_count = Some(Self::result_key(p));
            let line = format!("SIGNAL controller re-sent result No. {} from {}/{}/{} {}:{}:{} - already saved, skipped",
                               g(p, COUNT).trim_start_matches('0'), g(p, Y), g(p, M), g(p, D), g(p, H), g(p, MI), g(p, S));
            self.cons(&line.replacen("SIGNAL ", "SIGNAL  ", 1));
            self.engine.note(&line);
            return;
        }
        // Settings > Barcodes > Barcode on: nothing counts until a part is scanned
        if self.waiting_for_scan() {
            let key = Self::result_key(p);
            if Some(&key) == self.last_device_count.as_ref() {
                return;
            }
            self.last_device_count = Some(key);
            self.curve.clear();
            self.curve_active = false;
            let line = format!("SIGNAL result No. {} ({}) not counted: no barcode scanned",
                               g(p, COUNT).trim_start_matches('0'), g(p, STATUS).trim_end_matches('_'));
            self.cons(&line.replacen("SIGNAL ", "SIGNAL  ", 1));
            self.engine.note(&line);
            self.scan_error("Scan the part barcode first · that tightening was not counted");
            self.notice("Scan the barcode first", "Nothing is counted or saved until the part barcode is scanned.", "warning");
            return;
        }
        let count = g(p, COUNT).to_string();
        let unit = torque_unit_name(g(p, TQUNIT)).unwrap_or(g(p, TQUNIT)).to_string();
        let status = g(p, STATUS).trim_end_matches('_').to_string();
        let torque = g(p, TORQUE).to_string();
        let ftime = g(p, FTIME).to_string();
        let thread = g(p, FTHREAD).to_string();
        let screw = g(p, SCREW).to_string();
        let prog = g(p, PROGUNIT).to_string();
        let clock = format!("{}:{}:{}", g(p, H), g(p, MI), g(p, S));

        self.set("verdict", &status);
        self.set("verdict_detail", &format!("{} {}  ·  {} s  ·  screw {}  ·  {}", fixed(fnum(&torque, 0.0), 3),
                                            unit, fixed(fnum(&ftime, 0.0), 3), screw, clock));
        self.set_detail("torque", &fixed(fnum(&torque, 0.0), 4), &unit);
        self.set_detail("time", &fixed(fnum(&ftime, 0.0), 3), "seconds");
        self.set_detail("thread", &fixed(fnum(&thread, 0.0), 1), "turns");
        self.set("program", &prog);
        self.set("device_id", g(p, DEVID));
        self.set("jobseq", &format!("{} / {}", g(p, JOB), g(p, SEQ)));
        let inc = incdec(g(p, INCDEC)).unwrap_or("");
        let split: Vec<&str> = screw.split('/').collect();
        match (split.len(), split.first().and_then(|x| py_int(x)), split.get(1).and_then(|x| py_int(x))) {
            (2, Some(rem), Some(tot)) => {
                let detail = match inc {
                    "DEC" => "remaining",
                    "INC" => "done",
                    _ => "",
                };
                if !detail.is_empty() {
                    self.screw_style = detail.into();
                }
                if self.part_count.is_some() {
                    let fresh = Some(Self::result_key(p)) != self.last_device_count;
                    let ok = fresh && status.to_uppercase().starts_with("OK");
                    self.seq_moved(g(p, JOB), g(p, SEQ), &screw, ok);
                    let whole = self.part_base + tot;
                    if let Some((_, total)) = self.part_count.as_mut() {
                        if total.is_some() && *total != Some(whole) {
                            self.engine.note(&format!("SIGNAL part total follows the controller: {} screws", whole));
                        }
                        *total = Some(whole);
                    }
                    self.show_part_count();
                } else {
                    self.set_detail("screw", &format!("{} / {}", rem, tot), detail);
                }
            }
            _ if self.part_count.is_some() => self.show_part_count(),
            _ => self.set("screw", &screw),
        }
        self.jobseq_seen(g(p, JOB), g(p, SEQ));

        self.dev("Torque Unit", &unit);
        let setting = data100_to_setting(g(p, TQUNIT));
        self.learn_unit(setting);
        self.note_program(&prog);
        self.dev("Tool SN", Self::or_dash(&clean_sn(g(p, TOOLSN))));
        self.dev("Device SN", Self::or_dash(&clean_sn(g(p, DEVSN))));
        self.dev("Device ID", Self::or_dash(g(p, DEVID)));
        self.dev("Job", Self::or_dash(g(p, JOB)));
        self.dev("Sequence", Self::or_dash(g(p, SEQ)));
        self.dev("Program Unit", Self::or_dash(&prog));
        let stop = tool_stop(g(p, TOOLSTOP)).unwrap_or(g(p, TOOLSTOP)).to_string();
        self.dev("Tool Stop Status", Self::or_dash(&stop));
        let time = format!("{}/{}/{} {}", g(p, Y), g(p, M), g(p, D), clock);
        self.dev("Device Time", &time);
        let dtype = if g(p, DEVTYPE) == "4" { "TCG" } else { Self::or_dash(g(p, DEVTYPE)) }.to_string();
        self.dev("Device Type", &dtype);
        self.dev("Tool Connected", "Yes");
        self.dev("Screw Count", Self::or_dash(&screw));

        // only a NEW device count is a genuinely new tightening record
        let key = Self::result_key(p);
        if Some(&key) == self.last_device_count.as_ref() {
            return;
        }
        self.last_device_count = Some(key);
        self.curve_active = false;
        // a screw before the next heartbeat: that heartbeat cannot show the restart any more
        self.restart_check = None;
        self.saved_result = stamp;
        // best effort: without it a re-sent result is only recorded twice
        if std::fs::create_dir_all(&self.log_dir).is_ok() {
            let _ = std::fs::write(self.log_dir.join(LAST_RESULT_FILE), &self.saved_result);
        }

        let up = status.to_uppercase();
        if up.contains("OKALL") {
            self.okall_seen = true;
        }
        let state = self.get("io_state");
        let line = format!("SIGNAL result {} at screw {} · controller: {}", status, screw,
                           if state.is_empty() { "--" } else { &state });
        self.cons(&line.replacen("SIGNAL ", "SIGNAL  ", 1));
        self.engine.note(&line);
        if up.contains("OKALL") {
            self.counts[2] += 1;
            self.counts[0] += 1;
        } else if up == "OK" {
            self.counts[0] += 1;
        } else if up.contains('N') {
            self.counts[1] += 1;
        }
        self.refresh_counts();
        let undo = self.restart_undo.take();
        if let Some((done, _)) = self.part_count.as_mut() {
            if let (Some(before), true) = (undo, up.contains("OKALL")) {
                // the controller wrapped its count at the last screw and its heartbeat came
                // before this OKALL: not a cleared sequence, the part ends here
                *done = (*done).max(before);
            }
            if up.starts_with("OK") {
                *done += 1;
            }
            self.show_part_count();
        }

        let row: Vec<Value> = vec![
            json!(self.records.len() + 1),
            s(&time),
            s(&count),
            s(&clean_sn(g(p, TOOLSN))),
            s(&ftime),
            s(&torque),
            s(&unit),
            s(&thread),
            s(&status),
            s(&screw),
            s(incdec(g(p, INCDEC)).unwrap_or(g(p, INCDEC))),
            s(&self.barcode),
            s(g(p, JOB)),
            s(g(p, SEQ)),
            s(&prog),
        ];
        self.records.push(row.clone());

        // Settings > XML > Hide NG: an NG result is shown but never reaches a saved file
        let hidden = self.hide_ng() && record::is_ng(&status);
        if self.csv_autosave && !hidden {
            let written = (|| -> std::io::Result<()> {
                if self.csv.is_none() {
                    self.csv = Some(CsvLog::open(&self.log_dir)?);
                }
                let renumber = self.hide_ng();
                self.csv.as_mut().map(|c| c.write(&row, renumber)).unwrap_or(Ok(()))
            })();
            if let Err(e) = written {
                self.csv = None;
                self.scan_error(&format!("CSV logging failed: {}", reason(&e)));
            }
        }
        if !hidden {
            let entry = self.vendor_entry(p);
            if let Err(e) = self.append_xml(&entry) {
                let mut what = format!("{}: {}", self.xml_file_path, reason(&e));
                if let Some(local) = self.save_xml_locally(&entry) {
                    what.push_str(&format!(" · kept on this PC in {}", local.display()));
                }
                self.xml_failed(&what);
            }
        }
        // saved first, then shown: whoever sees the result can already find it in the files.
        // The window must see the whole curve before the result that ends it: a result first,
        // then its curve, would look like a new tightening starting
        self.flush_curve();
        self.emit("result", json!({"row": row}));
        // the part is complete when its own count is: the controller's OKALL can come early or
        // late when its count carried over from the part before
        let finished = match self.part_count {
            Some((done, Some(total))) => done >= total,
            Some((_, None)) | None => up.contains("OKALL"),
        };
        if finished && !self.barcode.is_empty() {
            self.part_complete();
        }
    }

    /// "remaining / total" or "done / total", the way the controller shows its own count.
    fn show_part_count(&mut self) {
        let Some((done, total)) = self.part_count else { return };
        let style = self.screw_style.clone();
        match total {
            Some(t) if style == "done" => self.set_detail("screw", &format!("{} / {}", done.min(t), t), "done"),
            Some(t) => self.set_detail("screw", &format!("{} / {}", (t - done).max(0), t), "remaining"),
            None => {}
        }
    }

    fn on_data101(&mut self, p: &[String]) {
        if self.waiting_for_scan() {
            return;
        }
        let (t, tq) = (fnum(g(p, 1), 0.0), fnum(g(p, 2), 0.0));
        if self.curve_active && !self.curve.is_empty() && t == 0.0 && tq == 0.0 {
            return; // the controller terminates the curve with a zero pair
        }
        if !self.curve_active {
            self.curve.clear();
            self.curve_active = true;
            self.curve_id += 1;
        }
        if self.curve.len() == CURVE_MAX {
            self.curve.pop_front();
        }
        self.curve.push_back([t, tq]);
        self.curve_dirty = true;
    }

    fn on_req101(&mut self, p: &[String], body: &str) {
        let mut tool = self.get("device/Tool SN");
        if tool == "--" || tool == "—" {
            tool.clear();
        }
        let bc = req101_barcode(body, p, &tool).trim_end_matches('_').trim().to_string();
        let bc = match self.checked_barcode(&bc) {
            Ok(Some(code)) => code,
            Ok(None) => return,
            Err(e) => {
                self.signal_event(&format!("Controller barcode refused: {}", e));
                self.scan_error(&e);
                return;
            }
        };
        match self.start_part(&bc) {
            Ok(true) => self.set("scan_note", &format!("Part {} received from the controller", bc)),
            Ok(false) => {}
            Err(e) => {
                self.signal_event(&format!("Controller barcode refused: {}", e));
                self.scan_error(&e);
            }
        }
    }

    fn on_ans151(&mut self, p: &[String]) {
        let (tool, dev) = (g(p, 9).to_string(), g(p, 10).to_string());
        self.cons(&format!("ANS151 -> tool={} device={}", tool, dev));
        if !tool.is_empty() {
            self.dev("Tool SN", &tool);
        }
        if !dev.is_empty() {
            self.dev("Device SN", &dev);
        }
    }

    fn on_ans116(&mut self, p: &[String]) {
        let (lo_r, hi_r, lo_t, hi_t) = (fnum(g(p, 12), 0.0), fnum(g(p, 13), 0.0), fnum(g(p, 14), 0.0),
                                        fnum(g(p, 15), 0.0));
        if hi_r <= 0.0 && hi_t <= 0.0 {
            return;
        }
        // the torque range is kgf.cm, like every step torque on the wire
        self.tool_limits = Some([lo_r, hi_r, lo_t, hi_t]);
        self.tool_name = g(p, 10).to_string();
        self.show_tool_limits();
        self.cons(&format!("Tool limits: RPM {}-{}, torque {}-{} kgf.cm", fmt_g(lo_r), fmt_g(hi_r),
                           fmt_g(lo_t), fmt_g(hi_t)));
    }

    /// {ANS108} uses a different layout than {CMD103}: each value goes to its own slot.
    fn on_ans108(&mut self, p: &[String]) {
        let payload = p.get(9..).map(|x| x.join(",")).unwrap_or_default();
        let mut slots: HashMap<usize, String> = ANS108_TO_CMD103.iter()
            .map(|&(slot, idx)| (slot, g(p, idx).to_string())).collect();
        let start = g(p, ANS108_START_SIGNAL);
        if start == "0" || start == "1" {
            slots.insert(14, if start == "0" { "1" } else { "0" }.into());
        }
        for (slot, val) in &slots {
            if is_digits(val) {
                self.set(&format!("controller/{}", slot_label(*slot)), val);
            }
        }
        for f in CTRL_MAP {
            let val = slots.get(&f.index).cloned().unwrap_or_default();
            if !is_digits(&val) {
                continue;
            }
            if f.kind == Kind::Choice {
                if let Some(name) = f.name_for(&val) {
                    self.set(&format!("controller/{}", tag(f)), name);
                }
            } else {
                self.set(&format!("controller/{}", tag(f)), &val);
            }
        }
        self.ctrl_loaded = true;
        let unit_code = slots.get(&2).cloned();
        self.learn_unit_code(unit_code.as_deref());
        self.cons(&format!("Controller settings read back: {}", payload));
        self.set("controller/note", "Loaded from controller. Change what you need, then Write.");
        self.controller_output = Some(self.get(&format!("controller/{}", slot_label(7))));
    }

    fn apply_readback(&mut self, payload: Vec<String>) {
        let rtype = g(&payload, 0).to_string();
        if rtype == "4" {
            let f = [g(&payload, 1).to_string(), g(&payload, 2).to_string(), g(&payload, 3).to_string()];
            self.set("program/note", &format!("Formula read: slope {}, intercept {}, offset {} (written back unchanged).",
                                              f[0], f[1], f[2]));
            self.formula = Some(f);
            return;
        }
        if rtype == "3" {
            self.apply_job_readback(&payload);
            return;
        }
        let num = fnum(g(&payload, 1), -1.0) as i64;
        let mine = match self.pending_read {
            Some(form) => {
                let f = self.form(form);
                f.rtype == rtype && Some(num) == f.requested_index.or(Some(num))
            }
            None => false,
        };
        let auto = match self.sp_wait {
            Some((w, n)) => w == rtype && n == num,
            None => false,
        };
        if auto && rtype == "2" {
            self.setpoint_program(&payload);
        }
        if rtype == "1" {
            if let Some(step) = self.active_step {
                if auto || num == step {
                    self.setpoint_step(&payload);
                }
            }
        }
        if !mine {
            return;
        }
        let form = match self.pending_read {
            Some(f) => f,
            None => return,
        };
        let (key, map) = {
            let f = self.form(form);
            (f.key, f.map)
        };
        for f in map {
            if f.index >= payload.len() {
                continue;
            }
            let mut raw = payload[f.index].clone();
            if f.kind == Kind::Choice {
                raw = f.name_for(&raw).map(String::from).unwrap_or(raw);
            } else if rtype == "1" && TS_TORQUE_FIELDS.contains(&f.label) {
                raw = wire_to_display(&raw, &self.shown_unit.clone());
            }
            self.set(&format!("{}/{}", key, f.label), &raw);
        }
        let (lo, hi) = self.form(form).read_safe;
        self.form_mut(form).readback = Some(payload);
        self.set(&format!("{}/note", key), &format!(
            "Loaded from controller. Fields {}\u{2013}{} are carried straight back into the next write, so values this form does not show are preserved instead of being reset to a default.", lo, hi));
        self.pending_read = None;
    }

    /// ANS124 sel 3: [1] job, [2] count, [3] block start (1 or 26), then (seq, TP, TR) triplets;
    /// retract dir/force/rpm are the 5th-3rd last.
    fn apply_job_readback(&mut self, payload: &[String]) {
        if payload.len() < 5 || !is_digits(&payload[1]) || py_int(&payload[1]) != self.read_job {
            return;
        }
        let count = fnum(g(payload, 2), 0.0) as i64;
        let start = g(payload, 3).to_string();
        let (base, n) = if self.dev_fw != 0.0 && self.dev_fw <= 1.011 {
            (0usize, (count.max(0) as usize).min(JS_SEQ_COUNT))
        } else {
            (if start == "26" { JS_HALF } else { 0 }, JS_HALF)
        };
        for k in 0..n {
            let (tp, tr) = (g(payload, 4 + 3 * k).to_string(), g(payload, 5 + 3 * k).to_string());
            if !tp.is_empty() && base + k < JS_SEQ_COUNT {
                self.set(&format!("job/Seq {:02} · Program", base + k + 1), &(fnum(&tp, 0.0) as i64).to_string());
                self.set(&format!("job/Seq {:02} · Repeat", base + k + 1), &(fnum(&tr, 0.0) as i64).to_string());
            }
        }
        let dir = dir_name(g_back(payload, 5)).map(String::from).unwrap_or_else(|| self.get("job/Retract direction"));
        self.set("job/Retract direction", &dir);
        self.set("job/Retract force (0–9)", g_back(payload, 4));
        self.set("job/Retract RPM", g_back(payload, 3));
        self.set("job/note", &format!("Loaded job {} from controller ({} sequences).", payload[1], count));
        if self.dev_fw != 0.0 && self.dev_fw <= 1.011 {
            self.job_loaded.extend([0, 1]);
        } else {
            self.job_loaded.insert(if start == "26" { 1 } else { 0 });
        }
        if self.job_loaded.len() == 2 {
            let job = self.read_job.unwrap_or(0);
            self.set("job/note", &format!("Loaded job {} · all 50 sequences.", job));
            self.screws_job_read(job);
        }
    }

    // ---- torque unit and set point --------------------------------------
    fn learn_unit(&mut self, setting_code: Option<&str>) {
        self.learn_unit_code(setting_code);
    }

    fn learn_unit_code(&mut self, setting_code: Option<&str>) {
        let unit = match setting_code.and_then(setting_unit) {
            Some(u) => u,
            None => return,
        };
        if Some(unit) == self.ctrl_unit {
            return;
        }
        self.ctrl_unit = Some(unit);
        if unit != self.shown_unit {
            for label in TS_TORQUE_FIELDS {
                let key = format!("step/{}", label);
                let v = convert_display(&self.get(&key), &self.shown_unit.clone(), unit);
                self.set(&key, &v);
            }
            self.shown_unit = unit.into();
        }
        self.set("torque/Unit", unit);
        self.refresh_unit_views();
    }

    fn refresh_unit_views(&mut self) {
        match self.ctrl_unit {
            Some(u) => self.set_detail("unit", u, "controller setting"),
            None => self.set_detail("unit", "", "not read yet"),
        }
        let note = format!("Torque values below are in {}{}", self.shown_unit,
                           if self.ctrl_unit.is_some() { "" } else { " (the controller's unit has not been read yet)" });
        self.set("step/unit_note", &note);
        self.show_tool_limits();
        self.show_setpoint();
    }

    fn show_tool_limits(&mut self) {
        if let Some([lo_r, hi_r, lo_t, hi_t]) = self.tool_limits {
            let unit = self.shown_unit.clone();
            let text = format!("RPM {}–{}      Torque {}–{} {}      Tool {}", fmt_g(lo_r), fmt_g(hi_r),
                               wire_value_to_display(lo_t, &unit), wire_value_to_display(hi_t, &unit), unit,
                               self.tool_name);
            self.set("tool_limits", &text);
        }
    }

    fn note_program(&mut self, prog: &str) {
        let n = fnum(prog, 0.0) as i64;
        if n <= 0 {
            return;
        }
        if Some(n) != self.active_prog {
            self.active_prog = Some(n);
            self.active_step = None;
            self.setpoint = None;
            self.refresh_setpoint();
        } else if self.setpoint.is_none()
            && self.sp_asked.map(|t| t.elapsed() > Duration::from_secs(if self.sp_tries < 3 { 5 } else { 60 }))
                .unwrap_or(true) {
            // a fresh plug-in can miss the first request: ask again until it is answered
            self.refresh_setpoint();
        }
    }

    fn refresh_setpoint(&mut self) {
        let prog = match self.active_prog {
            Some(p) if self.engine.running() => p,
            _ => return,
        };
        self.sp_asked = Some(Instant::now());
        self.sp_tries += 1;
        if self.sp_tries == 3 {
            self.engine.note("SIGNAL controller does not answer the program read (CMD124); asking once a minute");
        }
        let mut delay = 0;
        if self.ctrl_unit.is_none() {
            self.send_simple("CMD108", &["1", "1"], false);
            delay = 300;
        }
        self.sp_wait = Some(("2", prog));
        self.send_later(delay, "sp_prog", "CMD124", vec!["1".into(), "2".into(), prog.to_string(), "1".into()],
                        true, "query");
    }

    /// {ANS124} program: steps 1-5 are slots 4-8; the last step in use tightens to the final torque.
    fn setpoint_program(&mut self, payload: &[String]) {
        let steps: Vec<i64> = (4..9).map(|i| fnum(g(payload, i), 0.0) as i64).filter(|&s| s > 0).collect();
        self.sp_wait = None;
        self.sp_tries = 0;
        let step = match steps.last() {
            Some(&s) => s,
            None => return,
        };
        self.active_step = Some(step);
        self.sp_wait = Some(("1", step));
        self.send_later(300, "sp_step", "CMD124", vec!["1".into(), "1".into(), step.to_string(), "1".into()],
                        true, "query");
    }

    fn setpoint_step(&mut self, payload: &[String]) {
        // the step the scans write back is always the controller's own, as read last: a torque
        // changed on its front panel stays (a saved copy written back would undo it)
        let step_no = fnum(g(payload, 1), 0.0) as i64;
        if step_no > 0 {
            self.app_wrote_step = false;
            self.remember_step(step_no, payload);
        }
        self.setpoint = Some(Setpoint {
            prog: self.active_prog.unwrap_or(0),
            step: self.active_step.unwrap_or(0),
            rpm: g(payload, STEP_RPM).into(),
            torque: g(payload, STEP_TORQUE).into(),
            hi: g(payload, STEP_HI).into(),
            lo: g(payload, STEP_LO).into(),
            readback: payload.to_vec(),
        });
        if matches!(self.sp_wait, Some(("1", _))) {
            self.sp_wait = None;
        }
        self.show_setpoint();
        // a part scanned before the step was known: write it now, unless screws were driven
        if self.scan_write_due {
            self.scan_write_due = false;
            if !self.barcode.is_empty() && matches!(self.part_count, Some((0, _)) | None) {
                self.write_scan_step();
            }
        }
        if self.op_loading {
            self.op_loading = false;
            self.op_fill();
            self.screws_step_done();
        }
    }

    fn show_setpoint(&mut self) {
        let sp = match &self.setpoint {
            Some(sp) => sp.clone(),
            None => return,
        };
        let unit = self.shown_unit.clone();
        let detail = format!("{}  ·  HI {}  ·  LO {}  ·  P{} step {}", unit, wire_to_display(&sp.hi, &unit),
                             wire_to_display(&sp.lo, &unit), sp.prog, sp.step);
        self.set_detail("setpoint", &wire_to_display(&sp.torque, &unit), &detail);
    }

    /// Re-read what was written so the screen shows the controller's values.
    fn after_write_ack(&mut self, hdr: &str) {
        match hdr {
            "ANS103" => self.send_later(300, "ack_ctrl", "CMD108", strings(&["1", "1"]), false, "query"),
            "ANS121" => {
                if let Some(step) = self.active_step {
                    self.sp_wait = Some(("1", step));
                    self.send_later(600, "ack_step", "CMD124",
                                    vec!["1".into(), "1".into(), step.to_string(), "1".into()], true, "query");
                }
            }
            "ANS122" => self.refresh_setpoint(),
            "ANS123" => self.screws_half_acked(),
            _ => {}
        }
    }

    // ---- operator torque setup ---------------------------------------------
    fn op_unit(&self) -> String {
        let u = self.get("torque/Unit");
        if u.is_empty() { WIRE_UNIT.into() } else { u }
    }

    fn op_load(&mut self) {
        if !self.engine.running() {
            self.set("torque/note", "Connect to the controller first.");
            return;
        }
        let prog = match self.active_prog {
            Some(p) => p,
            None => {
                self.set("torque/note", "Waiting for the controller to report the running program. Try again in a few seconds.");
                return;
            }
        };
        self.op_loading = true;
        self.send_simple("CMD108", &["1", "1"], false);
        self.sp_wait = Some(("2", prog));
        self.send_later(300, "sp_prog", "CMD124", vec!["1".into(), "2".into(), prog.to_string(), "1".into()],
                        true, "query");
        self.op_show_screws();
        self.set("torque/note", "Loading from the controller…");
    }

    /// The heartbeat or a result named the running job and sequence.
    fn jobseq_seen(&mut self, job: &str, seq: &str) {
        if job.trim().is_empty() && seq.trim().is_empty() {
            return;
        }
        self.last_jobseq = Some((job.trim().to_string(), seq.trim().to_string()));
    }

    /// The running job and sequence from the controller's heartbeat or last result.
    fn running_jobseq(&self) -> Option<(i64, i64)> {
        let (job, seq) = self.last_jobseq.as_ref()?;
        let job = job.trim().parse::<i64>().ok().filter(|j| (1..=50).contains(j))?;
        let seq = seq.trim().parse::<i64>().ok().filter(|s| (1..=JS_SEQ_COUNT as i64).contains(s))?;
        Some((job, seq))
    }

    /// The running sequence's screw count: REQ100 field 27 "remaining / total screws" (KL-TCG
    /// Basic Data Output Protocol). The heartbeat comes every second, so nothing has to be read.
    fn heartbeat_screws(&self) -> Option<(i64, i64, i64)> {
        let (job, seq) = self.running_jobseq()?;
        let (_, _, screw, _) = self.signals.as_ref()?;
        let total = screw.split_once('/')?.1.trim().parse::<i64>().ok().filter(|t| *t > 0)?;
        Some((job, seq, total))
    }

    /// Torque setup's screw count, as the controller reports it now.
    fn op_show_screws(&mut self) {
        self.op_screws = self.heartbeat_screws();
        self.op_screws_due = self.op_screws.is_none();
        let shown = self.op_screws.map(|(_, _, t)| t.to_string()).unwrap_or_default();
        self.set("torque/Screws", &shown);
        self.set("torque/target", &self.op_target());
    }

    fn op_target(&self) -> String {
        let step = match &self.setpoint {
            Some(sp) if self.op_loaded => format!("Program {}  ·  Step {}", sp.prog, sp.step),
            _ => String::new(),
        };
        let seq = match &self.op_screws {
            Some((job, seq, _)) => format!("Job {}  ·  Sequence {}", job, seq),
            None => String::new(),
        };
        let both: Vec<String> = [step, seq].into_iter().filter(|s| !s.is_empty()).collect();
        both.join("  ·  ")
    }

    /// A changed screw count, checked: (job, sequence, from, to), or None when unchanged.
    fn op_screws_write(&mut self, problems: &mut Vec<String>, lines: &mut Vec<String>)
                       -> Option<(i64, i64, i64, i64)> {
        let raw = self.get("torque/Screws").trim().to_string();
        let Some((job, seq, was)) = self.op_screws else {
            if !raw.is_empty() {
                problems.push("• Screw count: the controller has not reported its screw count yet. Press Load again.".into());
            }
            return None;
        };
        if raw.is_empty() {
            self.set("torque/Screws", &was.to_string());
            return None;
        }
        let count = fmt_int(&raw);
        self.set("torque/Screws", &count);
        if let Some(err) = validate_field(&count, Kind::Int, Some(1.0), Some(99.0)) {
            problems.push(format!("• Screw count: {}", err));
            return None;
        }
        let to = count.parse::<i64>().unwrap_or(was);
        if to == was {
            return None;
        }
        if self.running_jobseq() != Some((job, seq)) {
            problems.push("• Screw count: the controller moved to another sequence. Press Load again.".into());
            return None;
        }
        lines.push(format!("Screw count  {} → {}  (job {}, sequence {})", was, to, job, seq));
        Some((job, seq, was, to))
    }

    /// Move the screw count write to its next stage, with a time limit for the controller's answer.
    fn screws_stage(&mut self, mut write: ScrewWrite) {
        write.token = self.next_id();
        let ms = match write.stage {
            ScrewStage::Step => 8000,
            ScrewStage::ReadJob => 5000,
            ScrewStage::FirstHalf | ScrewStage::SecondHalf => 4000,
            ScrewStage::Confirm => 6000,
        };
        self.after(ms, Timer::Screws(write.token));
        self.screw_write = Some(write);
    }

    fn screws_failed(&mut self, why: &str) {
        let Some(w) = self.screw_write.take() else { return };
        let text = format!("Screw count {} → {} not written (job {}, sequence {}): {}", w.from, w.to, w.job, w.seq, why);
        self.engine.note(&format!("SIGNAL {}", text));
        self.cons(&text);
        self.set("torque/note", &text);
        self.write_error("Screw count", &text);
    }

    /// The step write was read back: now read the job, alone on the line.
    fn screws_step_done(&mut self) {
        let Some(w) = self.screw_write.clone().filter(|w| w.stage == ScrewStage::Step) else { return };
        if self.running_jobseq() != Some((w.job, w.seq)) {
            self.screws_failed("the controller moved to another sequence");
            return;
        }
        self.read_job = Some(w.job);
        self.job_loaded.clear();
        self.set("job/Job number", &w.job.to_string());
        self.set("torque/note", "Step written. Reading the job for the screw count…");
        self.send_later(300, "op_job_read", "CMD124", vec!["1".into(), "3".into(), w.job.to_string(), "1".into()],
                        true, "query");
        self.screws_stage(ScrewWrite { stage: ScrewStage::ReadJob, ..w });
    }

    /// Both halves of a job came back: write the first half with only this sequence's count changed.
    fn screws_job_read(&mut self, job: i64) {
        let Some(w) = self.screw_write.clone().filter(|w| w.stage == ScrewStage::ReadJob && w.job == job) else { return };
        let key = format!("job/Seq {:02} · Repeat", w.seq);
        let program = fnum(&self.get(&format!("job/Seq {:02} · Program", w.seq)), 0.0) as i64;
        let on_ctrl = fnum(&self.get(&key), 0.0) as i64;
        if program <= 0 {
            self.screws_failed("that sequence has no program in the job");
            return;
        }
        if on_ctrl != w.from {
            // the heartbeat's total is not this sequence's count: do not guess which one to change
            self.screws_failed(&format!("the job holds {} screws for that sequence but the controller reports {}",
                                        on_ctrl, w.from));
            return;
        }
        self.set(&key, &w.to.to_string());
        let (first, _) = self.js_payloads();
        // a moment after the controller's last frame (and the CMD100 that answers it)
        self.send_later(300, "op_job", "CMD123", first, true, "write");
        self.screws_stage(ScrewWrite { stage: ScrewStage::FirstHalf, ..w });
    }

    /// ANS123: the second half goes after the first is in; after both, wait for the heartbeat.
    fn screws_half_acked(&mut self) {
        let Some(w) = self.screw_write.clone() else { return };
        match w.stage {
            ScrewStage::FirstHalf => {
                let (_, second) = self.js_payloads();
                self.send_later(300, "job_write", "CMD123", second, true, "write");
                self.screws_stage(ScrewWrite { stage: ScrewStage::SecondHalf, ..w });
            }
            ScrewStage::SecondHalf => {
                self.set("torque/note", &format!("Screw count sent. Waiting for the controller to show {} screws…", w.to));
                self.screws_stage(ScrewWrite { stage: ScrewStage::Confirm, ..w });
            }
            _ => {}
        }
    }

    /// The heartbeat shows the new total: done.
    fn screws_confirm(&mut self) {
        let Some(w) = self.screw_write.clone().filter(|w| w.stage == ScrewStage::Confirm) else { return };
        if self.heartbeat_screws() != Some((w.job, w.seq, w.to)) {
            return;
        }
        self.screw_write = None;
        self.op_screws = Some((w.job, w.seq, w.to));
        self.set("torque/Screws", &w.to.to_string());
        let text = format!("Screw count {} → {} on the controller (job {}, sequence {}).", w.from, w.to, w.job, w.seq);
        self.engine.note(&format!("SIGNAL {}", text));
        self.cons(&text);
        self.set("torque/note", &text);
        self.notice("Screw count", &text, "success");
    }

    fn screws_timeout(&mut self, token: u64) {
        let Some(stage) = self.screw_write.as_ref().filter(|w| w.token == token).map(|w| w.stage) else { return };
        self.screws_failed(match stage {
            ScrewStage::Step => "the step write was not read back",
            ScrewStage::ReadJob => "the controller did not send the job",
            ScrewStage::FirstHalf => "the controller did not acknowledge the first job half",
            ScrewStage::SecondHalf => "the controller did not acknowledge the second job half (sequences 26-50)",
            ScrewStage::Confirm => "the job was written but the controller still reports the old screw count",
        });
    }

    fn op_fill(&mut self) {
        let sp = match &self.setpoint {
            Some(sp) => sp.clone(),
            None => return,
        };
        let unit = self.ctrl_unit.unwrap_or(WIRE_UNIT).to_string();
        self.set("torque/Unit", &unit);
        self.op_shown_unit = unit.clone();
        self.set("torque/unit_note", &format!("Torque values are in {}", unit));
        self.set("torque/Set Torque", &wire_to_display(&sp.torque, &unit));
        self.set("torque/HI Torque", &wire_to_display(&sp.hi, &unit));
        self.set("torque/LO Torque", &wire_to_display(&sp.lo, &unit));
        self.set("torque/RPM", &fmt_int(&sp.rpm));
        self.op_loaded = true;
        self.set("torque/target", &self.op_target());
        self.set("torque/note", "Loaded from the controller. Change what you need, then Write.");
    }

    fn op_check(&mut self) -> (Vec<String>, HashMap<&'static str, f64>, String) {
        let unit = self.op_unit();
        let mut problems = Vec::new();
        let mut wire = HashMap::new();
        for label in ["Set Torque", "HI Torque", "LO Torque"] {
            let key = format!("torque/{}", label);
            let v = fmt_field(&self.get(&key), Kind::Float, Some(decimals(&unit)));
            self.set(&key, &v);
            match py_float(&display_to_wire(&v, &unit)) {
                None => {
                    problems.push(format!("• {}: not a number", label));
                    continue;
                }
                Some(w) => {
                    wire.insert(label, w);
                    if !(WIRE_MIN <= w && w <= WIRE_MAX) {
                        problems.push(format!("• {}: must be {}–{} {}", label, wire_value_to_display(WIRE_MIN, &unit),
                                              wire_value_to_display(WIRE_MAX, &unit), unit));
                    }
                }
            }
        }
        let rpm = fmt_int(&self.get("torque/RPM"));
        self.set("torque/RPM", &rpm);
        let rpm_value = if is_digits(&rpm) { rpm.parse::<f64>().ok() } else { None };
        if !matches!(rpm_value, Some(r) if (1.0..=99999.0).contains(&r)) {
            problems.push("• RPM: must be a whole number 1–99999".into());
        }
        if wire.len() == 3 && !(wire["LO Torque"] <= wire["Set Torque"] && wire["Set Torque"] <= wire["HI Torque"]) {
            problems.push("• Set Torque must lie between LO Torque and HI Torque".into());
        }
        if let Some([lo_r, hi_r, lo_t, hi_t]) = self.tool_limits {
            if let Some(r) = rpm_value {
                if !(lo_r <= r && r <= hi_r) {
                    problems.push(format!("• RPM {} is outside this tool's range {}–{}", rpm, fmt_g(lo_r), fmt_g(hi_r)));
                }
            }
            if let Some(&t) = wire.get("Set Torque") {
                if !(lo_t <= t && t <= hi_t) {
                    problems.push(format!("• Set Torque is outside this tool's range {}–{} {}",
                                          wire_value_to_display(lo_t, &unit), wire_value_to_display(hi_t, &unit), unit));
                }
            }
        }
        (problems, wire, rpm)
    }

    fn op_write(&mut self) {
        if !self.engine.running() {
            self.set("torque/note", "Connect to the controller first.");
            return;
        }
        let sp = match &self.setpoint {
            Some(sp) if Some(sp.step) == self.active_step && Some(sp.prog) == self.active_prog => sp.clone(),
            _ => {
                self.set("torque/note", "Press Load first, so the rest of the step is kept.");
                return;
            }
        };
        let unit = self.op_unit();
        let new_unit = Some(unit.as_str()) != self.ctrl_unit;
        if new_unit && !self.ctrl_loaded {
            self.set("torque/note", "Press Load first, so the controller settings are kept.");
            return;
        }
        let (mut problems, wire, rpm) = self.op_check();
        let mut screw_lines = Vec::new();
        let screws = self.op_screws_write(&mut problems, &mut screw_lines);
        if !problems.is_empty() {
            self.write_error("Write blocked", &problems.join("\n"));
            return;
        }
        let mut payload = strings(TS_TEMPLATE);
        carry_readback(&mut payload, &sp.readback, "1", (1, 13));
        payload[STEP_NO] = sp.step.to_string();
        payload[STEP_RPM] = rpm.clone();
        payload[STEP_TORQUE] = fixed(wire["Set Torque"], 2);
        payload[STEP_HI] = fixed(wire["HI Torque"], 2);
        payload[STEP_LO] = fixed(wire["LO Torque"], 2);
        let tc = payload.last().map(|x| x.is_empty()).unwrap_or(false);
        if tc {
            payload.pop();
        }
        let mut lines = vec![
            format!("Set Torque   {} {}", self.get("torque/Set Torque"), unit),
            format!("HI Torque    {} {}", self.get("torque/HI Torque"), unit),
            format!("LO Torque    {} {}", self.get("torque/LO Torque"), unit),
            format!("RPM          {}", rpm),
        ];
        if new_unit {
            lines.push(format!("Torque unit  {} → {}", self.ctrl_unit.unwrap_or("?"), unit));
        }
        lines.extend(screw_lines);
        let mut settings: Vec<String> = (0..16).map(|i| {
            let v = self.get(&format!("controller/{}", slot_label(i)));
            fmt_int(if v.is_empty() { "0" } else { &v })
        }).collect();
        settings[2] = setting_code(&unit).unwrap_or("2").into();
        let action = Action::OpWrite { prog: sp.prog, step: sp.step, new_unit, settings, payload, tc, screws };
        self.confirm_write("Write to controller", &format!("Program {}, step {}:\n\n{}", sp.prog, sp.step,
                                                           lines.join("\n")), action);
    }

    // ---- engineer forms --------------------------------------------------------
    fn confirm_write(&mut self, title: &str, text: &str, action: Action) {
        let token = self.next_id();
        self.confirmation = Some((token, self.link_id, self.role.clone(), action));
        self.emit("confirm", json!({"id": token, "title": title, "text": text}));
    }

    fn run_action(&mut self, action: Action) {
        match action {
            Action::Frame { frame, source } => {
                if frame.starts_with("{CMD121,") && self.engine.send_frame(&frame, source) {
                    self.app_wrote_step = true;
                } else if !frame.starts_with("{CMD121,") {
                    self.engine.send_frame(&frame, source);
                }
            }
            Action::JobWrite { first, second } => {
                let mut fields = pc_stamp();
                fields.extend(first);
                if self.engine.send_frame(&build("CMD123", &fields, true), "write") {
                    self.send_later(1000, "job_write", "CMD123", second, true, "write");
                }
            }
            Action::OpWrite { prog, step, new_unit, settings, payload, tc, screws } => {
                if (self.active_prog, self.active_step) != (Some(prog), Some(step)) {
                    self.write_error("Write blocked", "The running step changed. Load it again before writing.");
                    return;
                }
                if let Some((j, s, _, _)) = &screws {
                    if self.running_jobseq() != Some((*j, *s)) {
                        self.write_error("Write blocked", "The running sequence changed. Load it again before writing.");
                        return;
                    }
                }
                let ok = if new_unit {
                    let mut fields = pc_stamp();
                    fields.extend(settings);
                    let ok = self.engine.send_frame(&build("CMD103", &fields, false), "write");
                    if ok {
                        self.send_later(400, "op_step", "CMD121", payload, tc, "write");
                    }
                    ok
                } else {
                    let mut fields = pc_stamp();
                    fields.extend(payload);
                    self.engine.send_frame(&build("CMD121", &fields, tc), "write")
                };
                if ok {
                    self.app_wrote_step = true;
                    self.set("torque/note", "Write sent. Waiting for controller read-back.");
                    if let Some((job, seq, from, to)) = screws {
                        // the job goes out only after the step write is read back (screws_step_done)
                        self.screws_stage(ScrewWrite { job, seq, from, to, stage: ScrewStage::Step, token: 0 });
                    }
                }
            }
        }
    }

    fn compose(&mut self, form: Form) -> (Vec<String>, bool) {
        let (key, map, template, rtype, read_safe, rb) = {
            let f = self.form(form);
            (f.key, f.map, f.template, f.rtype, f.read_safe, f.readback.clone())
        };
        let mut payload = strings(template);
        if let Some(rb) = &rb {
            carry_readback(&mut payload, rb, rtype, read_safe);
        }
        if rtype == "2" {
            // formula from the controller, REC bits only on FW >= 2.004
            if let Some(formula) = &self.formula {
                for (slot, val) in TP_FORMULA_SLOTS.iter().zip(formula) {
                    payload[*slot] = val.clone();
                }
            }
            if let Some(rb) = &rb {
                if rb.len() > 13 && !rb[13].is_empty() {
                    payload[TP_REC_SLOT] = rb[13].clone();
                }
            }
            if self.dev_fw != 0.0 && self.dev_fw < REC_FIRMWARE {
                payload.remove(TP_REC_SLOT);
            }
        }
        let shown = self.shown_unit.clone();
        for f in map {
            let fkey = format!("{}/{}", key, f.label);
            let raw0 = self.get(&fkey).trim().to_string();
            let raw = if f.kind == Kind::Choice {
                f.code_for(&raw0).map(String::from).unwrap_or(raw0)
            } else if rtype == "1" && TS_TORQUE_FIELDS.contains(&f.label) {
                self.set(&fkey, &fmt_field(&raw0, f.kind, Some(decimals(&shown))));
                display_to_wire(&raw0, &shown)
            } else {
                let v = fmt_field(&raw0, f.kind, f.spec);
                self.set(&fkey, &v);
                v
            };
            while payload.len() <= f.index {
                payload.push("0".into());
            }
            payload[f.index] = raw;
        }
        if payload.last().map(|x| x.is_empty()).unwrap_or(false) {
            payload.pop();
            (payload, true)
        } else {
            (payload, false)
        }
    }

    fn read_params(&mut self, form: Form) {
        let key = self.form(form).key;
        let idx_raw = self.get(&format!("{}/Read index", key));
        let idx = fmt_int(if idx_raw.is_empty() { "1" } else { &idx_raw });
        self.set(&format!("{}/Read index", key), &idx);
        self.pending_read = Some(form);
        let rtype = self.form(form).rtype;
        self.form_mut(form).requested_index = py_int(&idx);
        self.send_simple("CMD124", &["1", rtype, &idx, "1"], true);
        if rtype == "2" {
            self.send_later(300, "formula", "CMD124", strings(&["1", "4", "0", "1"]), true, "query");
        }
        let title = self.form(form).title;
        self.cons(&format!("Read requested: {} #{}", title, idx));
    }

    fn check_limits(&self, form: Form) -> Vec<String> {
        let [lo_r, hi_r, lo_t, hi_t] = match self.tool_limits {
            Some(l) => l,
            None => return vec![],
        };
        let f = self.form(form);
        let mut problems = Vec::new();
        if f.map.iter().any(|p| p.label == "RPM") {
            let r = fnum(&self.get(&format!("{}/RPM", f.key)), -1.0);
            if r >= 0.0 && !(lo_r <= r && r <= hi_r) {
                problems.push(format!("RPM {} is outside this tool's range {}-{}", fmt_g(r), fmt_g(lo_r), fmt_g(hi_r)));
            }
        }
        let unit = &self.shown_unit;
        for name in TS_TORQUE_FIELDS {
            if f.map.iter().any(|p| p.label == *name) {
                let t = fnum(&self.get(&format!("{}/{}", f.key, name)), -1.0);
                if t > 0.0 && !(lo_t <= to_wire(t, unit) && to_wire(t, unit) <= hi_t) {
                    problems.push(format!("{} {} {} is outside this tool's range {}-{} {}", name, fmt_g(t), unit,
                                          wire_value_to_display(lo_t, unit), wire_value_to_display(hi_t, unit), unit));
                }
            }
        }
        problems
    }

    fn write_params(&mut self, form: Form) {
        // Validate every field first: one malformed value and the controller drops the frame.
        let (key, map, rtype, wcmd) = {
            let f = self.form(form);
            (f.key, f.map, f.rtype, f.wcmd)
        };
        let shown = self.shown_unit.clone();
        let mut problems = Vec::new();
        for f in map {
            if f.kind == Kind::Choice {
                continue;
            }
            let fkey = format!("{}/{}", key, f.label);
            let torque = rtype == "1" && TS_TORQUE_FIELDS.contains(&f.label);
            let value = if torque {
                let v = fmt_field(&self.get(&fkey), f.kind, Some(decimals(&shown)));
                self.set(&fkey, &v);
                display_to_wire(&v, &shown)
            } else {
                let v = fmt_field(&self.get(&fkey), f.kind, f.spec);
                self.set(&fkey, &v);
                v
            };
            if let Some(mut err) = validate_field(&value, f.kind, f.lo, f.hi) {
                if torque {
                    err.push_str(" kgf.cm");
                }
                problems.push(format!("\u{2022} {}: {}", f.label, err));
            }
        }
        problems.extend(self.check_limits(form).into_iter().map(|p| format!("\u{2022} {}", p)));
        if rtype == "2" && self.formula.is_none() {
            problems.push("\u{2022} Press 'Read from controller' first: a program write also carries the calibration formula, which must be the controller's own values".into());
        }
        let (payload, tc) = self.compose(form);
        let mut fields = pc_stamp();
        fields.extend(payload);
        let frame = build(wcmd, &fields, tc);
        if !problems.is_empty() {
            self.write_error("Write blocked", &format!(
                "These values would make the controller reject the whole frame, so nothing would change:\n\n{}",
                problems.join("\n")));
            return;
        }
        self.confirm_write("Write to controller", &format!("Send these parameters to the controller?\n\n{}", frame),
                           Action::Frame { frame: frame.clone(), source: "write" });
    }

    fn js_payloads(&self) -> (Vec<String>, Vec<String>) {
        let or = |v: String, d: &str| if v.is_empty() { d.to_string() } else { v };
        let job = fmt_int(&or(self.get("job/Job number"), "1"));
        let tail = vec![
            dir_code(&self.get("job/Retract direction")).unwrap_or("0").to_string(),
            fmt_int(&or(self.get("job/Retract force (0–9)"), "5")),
            fmt_int(&or(self.get("job/Retract RPM"), "500")),
            "1".to_string(),
        ];
        let mut out = Vec::new();
        for half in 0..2 {
            let mut payload = vec!["1".to_string(), job.clone(), half.to_string()];
            for i in half * JS_HALF..half * JS_HALF + JS_HALF {
                payload.push(fmt_int(&or(self.get(&format!("job/Seq {:02} · Program", i + 1)), "0")));
                payload.push(fmt_int(&or(self.get(&format!("job/Seq {:02} · Repeat", i + 1)), "0")));
            }
            payload.extend(tail.iter().cloned());
            out.push(payload);
        }
        let second = out.pop().unwrap_or_default();
        let first = out.pop().unwrap_or_default();
        (first, second)
    }

    fn write_js(&mut self) {
        let mut problems = Vec::new();
        for i in 0..JS_SEQ_COUNT {
            for name in ["Program", "Repeat"] {
                let v = self.get(&format!("job/Seq {:02} · {}", i + 1, name));
                let v = if v.is_empty() { "0".to_string() } else { v };
                if let Some(err) = validate_field(&v, Kind::Int, Some(0.0), Some(99.0)) {
                    let shown = if name == "Repeat" { "screw count" } else { "program" };
                    problems.push(format!("\u{2022} Seq {} {}: {}", i + 1, shown, err));
                }
            }
        }
        let force = self.get("job/Retract force (0–9)");
        let force = if force.is_empty() { "5".to_string() } else { force };
        if let Some(err) = validate_field(&force, Kind::Int, Some(0.0), Some(9.0)) {
            problems.push(format!("\u{2022} Retract force: {}", err));
        }
        if !problems.is_empty() {
            problems.truncate(15);
            self.write_error("Write blocked", &problems.join("\n"));
            return;
        }
        let (first, second) = self.js_payloads();
        let mut fields = pc_stamp();
        fields.extend(first.iter().cloned());
        let preview: String = build("CMD123", &fields, true).chars().take(260).collect();
        let text = format!("Send both halves of job {}, one second apart?\n\n{}\n\nReverse button direction: {} (field {} = {}).",
                           first[1], preview, self.get("job/Retract direction"), JS_RETRACT_DIR, first[JS_RETRACT_DIR]);
        self.confirm_write("Write Job Sequence", &text, Action::JobWrite { first, second });
    }

    fn read_js(&mut self) {
        let job = self.get("job/Job number");
        let job = fmt_int(if job.is_empty() { "1" } else { &job });
        self.set("job/Job number", &job);
        self.send_simple("CMD124", &["1", "3", &job, "1"], true);
        self.cons(&format!("Read requested: Job Sequence #{}", job));
    }

    fn write_ctrl(&mut self) {
        // start from the raw slots so untouched slots keep the controller's own values
        let mut payload: Vec<String> = (0..16).map(|i| {
            let v = self.get(&format!("controller/{}", slot_label(i)));
            fmt_int(if v.is_empty() { "0" } else { &v })
        }).collect();
        for f in CTRL_MAP {
            let raw = self.get(&format!("controller/{}", f.label)).trim().to_string();
            payload[f.index] = if f.kind == Kind::Choice {
                f.code_for(&raw).map(String::from).unwrap_or(raw)
            } else {
                fmt_field(&raw, f.kind, f.spec)
            };
        }
        let mut fields = pc_stamp();
        fields.extend(payload.iter().cloned());
        let frame = build("CMD103", &fields, false);
        let warn = if Some(&payload[7]) != self.controller_output.as_ref() {
            "Changing Output Select can interrupt the controller connection.\n\n"
        } else {
            ""
        };
        self.confirm_write("Write controller settings", &format!("{}Send these settings to the controller?\n\n{}", warn, frame),
                           Action::Frame { frame, source: "write" });
    }

    // ---- recording -------------------------------------------------------------
    fn scan_error(&mut self, msg: &str) {
        self.set("scan_note", msg);
    }

    fn xml_folder(&self) -> PathBuf {
        let dir = config::text(&self.cfg, "xml_dir");
        if dir.is_empty() { self.data_dir.join("XMLFiles") } else { PathBuf::from(dir) }
    }

    /// Picks the part file. The folder is often a network share: when this PC cannot reach it
    /// the part still starts (the file path is kept) and every result tries the share again,
    /// so a share that comes back is used at once and nothing fails silently.
    fn open_xml(&mut self, barcode: &str) {
        self.xml = None;
        self.xml_file_path.clear();
        self.xml_before = None;
        self.xml_before_unknown = false;
        self.unsent_before = None;
        if !config::flag(&self.cfg, "xml_enabled", true) {
            return;
        }
        let folder = self.xml_folder();
        let path = folder.join(format!("{}.xml", record::safe_name(barcode)));
        self.xml_file_path = path.to_string_lossy().into_owned();
        self.xml = Some(PartXml { path: path.clone() });
        if let Err(e) = std::fs::create_dir_all(&folder) {
            self.xml_before_unknown = true;
            self.xml_failed(&format!("cannot reach the XML folder {}: {}", folder.display(), reason(&e)));
            return;
        }
        // results of this barcode kept on this PC: into the share before the part starts, so
        // Reset part never takes them back
        if let Err(e) = self.send_unsent(&path, None) {
            self.cons(&format!("Kept results for {} not sent yet: {}", path.display(), reason(&e)));
        }
        self.unsent_before = path.file_name().and_then(|n| self.unsent_dir().map(|d| d.join(n)))
            .and_then(|p| std::fs::read(p).ok());
        match std::fs::read(&path) {
            Ok(bytes) => self.xml_before = Some(bytes),
            // file / path not found only: a network name that drops out also reads as NotFound,
            // and Reset part would then delete a file that holds earlier parts
            Err(e) if matches!(e.raw_os_error(), Some(2) | Some(3)) || (e.raw_os_error().is_none() && e.kind() == std::io::ErrorKind::NotFound) => {}
            Err(e) => {
                self.xml_before_unknown = true;
                self.xml_failed(&format!("cannot read {}: {}", path.display(), reason(&e)));
            }
        }
    }

    /// An XML problem is never silent: Live note, a toast and a SIGNAL line in the raw log.
    fn xml_failed(&mut self, what: &str) {
        let line = format!("SIGNAL XML NOT SAVED: {}", what);
        self.cons(&line.replacen("SIGNAL ", "SIGNAL  ", 1));
        self.engine.note(&line);
        self.scan_error(&format!("XML not saved · {}", what));
        self.notice("XML not saved", what, "error");
    }

    fn show_part(&mut self, code: &str) {
        self.set("barcode", code);
        let name = Path::new(&self.xml_file_path).file_name().map(|n| n.to_string_lossy().into_owned())
            .unwrap_or_default();
        self.set("part_file", &name);
    }

    /// The controller's screw count finished (OKALL): this part's file is complete.
    fn part_complete(&mut self) {
        let done = std::mem::take(&mut self.barcode);
        self.xml = None;
        self.xml_file_path.clear();
        self.xml_before = None;
        self.xml_before_unknown = false;
        self.unsent_before = None;
        self.part_seq = None;
        self.scan_write_due = false;
        self.set("barcode", "");
        self.set("part_file", "");
        self.set("scan_note", &format!("{} complete · scan the next part", done));
        self.engine.note(&format!("SIGNAL part {} complete", done));
        self.part_count = None;
    }

    fn vendor_entry(&self, p: &[String]) -> Vec<(&'static str, String)> {
        use d100::*;
        let user = config::text(&self.cfg, "xml_user");
        vec![
            ("User", if user.is_empty() { "Administrator".into() } else { user }),
            ("Date_Time", format!("{}-{}-{} {}:{}:{}", g(p, Y), g(p, M), g(p, D), g(p, H), g(p, MI), g(p, S))),
            ("Barcode", self.barcode.clone()),
            ("Status", g(p, STATUS).into()),
            ("Tool_SN", g(p, TOOLSN).into()),
            ("Device_SN", g(p, DEVSN).into()),
            ("Device_Count", g(p, COUNT).into()),
            ("Job", g(p, JOB).into()),
            ("Sequence", g(p, SEQ).into()),
            ("Program_unit", g(p, PROGUNIT).into()),
            ("Torque", g(p, TORQUE).into()),
            ("Torque_unit", g(p, TQUNIT).into()),
            ("Fastening_time", g(p, FTIME).into()),
            ("Fastening_thread", g(p, FTHREAD).into()),
            ("Screw_count", g(p, SCREW).into()),
            ("Tool_Stop_Status", g(p, TOOLSTOP).into()),
        ]
    }

    fn append_xml(&mut self, entry: &[(&'static str, String)]) -> std::io::Result<()> {
        if !config::flag(&self.cfg, "xml_enabled", true) {
            return Ok(());
        }
        if self.xml.is_none() {
            if !self.barcode.is_empty() {
                // the part's file was dropped (Settings changed): pick it again
                let code = self.barcode.clone();
                self.open_xml(&code);
            } else if config::flag(&self.cfg, "barcode_required", true) {
                // Settings > Barcodes > Barcode on: no scan, no XML
                self.set("scan_note", "Not saved to XML · scan the part barcode first");
                return Ok(());
            } else if !config::flag(&self.cfg, "xml_unassigned", true) {
                return Ok(());
            } else {
                self.open_xml("NO-BARCODE");
            }
            if self.xml.is_none() {
                return Ok(());
            }
        }
        let fields = xml_fields(entry);
        if let Some(target) = self.xml.as_ref().map(|x| x.path.clone()) {
            // results kept on this PC while the share was down go first, in their order
            let sent = self.send_unsent(&target, Some(fields))?;
            if sent > 0 {
                self.notice("XML sent", &format!("{} result(s) kept on this PC were added to the part file.", sent), "success");
            }
        }
        if !self.xml_file_path.is_empty() {
            let name = Path::new(&self.xml_file_path).file_name().map(|n| n.to_string_lossy().into_owned())
                .unwrap_or_default();
            self.set("scan_note", &format!("Logging \u{2192} {}", name));
            self.engine.note(&format!("XML saved -> {}", self.xml_file_path));
        }
        Ok(())
    }

    /// The share refused the result: keep it on this PC (data folder XMLFiles_unsent, same file
    /// name) so it is never lost. The part's next result, and a retry once a minute, add the kept
    /// results to the share file in their order and then remove them here.
    fn save_xml_locally(&mut self, entry: &[(&'static str, String)]) -> Option<PathBuf> {
        let file = Path::new(&self.xml_file_path).file_name()?.to_os_string();
        let local = self.unsent_dir()?;
        std::fs::create_dir_all(&local).ok()?;
        let path = local.join(file);
        PartXml { path: path.clone() }.append(&xml_fields(entry)).ok()?;
        self.unsent_next.get_or_insert_with(|| Instant::now() + Duration::from_secs(60));
        Some(path)
    }

    /// Where results wait for the share; None when the XML folder is this PC's own folder.
    fn unsent_dir(&self) -> Option<PathBuf> {
        let local = self.data_dir.join("XMLFiles_unsent");
        let folder = self.xml_folder();
        if local == folder {
            return None;
        }
        Some(local)
    }

    /// The results of `name` kept on this PC, in their order ([] when there are none).
    fn unsent_entries(&self, name: &std::ffi::OsStr) -> std::io::Result<(Option<PathBuf>, Vec<String>)> {
        let Some(dir) = self.unsent_dir() else { return Ok((None, Vec::new())) };
        let path = dir.join(name);
        let entries = PartXml::entries(&path)?;
        Ok((Some(path), entries))
    }

    /// Adds `name`'s kept results (then `extra`) to the share file in one write and forgets them
    /// here. Returns how many kept results went to the share.
    fn send_unsent(&mut self, target: &Path, extra: Option<String>) -> std::io::Result<usize> {
        let Some(name) = target.file_name() else { return Ok(0) };
        let (kept, mut entries) = self.unsent_entries(name)?;
        let sent = entries.len();
        if sent == 0 && extra.is_none() {
            return Ok(0);
        }
        if let Some(parent) = target.parent() {
            std::fs::create_dir_all(parent)?;
        }
        entries.extend(extra);
        PartXml { path: target.to_path_buf() }.append_many(&entries)?;
        if let (Some(kept), true) = (kept, sent > 0) {
            if let Err(e) = std::fs::remove_file(&kept) {
                // in the share now: a copy left here would be sent twice
                self.cons(&format!("Could not remove {}: {}", kept.display(), reason(&e)));
                let _ = std::fs::write(&kept, b"");
            }
            let line = format!("SIGNAL XML sent from this PC: {} kept result(s) -> {}", sent, target.display());
            self.cons(&line.replacen("SIGNAL ", "SIGNAL  ", 1));
            self.engine.note(&line);
        }
        Ok(sent)
    }

    /// Once a minute while results wait on this PC: offer them to the share again.
    fn retry_unsent(&mut self) {
        self.unsent_next = None;
        let Some(dir) = self.unsent_dir() else { return };
        let Ok(list) = std::fs::read_dir(&dir) else { return };
        let names: Vec<std::ffi::OsString> = list.flatten()
            .filter(|e| e.path().extension().map(|x| x.eq_ignore_ascii_case("xml")).unwrap_or(false))
            .map(|e| e.file_name())
            .collect();
        let (mut sent, mut waiting) = (0, 0);
        let folder = self.xml_folder();
        for name in names {
            match self.send_unsent(&folder.join(&name), None) {
                Ok(n) => sent += n,
                Err(_) => waiting += 1,
            }
        }
        if waiting > 0 {
            self.unsent_next = Some(Instant::now() + Duration::from_secs(60));
        }
        if sent > 0 {
            self.notice("XML sent", &format!("{} result(s) kept on this PC were added to the XML folder.", sent), "success");
        }
    }

    fn hide_ng(&self) -> bool {
        config::flag(&self.cfg, "xml_hide_ng", true)
    }

    fn refresh_counts(&mut self) {
        self.update("counts", json!({"OK": self.counts[0], "NG": self.counts[1], "OKALL": self.counts[2]}));
    }

    fn barcode_len(&self) -> Result<usize, String> {
        let raw = config::text(&self.cfg, "barcode_len");
        if raw.trim().is_empty() {
            return Ok(0);
        }
        py_int(&raw).map(|n| n.max(0) as usize).ok_or_else(|| "The barcode length setting is not a whole number.".into())
    }

    fn refresh_barcode_rule(&mut self) {
        let minimum = if config::flag(&self.cfg, "barcode_enforce", true) { self.barcode_len().unwrap_or(0) } else { 0 };
        self.update("barcode_length", json!(minimum));
    }

    fn scan(&mut self, value: &str) -> Result<(), String> {
        // every PC scan goes in the raw log: a missing XML is then explained by the log alone
        let result = (|| -> Result<Option<String>, String> {
            let Some(code) = self.checked_barcode(value)? else { return Ok(None) };
            if self.start_part(&code)? {
                self.set("scan_note", &format!("Active part · {}", code));
            }
            Ok(Some(code))
        })();
        match &result {
            Ok(Some(code)) => self.engine.note(&format!("SIGNAL scan {} · part {}", code, self.barcode)),
            Ok(None) => {}
            Err(e) => self.engine.note(&format!("SIGNAL scan refused: {}", e)),
        }
        result.map(|_| ())
    }

    /// Settings > Barcodes rules (upper case, length, prefix), for the PC scanner and the
    /// controller's own (REQ101) alike. Ok(None): nothing was scanned.
    fn checked_barcode(&self, value: &str) -> Result<Option<String>, String> {
        let mut code = value.trim().to_string();
        if config::flag(&self.cfg, "barcode_upper", true) {
            code = code.to_uppercase();
        }
        if code.is_empty() {
            return Ok(None);
        }
        if config::flag(&self.cfg, "barcode_enforce", true) {
            let length = self.barcode_len()?;
            let prefix = config::text(&self.cfg, "barcode_prefix").trim().to_string();
            let n = code.chars().count();
            if length > 0 && n != length {
                return Err(format!("Scanned {} · needs {} characters, it has {}.", code, length, n));
            }
            if !prefix.is_empty() && !code.starts_with(&prefix) {
                return Err(format!("Scanned {} · must start with {}.", code, prefix));
            }
        }
        Ok(Some(code))
    }

    /// Settings > Barcodes > Barcode on and no part scanned yet: results are not counted.
    fn waiting_for_scan(&self) -> bool {
        config::flag(&self.cfg, "barcode_required", true) && self.barcode.is_empty()
    }

    /// Starts a part for a checked barcode. Interlock: while a part is open (its XML not
    /// complete) no other barcode starts; scanning the open part again changes nothing.
    /// Ok(false): that part was already open.
    fn start_part(&mut self, code: &str) -> Result<bool, String> {
        if !self.barcode.is_empty() {
            if code == self.barcode {
                self.set("scan_note", &format!("{} is already the active part", code));
                return Ok(false);
            }
            let progress = match self.part_count {
                Some((done, Some(total))) => format!(" ({} of {} screws done)", done, total),
                Some((done, None)) => format!(" ({} screws done)", done),
                None => String::new(),
            };
            return Err(format!("Scanned {} · part {}{} is not finished, its XML is not complete. Finish it, or press Reset part.",
                               code, self.barcode, progress));
        }
        self.open_xml(code);
        self.barcode = code.to_string();
        self.show_part(code);
        self.reset_screw_count();
        self.rewrite_step_for_scan();
        Ok(true)
    }

    /// Live > Reset part (anyone): stop the open part and take back its XML: the file goes back to
    /// how it was before this operation (deleted when this operation created it).
    fn reset_part(&mut self) -> Result<(), String> {
        if self.barcode.is_empty() {
            return Err("No part is in progress.".into());
        }
        // the file first: when the share refuses it, the part stays open (Reset part can be
        // pressed again) instead of being dropped with its XML half taken back
        let path = self.xml_file_path.clone();
        let mut what = "no XML file had been written".to_string();
        if self.xml_before_unknown && !path.is_empty() {
            what = format!("{} left as it is (it could not be read when the part started)", path);
        } else if !path.is_empty() {
            let file = Path::new(&path);
            let name = file.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
            match &self.xml_before {
                Some(bytes) => {
                    std::fs::write(file, bytes).map_err(|e| format!("{}: {}", path, reason(&e)))?;
                    what = format!("{} put back as it was before this part", name);
                }
                None if file.exists() => {
                    std::fs::remove_file(file).map_err(|e| format!("{}: {}", path, reason(&e)))?;
                    what = format!("{} deleted", name);
                }
                None => {}
            }
        }
        // this part's results kept on this PC (share down) are taken back as well
        if let Some(kept) = Path::new(&path).file_name().and_then(|n| self.unsent_dir().map(|d| d.join(n))) {
            match &self.unsent_before {
                Some(bytes) => { let _ = std::fs::write(&kept, bytes); }
                None => { let _ = std::fs::remove_file(&kept); }
            }
        }
        let code = std::mem::take(&mut self.barcode);
        self.xml_file_path.clear();
        self.xml_before = None;
        self.xml_before_unknown = false;
        self.unsent_before = None;
        self.xml = None;
        self.part_count = None;
        self.part_seq = None;
        self.scan_write_due = false;
        self.set("barcode", "");
        self.set("part_file", "");
        self.signal_event(&format!("Part {} reset on Live · {}", code, what));
        self.set("scan_note", &format!("{} reset · {} · scan the next part", code, what));
        self.notice("Part reset", &format!("{}: {}.", code, what), "success");
        Ok(())
    }

    /// Settings > Barcodes > "Start the screw count again on each scan": the controller has no
    /// command that restarts its count, but writing a step does (line log 2026-12-07: a step
    /// write took it from 1/5 back to 5/5). So each scan reads the running step from the
    /// controller and writes exactly that back: settings changed on its front panel are kept.
    fn rewrite_step_for_scan(&mut self) {
        if !config::flag(&self.cfg, "scan_reset_screws", true) {
            return;
        }
        if self.require_connected().is_err() {
            self.signal_event("Scan: controller offline, its screw count was not restarted");
            return;
        }
        self.scan_write_due = true;
        if self.active_prog.is_none() {
            self.signal_event("Scan: the running step is not read yet; it is written once read");
            return;
        }
        self.sp_tries = 0;
        self.refresh_setpoint();
        self.after(3000, Timer::ScanWrite);
    }

    /// Writes the running step back as read from the controller (see rewrite_step_for_scan).
    fn write_scan_step(&mut self) {
        if !config::flag(&self.cfg, "scan_reset_screws", true) || self.require_connected().is_err() {
            self.scan_write_due = false;
            return;
        }
        let Some(step) = self.active_step else {
            self.signal_event("Scan: the running step is not read yet; it is written once read");
            self.scan_write_due = true;
            self.refresh_setpoint();
            return;
        };
        if !self.scan_program.contains_key(&step.to_string()) {
            if let Some(sp) = self.setpoint.clone().filter(|sp| sp.step == step) {
                self.remember_step(step, &sp.readback);
            }
        }
        let Some(fields) = self.scan_program.get(&step.to_string()).and_then(Value::as_array).cloned() else {
            self.signal_event(&format!("Scan: step {} not read yet; it is written once read", step));
            self.scan_write_due = true;
            self.refresh_setpoint();
            return;
        };
        let mut payload: Vec<String> = fields.iter().map(config::value_text).collect();
        let tc = payload.last().map(|x| x.is_empty()).unwrap_or(false);
        if tc {
            payload.pop();
        }
        let mut frame = pc_stamp();
        frame.extend(payload);
        self.scan_write_due = false;
        if self.engine.send_frame(&build("CMD121", &frame, tc), "scan write") {
            self.scan_write_sent = true;
            self.signal_event(&format!("Scan: step {} written back to restart the controller's screw count", step));
            self.restart_check = Some(Instant::now() + Duration::from_millis(300));
        }
    }

    /// Keep a step's values as the ones every scan writes back.
    fn remember_step(&mut self, step: i64, readback: &[String]) {
        let mut payload = strings(TS_TEMPLATE);
        carry_readback(&mut payload, readback, "1", (1, 13));
        payload[STEP_NO] = step.to_string();
        let values: Vec<Value> = payload.iter().map(|v| s(v)).collect();
        if self.scan_program.get(&step.to_string()).and_then(Value::as_array) == Some(&values) {
            return; // read again, unchanged
        }
        self.scan_program.insert(step.to_string(), Value::Array(values));
        let mut change = Map::new();
        change.insert("scan_program".into(), Value::Object(self.scan_program.clone()));
        if let Err(e) = self.save_preferences(change) {
            self.cons(&format!("Could not save the step for scans: {}", e));
        }
        self.cons(&format!("Step {} saved: each scan writes it back to the controller", step));
    }

    /// Settings > Barcodes > "Start the screw count again on each scan": the scanned part is
    /// counted from screw 1 here. The KL-TCG manual has no PC command that restarts the
    /// controller's own count (only its Left key held 3 s, or the CN13+CN14 sequence-clear
    /// input), so the window and the part file use this count, never the controller's.
    fn reset_screw_count(&mut self) {
        if !config::flag(&self.cfg, "scan_reset_screws", true) {
            self.part_count = None;
            return;
        }
        // the part's size: the controller's total, as last shown ("rem / total  ·  detail")
        // the controller's program now: its heartbeat, else the count last shown
        let raw = match &self.signals {
            Some((_, _, screw, _)) if screw.contains('/') => screw.clone(),
            _ => self.get("screw"),
        };
        let count = raw.split("  ·  ").next().unwrap_or("").to_string();
        let total = count.split('/').nth(1).and_then(|t| t.trim().parse::<i64>().ok()).filter(|t| *t > 0);
        self.part_count = Some((0, total));
        self.part_base = 0;
        self.part_seq = self.last_jobseq.clone();
        self.restart_undo = None;
        self.show_part_count();
        self.cons("Screw count started again for the new part");
    }

    fn set_csv_autosave(&mut self, enabled: bool) {
        self.csv_autosave = enabled;
        self.update("csv_autosave", Value::Bool(enabled));
        if !enabled {
            self.csv = None;
        }
    }

    fn save_preferences(&mut self, changes: Map<String, Value>) -> Result<(), String> {
        let mut new = self.cfg.clone();
        for (k, v) in changes {
            new.insert(k, v);
        }
        config::save_config(&self.cfg_path, &new)?;
        self.cfg = new;
        Ok(())
    }

    fn verify_password(&self, role: &str, password: &str) -> bool {
        let (salt, digest) = if role == "operator" { ("op_salt", "op_hash") } else { ("salt", "pw_hash") };
        config::same(&config::hash_pw(password, &config::text(&self.cfg, salt)), &config::text(&self.cfg, digest))
    }

    fn require(&self, role: &str) -> Result<(), String> {
        if self.role != "engineer" && self.role != role {
            return Err(format!("Sign in as {} to use this feature.", role));
        }
        Ok(())
    }

    fn require_connected(&self) -> Result<(), String> {
        let online = self.state.get("link").and_then(|l| l.get("status")).and_then(Value::as_str) == Some("online");
        if !self.engine.running() || !online {
            return Err("Connect to the controller first.".into());
        }
        Ok(())
    }

    // ---- requests from the window --------------------------------------------------
    fn apply_connection(&mut self, request: &Value) -> Result<(), String> {
        let mut values = Map::new();
        for key in CONNECTION_KEYS {
            let v = request.get(key).ok_or_else(|| format!("Missing connection value: {}", key))?;
            values.insert(key.into(), v.clone());
        }
        let mode = config::text(&values, "conn_mode");
        if mode != SERIAL && mode != LAN {
            return Err("Choose RS-232 or LAN.".into());
        }
        for key in ["conn_port", "conn_baud", "conn_host", "conn_tcpport"] {
            let v = config::text(&values, key).trim().to_string();
            values.insert(key.into(), s(&v));
        }
        if mode == LAN {
            let (host, port) = (config::text(&values, "conn_host"), config::text(&values, "conn_tcpport"));
            let ok = is_digits(&port) && port.parse::<u32>().map(|p| (1..=65535).contains(&p)).unwrap_or(false);
            if host.is_empty() || !ok {
                return Err("Enter the controller address and a TCP port from 1 to 65535.".into());
            }
        } else {
            let baud = config::text(&values, "conn_baud");
            let ok = is_digits(&baud) && baud.parse::<u64>().map(|b| (1..=4_000_000).contains(&b)).unwrap_or(false);
            if !ok {
                return Err("Enter a valid RS-232 baud rate.".into());
            }
        }
        self.save_preferences(values.clone())?;
        self.disconnect();
        for (k, v) in values {
            self.link_prefs.insert(k, v);
        }
        if self.opening {
            self.link("searching", "Switching connection…");
        } else {
            self.connect();
        }
        Ok(())
    }

    fn values_text(values: &Value, key: &str) -> Result<String, String> {
        values.get(key).map(config::value_text).ok_or_else(|| format!("Missing value: {}", key))
    }

    fn set_values(&mut self, form: &str, labels: &[String], values: &Value) {
        for label in labels {
            if let Some(v) = values.get(label.as_str()) {
                let text = config::value_text(v).trim().to_string();
                self.set(&format!("{}/{}", form, label), &text);
            }
        }
    }

    fn form_labels(&self, form: &str) -> Vec<String> {
        self.forms.get(form).and_then(Value::as_array).map(|list| {
            list.iter().filter_map(|f| f.get("label").and_then(Value::as_str).map(String::from)).collect()
        }).unwrap_or_default()
    }

    fn controller_action(&mut self, form: &str, action: &str, values: &Value) -> Result<(), String> {
        self.require(if form == "torque" { "operator" } else { "engineer" })?;
        self.require_connected()?;
        if action == "write" && (self.screw_write.is_some()
            || ["op_step", "op_job", "job_write"].iter().any(|k| self.jobs.contains_key(k))) {
            return Err("The previous write is still in progress.".into());
        }
        match form {
            "torque" => {
                if action == "read" {
                    self.op_loaded = false;
                    self.op_load();
                    return Ok(());
                }
                if !self.op_loaded {
                    return Err("Load the active step from the controller first.".into());
                }
                let unit = Self::values_text(values, "Unit")?;
                if setting_code(&unit).is_none() {
                    return Err("Select a torque unit.".into());
                }
                self.set("torque/Unit", &unit);
                self.op_shown_unit = unit;
                let labels = strings(&["Set Torque", "HI Torque", "LO Torque", "RPM", "Screws"]);
                self.set_values("torque", &labels, values);
                self.op_write();
            }
            "controller" => {
                if action == "read" {
                    self.send_simple("CMD108", &["1", "1"], false);
                    return Ok(());
                }
                if !self.ctrl_loaded {
                    return Err("Read the controller settings before writing.".into());
                }
                for f in CTRL_MAP {
                    let value = Self::values_text(values, f.label)?;
                    let error = validate_field(&value, f.kind, f.lo, f.hi);
                    if error.is_some() || (f.kind == Kind::Choice && f.code_for(&value).is_none()) {
                        return Err(format!("{} · {}", f.label, error.unwrap_or_else(|| "Select a value.".into())));
                    }
                }
                for i in 0..16 {
                    if let Some(v) = values.get(slot_label(i).as_str()) {
                        if !is_digits(&config::value_text(v)) {
                            return Err(format!("Controller slot {} needs a whole number.", i));
                        }
                    }
                }
                let labels = self.form_labels("controller");
                self.set_values("controller", &labels, values);
                self.write_ctrl();
            }
            "step" | "program" => {
                let which = if form == "step" { Form::Step } else { Form::Program };
                if action == "read" {
                    let index = Self::values_text(values, "Read index")?;
                    let max = if which == Form::Step { 250 } else { 99 };
                    if !is_digits(&index) || !index.parse::<u32>().map(|i| (1..=max).contains(&i)).unwrap_or(false) {
                        return Err("Enter a valid read index.".into());
                    }
                    self.form_mut(which).readback = None;
                    if which == Form::Program {
                        self.formula = None;
                    }
                    self.set(&format!("{}/note", form), &format!("Reading {} {}…", form, index));
                    self.set(&format!("{}/Read index", form), &index);
                    self.read_params(which);
                    return Ok(());
                }
                let index = Self::values_text(values, if which == Form::Step { "Step" } else { "Program" })?;
                let loaded = self.form(which).readback.as_ref().map(|rb| py_int(g(rb, 1)));
                let ok = match loaded {
                    Some(Some(n)) => is_digits(&index) && index.parse::<i64>().ok() == Some(n),
                    _ => false,
                };
                if !ok {
                    return Err(format!("Read this {} from the controller before writing.", form));
                }
                let map = self.form(which).map;
                for f in map {
                    let value = Self::values_text(values, f.label)?.trim().to_string();
                    if f.kind == Kind::Choice && f.code_for(&value).is_none() {
                        return Err(format!("{} · Select a value.", f.label));
                    }
                    if f.kind == Kind::Text && (!value.chars().all(|c| c.is_ascii() && !c.is_ascii_control())
                        || value.contains([',', '{', '}'])) {
                        return Err(format!("{} · Use ASCII letters, numbers or spaces.", f.label));
                    }
                }
                let labels: Vec<String> = map.iter().map(|f| f.label.to_string()).collect();
                self.set_values(form, &labels, values);
                self.write_params(which);
            }
            "job" => {
                let job = Self::values_text(values, "Job number")?;
                if !is_digits(&job) || !job.parse::<u32>().map(|j| (1..=50).contains(&j)).unwrap_or(false) {
                    return Err("Enter a job number from 1 to 50.".into());
                }
                self.set("job/Job number", &job);
                if action == "read" {
                    self.job_loaded.clear();
                    self.read_job = job.parse().ok();
                    self.read_js();
                    return Ok(());
                }
                if self.job_loaded.len() != 2 || self.read_job != job.parse().ok() {
                    return Err("Read both halves of this job from the controller first.".into());
                }
                let rpm = Self::values_text(values, "Retract RPM")?;
                if !is_digits(&rpm) || !rpm.parse::<u64>().map(|r| (1..=99999).contains(&r)).unwrap_or(false) {
                    return Err("Enter a retract RPM from 1 to 99999.".into());
                }
                let labels = self.form_labels("job");
                let labels: Vec<String> = labels.into_iter().filter(|l| l != "Job number").collect();
                self.set_values("job", &labels, values);
                self.write_js();
            }
            _ => return Err(format!("Unknown form: {}", form)),
        }
        Ok(())
    }

    fn request(&mut self, msg: &Value) -> Result<(), String> {
        let action = msg.get("action").and_then(Value::as_str).ok_or("Missing action")?.to_string();
        let text = |key: &str| -> Result<String, String> { Self::values_text(msg, key) };
        match action.as_str() {
            "sign_in" => {
                let role = text("role")?;
                let password = text("password")?;
                if !(role == "operator" || role == "engineer") || !self.verify_password(&role, &password) {
                    return Err("Invalid role or password.".into());
                }
                self.role = role.clone();
                self.set("role", &role);
            }
            "sign_out" => {
                self.role.clear();
                self.op_loaded = false;
                self.confirmation = None;
                self.set("role", "");
            }
            "connect" | "disconnect" => {
                self.require("engineer")?;
                if action == "connect" {
                    let values = msg.get("values").cloned().ok_or("Missing connection values")?;
                    self.apply_connection(&values)?;
                } else {
                    self.disconnect();
                }
            }
            "read" | "write" => {
                let form = text("form")?;
                let values = msg.get("values").cloned().unwrap_or(Value::Object(Map::new()));
                self.controller_action(&form, &action, &values)?;
            }
            "confirm" => {
                let id = msg.get("id").and_then(Value::as_u64);
                let accept = msg.get("accept").and_then(Value::as_bool).unwrap_or(false);
                let pending = self.confirmation.take();
                match pending {
                    Some((token, link, role, act)) if Some(token) == id && link == self.link_id && role == self.role => {
                        if accept {
                            self.require_connected()?;
                            self.run_action(act);
                        }
                    }
                    // the link dropped or the engineer signed out while the dialog was open:
                    // nothing was sent, so say so instead of closing quietly
                    _ if accept => self.notice("Not sent", "The connection or sign-in changed while the dialog was open · nothing was written. Try again.", "warning"),
                    _ => {}
                }
            }
            "scan" => self.scan(&text("code")?)?,
            "reset_part" => self.reset_part()?,
            "clear_curve" => {
                self.curve.clear();
                self.curve_active = false;
                self.curve_id += 1;
                self.curve_dirty = true;
            }
            "reset" => {
                self.counts = [0; 3];
                self.refresh_counts();
            }
            "clear_results" => {
                self.records.clear();
                self.emit("clear_results", json!({}));
            }
            "export_csv" | "export_xml" => {
                if self.records.is_empty() {
                    return Err("No results to export yet.".into());
                }
                let rows = record::saved_rows(&self.records, self.hide_ng());
                if rows.is_empty() {
                    return Err("Every result is NG and NG results are hidden from saved files.".into());
                }
                let path = text("path")?;
                let result = if action == "export_csv" {
                    record::save_csv(Path::new(&path), &rows)
                } else {
                    record::save_xml(Path::new(&path), &rows)
                };
                result.map_err(|e| format!("{}: {}", path, reason(&e)))?;
                self.notice("Export complete", &path, "success");
            }
            "csv_autosave" => {
                let enabled = msg.get("enabled").map(|v| config::flag(&json!({"v": v}).as_object().cloned().unwrap_or_default(), "v", false))
                    .ok_or("Missing value: enabled")?;
                self.set_csv_autosave(enabled);
            }
            "appearance" => {
                let theme = text("theme")?;
                if !matches!(theme.as_str(), "light" | "dark" | "system") {
                    return Err("Choose System, Light or Dark.".into());
                }
                let mut change = Map::new();
                change.insert("theme".into(), s(&theme));
                self.save_preferences(change)?;
                self.set("theme", &theme);
            }
            "preferences" => {
                self.require("engineer")?;
                let values = msg.get("values").cloned().ok_or("Missing preferences")?;
                let mut changes = Map::new();
                for key in PREFERENCES {
                    if let Some(v) = values.get(key) {
                        changes.insert(key.into(), v.clone());
                    }
                }
                let len = changes.get("barcode_len").map(config::value_text)
                    .unwrap_or_else(|| config::text(&self.cfg, "barcode_len"));
                if !is_digits(&len) {
                    return Err("Barcode length must be a whole number.".into());
                }
                if let Some(Value::String(t)) = changes.get("theme") {
                    if !matches!(t.as_str(), "light" | "dark" | "system") {
                        return Err("Choose System, Light or Dark.".into());
                    }
                }
                // the window sends every field on each save: only a different folder counts, or
                // the open part file is re-opened and Reset part would lose what it must put back
                let xml_dir_changed = changes.get("xml_dir").map(config::value_text)
                    .map_or(false, |d| d.trim() != config::text(&self.cfg, "xml_dir").trim());
                self.save_preferences(changes)?;
                let csv = config::flag(&self.cfg, "csv_autosave", true);
                self.set_csv_autosave(csv);
                self.refresh_barcode_rule();
                let theme = config::text(&self.cfg, "theme");
                self.set("theme", if theme.is_empty() { "system" } else { &theme });
                if !config::flag(&self.cfg, "xml_enabled", true) || xml_dir_changed {
                    self.xml = None;
                }
                self.notice("Preferences saved", "", "success");
            }
            "password" => {
                self.require("engineer")?;
                let role = text("role")?;
                if role != "engineer" && role != "operator" {
                    return Err("Select an account.".into());
                }
                if role == "engineer" && !self.verify_password("engineer", &text("current")?) {
                    return Err("Enter the current engineer password.".into());
                }
                let password = text("password")?;
                if password.chars().count() < 4 {
                    return Err("Use at least four characters.".into());
                }
                let salt = config::token_hex(8);
                let (ks, kh) = if role == "operator" { ("op_salt", "op_hash") } else { ("salt", "pw_hash") };
                let mut change = Map::new();
                change.insert(kh.into(), s(&config::hash_pw(&password, &salt)));
                change.insert(ks.into(), s(&salt));
                self.save_preferences(change)?;
                self.notice("Password updated", "", "success");
            }
            "limits" => {
                self.require("engineer")?;
                self.require_connected()?;
                self.send_simple("CMD116", &["1", "1"], false);
            }
            "console" => {
                self.require("engineer")?;
                self.require_connected()?;
                let cmd = text("command")?.trim().to_string();
                let fields = text("fields")?.trim().to_string();
                if cmd.is_empty() || !cmd.chars().all(|c| c.is_ascii_alphanumeric()) || fields.contains(['{', '}', '\r', '\n']) {
                    return Err("Enter a command header and comma-separated fields.".into());
                }
                let list: Vec<String> = if fields.is_empty() { vec![] } else { fields.split(',').map(String::from).collect() };
                let frame = build(&cmd, &list, true);
                self.confirm_write("Send raw frame", &frame.clone(), Action::Frame { frame, source: "console" });
            }
            "console_options" => {
                self.require("engineer")?;
                let flag = |k: &str| msg.get(k).and_then(Value::as_bool).unwrap_or(false);
                self.pause = flag("pause");
                self.hide_hb = flag("hide");
                self.ack_none = flag("passive");
                self.engine.set_ack(!self.ack_none);
            }
            "list_ports" => {
                let ports = candidate_ports(&self.last_serial_port);
                self.emit("ports", json!({"ports": ports}));
            }
            "snapshot" => {
                // a reloaded window asks for everything again
                self.emit("snapshot", json!({"values": self.state, "results": self.records,
                                             "curve": self.curve.iter().collect::<Vec<_>>(),
                                             "curve_id": self.curve_id,
                                             "headers": self.headers}));
            }
            other => return Err(format!("Unknown action: {}", other)),
        }
        Ok(())
    }

    // ---- main loop -----------------------------------------------------------------
    fn tick(&mut self, item: Option<Inbox>) -> bool {
        match item {
            Some(Inbox::Stop) => return false,
            Some(Inbox::Request(msg)) => {
                if let Err(e) = self.request(&msg) {
                    let action = msg.get("action").and_then(Value::as_str).unwrap_or("");
                    if e == "Invalid role or password." {
                        self.notice("Sign-in failed", &e, "error");
                    } else if action == "scan" {
                        self.scan_error(&e);
                        self.write_error("Wrong barcode", &e);
                    } else if action == "reset_part" {
                        self.write_error("Reset part failed", &e);
                    } else {
                        self.write_error("Action failed", &e);
                    }
                }
            }
            Some(Inbox::Opened(opened)) => self.on_opened(*opened),
            Some(Inbox::Invalid(text)) => self.write_error("Invalid request", &text),
            None => {}
        }
        for _ in 0..256 {
            match self.engine.try_event() {
                Some(event) => self.on_engine_event(event),
                None => break,
            }
        }
        if let Some(t) = self.last_message_at {
            if t.elapsed() >= Duration::from_secs(15) {
                self.on_engine_event(EngineEvent::Lost("No controller frames received for 15 seconds.".into()));
            }
        }
        let now = Instant::now();
        if self.unsent_next.map(|t| now >= t).unwrap_or(false) {
            self.retry_unsent();
        }
        while let Some(Reverse((when, key))) = self.timers.peek().copied() {
            if when > now {
                break;
            }
            self.timers.pop();
            let action = self.timer_actions.remove(&key);
            if self.cancelled.remove(&key) {
                continue;
            }
            if let Some(timer) = action {
                self.run_timer(timer);
            }
        }
        true
    }

    fn flush(&mut self) {
        if !self.dirty.is_empty() {
            let values = std::mem::take(&mut self.dirty);
            self.emit("state", json!({"values": values}));
        }
        if !self.frames.is_empty() {
            let lines = std::mem::take(&mut self.frames);
            let headers = self.headers.clone();
            self.emit("frames", json!({"lines": lines, "headers": headers}));
        }
        self.flush_curve();
    }

    fn flush_curve(&mut self) {
        if self.curve_dirty {
            self.curve_dirty = false;
            let points: Vec<[f64; 2]> = self.curve.iter().copied().collect();
            self.emit("curve", json!({"points": points, "id": self.curve_id}));
        }
    }

    pub fn run(&mut self) {
        self.start();
        self.flush();
        loop {
            let first = match self.inbox.recv_timeout(Duration::from_millis(25)) {
                Ok(item) => Some(item),
                Err(RecvTimeoutError::Timeout) => None,
                Err(RecvTimeoutError::Disconnected) => Some(Inbox::Stop),
            };
            let mut items = vec![first];
            while items.len() < 64 {
                match self.inbox.try_recv() {
                    Ok(item) => items.push(Some(item)),
                    Err(_) => break,
                }
            }
            let mut keep = true;
            for item in items {
                let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| self.tick(item)));
                match result {
                    Ok(true) => {}
                    Ok(false) => keep = false,
                    Err(panic) => {
                        let text = panic.downcast_ref::<String>().cloned()
                            .or_else(|| panic.downcast_ref::<&str>().map(|s| s.to_string()))
                            .unwrap_or_else(|| "unknown error".into());
                        self.write_error("Internal error", &text);
                    }
                }
                if !keep {
                    break;
                }
            }
            self.flush();
            if !keep {
                break;
            }
        }
        self.disconnect();
        self.xml = None;
        self.flush();
    }
}

fn xml_fields(entry: &[(&'static str, String)]) -> String {
    entry.iter().map(|(k, v)| format!("<{k}>{}</{k}>\r\n", record::xesc(v))).collect()
}

pub fn slot_label(i: usize) -> String {
    format!("Slot {} · {}", i, CTRL_SLOT_NAMES[i])
}

/// Copy the controller's own values into a write payload, so fields the form does not show
/// are kept instead of reset to a default.
fn carry_readback(payload: &mut [String], rb: &[String], rtype: &str, read_safe: (usize, usize)) {
    let (lo, hi) = read_safe;
    let end = (hi + 1).min(payload.len()).min(rb.len());
    for i in lo..end {
        payload[i] = rb[i].clone();
    }
    // keep the controller's KP/KI/torque-increase/slope
    if rtype == "1" {
        for (w, r) in TS_READ_EXTRA {
            if r < rb.len() && w < payload.len() && !rb[r].is_empty() {
                payload[w] = rb[r].clone();
            }
        }
    }
}

fn open_controller(settings: &Map<String, Value>, cancel: &AtomicBool, log_dir: &Path, last_port: &str,
                   generation: u64) -> Opened {
    let fail = |error: String, retry: bool| Opened { generation, engine: None, endpoint: String::new(),
                                                     initial: vec![], error, retry };
    let mode = config::text(settings, "conn_mode");
    enum Target {
        Tcp(String, u16),
        Serial(String, u32),
    }
    let targets: Vec<(String, Target)> = if mode == LAN {
        let host = config::text(settings, "conn_host").trim().to_string();
        let port = config::text(settings, "conn_tcpport").trim().parse::<u32>().ok().filter(|p| (1..=65535).contains(p));
        match (host.is_empty(), port) {
            (false, Some(port)) => vec![(format!("{}:{}", host, port), Target::Tcp(host, port as u16))],
            // the saved default is incomplete: retrying cannot help, so stay quiet
            _ => return fail("Set up the connection · Enter the LAN controller address and TCP port.".into(), false),
        }
    } else {
        let baud = match config::text(settings, "conn_baud").trim().parse::<u32>() {
            Ok(b) if b > 0 => b,
            _ => return fail("Set up the connection · Enter a positive serial baud rate.".into(), false),
        };
        let chosen = config::text(settings, "conn_port").trim().to_string();
        let ports = if chosen.is_empty() { candidate_ports(last_port) } else { vec![chosen] };
        if ports.is_empty() {
            return fail("No RS-232 ports were found.".into(), true);
        }
        ports.into_iter().map(|p| (p.clone(), Target::Serial(p, baud))).collect()
    };
    let mut error = String::new();
    for (label, target) in targets {
        if cancel.load(Ordering::SeqCst) {
            break;
        }
        let mut engine = Engine::new(log_dir);
        let opened = match &target {
            Target::Tcp(host, port) => engine.connect_tcp(host, *port),
            Target::Serial(port, baud) => engine.connect_serial(port, *baud),
        };
        let result = opened.map_err(|e| reason(&e)).and_then(|_| wait_for_controller(&engine, cancel));
        match result {
            Ok(initial) => return Opened { generation, engine: Some(engine), endpoint: label, initial,
                                           error: String::new(), retry: true },
            Err(why) => {
                error = format!("{} · {}", label, why);
                engine.disconnect();
            }
        }
    }
    fail(error, true)
}

fn wait_for_controller(engine: &Engine, cancel: &AtomicBool) -> Result<Vec<EngineEvent>, String> {
    let minimum = |hdr: &str| match hdr {
        "REQ100" => Some(25),
        "DATA100" => Some(27),
        "REQ101" => Some(13),
        _ => None,
    };
    let mut events = Vec::new();
    // give the controller time to speak before sending anything on a COM port
    for (round, delay) in [1.2f64, 2.2].into_iter().enumerate() {
        let end = Instant::now() + Duration::from_secs_f64(delay);
        while !cancel.load(Ordering::SeqCst) && Instant::now() < end {
            let item = match engine.event_timeout(Duration::from_millis(100)) {
                Some(item) => item,
                None => continue,
            };
            if let EngineEvent::Lost(why) = &item {
                return Err(why.clone());
            }
            let done = match &item {
                EngineEvent::Rx { body, hdr, truncated: false } => {
                    minimum(hdr).map(|m| body.split(',').count() >= m).unwrap_or(false)
                }
                _ => false,
            };
            events.push(item);
            if done {
                return Ok(events);
            }
        }
        if cancel.load(Ordering::SeqCst) {
            break;
        }
        if round == 0 {
            engine.send_frame(&build("CMD100", &stamped(&["1", "1"]), true), "handshake");
        }
    }
    Err("No KL-TCG reply.".into())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Mutex;

    struct Temp(PathBuf);
    impl Drop for Temp {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn temp() -> Temp {
        let dir = std::env::temp_dir().join(format!("kltcg-test-{}", config::token_hex(6)));
        std::fs::create_dir_all(&dir).unwrap();
        Temp(dir)
    }

    fn studio(dir: &Path) -> (Studio, Arc<Mutex<Vec<Value>>>) {
        let events = Arc::new(Mutex::new(Vec::new()));
        let sink = Arc::clone(&events);
        let out: Outbox = Box::new(move |v| sink.lock().unwrap().push(v));
        let mut st = Studio::new(out, Map::new(), dir.join("settings.json"), dir.to_path_buf());
        // never the line's network share
        st.cfg.insert("xml_dir".into(), json!(dir.join("XMLFiles").to_string_lossy()));
        // most tests feed results without a scan; the ones about the Barcode switch turn it on
        st.cfg.insert("barcode_required".into(), json!(false));
        (st, events)
    }

    fn data100(pairs: &[(usize, &str)]) -> String {
        let mut fields = vec![String::new(); 28];
        fields[0] = "DATA100".into();
        for (i, v) in pairs {
            fields[*i] = v.to_string();
        }
        fields.join(",")
    }

    #[test]
    fn curves_that_start_alike_still_get_new_numbers() {
        // a real controller starts every curve at the same point: the window tells them
        // apart by the number, so each tightening's curve must get its own
        let t = temp();
        let (mut app, _) = studio(&t.0);
        let mut ids = Vec::new();
        for n in 0..2 {
            for (a, b) in [("00.004", "000.00"), ("00.044", "001.20"), ("00.000", "000.00")] {
                app.on_data101(&strings(&["DATA101", a, b]));
            }
            ids.push(app.curve_id);
            let count = format!("{:010}", 30001 + n);
            app.on_rx(&frame(&vendor_fields(&count, "OK___", "02/03", "")), "DATA100", false);
        }
        assert_eq!(app.curve.len(), 2);
        assert_ne!(ids[0], ids[1]);
    }

    #[test]
    fn curve_ignores_the_end_marker_and_can_be_cleared() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        for (a, b) in [("0.000", "0.00"), ("0.200", "2.12"), ("00.000", "000.00")] {
            app.on_data101(&strings(&["DATA101", a, b]));
        }
        assert_eq!(app.curve.iter().copied().collect::<Vec<_>>(), vec![[0.0, 0.0], [0.2, 2.12]]);
        app.request(&json!({"action": "clear_curve"})).unwrap();
        assert!(app.curve.is_empty());
        assert!(!app.curve_active);
    }

    #[test]
    fn truncated_result_and_same_count_on_two_controllers() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.csv_autosave = false;
        app.cfg.insert("xml_enabled".into(), json!(false));
        let mut f = vec![(d100::COUNT, "42"), (d100::STATUS, "OK"), (d100::DEVSN, "ControllerA"), (d100::TORQUE, "3.00")];
        app.on_rx(&data100(&f), "DATA100", true);
        assert!(app.records.is_empty());
        app.on_rx(&data100(&f), "DATA100", false);
        app.on_rx(&data100(&f), "DATA100", false);
        f[2] = (d100::DEVSN, "ControllerB");
        app.on_rx(&data100(&f), "DATA100", false);
        assert_eq!(app.records.len(), 2);
        assert_eq!(app.counts[0], 2);
    }

    fn vendor_fields(count: &str, status: &str, screw: &str, stop: &str) -> Vec<(usize, String)> {
        use d100::*;
        [(Y, "2026"), (M, "12"), (D, "01"), (H, "17"), (MI, "47"), (S, "53"), (DEVID, "001"),
         (TOOLSN, "T00VE00001__________"), (DEVSN, "C00Z-E00001_________"), (COUNT, count), (JOB, "01"),
         (SEQ, "01"), (PROGUNIT, "01"), (TORQUE, "0005.0200"), (TQUNIT, "2"), (FTIME, "0003.1430"),
         (FTHREAD, "0013.6"), (SCREW, screw), (STATUS, status), (TOOLSTOP, stop)]
            .iter().map(|(i, v)| (*i, v.to_string())).collect()
    }

    fn frame(fields: &[(usize, String)]) -> String {
        let pairs: Vec<(usize, &str)> = fields.iter().map(|(i, v)| (*i, v.as_str())).collect();
        data100(&pairs)
    }

    #[test]
    fn part_xml_matches_the_vendor_file() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.csv_autosave = false;
        app.cfg.insert("xml_dir".into(), json!(t.0.to_string_lossy()));
        app.scan("FIC00000001").unwrap();
        let path = t.0.join("FIC00000001.xml");
        assert_eq!(app.xml_file_path, path.to_string_lossy());
        app.on_rx(&frame(&vendor_fields("0000000101", "OKALL", "00/01", "0")), "DATA100", false);
        let expected = concat!(
            "<LogEntries>\r\n<LogEntry>\r\n<User>Administrator</User>\r\n",
            "<Date_Time>2026-12-01 17:47:53</Date_Time>\r\n<Barcode>FIC00000001</Barcode>\r\n",
            "<Status>OKALL</Status>\r\n<Tool_SN>T00VE00001__________</Tool_SN>\r\n",
            "<Device_SN>C00Z-E00001_________</Device_SN>\r\n",
            "<Device_Count>0000000101</Device_Count>\r\n<Job>01</Job>\r\n",
            "<Sequence>01</Sequence>\r\n<Program_unit>01</Program_unit>\r\n",
            "<Torque>0005.0200</Torque>\r\n<Torque_unit>2</Torque_unit>\r\n",
            "<Fastening_time>0003.1430</Fastening_time>\r\n",
            "<Fastening_thread>0013.6</Fastening_thread>\r\n<Screw_count>00/01</Screw_count>\r\n",
            "<Tool_Stop_Status>0</Tool_Stop_Status>\r\n</LogEntry>\r\n</LogEntries>");
        assert_eq!(std::fs::read(&path).unwrap(), expected.as_bytes());
        assert_eq!(app.get("device_id"), "001");

        app.scan("FIC00000002").unwrap();
        app.reset_part().unwrap(); // a part is never left open for another: reset it first
        app.scan("FIC00000001").unwrap();
        app.on_rx(&frame(&vendor_fields("0000000102", "OKALL", "00/01", "0")), "DATA100", false);
        let text = std::fs::read_to_string(&path).unwrap();
        assert_eq!(text.matches("<LogEntry>").count(), 2);
        assert!(text.ends_with("</LogEntry>\r\n</LogEntries>"));
        let xmls: Vec<String> = std::fs::read_dir(&t.0).unwrap().filter_map(|e| e.ok())
            .map(|e| e.file_name().to_string_lossy().into_owned()).filter(|n| n.ends_with(".xml")).collect();
        assert_eq!(xmls, vec!["FIC00000001.xml".to_string()]);
    }

    #[test]
    fn multi_screw_part_file_holds_one_count_cycle() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.csv_autosave = false;
        app.cfg.insert("xml_dir".into(), json!(t.0.to_string_lossy()));
        app.cfg.insert("xml_unassigned".into(), json!(false));
        app.cfg.insert("xml_hide_ng".into(), json!(false));
        app.cfg.insert("barcode_required".into(), json!(true));
        app.scan("FIC00000003").unwrap();
        let mut cycle: Vec<(String, String)> = vec![("OK___".into(), "07/08".into()), ("1NG-F".into(), "07/08".into())];
        for n in (1..=6).rev() {
            cycle.push(("OK___".into(), format!("{:02}/08", n)));
        }
        cycle.push(("OKALL".into(), "00/08".into()));
        cycle.push(("OK___".into(), "07/08".into()));
        for (number, (status, screw)) in cycle.iter().enumerate() {
            let count = format!("{:010}", 10512 + number);
            app.on_rx(&frame(&vendor_fields(&count, status, screw, "")), "DATA100", false);
        }
        let text = std::fs::read_to_string(t.0.join("FIC00000003.xml")).unwrap();
        assert_eq!(text.matches("<LogEntry>").count(), 9);
        assert!(text.contains("<Status>OK___</Status>"));
        assert!(text.contains("<Status>1NG-F</Status>"));
        assert!(text.ends_with("<Screw_count>00/08</Screw_count>\r\n<Tool_Stop_Status></Tool_Stop_Status>\r\n</LogEntry>\r\n</LogEntries>"));
        assert_eq!(app.get("barcode"), "");
        // the result after OKALL had no scan: Barcode is on, so it is not even counted
        assert!(app.get("scan_note").starts_with("Scan the part barcode first"));
        assert_eq!(app.records.len(), 9);
    }

    #[test]
    fn a_scan_starts_the_part_count_again_whatever_the_controller_counts() {
        // the controller's count carried over: 3 of 8 left when the new part is scanned
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.csv_autosave = false;
        app.cfg.insert("xml_hide_ng".into(), json!(false));
        app.on_rx(&frame(&vendor_fields("0000040001", "OK___", "03/08", "")), "DATA100", false);
        app.scan("FIC00000007").unwrap();
        assert_eq!(app.get("screw"), "8 / 8  ·  remaining");
        // controller: 02, 01, OKALL at 00 (early for this part), then 07, 06 ...; one NG on the way
        let cycle = [("OK___", "02/08"), ("1NG-F", "02/08"), ("OK___", "01/08"), ("OKALL", "00/08"),
                     ("OK___", "07/08"), ("OK___", "06/08"), ("OK___", "05/08"), ("OK___", "04/08")];
        for (n, (status, screw)) in cycle.iter().enumerate() {
            app.on_rx(&frame(&vendor_fields(&format!("{:010}", 40002 + n), status, screw, "")), "DATA100", false);
        }
        // 7 OK so far: the controller's early OKALL did not close the part
        assert_eq!(app.get("screw"), "1 / 8  ·  remaining");
        assert_eq!(app.get("barcode"), "FIC00000007");
        app.on_rx(&frame(&vendor_fields("0000040010", "OK___", "03/08", "")), "DATA100", false);
        assert_eq!(app.get("barcode"), "");
        let text = std::fs::read_to_string(t.0.join("XMLFiles").join("FIC00000007.xml")).unwrap();
        assert_eq!(text.matches("<LogEntry>").count(), 9);
        // no command is sent to the controller for this
        assert!(!app.frames.iter().any(|l| l.contains("CMD151")));
    }

    /// line log 2026-12-09 13:17-13:19: part scanned at 5 screws, program changed to 1 screw
    /// on the controller, OKALL came at 00/01 - the part must finish, not wait for 4 more
    #[test]
    fn part_follows_a_program_change_on_the_controller() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.csv_autosave = false;
        app.cfg.insert("barcode_required".into(), json!(true));
        app.on_rx(&req100("1", "0", "05/05"), "REQ100", false);
        app.scan("FIC30490LZ8").unwrap();
        assert_eq!(app.get("screw"), "5 / 5  ·  remaining");
        app.on_rx(&req100("1", "0", "1/1"), "REQ100", false);
        assert_eq!(app.get("screw"), "1 / 1  ·  remaining");
        app.on_rx(&frame(&vendor_fields("0000000059", "OKALL", "00/01", "")), "DATA100", false);
        assert_eq!(app.get("barcode"), "");
        // so the next part's scan is accepted
        app.scan("FIC30490LZ9").unwrap();
        assert_eq!(app.get("barcode"), "FIC30490LZ9");
    }

    /// one line PC cannot reach the XML share: the result is kept on the PC, the failure is
    /// shown, and the share is tried again on the next result
    #[test]
    fn unreachable_xml_folder_is_reported_and_kept_locally() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.csv_autosave = false;
        app.cfg.insert("barcode_required".into(), json!(true));
        // a file where the folder should be: the folder can never be made
        let blocker = t.0.join("share");
        std::fs::write(&blocker, b"x").unwrap();
        app.cfg.insert("xml_dir".into(), json!(blocker.join("XMLBarcode").to_string_lossy()));
        app.scan("FIC00000042").unwrap();
        app.on_rx(&frame(&vendor_fields("0000070001", "OK___", "01/02", "")), "DATA100", false);
        assert!(app.get("scan_note").starts_with("XML not saved"), "{}", app.get("scan_note"));
        assert!(app.frames.iter().any(|l| l.contains("XML NOT SAVED")));
        let local = t.0.join("XMLFiles_unsent").join("FIC00000042.xml");
        assert_eq!(std::fs::read_to_string(&local).unwrap().matches("<LogEntry>").count(), 1);
        // the share is back: the kept result goes there first, then the new one
        std::fs::remove_file(&blocker).unwrap();
        app.on_rx(&frame(&vendor_fields("0000070002", "OKALL", "00/02", "")), "DATA100", false);
        let shared = blocker.join("XMLBarcode").join("FIC00000042.xml");
        let text = std::fs::read_to_string(&shared).unwrap();
        assert_eq!(text.matches("<LogEntry>").count(), 2);
        assert!(text.find("0000070001").unwrap() < text.find("0000070002").unwrap());
        assert!(!local.exists());
    }

    /// results kept on this PC reach the share by themselves once it is back (no new result needed)
    #[test]
    fn kept_results_are_sent_when_the_share_comes_back() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.csv_autosave = false;
        app.cfg.insert("barcode_required".into(), json!(true));
        let blocker = t.0.join("share");
        std::fs::write(&blocker, b"x").unwrap();
        app.cfg.insert("xml_dir".into(), json!(blocker.join("XMLBarcode").to_string_lossy()));
        app.scan("FIC00000043").unwrap();
        app.on_rx(&frame(&vendor_fields("0000071001", "OK___", "01/02", "")), "DATA100", false);
        app.on_rx(&frame(&vendor_fields("0000071002", "OKALL", "00/02", "")), "DATA100", false);
        assert_eq!(app.get("barcode"), "");
        let local = t.0.join("XMLFiles_unsent").join("FIC00000043.xml");
        assert_eq!(std::fs::read_to_string(&local).unwrap().matches("<LogEntry>").count(), 2);
        assert!(app.unsent_next.is_some());
        app.retry_unsent(); // still down: kept, tried again later
        assert!(local.exists() && app.unsent_next.is_some());
        std::fs::remove_file(&blocker).unwrap();
        app.retry_unsent();
        let shared = blocker.join("XMLBarcode").join("FIC00000043.xml");
        let text = std::fs::read_to_string(&shared).unwrap();
        assert_eq!(text.matches("<LogEntry>").count(), 2);
        assert!(text.find("0000071001").unwrap() < text.find("0000071002").unwrap());
        assert!(!local.exists() && app.unsent_next.is_none());
    }

    /// Reset part takes back what the part kept on this PC too
    #[test]
    fn reset_part_takes_back_kept_results() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.csv_autosave = false;
        app.cfg.insert("barcode_required".into(), json!(true));
        let blocker = t.0.join("share");
        std::fs::write(&blocker, b"x").unwrap();
        app.cfg.insert("xml_dir".into(), json!(blocker.join("XMLBarcode").to_string_lossy()));
        app.scan("FIC00000044").unwrap();
        app.on_rx(&frame(&vendor_fields("0000072001", "OK___", "01/02", "")), "DATA100", false);
        let local = t.0.join("XMLFiles_unsent").join("FIC00000044.xml");
        assert!(local.exists());
        app.reset_part().unwrap();
        assert!(!local.exists());
    }

    fn req100_seq(job: &str, seq: &str, screw: &str) -> String {
        let mut f: Vec<String> = req100("1", "0", screw).split(',').map(String::from).collect();
        f[r100::JOB] = job.into();
        f[r100::SEQ] = seq.into();
        f.join(",")
    }

    /// job mode: the controller moves to a sequence with fewer screws while a part is open; the
    /// part goes on with that sequence instead of finishing at once
    #[test]
    fn job_sequence_with_fewer_screws_does_not_finish_the_part() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.csv_autosave = false;
        app.cfg.insert("barcode_required".into(), json!(true));
        app.on_rx(&req100_seq("01", "01", "05/05"), "REQ100", false);
        app.scan("FIC00000045").unwrap();
        let ok = |n: &str, screw: &str, seq: &str| {
            let mut f = vendor_fields(n, "OK___", screw, "");
            for (i, v) in f.iter_mut() {
                if *i == d100::SEQ { *v = seq.into(); }
            }
            frame(&f)
        };
        app.on_rx(&ok("0000073001", "04/05", "01"), "DATA100", false);
        app.on_rx(&ok("0000073002", "03/05", "01"), "DATA100", false);
        app.on_rx(&ok("0000073003", "02/05", "01"), "DATA100", false);
        // sequence 2 has 2 screws: 3 done >= 2 used to finish the part here
        app.on_rx(&req100_seq("01", "02", "02/02"), "REQ100", false);
        assert_eq!(app.get("barcode"), "FIC00000045");
        assert_eq!(app.part_count, Some((3, Some(5))));
        app.on_rx(&ok("0000073004", "01/02", "02"), "DATA100", false);
        assert_eq!(app.get("barcode"), "FIC00000045");
        app.on_rx(&ok("0000073005", "00/02", "02"), "DATA100", false);
        assert_eq!(app.get("barcode"), "");
    }

    /// the same move seen first in a result (no heartbeat between)
    #[test]
    fn job_sequence_move_seen_in_a_result() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.csv_autosave = false;
        app.cfg.insert("barcode_required".into(), json!(true));
        app.on_rx(&req100_seq("01", "01", "03/03"), "REQ100", false);
        app.scan("FIC00000046").unwrap();
        let ok = |n: &str, screw: &str, seq: &str| {
            let mut f = vendor_fields(n, "OK___", screw, "");
            for (i, v) in f.iter_mut() {
                if *i == d100::SEQ { *v = seq.into(); }
            }
            frame(&f)
        };
        app.on_rx(&ok("0000074001", "02/03", "01"), "DATA100", false);
        app.on_rx(&ok("0000074002", "01/03", "01"), "DATA100", false);
        // first screw of a 2-screw sequence 2: 3 counted >= 2 must not end the part
        app.on_rx(&ok("0000074003", "01/02", "02"), "DATA100", false);
        assert_eq!(app.get("barcode"), "FIC00000046");
        app.on_rx(&ok("0000074004", "00/02", "02"), "DATA100", false);
        assert_eq!(app.get("barcode"), "");
    }

    #[test]
    fn set_menu_and_unknown_controller_frames_are_shown() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        let mut f: Vec<String> = req100("1", "0", "5/5").split(',').map(String::from).collect();
        f[14] = "3".into();
        app.on_rx(&f.join(","), "REQ100", false);
        assert_eq!(app.get("io_state"), "Controller in its SET menu");
        app.on_rx("REQ104,2026,12,09,13,18,24,2102,7540,1,T35VE00273,C14Z-E01335,0,", "REQ104", false);
        assert!(app.frames.iter().any(|l| l.contains("REQ104")));
    }

    fn req100(enabled: &str, stop: &str, screw: &str) -> String {
        let mut f = vec![String::new(); 28];
        f[0] = "REQ100".into();
        f[24] = enabled.into();
        f[25] = stop.into();
        f[26] = screw.into();
        f.join(",")
    }

    #[test]
    fn controller_signals_are_shown_and_a_cleared_sequence_restarts_the_part() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.csv_autosave = false;
        app.on_rx(&req100("1", "0", "08/08"), "REQ100", false);
        assert_eq!(app.get("io_state"), "Ready");
        app.on_rx(&req100("1", "E", "08/08"), "REQ100", false);
        assert_eq!(app.get("io_state"), "Waiting for the sensor (GATE once)");
        app.on_rx(&req100("0", "0", "08/08"), "REQ100", false);
        // the controller locks the tool after every screw: normal, not an error
        assert_eq!(app.get("io_tone"), "wait");
        app.on_rx(&req100("1", "0", "08/08"), "REQ100", false);
        app.scan("FIC00000009").unwrap();
        for (n, screw) in ["07/08", "06/08", "05/08"].iter().enumerate() {
            app.on_rx(&frame(&vendor_fields(&format!("{:010}", 50001 + n), "OK___", screw, "")), "DATA100", false);
            app.on_rx(&req100("1", "0", screw), "REQ100", false);
        }
        assert_eq!(app.get("screw"), "5 / 8  ·  remaining");
        // the controller's count goes back to 08/08 with no OKALL: cleared on the controller
        app.on_rx(&req100("1", "0", "08/08"), "REQ100", false);
        assert_eq!(app.get("screw"), "8 / 8  ·  remaining");
        assert!(app.frames.iter().any(|l| l.contains("Screw count restarted on the controller")));
        // after a real OKALL the same jump is normal and changes nothing here
        let (mut b, _) = studio(&t.0);
        b.csv_autosave = false;
        b.on_rx(&req100("1", "0", "01/02"), "REQ100", false);
        b.on_rx(&frame(&vendor_fields("0000060001", "OKALL", "00/02", "")), "DATA100", false);
        b.on_rx(&req100("1", "0", "02/02"), "REQ100", false);
        assert!(!b.frames.iter().any(|l| l.contains("restarted")));
    }

    #[test]
    fn barcode_on_saves_no_xml_without_a_scan() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.csv_autosave = false;
        app.cfg.insert("xml_dir".into(), json!(t.0.to_string_lossy()));
        // defaults: Barcode on, Hide NG on
        app.cfg.remove("barcode_required");
        assert!(config::flag(&app.cfg, "barcode_required", true));
        assert!(app.hide_ng());
        app.on_rx(&frame(&vendor_fields("0000030001", "OK___", "02/03", "")), "DATA100", false);
        let xmls = std::fs::read_dir(&t.0).unwrap().filter_map(|e| e.ok())
            .filter(|e| e.file_name().to_string_lossy().ends_with(".xml")).count();
        assert_eq!(xmls, 0);
        assert!(app.get("scan_note").starts_with("Scan the part barcode first"));
        assert!(app.records.is_empty());
        app.scan("FIC00000005").unwrap();
        app.on_rx(&frame(&vendor_fields("0000030002", "OK___", "01/03", "")), "DATA100", false);
        assert!(t.0.join("FIC00000005.xml").exists());
    }

    #[test]
    fn hide_ng_is_switched_on_once_for_old_settings() {
        let t = temp();
        let path = t.0.join("old.json");
        std::fs::write(&path, r#"{"xml_hide_ng": false}"#).unwrap();
        let cfg = config::load_config(&path, &t.0);
        assert!(config::flag(&cfg, "xml_hide_ng", false));
        // turned off after the move: it stays off
        std::fs::write(&path, r#"{"xml_hide_ng": false, "defaults_rev": 1}"#).unwrap();
        let cfg = config::load_config(&path, &t.0);
        assert!(!config::flag(&cfg, "xml_hide_ng", true));
        // the old built-in folder and a blank address move to the line's; chosen ones stay
        let old = t.0.join("XMLFiles").to_string_lossy().into_owned();
        std::fs::write(&path, json!({"xml_dir": old, "conn_host": ""}).to_string()).unwrap();
        let cfg = config::load_config(&path, &t.0);
        assert_eq!(config::text(&cfg, "xml_dir"), config::DEFAULT_XML_DIR);
        assert_eq!(config::text(&cfg, "conn_host"), "192.168.0.7");
        std::fs::write(&path, json!({"xml_dir": "D:\\Parts", "conn_host": "10.0.0.5"}).to_string()).unwrap();
        let cfg = config::load_config(&path, &t.0);
        assert_eq!(config::text(&cfg, "xml_dir"), "D:\\Parts");
        assert_eq!(config::text(&cfg, "conn_host"), "10.0.0.5");
        // rev 2: the line controller moves to port 23; another controller keeps its port
        std::fs::write(&path, r#"{"defaults_rev": 1, "conn_host": "192.168.0.7", "conn_tcpport": "4001"}"#).unwrap();
        assert_eq!(config::text(&config::load_config(&path, &t.0), "conn_tcpport"), "23");
        std::fs::write(&path, r#"{"defaults_rev": 1, "conn_host": "10.0.0.5", "conn_tcpport": "4001"}"#).unwrap();
        assert_eq!(config::text(&config::load_config(&path, &t.0), "conn_tcpport"), "4001");
        std::fs::write(&path, r#"{"defaults_rev": 2, "conn_host": "192.168.0.7", "conn_tcpport": "4001"}"#).unwrap();
        assert_eq!(config::text(&config::load_config(&path, &t.0), "conn_tcpport"), "4001");
    }

    #[test]
    fn barcode_off_keeps_results_without_a_scan() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.csv_autosave = false;
        app.cfg.insert("xml_dir".into(), json!(t.0.to_string_lossy()));
        app.cfg.insert("barcode_required".into(), json!(false));
        app.on_rx(&frame(&vendor_fields("0000030003", "OK___", "02/03", "")), "DATA100", false);
        assert!(t.0.join("NO-BARCODE.xml").exists());
    }

    #[test]
    fn nothing_counts_before_a_scan_when_the_barcode_is_required() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.cfg.insert("barcode_required".into(), json!(true));
        app.on_rx(&frame(&vendor_fields("0000050001", "OK___", "02/03", "")), "DATA100", false);
        assert_eq!(app.records.len(), 0);
        assert_eq!(app.counts, [0, 0, 0]);
        app.scan("FIC00000011").unwrap();
        app.on_rx(&frame(&vendor_fields("0000050002", "OK___", "02/03", "")), "DATA100", false);
        assert_eq!(app.records.len(), 1);
    }

    #[test]
    fn next_scan_waits_until_the_part_xml_is_complete() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.cfg.insert("barcode_required".into(), json!(true));
        app.on_rx(&frame(&vendor_fields("0000060001", "OK___", "01/02", "")), "DATA100", false); // learns 2 screws
        app.scan("FIC00000021").unwrap();
        app.on_rx(&frame(&vendor_fields("0000060002", "OK___", "01/02", "")), "DATA100", false);
        assert!(app.scan("FIC00000022").is_err());
        assert!(app.scan("FIC00000021").is_ok()); // the open part again: no change
        assert_eq!(app.part_count, Some((1, Some(2))));
        app.on_rx(&frame(&vendor_fields("0000060003", "OKALL", "00/02", "")), "DATA100", false);
        assert!(app.barcode.is_empty());
        assert!(app.scan("FIC00000022").is_ok());
    }

    #[test]
    fn reset_part_takes_back_only_this_operation() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.cfg.insert("barcode_required".into(), json!(true));
        let xml = t.0.join("XMLFiles").join("FIC00000031.xml");
        app.scan("FIC00000031").unwrap();
        app.on_rx(&frame(&vendor_fields("0000070001", "OK___", "02/03", "")), "DATA100", false);
        assert!(xml.exists());
        app.reset_part().unwrap();
        assert!(!xml.exists());
        assert!(app.barcode.is_empty());
        assert!(app.scan("FIC00000032").is_ok());
        app.reset_part().unwrap();
        // a barcode with an older file: the reset puts that file back untouched
        std::fs::write(&xml, b"older").unwrap();
        app.scan("FIC00000031").unwrap();
        app.on_rx(&frame(&vendor_fields("0000070002", "OK___", "02/03", "")), "DATA100", false);
        app.reset_part().unwrap();
        assert_eq!(std::fs::read(&xml).unwrap(), b"older");
    }

    #[test]
    fn scans_write_back_the_step_as_read_last() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        let rb = |tq: &str| -> Vec<String> {
            ["1", "1", "******", "200", "2", "0.000", "5.0", tq, "1", "0.8", "999.9", "0.0", "12.67", "10.37", "+0", "10", "10", "0", "+0"]
                .iter().map(|x| x.to_string()).collect()
        };
        app.setpoint_step(&rb("11.52"));
        let saved = |app: &Studio| app.scan_program["1"][7].as_str().unwrap().to_string();
        assert_eq!(saved(&app), "11.52");
        // changed on the controller's front panel: the next scan writes the new torque, never the old
        app.setpoint_step(&rb("9.22"));
        assert_eq!(saved(&app), "9.22");
        assert_eq!(app.scan_program["1"].as_array().unwrap().len(), 21);
    }

    #[test]
    fn result_resent_after_restart_is_not_recorded_twice() {
        let t = temp();
        let data = frame(&vendor_fields("0000000483", "OKALL", "00/05", ""));
        {
            let (mut app, _) = studio(&t.0);
            app.on_rx(&data, "DATA100", false);
            assert_eq!(app.records.len(), 1);
        }
        // a new run: the controller sends No. 483 again because it never saw the ack
        let (mut app, _) = studio(&t.0);
        app.on_rx(&data, "DATA100", false);
        assert_eq!(app.records.len(), 0);
        // the next real result is recorded as usual
        app.on_rx(&frame(&vendor_fields("0000000484", "OK___", "04/05", "")), "DATA100", false);
        assert_eq!(app.records.len(), 1);
    }

    #[test]
    fn hide_ng_keeps_ng_out_of_every_saved_file() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.log_dir = t.0.join("logs");
        app.cfg.insert("xml_dir".into(), json!(t.0.to_string_lossy()));
        app.cfg.insert("xml_hide_ng".into(), json!(true));
        app.csv_autosave = true;
        app.scan("FIC00000004").unwrap();
        let cycle = [("OK___", "02/03"), ("1NG-F", "02/03"), ("NG-T", "02/03"), ("OK___", "01/03"), ("OKALL", "00/03")];
        for (number, (status, screw)) in cycle.iter().enumerate() {
            let count = format!("{:010}", 20001 + number);
            app.on_rx(&frame(&vendor_fields(&count, status, screw, "")), "DATA100", false);
        }
        // on screen: every result, NG counted
        assert_eq!(app.records.len(), 5);
        assert_eq!(app.counts[1], 2);
        // part XML: OK results only
        let xml = std::fs::read_to_string(t.0.join("FIC00000004.xml")).unwrap();
        assert_eq!(xml.matches("<LogEntry>").count(), 3);
        assert!(!xml.contains("NG"));
        assert!(xml.ends_with("</LogEntry>\r\n</LogEntries>"));
        // CSV auto-save: OK results only, numbered 1..3 with no gaps
        let csv_path = std::fs::read_dir(&app.log_dir).unwrap().filter_map(|e| e.ok()).map(|e| e.path())
            .find(|p| p.extension().map(|x| x == "csv").unwrap_or(false)).unwrap();
        app.csv = None;
        let csv = std::fs::read_to_string(&csv_path).unwrap();
        let rows: Vec<&str> = csv.lines().skip(1).collect();
        assert_eq!(rows.len(), 3);
        assert!(!csv.contains("NG"));
        let numbers: Vec<&str> = rows.iter().map(|r| r.split(',').next().unwrap()).collect();
        assert_eq!(numbers, vec!["1", "2", "3"]);
        // exports
        let out_csv = t.0.join("export.csv");
        app.request(&json!({"action": "export_csv", "path": out_csv.to_string_lossy()})).unwrap();
        let text = std::fs::read_to_string(&out_csv).unwrap();
        assert_eq!(text.lines().count(), 4);
        assert!(!text.contains("NG"));
        let out_xml = t.0.join("export.xml");
        app.request(&json!({"action": "export_xml", "path": out_xml.to_string_lossy()})).unwrap();
        let text = std::fs::read_to_string(&out_xml).unwrap();
        assert_eq!(text.matches("<LogEntry>").count(), 3);
        assert!(!text.contains("NG"));
        // switched off again: NG is saved as before
        app.cfg.insert("xml_hide_ng".into(), json!(false));
        app.request(&json!({"action": "export_csv", "path": out_csv.to_string_lossy()})).unwrap();
        assert_eq!(std::fs::read_to_string(&out_csv).unwrap().matches("NG").count(), 2);
    }

    #[test]
    fn export_with_only_hidden_ng_says_why() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.csv_autosave = false;
        app.cfg.insert("xml_enabled".into(), json!(false));
        app.cfg.insert("xml_hide_ng".into(), json!(true));
        app.on_rx(&frame(&vendor_fields("0000030001", "1NG-F", "01/01", "")), "DATA100", false);
        let path = t.0.join("x.csv");
        let err = app.request(&json!({"action": "export_csv", "path": path.to_string_lossy()})).unwrap_err();
        assert!(err.contains("hidden"), "{err}");
        assert!(!path.exists());
    }

    #[test]
    fn the_curve_reaches_the_window_before_its_result() {
        let t = temp();
        let (mut app, events) = studio(&t.0);
        app.csv_autosave = false;
        app.cfg.insert("xml_enabled".into(), json!(false));
        for (a, b) in [("00.040", "000.10"), ("00.080", "001.20"), ("00.000", "000.00")] {
            app.on_rx(&format!("DATA101,{},{},1234,", a, b), "DATA101", false);
        }
        app.on_rx(&frame(&vendor_fields("0000040001", "OK___", "01/02", "")), "DATA100", false);
        let names: Vec<String> = events.lock().unwrap().iter()
            .map(|e| e.get("event").and_then(Value::as_str).unwrap_or("").to_string())
            .filter(|n| n == "curve" || n == "result").collect();
        assert_eq!(names, vec!["curve", "result"]);
    }

    #[test]
    fn only_the_default_link_is_tried_and_bad_setup_stays_quiet() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        for (k, v) in [("conn_mode", json!(LAN)), ("conn_host", json!("")), ("conn_tcpport", json!("")),
                       ("auto_connect", json!(true))] {
            app.link_prefs.insert(k.into(), v);
        }
        let opened = open_controller(&app.link_prefs.clone(), &AtomicBool::new(false), &app.log_dir.clone(), "", app.link_id);
        assert!(opened.engine.is_none());
        assert!(!opened.retry);
        app.on_opened(opened);
        assert_eq!(app.state["link"]["status"], "error");
        assert!(app.state["link"]["text"].as_str().unwrap().contains("Set up the connection"));
        assert!(app.timers.is_empty());
    }

    #[test]
    fn scan_rules() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.cfg.insert("xml_enabled".into(), json!(false));
        assert!(app.scan("fic123").unwrap_err().contains("11 characters"));
        assert!(app.scan("ABC00000001").unwrap_err().contains("start with FIC"));
        app.scan(" fic00000009 ").unwrap();
        assert_eq!(app.get("barcode"), "FIC00000009");
    }

    #[test]
    fn job_payloads_split_in_two_halves() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        app.set("job/Seq 01 · Repeat", "2");
        app.set("job/Seq 26 · Program", "1");
        let (first, second) = app.js_payloads();
        assert_eq!(first.len(), 57);
        assert_eq!(&first[..3], &strings(&["1", "1", "0"])[..]);
        assert_eq!(first[4], "2");
        assert_eq!(second[2], "1");
        assert_eq!(second[3], "1");
        assert_eq!(first[JS_RETRACT_DIR], "0");
    }

    /// ANS124 sel 3 half as the controller sends it: job, count, then (seq, program, screw
    /// count) triplets, then tool SN, device SN, retract dir/force/rpm
    fn job_half(job: &str, start: &str, counts: &[(usize, &str)]) -> Vec<String> {
        let mut p = strings(&["3", job, "02"]);
        let base: usize = if start == "26" { 26 } else { 1 };
        for k in 0..JS_HALF {
            let n = base + k;
            let count = counts.iter().find(|(s, _)| *s == n).map(|(_, c)| *c).unwrap_or("0");
            p.extend([n.to_string(), if count == "0" { "0" } else { "1" }.to_string(), count.to_string()]);
        }
        p.extend(strings(&["T01VE00170", "t20230302u0", "0", "5", "500", "1"]));
        p
    }

    /// heartbeat: job 1, sequence 2, 3 screws; Torque setup loaded
    fn screws_loaded(app: &mut Studio) {
        app.on_rx(&req100_seq("01", "02", "03/03"), "REQ100", false);
        app.op_show_screws();
    }

    /// Load takes the count from the heartbeat (REQ100 field 27) and sends no job read: the
    /// job read used to go out next to the step read and the controller answered only one
    #[test]
    fn torque_setup_screw_count_comes_from_the_heartbeat() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        screws_loaded(&mut app);
        assert_eq!(app.get("torque/Screws"), "3");
        assert_eq!(app.op_screws, Some((1, 2, 3)));
        assert!(app.get("torque/target").contains("Job 1  ·  Sequence 2"));
        assert!(!app.jobs.contains_key("op_job_read"), "Load must not read the job");
        // no heartbeat yet: blank, still no read
        let (mut app, _) = studio(&t.0);
        app.op_show_screws();
        assert_eq!(app.get("torque/Screws"), "");
        assert!(!app.jobs.contains_key("op_job_read"));
        // the next heartbeat fills it in
        app.on_rx(&req100_seq("01", "01", "04/04"), "REQ100", false);
        assert_eq!(app.get("torque/Screws"), "4");
        assert_eq!(app.op_screws, Some((1, 1, 4)));
        assert!(!app.op_screws_due);
    }

    /// Write: step -> (read back) -> job read -> first half -> ANS123 -> second half -> ANS123 ->
    /// heartbeat shows the new total. Nothing of the job goes out before the step is read back.
    #[test]
    fn torque_setup_screw_count_writes_one_frame_at_a_time() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        screws_loaded(&mut app);
        let (mut problems, mut lines) = (Vec::new(), Vec::new());
        assert!(app.op_screws_write(&mut problems, &mut lines).is_none(), "unchanged: no job write");
        app.set("torque/Screws", "8");
        let (job, seq, from, to) = app.op_screws_write(&mut problems, &mut lines).unwrap();
        assert!(problems.is_empty(), "{:?}", problems);
        assert_eq!((job, seq, from, to), (1, 2, 3, 8));
        assert!(lines[0].contains("3 → 8"));
        app.screws_stage(ScrewWrite { job, seq, from, to, stage: ScrewStage::Step, token: 0 });
        assert!(!app.jobs.contains_key("op_job_read"), "job read waits for the step read-back");

        app.screws_step_done();
        assert_eq!(app.screw_write.as_ref().map(|w| w.stage), Some(ScrewStage::ReadJob));
        assert!(app.jobs.contains_key("op_job_read"));
        assert!(!app.jobs.contains_key("op_job"));

        app.apply_readback(job_half("1", "1", &[(1, "5"), (2, "3")]));
        assert!(!app.jobs.contains_key("op_job"), "one half is not the whole job");
        app.apply_readback(job_half("1", "26", &[]));
        assert_eq!(app.screw_write.as_ref().map(|w| w.stage), Some(ScrewStage::FirstHalf));
        assert!(app.jobs.contains_key("op_job"));
        assert!(!app.jobs.contains_key("job_write"), "second half waits for ANS123");
        let (first, second) = app.js_payloads();
        assert_eq!((first[3].as_str(), first[4].as_str()), ("1", "5"), "seq 1 kept");
        assert_eq!((first[5].as_str(), first[6].as_str()), ("1", "8"), "seq 2 changed");
        assert_eq!(second[2], "1");

        app.screws_half_acked();
        assert_eq!(app.screw_write.as_ref().map(|w| w.stage), Some(ScrewStage::SecondHalf));
        assert!(app.jobs.contains_key("job_write"));
        app.screws_half_acked();
        assert_eq!(app.screw_write.as_ref().map(|w| w.stage), Some(ScrewStage::Confirm));

        app.on_rx(&req100_seq("01", "02", "03/03"), "REQ100", false);
        assert!(app.screw_write.is_some(), "old total: not confirmed yet");
        app.on_rx(&req100_seq("01", "02", "08/08"), "REQ100", false);
        assert!(app.screw_write.is_none());
        assert_eq!(app.op_screws, Some((1, 2, 8)));
        assert!(app.get("torque/note").contains("3 → 8"));
    }

    #[test]
    fn torque_setup_screw_count_stops_when_the_controller_disagrees_or_is_silent() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        screws_loaded(&mut app);
        // the job holds another count for the running sequence than the heartbeat shows
        app.screws_stage(ScrewWrite { job: 1, seq: 2, from: 3, to: 8, stage: ScrewStage::Step, token: 0 });
        app.screws_step_done();
        app.apply_readback(job_half("1", "1", &[(2, "4")]));
        app.apply_readback(job_half("1", "26", &[]));
        assert!(app.screw_write.is_none());
        assert!(!app.jobs.contains_key("op_job"), "nothing written");
        assert!(app.get("torque/note").contains("not written"));
        // no answer at a stage: stops there
        app.screws_stage(ScrewWrite { job: 1, seq: 2, from: 3, to: 8, stage: ScrewStage::ReadJob, token: 0 });
        let token = app.screw_write.as_ref().unwrap().token;
        app.screws_timeout(token + 1000);
        assert!(app.screw_write.is_some(), "another chain's timer does nothing");
        app.screws_timeout(token);
        assert!(app.screw_write.is_none());
        assert!(app.get("torque/note").contains("did not send the job"));
    }

    #[test]
    fn torque_setup_screw_count_rules() {
        let t = temp();
        let (mut app, _) = studio(&t.0);
        for bad in ["0", "100", "x"] {
            screws_loaded(&mut app);
            app.set("torque/Screws", bad);
            let (mut problems, mut lines) = (Vec::new(), Vec::new());
            assert!(app.op_screws_write(&mut problems, &mut lines).is_none());
            assert!(problems[0].contains("Screw count"), "{}: {:?}", bad, problems);
        }
        // empty: unchanged, no job write
        screws_loaded(&mut app);
        app.set("torque/Screws", "");
        let (mut problems, mut lines) = (Vec::new(), Vec::new());
        assert!(app.op_screws_write(&mut problems, &mut lines).is_none() && problems.is_empty());
        assert_eq!(app.get("torque/Screws"), "3");
        // the controller moved on: Load again
        screws_loaded(&mut app);
        app.set("torque/Screws", "4");
        app.on_rx(&req100_seq("01", "03", "02/02"), "REQ100", false);
        let (mut problems, mut lines) = (Vec::new(), Vec::new());
        assert!(app.op_screws_write(&mut problems, &mut lines).is_none());
        assert!(problems[0].contains("another sequence"));
        // no heartbeat yet: a typed count is refused, an empty one is left alone
        let (mut app, _) = studio(&t.0);
        let (mut problems, mut lines) = (Vec::new(), Vec::new());
        assert!(app.op_screws_write(&mut problems, &mut lines).is_none() && problems.is_empty());
        app.set("torque/Screws", "4");
        assert!(app.op_screws_write(&mut problems, &mut lines).is_none());
        assert!(problems[0].contains("Press Load"));
    }
}
