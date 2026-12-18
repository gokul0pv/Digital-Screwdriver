//! The native window: a Slint interface drawn by Slint's software renderer, so the exe runs on
//! any Windows PC with nothing else installed (no WebView2, no GPU driver, no runtime).
//!
//! The controller service runs on its own thread with the same JSON contract as `--stdio`.
//! Its events are queued and handled on the UI thread in batches; the screens' callbacks become
//! service requests. This module also keeps the state the old web page kept: drafts of the
//! controller forms, the results, the console, toasts, the live screwdriver and the chart.

use std::cell::RefCell;
use std::collections::HashMap;
use std::rc::Rc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::Sender;
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use serde_json::{json, Map, Value};
use slint::{ComponentHandle, Model, ModelRc, SharedString, VecModel};

use crate::config;
use crate::service::{self, Inbox, Outbox, Studio};

slint::include_modules!();

const MAX_ROWS: usize = 50_000;
const MAX_LINES: usize = 250;
const RECENT: usize = 60;
/// shortest text taken as a scan when no Enter ends it (scanner typing anywhere)
const MIN_SCAN: usize = 4;
const DESIGN: (f32, f32) = (1380.0, 900.0);

pub fn message_box(title: &str, text: &str) {
    let _ = rfd::MessageDialog::new().set_title(title).set_description(text)
        .set_level(rfd::MessageLevel::Info).show();
}

// ---- small helpers ------------------------------------------------------------------------

fn ss(s: &str) -> SharedString {
    SharedString::from(s)
}

fn text(v: &Value) -> String {
    config::value_text(v)
}

/// JavaScript's parseFloat: the leading number of a string.
fn parse_float(s: &str) -> Option<f64> {
    let s = s.trim_start();
    let b = s.as_bytes();
    let mut i = 0;
    if i < b.len() && (b[i] == b'+' || b[i] == b'-') {
        i += 1;
    }
    let digits_start = i;
    while i < b.len() && b[i].is_ascii_digit() {
        i += 1;
    }
    if i < b.len() && b[i] == b'.' {
        i += 1;
        while i < b.len() && b[i].is_ascii_digit() {
            i += 1;
        }
    }
    if i == digits_start || (i == digits_start + 1 && b[digits_start] == b'.') {
        return None;
    }
    let mut end = i;
    if i < b.len() && (b[i] == b'e' || b[i] == b'E') {
        let mut j = i + 1;
        if j < b.len() && (b[j] == b'+' || b[j] == b'-') {
            j += 1;
        }
        let k = j;
        while j < b.len() && b[j].is_ascii_digit() {
            j += 1;
        }
        if j > k {
            end = j;
        }
    }
    s[..end].parse::<f64>().ok().filter(|v| v.is_finite())
}

fn verdict_of(status: &str) -> &'static str {
    let up = status.to_uppercase();
    if up.is_empty() {
        "neutral"
    } else if up.contains("OKALL") {
        "batch"
    } else if up.starts_with("REV") {
        "reverse"
    } else if up.starts_with("OK") {
        "pass"
    } else if up.contains('N') {
        "fail"
    } else {
        "neutral"
    }
}

/// A torque for the 4-digit TORQUE display (DSEG7 font): "!" is an unlit digit, "." takes no width.
fn tcg_seg(v: f64) -> String {
    let t = if v.abs() < 100.0 { format!("{:.2}", v) } else if v.abs() < 1000.0 { format!("{:.1}", v) } else { format!("{:.0}", v) };
    let cells = t.chars().filter(|c| *c != '.').count();
    format!("{}{}", "!".repeat(4usize.saturating_sub(cells)), t)
}

/// The KL-TCG manual's steps for a key (or the lamps / LCM) clicked on the Controller page picture.
fn tcg_guide(k: &str) -> (&'static str, &'static str, &'static str) {
    match k {
        "ESC" => ("ESC: the setting menus",
            "1. On the status page, hold ESC about 3 s until it beeps.\n2. Type the password, press ENTER.\n3. Pick Control setting, Program setting, Screw setting or File management.\n4. ESC goes back to the status page.",
            "The same settings are read and written here in the tabs. While the SET menu is open the controller sends heartbeats about 10 s apart; leaving it makes this app read the running step again."),
        "UP" => ("UP",
            "On the status page: press and let go to view the tool setting.\nIn the menus: move up.",
            "Nothing is sent to this PC."),
        "DOWN" => ("DOWN",
            "On the status page: hold about 3 s (beep) to go to the last job sequence.\nIn the menus: move down.",
            "A sequence change shows here as a new Job / JS on the LCM."),
        "LEFT" => ("LEFT",
            "On the status page: hold about 3 s (beep) to go back to the first job sequence. This also starts the screw count again.\nIn the menus: move left.",
            "This app follows that restart: the open part counts from screw 1 again."),
        "RIGHT" => ("RIGHT",
            "On the status page: hold about 3 s (beep) to go to the next job sequence.\nIn the menus: move right.",
            ""),
        "ENTER" => ("ENTER",
            "In the menus: select and confirm.\nAfter OKALL Stop (C3 on the LCM) or an NG Stop lock (NS): press ENTER to free the screwdriver.",
            "OKALL Stop and NG Stop are in Program > OK ALL Stop / NG Stop."),
        "LAMPS-L" => ("OK, NG, OKALL",
            "OK: the last tightening was inside its limits.\nNG: outside them (NGQ torque, NGC turns).\nOKALL: every screw of the batch is done.",
            "Here they follow the last result the controller sent."),
        "LAMPS-R" => ("Start, Rev, Dis",
            "Start: the screwdriver is running.\nRev: a reverse (removing a screw).\nDis: the screwdriver is disabled (DISABLE input, a lock after NG/OKALL Stop, or after each screw on some stations).",
            "Here Start lights while a curve comes in, Dis when the heartbeat says the tool is disabled."),
        "TORQUE" => ("TORQUE display",
            "The torque of the last tightening, in the controller's unit.",
            "The same value is the Last torque tile on Live."),
        "LCM" => ("Status page (LCM)",
            "Job and JS: job and job sequence. Time: tightening time.\nTP: tightening program. TR: screws in the sequence. Thread: turns.\nLine 3: step name, last torque / set torque and unit.\nStatus: OK, NGQ, NGC, OKALL.",
            "Rebuilt here from what the controller sends; the real LCM can differ in spacing."),
        _ => ("", "", ""),
    }
}

fn verdict_text(status: &str) -> String {
    if status.eq_ignore_ascii_case("OKALL") { "OK ALL".into() } else { status.to_string() }
}

fn to_row(cells: &[Value]) -> RowData {
    let c: Vec<String> = (0..15).map(|i| cells.get(i).map(text).unwrap_or_default()).collect();
    let torque3 = parse_float(&c[5]).map(|v| format!("{:.3}", v)).unwrap_or_else(|| c[5].clone());
    RowData {
        no: ss(&c[0]),
        time: ss(&c[1]),
        clock: ss(c[1].rsplit(' ').next().unwrap_or("")),
        count: ss(&c[2]),
        tool: ss(&c[3]),
        ftime: ss(&c[4]),
        torque: ss(&c[5]),
        torque3: ss(&torque3),
        unit: ss(&c[6]),
        thread: ss(&c[7]),
        status: ss(&c[8]),
        verdict: ss(&verdict_text(&c[8])),
        screw: ss(&c[9]),
        incdec: ss(&c[10]),
        barcode: ss(&c[11]),
        job: ss(&c[12]),
        seq: ss(&c[13]),
        prog: ss(&c[14]),
        kind: ss(verdict_of(&c[8])),
    }
}

fn ease_out_cubic(x: f64) -> f64 {
    1.0 - (1.0 - x).powi(3)
}

/// A round step that gives 4-6 grid lines up to max.
fn grid_step(max: f64) -> f64 {
    let raw = max / 5.0;
    let p = 10f64.powf(raw.log10().floor());
    for m in [1.0, 2.0, 2.5, 5.0, 10.0] {
        if m * p >= raw {
            return m * p;
        }
    }
    10.0 * p
}

fn nice_max(v: f64) -> f64 {
    if !(v > 0.0) {
        return 1.0;
    }
    let p = 10f64.powf(v.log10().floor());
    for m in [1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0] {
        if m * p >= v * 1.08 {
            return m * p;
        }
    }
    10.0 * p
}

/// A dashed horizontal line from x0 to x1 at y, as path commands.
fn dashed_h(out: &mut String, x0: f64, x1: f64, y: f64, on: f64, off: f64) {
    let mut x = x0;
    while x < x1 {
        let e = (x + on).min(x1);
        out.push_str(&format!("M{:.1} {:.1}L{:.1} {:.1}", x, y, e, y));
        x += on + off;
    }
}

/// Give the window the icon embedded in the exe (resource 1, all sizes), for the title bar
/// and the taskbar. The .ico holds PNG images, which Windows decodes itself.
#[cfg(windows)]
fn set_window_icon(hwnd: isize) {
    #[link(name = "user32")]
    extern "system" {
        fn LoadImageW(inst: isize, name: *const u16, kind: u32, cx: i32, cy: i32, flags: u32) -> isize;
        fn SendMessageW(hwnd: isize, msg: u32, wparam: usize, lparam: isize) -> isize;
        fn GetSystemMetrics(index: i32) -> i32;
    }
    #[link(name = "kernel32")]
    extern "system" {
        fn GetModuleHandleW(name: *const u16) -> isize;
    }
    const IMAGE_ICON: u32 = 1;
    const WM_SETICON: u32 = 0x0080;
    unsafe {
        let module = GetModuleHandleW(std::ptr::null());
        for (which, cx, cy) in [(0usize, 49, 50), (1usize, 11, 12)] {
            let icon = LoadImageW(module, 1 as *const u16, IMAGE_ICON, GetSystemMetrics(cx), GetSystemMetrics(cy), 0);
            if icon != 0 {
                SendMessageW(hwnd, WM_SETICON, which, icon);
            }
        }
    }
}

#[cfg(not(windows))]
fn set_window_icon(_hwnd: isize) {}

/// The window's handle, for file dialogs owned by it (they run on their own threads).
#[derive(Clone, Copy)]
struct Parent(isize);

impl raw_window_handle::HasWindowHandle for Parent {
    fn window_handle(&self) -> Result<raw_window_handle::WindowHandle<'_>, raw_window_handle::HandleError> {
        let hwnd = std::num::NonZeroIsize::new(self.0).ok_or(raw_window_handle::HandleError::Unavailable)?;
        let raw = raw_window_handle::RawWindowHandle::Win32(raw_window_handle::Win32WindowHandle::new(hwnd));
        Ok(unsafe { raw_window_handle::WindowHandle::borrow_raw(raw) })
    }
}

impl raw_window_handle::HasDisplayHandle for Parent {
    fn display_handle(&self) -> Result<raw_window_handle::DisplayHandle<'_>, raw_window_handle::HandleError> {
        Ok(raw_window_handle::DisplayHandle::windows())
    }
}

fn parent_of(ui: &AppWindow) -> Option<Parent> {
    use raw_window_handle::HasWindowHandle;
    let handle = ui.window().window_handle();
    let raw = handle.window_handle().ok()?.as_raw();
    match raw {
        raw_window_handle::RawWindowHandle::Win32(h) => Some(Parent(h.hwnd.get())),
        _ => None,
    }
}

// ---- the event queue from the service thread -------------------------------------------------

struct Queue {
    items: Mutex<Vec<Value>>,
    scheduled: AtomicBool,
}

thread_local! {
    static GUI: RefCell<Option<Rc<RefCell<Gui>>>> = const { RefCell::new(None) };
}

/// Run `f` with the window state. A callback that arrives while the state is busy (a Slint
/// callback fired from inside a state update) is run a moment later instead.
fn with_gui(f: impl FnOnce(&mut Gui) + 'static) {
    let gui = GUI.with(|g| g.borrow().clone());
    let Some(gui) = gui else { return };
    if let Ok(mut g) = gui.try_borrow_mut() {
        f(&mut g);
        return;
    }
    slint::Timer::single_shot(Duration::ZERO, move || with_gui(f));
}

fn drain(queue: &Arc<Queue>) {
    queue.scheduled.store(false, Ordering::SeqCst);
    let items = std::mem::take(&mut *queue.items.lock().unwrap());
    if items.is_empty() {
        return;
    }
    with_gui(move |g| {
        for e in items {
            g.handle(e);
        }
        g.refresh();
    });
}

// ---- the live screwdriver --------------------------------------------------------------------

#[derive(PartialEq, Clone, Copy)]
enum Phase {
    Idle,
    Run,
    Done,
}

/// The screwdriver follows the controller: it starts turning on the first curve sample of a
/// tightening, shows each live torque sample as it arrives, and stops the moment the result
/// frame arrives. Nothing is replayed afterwards, so the window is never behind the tool.
struct Driver {
    phase: Phase,
    turn: f64,
    progress: f64,
    shown: Option<f64>,
    rpm: i32,
    run_start: Instant,
    last_frame: Instant,
    /// when the latest curve sample arrived; a run with no samples for RUN_STALL ends
    last_sample: Instant,
    /// the controller's own time of the latest sample, seconds
    curve_t: f64,
    /// how long a tightening usually takes here (the previous result), for the sink depth
    expect_s: f64,
    /// the torque the run is heading for (the previous result or the set point)
    ref_torque: Option<f64>,
    last_first: String,
    glow_start: Option<Instant>,
    /// a curve that came all at once (with or just after its result) is played back over this
    /// many seconds from this moment, so the tool is still seen turning
    replay: Option<(Instant, f64)>,
    /// when the latest result arrived
    result_at: Option<Instant>,
    /// that result came with its curve
    result_curve: bool,
    /// the playback has no curve: a climb to the result torque
    synthetic: bool,
}

/// A finished tightening plays on the tool over this long (its own time, clamped): short
/// enough to keep up with the line, long enough to be seen.
const PLAY_MIN: f64 = 0.3;
const PLAY_MAX: f64 = 0.55;

/// A trace for a result that came without a curve: a quick run-down, then the climb to the
/// final torque as the screw seats, over the result's fastening time.
fn modeled_curve(ftime: f64, torque: f64) -> Vec<(f64, f64)> {
    const N: usize = 48;
    (0..=N).map(|i| {
        let u = i as f64 / N as f64;
        let seat = ((u - 0.55) / 0.45).clamp(0.0, 1.0);
        let v = 0.06 * u + 0.94 * seat * seat * (3.0 - 2.0 * seat);
        (ftime * u, torque * v)
    }).collect()
}

/// A curve that starts this soon after a result without one belongs to that result.
const LATE_CURVE: Duration = Duration::from_secs(3);

/// A run whose samples stopped and whose result never came is ended after this long.
const RUN_STALL: Duration = Duration::from_secs(4);

impl Driver {
    fn new() -> Driver {
        Driver {
            phase: Phase::Idle,
            turn: 0.0,
            progress: 0.0,
            shown: None,
            rpm: 0,
            run_start: Instant::now(),
            last_frame: Instant::now(),
            last_sample: Instant::now(),
            curve_t: 0.0,
            expect_s: 0.6,
            ref_torque: None,
            last_first: String::new(),
            glow_start: None,
            replay: None,
            result_at: None,
            result_curve: true,
            synthetic: false,
        }
    }
}

// ---- forms ------------------------------------------------------------------------------------

#[derive(Clone)]
enum Slot {
    Field(Rc<VecModel<FieldData>>, usize),
    Seq(usize, bool),
}

struct Forms {
    torque: Rc<VecModel<FieldData>>,
    controller_main: Rc<VecModel<FieldData>>,
    controller_slots: Rc<VecModel<FieldData>>,
    step_index: Rc<VecModel<FieldData>>,
    step_main: Rc<VecModel<FieldData>>,
    step_slots: Rc<VecModel<FieldData>>,
    program_index: Rc<VecModel<FieldData>>,
    program_main: Rc<VecModel<FieldData>>,
    program_slots: Rc<VecModel<FieldData>>,
    job_index: Rc<VecModel<FieldData>>,
    job_main: Rc<VecModel<FieldData>>,
    seqs_a: Rc<VecModel<SeqRow>>,
    seqs_b: Rc<VecModel<SeqRow>>,
}

impl Forms {
    fn new() -> Forms {
        let m = || Rc::new(VecModel::<FieldData>::default());
        Forms {
            torque: m(),
            controller_main: m(),
            controller_slots: m(),
            step_index: m(),
            step_main: m(),
            step_slots: m(),
            program_index: m(),
            program_main: m(),
            program_slots: m(),
            job_index: m(),
            job_main: m(),
            seqs_a: Rc::new(VecModel::default()),
            seqs_b: Rc::new(VecModel::default()),
        }
    }
}

const TORQUE_KEYS: [&str; 3] = ["Set Torque", "HI Torque", "LO Torque"];

// ---- the window state -------------------------------------------------------------------------

struct Gui {
    ui: slint::Weak<AppWindow>,
    inbox: Sender<Inbox>,
    st: Map<String, Value>,
    ready: bool,
    shown: bool,
    closing: bool,
    // forms: field order per form, drafts by "form/label", where each draft is shown
    order: Vec<(String, Vec<String>)>,
    drafts: HashMap<String, String>,
    slots: HashMap<String, Slot>,
    forms: Forms,
    units: HashMap<String, (f64, f64, usize)>,
    last_unit: String,
    connection: Map<String, Value>,
    preferences: Map<String, Value>,
    pending_prefs: Option<Map<String, Value>>,
    prefs_saved: bool,
    system_dark: bool,
    motion: bool,
    // results
    rows: Rc<VecModel<RowData>>,
    failed: Rc<VecModel<RowData>>,
    fail_only: bool,
    fails: usize,
    recent: Rc<VecModel<RowData>>,
    last: Option<RowData>,
    pulse: i32,
    // console
    lines: Rc<VecModel<LineData>>,
    headers: Rc<VecModel<Count>>,
    // live
    curve: Vec<(f64, f64)>,
    running: bool,
    run_torque: Option<f64>,
    driver: Driver,
    chart_size: (f64, f64),
    reveal: f64,
    reveal_start: Option<Instant>,
    /// how long the trace takes to draw itself, ms
    reveal_ms: f64,
    chart_first: String,
    /// which tightening the curve belongs to (the service's curve number)
    curve_key: String,
    chart_key: String,
    /// the trace is modelled from the result (no curve from the controller over LAN)
    modeled: bool,
    modeled_n: u64,
    /// the signal list last pushed to the window (only a change rebuilds it)
    io_events_n: usize,
    io_events_top: Option<String>,
    animator: slint::Timer,
    // toasts
    toasts: Rc<VecModel<ToastData>>,
    toast_id: i32,
    // pages and sign-in
    page: String,
    pending_page: Option<String>,
    /// wrong passwords typed in the open sign-in dialog
    signin_fails: i32,
    confirm_id: u64,
    // a scanner typing while no text box has the keyboard
    scan_buffer: String,
    scan_last: Instant,
    scan_timer: slint::Timer,
    parent: Option<Parent>,
}

impl Gui {
    fn ui(&self) -> AppWindow {
        self.ui.upgrade().expect("window")
    }

    fn send(&self, request: Value) {
        let _ = self.inbox.send(Inbox::Request(request));
    }

    fn st(&self, key: &str, fallback: &str) -> String {
        let v = self.st.get(key).map(text).unwrap_or_default();
        if v.is_empty() { fallback.to_string() } else { v }
    }

    /// "value  ·  detail" metrics from the service.
    fn metric(&self, key: &str) -> (String, String) {
        let raw = self.st(key, "");
        match raw.find("  ·  ") {
            Some(i) => {
                let v = &raw[..i];
                (if v.is_empty() { "—".into() } else { v.to_string() }, raw[i + "  ·  ".len()..].to_string())
            }
            None => (if raw.is_empty() { "—".into() } else { raw }, String::new()),
        }
    }

    fn role(&self) -> String {
        self.st("role", "")
    }

    fn link(&self) -> (String, String) {
        match self.st.get("link") {
            Some(Value::Object(o)) => (
                o.get("status").map(text).unwrap_or_else(|| "searching".into()),
                o.get("text").map(text).unwrap_or_else(|| "Starting…".into()),
            ),
            _ => ("searching".into(), "Starting…".into()),
        }
    }

    // ---- service events ---------------------------------------------------------------------
    fn handle(&mut self, e: Value) {
        let Value::Object(e) = e else { return };
        let event = e.get("event").and_then(Value::as_str).unwrap_or("").to_string();
        match event.as_str() {
            "init" => self.init(&e),
            "state" => {
                if let Some(Value::Object(values)) = e.get("values") {
                    self.apply_state(values);
                }
            }
            "snapshot" => {
                if let Some(Value::Object(values)) = e.get("values") {
                    self.apply_state(values);
                }
                self.clear_rows();
                if let Some(Value::Array(results)) = e.get("results") {
                    for r in results {
                        if let Value::Array(cells) = r {
                            self.add_result(cells, false);
                        }
                    }
                }
                self.set_curve(e.get("points").or_else(|| e.get("curve")), e.get("curve_id"), false);
                if let Some(Value::Object(h)) = e.get("headers") {
                    self.set_headers(h);
                }
            }
            "result" => {
                if let Some(Value::Array(cells)) = e.get("row") {
                    let cells = cells.clone();
                    self.add_result(&cells, true);
                }
            }
            "clear_results" => {
                self.clear_rows();
                self.last = None;
            }
            "curve" => self.set_curve(e.get("points"), e.get("id"), true),
            "frames" => {
                if let Some(Value::Array(lines)) = e.get("lines") {
                    for l in lines {
                        let line = text(l);
                        let tone = if line.contains("TX [") {
                            "tx"
                        } else if line.contains("<TRUNCATED") {
                            "warn"
                        } else if line.contains("  RX {") {
                            "rx"
                        } else {
                            "info"
                        };
                        self.lines.push(LineData { text: ss(&line), tone: ss(tone) });
                    }
                    let extra = self.lines.row_count().saturating_sub(MAX_LINES);
                    if extra > 0 {
                        let keep: Vec<LineData> = self.lines.iter().skip(extra).collect();
                        self.lines.set_vec(keep);
                    }
                }
                if let Some(Value::Object(h)) = e.get("headers") {
                    self.set_headers(h);
                }
            }
            "confirm" => {
                let ui = self.ui();
                let store = ui.global::<Store>();
                self.confirm_id = e.get("id").and_then(Value::as_u64).unwrap_or(0);
                store.set_confirm_title(ss(&e.get("title").map(text).unwrap_or_default()));
                store.set_confirm_text(ss(&e.get("text").map(text).unwrap_or_default()));
                store.set_confirm_open(true);
            }
            "notice" => {
                let title = e.get("title").map(text).unwrap_or_default();
                let body = e.get("text").map(text).unwrap_or_default();
                if title == "Sign-in failed" || body == "Invalid role or password." {
                    let ui = self.ui();
                    let store = ui.global::<Store>();
                    if store.get_signin_open() {
                        // the dialog stays: the error shows in it, the page or action still waits
                        self.signin_fails += 1;
                        store.set_signin_error(ss("Wrong password. Try again."));
                        store.set_signin_fails(self.signin_fails);
                        return;
                    }
                    self.pending_page = None;
                }
                if title == "Preferences saved" {
                    if let Some(p) = self.pending_prefs.take() {
                        for (k, v) in p {
                            self.preferences.insert(k, v);
                        }
                        self.prefs_saved = true;
                        let prefs = self.preferences.clone();
                        self.apply_appearance(&prefs);
                        self.push_prefs();
                    }
                }
                let level = e.get("level").map(text).filter(|l| !l.is_empty()).unwrap_or_else(|| "info".into());
                self.toast(&title, &body, &level);
            }
            "ports" => {
                let ports: Vec<SharedString> = match e.get("ports") {
                    Some(Value::Array(a)) => a.iter().map(|p| ss(&text(p))).collect(),
                    _ => Vec::new(),
                };
                self.ui().global::<Store>().set_ports(ModelRc::new(VecModel::from(ports)));
            }
            "fatal" => {
                self.ui().global::<Store>().set_fatal(true);
                let title = e.get("title").map(text).unwrap_or_default();
                let body = e.get("text").map(text).unwrap_or_default();
                self.toast(&title, &body, "error");
            }
            _ => {}
        }
    }

    fn init(&mut self, e: &Map<String, Value>) {
        if let Some(Value::Object(units)) = e.get("units") {
            for (name, u) in units {
                let f = |k: &str| u.get(k).and_then(Value::as_f64).unwrap_or(1.0);
                let decimals = u.get("decimals").and_then(Value::as_u64).unwrap_or(2) as usize;
                self.units.insert(name.clone(), (f("to_wire"), f("from_wire"), decimals));
            }
        }
        if let Some(Value::Object(c)) = e.get("connection") {
            self.connection = c.clone();
        }
        if let Some(Value::Object(p)) = e.get("preferences") {
            self.preferences = p.clone();
        }
        if let Some(Value::Object(forms)) = e.get("forms") {
            self.build_forms(forms);
        }
        let ui = self.ui();
        let store = ui.global::<Store>();
        store.set_version(ss(&e.get("version").map(text).unwrap_or_default()));
        store.set_fatal(false);
        store.set_ready(true);
        let c = &self.connection;
        store.set_conn_mode(ss(if config::text(c, "conn_mode") == service::LAN { "lan" } else { "serial" }));
        store.set_conn_port(ss(&config::text(c, "conn_port")));
        let baud = config::text(c, "conn_baud");
        store.set_conn_baud(ss(if baud.is_empty() { "115200" } else { &baud }));
        store.set_conn_host(ss(&config::text(c, "conn_host")));
        store.set_conn_tcpport(ss(&config::text(c, "conn_tcpport")));
        store.set_conn_auto(config::flag(c, "auto_connect", true));
        let prefs = self.preferences.clone();
        self.apply_appearance(&prefs);
        self.push_prefs();
        self.ready = true;
        self.show_window();
    }

    fn build_forms(&mut self, forms: &Map<String, Value>) {
        self.order.clear();
        self.slots.clear();
        let f = &self.forms;
        let mut seqs_a = Vec::new();
        let mut seqs_b = Vec::new();
        let mut lists: HashMap<&'static str, Vec<FieldData>> = HashMap::new();
        let mut targets: Vec<(String, &'static str, usize)> = Vec::new();
        let mut seq_targets: Vec<(String, usize, bool)> = Vec::new();
        for (form, fields) in forms {
            let Value::Array(fields) = fields else { continue };
            let mut labels = Vec::new();
            for field in fields {
                let label = field.get("label").map(text).unwrap_or_default();
                let key = format!("{}/{}", form, label);
                let value = self.st.get(&key).map(text).unwrap_or_else(|| field.get("value").map(text).unwrap_or_default());
                self.drafts.insert(key.clone(), value.clone());
                labels.push(label.clone());
                // job sequence pairs
                if form == "job" && label.starts_with("Seq ") {
                    let n: usize = label[4..6].parse().unwrap_or(1);
                    let program = label.ends_with("Program");
                    let list = if n <= 25 { &mut seqs_a } else { &mut seqs_b };
                    let i = (n - 1) % 25;
                    while list.len() <= i {
                        list.push(SeqRow { n: ss(&format!("{:02}", if n <= 25 { list.len() + 1 } else { list.len() + 26 })),
                                           program: ss("0"), repeat: ss("0") });
                    }
                    if program {
                        list[i].program = ss(&value);
                    } else {
                        list[i].repeat = ss(&value);
                    }
                    seq_targets.push((key, n - 1, program));
                    continue;
                }
                let choices: Vec<SharedString> = match field.get("choices") {
                    Some(Value::Array(c)) => c.iter().map(|x| ss(&text(x))).collect(),
                    _ => Vec::new(),
                };
                let (bucket, title, suffix): (&'static str, String, String) = match form.as_str() {
                    "torque" => {
                        let title = match label.as_str() {
                            "Unit" => "Torque unit".to_string(),
                            "Set Torque" => "Set torque".to_string(),
                            "HI Torque" => "HI torque".to_string(),
                            "LO Torque" => "LO torque".to_string(),
                            "Screws" => "Screw count".to_string(),
                            other => other.to_string(),
                        };
                        let suffix = match label.as_str() {
                            "RPM" => "rpm".to_string(),
                            "Screws" => "screws".to_string(),
                            _ => String::new(),
                        };
                        ("torque", title, suffix)
                    }
                    "controller" if label.starts_with("Slot ") => ("controller_slots", label.clone(), String::new()),
                    "controller" => ("controller_main", label.clone(), String::new()),
                    "step" | "program" => {
                        let step = form == "step";
                        if label == "Read index" {
                            (if step { "step_index" } else { "program_index" },
                             if step { "Step number".into() } else { "Program number".into() }, String::new())
                        } else if label.starts_with("Slot ") {
                            (if step { "step_slots" } else { "program_slots" }, label.clone(), String::new())
                        } else {
                            (if step { "step_main" } else { "program_main" }, label.clone(), String::new())
                        }
                    }
                    "job" if label == "Job number" => ("job_index", label.clone(), String::new()),
                    "job" => ("job_main", label.clone(), String::new()),
                    _ => continue,
                };
                let list = lists.entry(bucket).or_default();
                targets.push((key, bucket, list.len()));
                list.push(FieldData {
                    form: ss(form),
                    label: ss(&label),
                    title: ss(&title),
                    value: ss(&value),
                    choices: ModelRc::new(VecModel::from(choices)),
                    suffix: ss(&suffix),
                });
            }
            self.order.push((form.clone(), labels));
        }
        let model = |name: &str| -> Rc<VecModel<FieldData>> {
            match name {
                "torque" => f.torque.clone(),
                "controller_main" => f.controller_main.clone(),
                "controller_slots" => f.controller_slots.clone(),
                "step_index" => f.step_index.clone(),
                "step_main" => f.step_main.clone(),
                "step_slots" => f.step_slots.clone(),
                "program_index" => f.program_index.clone(),
                "program_main" => f.program_main.clone(),
                "program_slots" => f.program_slots.clone(),
                "job_index" => f.job_index.clone(),
                _ => f.job_main.clone(),
            }
        };
        for name in ["torque", "controller_main", "controller_slots", "step_index", "step_main", "step_slots",
                     "program_index", "program_main", "program_slots", "job_index", "job_main"] {
            model(name).set_vec(lists.remove(name).unwrap_or_default());
        }
        for (key, bucket, i) in targets {
            self.slots.insert(key, Slot::Field(model(bucket), i));
        }
        for (key, i, program) in seq_targets {
            self.slots.insert(key, Slot::Seq(i, program));
        }
        f.seqs_a.set_vec(seqs_a);
        f.seqs_b.set_vec(seqs_b);
        self.last_unit = self.drafts.get("torque/Unit").cloned().unwrap_or_else(|| "kgf.cm".into());
        self.torque_suffix();
    }

    /// Show a draft in its field (the service read the controller, or a profile was loaded).
    fn put_draft(&mut self, key: &str, value: &str) {
        self.drafts.insert(key.to_string(), value.to_string());
        match self.slots.get(key).cloned() {
            Some(Slot::Field(model, i)) => {
                if let Some(mut row) = model.row_data(i) {
                    if row.value.as_str() != value {
                        row.value = ss(value);
                        model.set_row_data(i, row);
                    }
                }
            }
            Some(Slot::Seq(i, program)) => {
                let model = if i < 25 { &self.forms.seqs_a } else { &self.forms.seqs_b };
                if let Some(mut row) = model.row_data(i % 25) {
                    if program {
                        row.program = ss(value);
                    } else {
                        row.repeat = ss(value);
                    }
                    model.set_row_data(i % 25, row);
                }
            }
            None => {}
        }
    }

    fn torque_suffix(&mut self) {
        let unit = self.drafts.get("torque/Unit").cloned().unwrap_or_default();
        let model = self.forms.torque.clone();
        for i in 0..model.row_count() {
            if let Some(mut row) = model.row_data(i) {
                if TORQUE_KEYS.contains(&row.label.as_str()) && row.suffix.as_str() != unit {
                    row.suffix = ss(&unit);
                    model.set_row_data(i, row);
                }
            }
        }
    }

    fn values(&self, form: &str) -> Map<String, Value> {
        let mut out = Map::new();
        if let Some((_, labels)) = self.order.iter().find(|(f, _)| f == form) {
            for label in labels {
                let v = self.drafts.get(&format!("{}/{}", form, label)).cloned().unwrap_or_default();
                out.insert(label.clone(), Value::String(v));
            }
        }
        out
    }

    fn field_edited(&mut self, form: &str, label: &str, value: &str) {
        let key = format!("{}/{}", form, label);
        self.drafts.insert(key, value.to_string());
        if form == "torque" && label == "Unit" {
            // same torque, other unit: convert the typed numbers like the controller's own software
            let from = std::mem::replace(&mut self.last_unit, value.to_string());
            self.convert_torque(&from, value);
            self.torque_suffix();
        }
    }

    fn convert_torque(&mut self, from: &str, to: &str) {
        let (Some(a), Some(b)) = (self.units.get(from).copied(), self.units.get(to).copied()) else { return };
        if from == to {
            return;
        }
        for label in TORQUE_KEYS {
            let key = format!("torque/{}", label);
            if let Some(v) = self.drafts.get(&key).and_then(|v| parse_float(v)) {
                let converted = format!("{:.*}", b.2, v * a.0 * b.1);
                self.put_draft(&key, &converted);
            }
        }
    }

    fn apply_state(&mut self, values: &Map<String, Value>) {
        let mut role_changed = false;
        for (key, value) in values {
            self.st.insert(key.clone(), value.clone());
            if self.drafts.contains_key(key) {
                self.put_draft(key, &text(value));
            }
            match key.as_str() {
                "torque/Unit" => {
                    // the service loaded the step: follow its unit without converting
                    self.last_unit = text(value);
                    self.torque_suffix();
                }
                "theme" => {
                    let theme = text(value);
                    let mut p = Map::new();
                    p.insert("theme".into(), Value::String(theme));
                    self.apply_appearance(&p);
                }
                "role" => role_changed = true,
                _ => {}
            }
        }
        if role_changed && !self.role().is_empty() {
            // a right password: the dialog closes
            let ui = self.ui();
            let store = ui.global::<Store>();
            if store.get_signin_open() {
                store.set_signin_open(false);
                store.set_signin_error(ss(""));
            }
        }
        if role_changed && self.role().is_empty() {
            // signed out: a write waiting for Send and the password dialog belong to the old role
            let ui = self.ui();
            let store = ui.global::<Store>();
            store.set_confirm_open(false);
            store.set_pw_open(false);
        }
        if role_changed {
            // after a sign-in, open the page that asked for it
            if let Some(pending) = self.pending_page.clone() {
                if !self.role().is_empty() && self.allowed(&pending) {
                    self.pending_page = None;
                    self.set_page(&pending);
                }
            }
            if !self.allowed(&self.page.clone()) {
                self.set_page("dashboard");
            }
        }
    }

    // ---- results ------------------------------------------------------------------------------
    fn clear_rows(&mut self) {
        self.rows.set_vec(Vec::new());
        self.failed.set_vec(Vec::new());
        self.recent.set_vec(Vec::new());
        self.fails = 0;
    }

    fn add_result(&mut self, cells: &[Value], live: bool) {
        let row = to_row(cells);
        if self.rows.row_count() >= MAX_ROWS {
            if let Some(old) = self.rows.row_data(0) {
                if old.kind == "fail" {
                    self.fails = self.fails.saturating_sub(1);
                    if self.failed.row_count() > 0 {
                        self.failed.remove(0);
                    }
                }
            }
            self.rows.remove(0);
        }
        if row.kind == "fail" {
            self.fails += 1;
            self.failed.push(row.clone());
        }
        self.rows.push(row.clone());
        self.recent.insert(0, row.clone());
        if self.recent.row_count() > RECENT {
            self.recent.remove(RECENT);
        }
        self.last = Some(row);
        if live {
            self.pulse += 1;
            self.result_arrived();
        }
    }

    fn set_headers(&mut self, h: &Map<String, Value>) {
        let counts: Vec<Count> = h.iter().map(|(k, v)| Count { name: ss(k), n: v.as_i64().unwrap_or(0) as i32 }).collect();
        self.headers.set_vec(counts);
    }

    // ---- toasts ---------------------------------------------------------------------------------
    fn toast(&mut self, title: &str, body: &str, level: &str) {
        // the same message twice in a row is shown once
        let n = self.toasts.row_count();
        if n > 0 {
            if let Some(top) = self.toasts.row_data(n - 1) {
                if top.title == title && top.text == body && top.level == level {
                    return;
                }
            }
        }
        while self.toasts.row_count() >= 4 {
            self.toasts.remove(0);
        }
        self.toast_id += 1;
        let id = self.toast_id;
        self.toasts.push(ToastData { id, title: ss(title), text: ss(body), level: ss(level) });
        let ms = match level {
            "error" => 12000,
            "warning" => 8000,
            _ => 4500,
        };
        slint::Timer::single_shot(Duration::from_millis(ms), move || with_gui(move |g| g.dismiss(id)));
    }

    fn dismiss(&mut self, id: i32) {
        if let Some(i) = self.toasts.iter().position(|t| t.id == id) {
            self.toasts.remove(i);
        }
    }

    // ---- pages and access -----------------------------------------------------------------------
    fn need(page: &str) -> &'static str {
        match page {
            "log" | "torque" => "operator",
            "connection" | "engineering" | "console" | "preferences" => "engineer",
            _ => "",
        }
    }

    fn allowed(&self, page: &str) -> bool {
        let need = Self::need(page);
        let r = self.role();
        need.is_empty() || r == "engineer" || r == need
    }

    /// Live > Reset part: anyone may reset the part; only the usual question is asked
    fn ask_reset_part(&mut self) {
        self.ui().global::<Store>().set_ask_action(ss("reset-part"));
    }

    fn go(&mut self, page: &str) {
        if !self.ready && page != "dashboard" {
            return;
        }
        if !self.allowed(page) {
            self.pending_page = Some(page.to_string());
            let ui = self.ui();
            let store = ui.global::<Store>();
            store.set_signin_required(ss(Self::need(page)));
            store.set_signin_for(ss("This page"));
            store.set_signin_open(true);
            return;
        }
        self.set_page(page);
    }

    fn set_page(&mut self, page: &str) {
        if self.page == page {
            return;
        }
        if self.page == "preferences" && !self.prefs_saved {
            // appearance previews live; leaving without saving puts it back
            let prefs = self.preferences.clone();
            self.apply_appearance(&prefs);
        }
        if page == "preferences" {
            self.prefs_saved = false;
            self.push_prefs();
        }
        self.page = page.to_string();
        self.ui().global::<Store>().set_page(ss(page));
    }

    // ---- appearance -------------------------------------------------------------------------------
    fn flag_of(v: Option<&Value>, default: bool) -> bool {
        match v {
            None | Some(Value::Null) => default,
            Some(Value::Bool(b)) => *b,
            Some(other) => {
                let s = text(other).to_lowercase();
                if s.is_empty() { default } else { !["false", "0", "off", "no"].contains(&s.as_str()) }
            }
        }
    }

    fn apply_appearance(&mut self, prefs: &Map<String, Value>) {
        let ui = self.ui();
        let theme_g = ui.global::<Theme>();
        let store = ui.global::<Store>();
        let mut current = self.preferences.clone();
        for (k, v) in prefs {
            current.insert(k.clone(), v.clone());
        }
        let theme = config::text(&current, "theme");
        let theme = if theme.is_empty() { self.st("theme", "system") } else { theme };
        let theme = if prefs.contains_key("theme") { config::text(prefs, "theme") } else { theme };
        let dark = theme == "dark" || (theme != "light" && self.system_dark);
        theme_g.set_dark(dark);
        store.set_theme(ss(if theme.is_empty() { "system" } else { &theme }));
        self.title_bar(&theme);
        self.motion = Self::flag_of(current.get("ui_motion"), true);
        theme_g.set_motion(self.motion);
        let scale = config::text(&current, "ui_scale").trim_end_matches('%').parse::<f32>().ok()
            .filter(|s| (50.0..=250.0).contains(s)).map(|s| s / 100.0).unwrap_or(1.0);
        theme_g.set_scale(scale);
        let margin = config::text(&current, "ui_margin").parse::<f32>().ok().map(|m| m.clamp(0.0, 80.0)).unwrap_or(0.0);
        theme_g.set_edge(margin);
        self.chart_key.clear();
    }

    fn title_bar(&self, theme: &str) {
        use slint::winit_030::{winit, WinitWindowAccessor};
        let t = match theme {
            "dark" => Some(winit::window::Theme::Dark),
            "light" => Some(winit::window::Theme::Light),
            _ => None,
        };
        let ui = self.ui();
        ui.window().with_winit_window(|w| w.set_theme(t));
    }

    fn push_prefs(&self) {
        let p = &self.preferences;
        let scale = config::text(p, "ui_scale");
        let ui = self.ui();
        let store = ui.global::<Store>();
        let theme = config::text(p, "theme");
        store.set_prefs(Prefs {
            barcode_len: ss(&config::text(p, "barcode_len")),
            barcode_prefix: ss(&config::text(p, "barcode_prefix")),
            barcode_enforce: Self::flag_of(p.get("barcode_enforce"), true),
            barcode_upper: Self::flag_of(p.get("barcode_upper"), true),
            barcode_required: Self::flag_of(p.get("barcode_required"), true),
            scan_reset_screws: Self::flag_of(p.get("scan_reset_screws"), true),
            xml_dir: ss(&config::text(p, "xml_dir")),
            xml_enabled: Self::flag_of(p.get("xml_enabled"), true),
            xml_unassigned: Self::flag_of(p.get("xml_unassigned"), true),
            xml_hide_ng: Self::flag_of(p.get("xml_hide_ng"), true),
            csv_autosave: Self::flag_of(self.st.get("csv_autosave").or(p.get("csv_autosave")), true),
            theme: ss(if theme.is_empty() { "system" } else { &theme }),
            motion: Self::flag_of(p.get("ui_motion"), true),
            scale: ss(&scale),
            margin: config::text(p, "ui_margin").parse::<i32>().unwrap_or(0),
        });
    }

    fn scale_value(label: &str) -> String {
        let l = label.trim().trim_end_matches('%').trim().to_lowercase();
        if l.is_empty() || l == "auto" { "auto".into() } else { l }
    }

    fn save_prefs(&mut self, p: Prefs) {
        let len = p.barcode_len.trim().to_string();
        let len = if len.is_empty() { "0".to_string() } else { len };
        if !len.chars().all(|c| c.is_ascii_digit()) {
            self.toast("Check the barcode length", "Enter a whole number, or 0 for any length.", "error");
            return;
        }
        let values = json!({
            "barcode_len": len, "barcode_prefix": p.barcode_prefix.trim(), "barcode_enforce": p.barcode_enforce,
            "barcode_upper": p.barcode_upper, "barcode_required": p.barcode_required, "scan_reset_screws": p.scan_reset_screws, "xml_dir": p.xml_dir.trim(), "xml_enabled": p.xml_enabled,
            "xml_unassigned": p.xml_unassigned, "xml_hide_ng": p.xml_hide_ng, "csv_autosave": p.csv_autosave, "theme": p.theme.as_str(),
            "ui_motion": p.motion, "ui_scale": Self::scale_value(&p.scale), "ui_margin": p.margin.to_string(),
        });
        self.prefs_saved = true;
        self.pending_prefs = values.as_object().cloned();
        self.send(json!({"action": "preferences", "values": values}));
    }

    // ---- dialogs on their own threads ----------------------------------------------------------------
    fn dialog(&self, work: impl FnOnce(Option<Parent>) -> Box<dyn FnOnce(&mut Gui) + Send> + Send + 'static) {
        let parent = self.parent;
        thread::spawn(move || {
            let done = work(parent);
            let _ = slint::invoke_from_event_loop(move || with_gui(move |g| done(g)));
        });
    }

    fn file_dialog(parent: Option<Parent>) -> rfd::FileDialog {
        let d = rfd::FileDialog::new();
        match parent {
            Some(p) => d.set_parent(&p),
            None => d,
        }
    }

    fn export(&mut self, ext: &str) {
        let action = format!("export_{}", ext);
        if self.rows.row_count() == 0 {
            self.send(json!({"action": action, "path": ""}));
            return;
        }
        let name = format!("SmartScrewDriver-{}", chrono::Local::now().format("%Y%m%d-%H%M%S"));
        let ext = ext.to_string();
        self.dialog(move |parent| {
            let path = Self::file_dialog(parent)
                .add_filter(format!("{} file", ext.to_uppercase()), &[ext.as_str()])
                .set_file_name(format!("{}.{}", name, ext))
                .save_file();
            Box::new(move |g: &mut Gui| {
                if let Some(path) = path {
                    g.send(json!({"action": action, "path": path.to_string_lossy()}));
                }
            })
        });
    }

    fn save_profile(&mut self, form: &str, title: &str) {
        let mut data = self.values(form);
        if let Some(unit) = data.remove("Unit") {
            data.insert("Torque Unit".into(), unit); // 1.x profiles use this key
        }
        data.remove("Read index");
        let name = title.split_whitespace().collect::<Vec<_>>().join("-");
        self.dialog(move |parent| {
            let path = Self::file_dialog(parent).add_filter("JSON file", &["json"])
                .set_file_name(format!("{}.json", name)).save_file();
            let result = path.map(|path| {
                let body = serde_json::to_string_pretty(&Value::Object(data)).unwrap_or_default();
                std::fs::write(&path, body).map(|_| path.to_string_lossy().into_owned())
                    .map_err(|e| crate::engine::reason(&e))
            });
            Box::new(move |g: &mut Gui| match result {
                Some(Ok(path)) => g.toast("Profile saved", &path, "success"),
                Some(Err(e)) => g.toast("Profile not saved", &e, "error"),
                None => {}
            })
        });
    }

    fn load_profile(&mut self, form: &str) {
        let form = form.to_string();
        self.dialog(move |parent| {
            let path = Self::file_dialog(parent).add_filter("JSON file", &["json"]).pick_file();
            let result = path.map(|path| {
                let shown = path.to_string_lossy().into_owned();
                std::fs::read_to_string(&path).map_err(|e| crate::engine::reason(&e)).and_then(|t| {
                    match serde_json::from_str::<Value>(t.trim_start_matches('\u{feff}')) {
                        Ok(Value::Object(values)) => Ok((shown, values)),
                        Ok(_) => Err("The profile is not a JSON object.".to_string()),
                        Err(e) => Err(e.to_string()),
                    }
                })
            });
            Box::new(move |g: &mut Gui| match result {
                Some(Ok((path, values))) => g.apply_profile(&form, &path, values),
                Some(Err(e)) => g.toast("Profile could not be opened", &e, "error"),
                None => {}
            })
        });
    }

    fn apply_profile(&mut self, form: &str, path: &str, data: Map<String, Value>) {
        let labels: Vec<String> = self.order.iter().find(|(f, _)| f == form).map(|(_, l)| l.clone()).unwrap_or_default();
        let mut entries: Vec<(String, Value)> = data.into_iter().collect();
        // the unit first, so the torque numbers that follow are read in it
        entries.sort_by_key(|(k, _)| !k.contains("Unit"));
        let mut applied = 0;
        for (k, v) in entries {
            let label = if k == "Torque Unit" && labels.iter().any(|l| l == "Unit") { "Unit".to_string() } else { k };
            if labels.contains(&label) && label != "Read index" {
                let value = if v.is_null() { String::new() } else { text(&v) };
                self.put_draft(&format!("{}/{}", form, label), &value);
                if form == "torque" && label == "Unit" {
                    self.last_unit = value;
                    self.torque_suffix();
                }
                applied += 1;
            }
        }
        if applied > 0 {
            self.toast("Profile loaded", &format!("{} · {} values. Press Write to send them.", path, applied), "success");
        } else {
            self.toast("Nothing loaded", "The file has no values for this form.", "warning");
        }
    }

    fn pick_folder(&mut self, start: &str) {
        let start = start.trim().to_string();
        self.dialog(move |parent| {
            let mut d = Self::file_dialog(parent);
            if !start.is_empty() {
                d = d.set_directory(&start);
            }
            let path = d.pick_folder();
            Box::new(move |g: &mut Gui| {
                if let Some(path) = path {
                    let ui = g.ui();
                    let store = ui.global::<Store>();
                    store.set_picked_folder(ss(&path.to_string_lossy()));
                    store.set_picked_version(store.get_picked_version() + 1);
                }
            })
        });
    }

    // ---- scanner typing anywhere --------------------------------------------------------------------
    fn global_key(&mut self, key: &str) -> bool {
        let enter = key == "\n" || key == "\r" || key == "\t";
        if enter && !self.scan_buffer.is_empty() {
            self.flush_scan();
            return true;
        }
        let mut chars = key.chars();
        let (Some(c), None) = (chars.next(), chars.next()) else { return false };
        if c.is_control() || ('\u{f700}'..='\u{f8ff}').contains(&c) {
            return false;
        }
        let now = Instant::now();
        if now.duration_since(self.scan_last) >= Duration::from_millis(1000) {
            self.scan_buffer.clear();
        }
        self.scan_buffer.push(c);
        self.scan_last = now;
        self.scan_timer.start(slint::TimerMode::SingleShot, Duration::from_millis(150),
                              || with_gui(|g| g.flush_scan()));
        true
    }

    fn flush_scan(&mut self) {
        self.scan_timer.stop();
        let code = self.scan_buffer.trim().to_string();
        self.scan_buffer.clear();
        // a stray key press (or two) while no text box has the keyboard is not a scan
        if code.chars().count() >= MIN_SCAN {
            self.send(json!({"action": "scan", "code": code}));
        }
    }

    // ---- window -------------------------------------------------------------------------------------
    fn show_window(&mut self) {
        if self.shown {
            return;
        }
        self.shown = true;
        let ui = self.ui();
        let _ = ui.show();
        self.parent = parent_of(&ui);
        if let Some(p) = self.parent {
            set_window_icon(p.0);
        }
        // fit the design size into the screen; a small or overscanned panel opens maximized
        use slint::winit_030::WinitWindowAccessor;
        let fit = ui.window().with_winit_window(|w| {
            let m = w.current_monitor()?;
            let scale = m.scale_factor();
            let size = m.size().to_logical::<f64>(scale);
            Some((size.width, size.height, m.position(), m.size(), scale))
        }).flatten();
        if let Some((lw, lh, pos, phys, scale)) = fit {
            if lw < DESIGN.0 as f64 + 40.0 || lh < DESIGN.1 as f64 + 80.0 {
                ui.window().set_maximized(true);
            } else {
                ui.window().set_size(slint::LogicalSize::new(DESIGN.0, DESIGN.1));
                let ow = (DESIGN.0 as f64 * scale) as i32;
                let oh = (DESIGN.1 as f64 * scale) as i32;
                let x = pos.x + (phys.width as i32 - ow) / 2;
                let y = pos.y + (phys.height as i32 - oh) / 2 - (20.0 * scale) as i32;
                ui.window().set_position(slint::PhysicalPosition::new(x, y.max(pos.y)));
            }
        }
        let theme = ui.global::<Store>().get_theme().to_string();
        self.title_bar(&theme);
    }

    // ---- live view ------------------------------------------------------------------------------------
    /// `live`: samples streaming from the controller now (a snapshot after a reconnect is not).
    /// `id`: the service's number for this curve; a new number is a new tightening.
    fn set_curve(&mut self, points: Option<&Value>, id: Option<&Value>, live: bool) {
        let mut curve = Vec::new();
        if let Some(Value::Array(a)) = points {
            for p in a {
                if let Value::Array(xy) = p {
                    let x = xy.first().and_then(Value::as_f64);
                    let y = xy.get(1).and_then(Value::as_f64);
                    if let (Some(x), Some(y)) = (x, y) {
                        curve.push((x, y));
                    }
                }
            }
        }
        self.curve = curve;
        self.modeled = false;
        // never the first point alone: a real controller starts every curve at the same point
        self.curve_key = if self.curve.is_empty() {
            String::new()
        } else {
            match id.and_then(Value::as_u64) {
                Some(n) => format!("#{}", n),
                None => self.curve.first().map(|(x, y)| format!("{},{}", x, y)).unwrap_or_default(),
            }
        };
        self.curve_changed(live);
    }

    fn curve_changed(&mut self, live: bool) {
        let key = self.curve_key.clone();
        let new = !key.is_empty() && key != self.driver.last_first;
        self.driver.last_first = key.clone();
        if new && live {
            let late = !self.driver.result_curve
                && self.driver.result_at.map_or(false, |t| t.elapsed() < LATE_CURVE);
            if late {
                // the curve of the result that just came (this controller sends it afterwards):
                // draw it, and the tool, if it is still turning, plays it instead of a guess
                self.driver.result_curve = true;
                self.driver.synthetic = false;
                self.chart_first = key;
                let left = self.driver.replay
                    .map(|(t0, dur)| (dur - t0.elapsed().as_secs_f64()).max(0.0)).unwrap_or(0.0);
                self.sweep_chart(left.max(PLAY_MIN) * 1000.0);
                return;
            }
            // a new tightening: the tool started
            self.start_run();
        }
        if self.driver.phase == Phase::Run && self.driver.replay.is_none() {
            self.follow_curve();
        }
        if key != self.chart_first {
            self.chart_first = key;
            if self.driver.phase == Phase::Run && self.driver.replay.is_none() {
                // a live curve grows sample by sample
                self.reveal = 1.0;
                self.reveal_start = None;
            } else if self.curve.len() > 2 {
                // a curve that arrives all at once draws itself with a short sweep
                self.sweep_chart(380.0);
            }
        } else if self.driver.phase == Phase::Run && self.driver.replay.is_none() {
            self.reveal = 1.0;
            self.reveal_start = None;
        }
        self.chart_key.clear();
    }

    fn sweep_chart(&mut self, ms: f64) {
        if self.motion {
            self.reveal = 0.0;
            self.reveal_ms = ms;
            self.reveal_start = Some(Instant::now());
            self.animate();
        } else {
            self.reveal = 1.0;
            self.reveal_start = None;
        }
        self.chart_key.clear();
    }

    /// The newest sample is what the tool is doing now.
    fn follow_curve(&mut self) {
        if let Some(&(t, tq)) = self.curve.last() {
            let d = &mut self.driver;
            d.shown = Some(tq);
            d.curve_t = d.curve_t.max(t);
            d.last_sample = Instant::now();
            self.run_torque = d.shown;
        }
    }

    fn result_arrived(&mut self) {
        let now = Instant::now();
        let had_run = self.driver.phase == Phase::Run && self.driver.replay.is_none();
        self.driver.result_at = Some(now);
        self.driver.result_curve = had_run && !self.curve.is_empty();
        if !self.motion {
            if !had_run {
                // no curve came (LAN/WiFi): still draw the trace modelled from the result
                self.model_from_result();
            }
            self.finish_run();
            return;
        }
        let span = self.curve.last().map(|p| p.0).unwrap_or(0.0);
        let wall = now.duration_since(self.driver.run_start).as_secs_f64();
        if had_run && self.curve.len() > 1 && span > 0.05 && wall < 0.5 * span {
            // the whole curve came in one burst with the result: the run lasted no time at all
            // here, so play the curve back quickly (the result itself is already on screen)
            let dur = span.clamp(PLAY_MIN, PLAY_MAX);
            self.play(now, dur, false);
            self.sweep_chart(dur * 1000.0);
            return;
        }
        if had_run {
            // the curve streamed while the tool turned: the tightening is over now
            self.finish_run();
            return;
        }
        // no curve before this result: over LAN (and WiFi) the KL-TCG sends no {DATA101} at all,
        // so the trace is modelled from the result (its torque over its fastening time) and the
        // tool plays it at once; a real curve that still follows is drawn and played instead
        let ftime = self.result_ftime();
        let dur = ftime.clamp(PLAY_MIN, PLAY_MAX);
        if self.model_from_result() {
            self.start_run();
            self.play(now, dur, false);
            self.sweep_chart(dur * 1000.0);
        } else {
            self.start_run();
            self.play(now, dur, true);
        }
    }

    /// The fastening time of the result just shown. Read from the result row itself: the "time"
    /// state value reaches the window only after the result event, so it is one screw behind.
    fn result_ftime(&self) -> f64 {
        self.last.as_ref().and_then(|r| parse_float(&r.ftime))
            .or_else(|| parse_float(&self.metric("time").0))
            .filter(|s| *s > 0.0)
            .unwrap_or(0.5)
    }

    /// Replace the trace with one modelled from the last result (no curve came with it). A
    /// result with no torque clears the trace, so the previous screw's curve and peak go.
    fn model_from_result(&mut self) -> bool {
        let final_tq = self.last.as_ref().and_then(|r| parse_float(&r.torque)).unwrap_or(0.0);
        self.modeled_n += 1;
        self.curve_key = format!("model#{}", self.modeled_n);
        self.chart_first = self.curve_key.clone();
        if final_tq > 0.0 {
            self.curve = modeled_curve(self.result_ftime(), final_tq);
            self.modeled = true;
            true
        } else {
            self.curve.clear();
            self.modeled = false;
            false
        }
    }

    /// Play a finished tightening on the tool over `dur` seconds: from its curve, or (synthetic)
    /// a climb to the result torque when there is no curve.
    fn play(&mut self, now: Instant, dur: f64, synthetic: bool) {
        let reference = self.last.as_ref().and_then(|r| parse_float(&r.torque)).filter(|v| *v > 0.0);
        let d = &mut self.driver;
        d.phase = Phase::Run;
        d.replay = Some((now, dur));
        d.synthetic = synthetic;
        d.run_start = now;
        d.last_frame = now;
        d.last_sample = now;
        d.curve_t = 0.0;
        d.expect_s = dur;
        d.progress = 0.0;
        d.shown = Some(0.0);
        d.rpm = 980;
        d.glow_start = None;
        if reference.is_some() {
            d.ref_torque = reference;
        }
        // the result panel shows the result at once; only the tool, marker and trace play
        self.running = false;
        self.run_torque = None;
        self.chart_key.clear();
        self.animate();
    }

    /// The curve's torque at time t (seconds), straight lines between samples.
    fn curve_at(&self, t: f64) -> f64 {
        let c = &self.curve;
        match c.iter().position(|p| p.0 >= t) {
            None => c.last().map(|p| p.1).unwrap_or(0.0),
            Some(0) => c[0].1 * if c[0].0 > 0.0 { (t / c[0].0).clamp(0.0, 1.0) } else { 1.0 },
            Some(i) => {
                let (a, b) = (c[i - 1], c[i]);
                let f = if b.0 > a.0 { (t - a.0) / (b.0 - a.0) } else { 1.0 };
                a.1 + (b.1 - a.1) * f
            }
        }
    }

    fn start_run(&mut self) {
        let expect = parse_float(&self.metric("time").0).filter(|s| *s > 0.0).unwrap_or(0.6).clamp(0.2, 5.0);
        let reference = self.last.as_ref().and_then(|r| parse_float(&r.torque)).filter(|v| *v > 0.0)
            .or_else(|| parse_float(&self.metric("setpoint").0).filter(|v| *v > 0.0));
        let now = Instant::now();
        let d = &mut self.driver;
        d.run_start = now;
        d.last_frame = now;
        d.last_sample = now;
        d.curve_t = 0.0;
        d.expect_s = expect;
        d.ref_torque = reference;
        d.phase = Phase::Run;
        d.replay = None;
        d.progress = 0.0;
        d.shown = Some(0.0);
        d.rpm = 980;
        d.glow_start = None;
        self.running = true;
        self.run_torque = Some(0.0);
        // the frame timer also ends a run whose result never comes, so it runs with motion off
        self.animate();
    }

    fn finish_run(&mut self) {
        let d = &mut self.driver;
        d.phase = Phase::Done;
        d.replay = None;
        d.progress = 1.0;
        d.rpm = 0;
        if let Some(v) = self.last.as_ref().and_then(|r| parse_float(&r.torque)) {
            d.shown = Some(v);
        }
        d.glow_start = if self.motion { Some(Instant::now()) } else { None };
        self.running = false;
        self.run_torque = None;
        if self.motion {
            self.animate();
        }
    }

    /// One animation frame: the screwdriver, its ring and the chart sweep.
    fn tick(&mut self) {
        let now = Instant::now();
        let mut busy = false;
        if let Some((t0, dur)) = self.driver.replay {
            let f = now.duration_since(t0).as_secs_f64() / dur;
            if f >= 1.0 {
                self.finish_run();
            } else {
                let v = if self.driver.synthetic || self.curve.is_empty() {
                    // no curve: an S-shaped climb to the result torque
                    let target = self.driver.ref_torque.unwrap_or(0.0);
                    target * f * f * (3.0 - 2.0 * f)
                } else {
                    let span = self.curve.last().map(|p| p.0).unwrap_or(0.0);
                    self.curve_at(f * span)
                };
                self.driver.shown = Some(v);
                self.driver.last_sample = now;
            }
        }
        if self.driver.phase == Phase::Run {
            busy = true;
            let motion = self.motion;
            let d = &mut self.driver;
            let dt = now.duration_since(d.last_frame).as_secs_f64();
            d.last_frame = now;
            // how deep the bit has gone: the controller's time if it is ahead, else ours
            let t = d.curve_t.max(now.duration_since(d.run_start).as_secs_f64());
            let goal = (t / d.expect_s).min(0.95);
            d.progress = (d.progress + (goal - d.progress) * (dt * 14.0).min(1.0)).max(d.progress);
            // slows as the live torque builds towards where it is heading
            let load = match (d.shown, d.ref_torque) {
                (Some(v), Some(r)) if r > 0.0 => (v / r).clamp(0.0, 1.0),
                _ => d.progress,
            };
            let speed = 1.0 - 0.75 * load * load;
            if motion {
                d.turn += dt * 9.0 * speed;
            }
            d.rpm = (980.0 * speed).round() as i32;
            if now.duration_since(d.last_sample) > RUN_STALL {
                // the samples stopped and the result never came: stop turning
                d.phase = Phase::Idle;
                d.rpm = 0;
                self.running = false;
                self.run_torque = None;
                busy = false;
            }
        }
        if let Some(t0) = self.driver.glow_start {
            if now.duration_since(t0) < Duration::from_millis(1400) {
                busy = true;
            }
        }
        if let Some(t0) = self.reveal_start {
            self.reveal = (now.duration_since(t0).as_secs_f64() * 1000.0 / self.reveal_ms).min(1.0);
            if self.reveal < 1.0 {
                busy = true;
            } else {
                self.reveal_start = None;
            }
            self.chart_key.clear();
        }
        self.refresh();
        if !busy {
            self.animator.stop();
        }
    }

    fn animate(&mut self) {
        if self.animator.running() {
            return;
        }
        self.animator.start(slint::TimerMode::Repeated, Duration::from_millis(33), || with_gui(|g| g.tick()));
    }

    fn push_driver(&self, store: &Store) {
        let d = &self.driver;
        let phase = match d.phase {
            Phase::Idle => "idle",
            Phase::Run => "run",
            Phase::Done => "done",
        };
        store.set_drv_phase(ss(phase));
        let kind = self.last.as_ref().map(|r| r.kind.to_string()).unwrap_or_else(|| "neutral".into());
        store.set_drv_kind(ss(&kind));
        let sink = if d.phase == Phase::Idle { 0.0 } else { 52.0 * ease_out_cubic(d.progress) };
        let lift = if d.phase == Phase::Idle { 30.0 } else { (30.0 * (1.0 - d.progress * 8.0)).max(0.0) };
        store.set_drv_sink(sink as f32);
        store.set_drv_lift(lift as f32);
        let mut knurl = String::new();
        for k in 0..7 {
            let x = (k as f64 * 7.0 + d.turn * 21.0) % 49.0;
            knurl.push_str(&format!("M{:.2} 0L{:.2} 38", x, x - 6.0));
        }
        store.set_drv_knurl(ss(&knurl));
        let mut threads = String::new();
        let shift = (d.turn * 10.5) % 7.0;
        for k in 0..16 {
            let y = -8.0 + k as f64 * 7.0 + shift;
            threads.push_str(&format!("M0 {:.2}L22 {:.2}", y, y + 5.0));
        }
        store.set_drv_threads(ss(&threads));
        if d.phase == Phase::Run {
            store.set_drv_arrow(ss(&arrow_dashes(-d.turn * 40.0)));
        }
        store.set_drv_value(ss(&d.shown.map(|v| format!("{:.3}", v)).unwrap_or_else(|| "—".into())));
        let chip = match d.phase {
            Phase::Run => format!("Tightening · {} rpm", d.rpm),
            Phase::Done => self.last.as_ref().map(|r| r.verdict.to_string()).unwrap_or_else(|| "Ready".into()),
            Phase::Idle => "Ready".into(),
        };
        store.set_drv_chip(ss(if chip.is_empty() { "Ready" } else { &chip }));
        let glow = d.glow_start.map(|t0| (t0.elapsed().as_secs_f64() / 1.4).min(1.0)).unwrap_or(-1.0);
        store.set_drv_glow(if d.phase == Phase::Done { glow as f32 } else { -1.0 });
    }

    /// The tolerance window, target, axes and curve, in the chart's own pixels.
    fn push_chart(&mut self, store: &Store, lo: Option<f64>, hi: Option<f64>, target: Option<f64>,
                  labels: (&str, &str, &str)) {
        let (w, h) = self.chart_size;
        let rem = self.ui().global::<Theme>().get_rem() as f64;
        let key = format!("{w}|{h}|{rem}|{lo:?}|{hi:?}|{target:?}|{}|{}|{}", self.curve.len(), self.reveal, self.chart_first);
        if key == self.chart_key {
            return;
        }
        self.chart_key = key;
        store.set_ch_empty(self.curve.is_empty());
        store.set_ch_modeled(self.modeled && !self.curve.is_empty());
        if w < 10.0 || h < 10.0 {
            return;
        }
        let font = rem;
        let points = &self.curve;
        let top_v = points.iter().map(|p| p.1).fold(0.0f64, f64::max);
        let highest = nice_max(0f64.max(hi.unwrap_or(0.0)).max(target.unwrap_or(0.0)).max(top_v));
        let s = grid_step(highest);
        let max_t = ((highest - 1e-9) / s).ceil() * s;
        let max_x = points.iter().map(|p| p.0).fold(0.1f64, f64::max);
        let (left, right, top, bottom) = (font * 2.9, font * 1.5, font * 0.7, font * 1.7);
        let pw = (w - left - right).max(1.0);
        let ph = (h - top - bottom).max(1.0);
        let x = |t: f64| left + (t / max_x) * pw;
        let y = |v: f64| top + ph - (v / max_t) * ph;
        let mut labels_out: Vec<ChartLabel> = Vec::new();
        let mut label = |lx: f64, ly: f64, t: String, ha: i32, va: i32, tone: &str| {
            labels_out.push(ChartLabel { x: lx as f32, y: ly as f32, text: ss(&t), halign: ha, valign: va, tone: ss(tone) });
        };
        let y_step = grid_step(max_t);
        let y_dec = if y_step >= 1.0 { 0 } else if y_step >= 0.1 { 1 } else { 2 };
        let mut grid = String::new();
        let mut base = String::new();
        let mut v = 0.0;
        while v <= max_t + 1e-9 {
            let yy = y(v).round() + 0.5;
            if v == 0.0 {
                base.push_str(&format!("M{:.1} {:.1}L{:.1} {:.1}", left, yy, w - right, yy));
            } else {
                dashed_h(&mut grid, left, w - right, yy, 3.0, 4.0);
            }
            label(left - font * 0.45, yy, format!("{:.*}", y_dec, v), 2, 1, "");
            v += y_step;
        }
        store.set_ch_grid(ss(&grid));
        store.set_ch_base(ss(&base));
        let mut limits = String::new();
        match (lo, hi) {
            (Some(lo), Some(hi)) if hi > lo => {
                store.set_ch_window(true);
                store.set_ch_win_y(y(hi) as f32);
                store.set_ch_win_h((y(lo) - y(hi)) as f32);
                for v in [lo, hi] {
                    dashed_h(&mut limits, left, left + pw, y(v).round() + 0.5, 5.0, 4.0);
                }
                label(left + pw - 4.0, y(hi) - 3.0, format!("HI {}", labels.1), 2, 0, "ok");
                label(left + pw - 4.0, y(lo) + 3.0, format!("LO {}", labels.0), 2, 2, "ok");
            }
            _ => store.set_ch_window(false),
        }
        store.set_ch_limits(ss(&limits));
        let mut tline = String::new();
        if let Some(t) = target {
            dashed_h(&mut tline, left, left + pw, y(t).round() + 0.5, 6.0, 4.0);
            label(left + 6.0, y(t) - 3.0, format!("Target {}", labels.2), 0, 0, "target");
        }
        store.set_ch_target(ss(&tline));
        for i in 0..=4 {
            let t = max_x * i as f64 / 4.0;
            label(x(t), top + ph + font * 0.45, format!("{:.2}", t), 1, 2, "");
        }
        if points.is_empty() {
            store.set_ch_fill(ss(""));
            store.set_ch_curve(ss(""));
            store.set_ch_peak(false);
        } else {
            let shown = ((points.len() as f64 * self.reveal).ceil() as usize).max(2).min(points.len());
            let pts = &points[..shown];
            let mut fill = format!("M{:.1} {:.1}", x(pts[0].0), y(0.0));
            let mut line = String::new();
            for (i, (t, v)) in pts.iter().enumerate() {
                fill.push_str(&format!("L{:.1} {:.1}", x(*t), y(*v)));
                line.push_str(&format!("{}{:.1} {:.1}", if i == 0 { "M" } else { "L" }, x(*t), y(*v)));
            }
            fill.push_str(&format!("L{:.1} {:.1}Z", x(pts[pts.len() - 1].0), y(0.0)));
            store.set_ch_fill(ss(&fill));
            store.set_ch_curve(ss(&line));
            let mut peak = pts[0];
            for p in pts {
                if p.1 > peak.1 {
                    peak = *p;
                }
            }
            store.set_ch_peak(true);
            store.set_ch_peak_x(x(peak.0) as f32);
            store.set_ch_peak_y(y(peak.1) as f32);
        }
        store.set_ch_labels(ModelRc::new(VecModel::from(labels_out)));
    }

    /// Push everything the screens derive from the state.
    fn refresh(&mut self) {
        let Some(ui) = self.ui.upgrade() else { return };
        let store = ui.global::<Store>();
        // header
        let (status, link_text) = self.link();
        store.set_link_status(ss(&status));
        store.set_link_text(ss(&link_text));
        store.set_link_where(ss(link_text.strip_prefix("Connected · ").unwrap_or(&link_text)));
        store.set_online(status == "online");
        let jobseq = self.st("jobseq", "");
        let mut js = jobseq.split(" / ");
        let job = js.next().unwrap_or("");
        let seq = js.next().unwrap_or("");
        store.set_job(ss(if job.is_empty() { "—" } else { job }));
        store.set_seq(ss(if seq.is_empty() { "—" } else { seq }));
        store.set_program(ss(&self.st("program", "—")));
        store.set_device_id(ss(&self.st("device_id", "—")));
        store.set_role(ss(&self.role()));

        // live: result
        let setp = self.metric("setpoint");
        let target = parse_float(&setp.0);
        let find = |tag: &str| -> String {
            let d = &setp.1;
            d.find(tag).map(|i| {
                d[i + tag.len()..].chars().take_while(|c| c.is_ascii_digit() || *c == '.' || *c == '-').collect()
            }).unwrap_or_default()
        };
        let hi_text = find("HI ");
        let lo_text = find("LO ");
        let hi = parse_float(&hi_text);
        let lo = parse_float(&lo_text);
        let torque = self.metric("torque");
        // the marker rides up with the tool: live samples, or the played-back curve
        let replaying = self.driver.replay.is_some();
        let torque_value = if self.running {
            self.run_torque
        } else if replaying {
            self.driver.shown
        } else {
            parse_float(&torque.0)
        };
        store.set_mark_live(self.running || replaying);
        let torque_text = if self.running { format!("{:.3}", self.run_torque.unwrap_or(0.0)) } else { torque.0.clone() };
        let unit = if !torque.1.is_empty() {
            torque.1.clone()
        } else {
            setp.1.split("  ·  ").next().unwrap_or("").to_string()
        };
        let verdict = self.st("verdict", "");
        let kind = if self.running {
            "running".to_string()
        } else {
            self.last.as_ref().map(|r| r.kind.to_string()).unwrap_or_else(|| "neutral".into())
        };
        let badge = if self.running {
            "RUNNING".to_string()
        } else if !verdict.is_empty() {
            verdict_text(&verdict)
        } else if status == "online" {
            "READY".into()
        } else {
            "—".into()
        };
        store.set_badge(ss(&badge));
        store.set_kind(ss(&kind));
        store.set_pulse(self.pulse);
        store.set_torque_text(ss(&torque_text));
        store.set_unit(ss(&unit));
        store.set_lo_text(ss(&lo_text));
        store.set_hi_text(ss(&hi_text));
        store.set_target_text(ss(&setp.0));
        let span = {
            let m = hi.unwrap_or(0.0).max(torque_value.unwrap_or(0.0)).max(target.unwrap_or(0.0)) * 1.3;
            if m > 0.0 { m } else { 1.0 }
        };
        let pct = |v: f64| ((v / span) * 100.0).clamp(0.0, 100.0) as f32;
        store.set_has_window(lo.is_some() && hi.is_some());
        store.set_lo_pct(lo.map(pct).unwrap_or(0.0));
        store.set_hi_pct(hi.map(pct).unwrap_or(0.0));
        store.set_has_target(target.is_some());
        store.set_target_pct(target.map(pct).unwrap_or(0.0));
        store.set_has_mark(torque_value.is_some());
        store.set_mark_pct(torque_value.map(pct).unwrap_or(0.0));
        let time = self.metric("time").0;
        store.set_time_text(ss(&if time == "—" { time } else { format!("{} s", time) }));
        let thread = self.metric("thread").0;
        store.set_thread_text(ss(&if thread == "—" { thread } else { format!("{} turns", thread) }));
        store.set_unit_text(ss(&self.metric("unit").0));
        // the six tiles: set torque, last torque, unit, screw count, time, thread
        store.set_set_text(ss(&setp.0));
        store.set_last_text(ss(&torque.0));
        store.set_screw_text(ss(&self.metric("screw").0));
        let tool = self.last.as_ref().map(|r| r.tool.to_string()).filter(|t| !t.is_empty())
            .unwrap_or_else(|| self.st("device/Tool SN", "—"));
        store.set_tool_text(ss(&tool));
        store.set_last_head(ss(&self.last.as_ref()
            .map(|r| format!("#{} · {}", r.no, r.time.rsplit(' ').next().unwrap_or("")))
            .unwrap_or_default()));

        // Controller page: the KL-TCG front as the controller shows it now
        let online = status == "online";
        let up = verdict.to_uppercase();
        let seg = if self.running { self.run_torque } else { parse_float(&torque.0) };
        store.set_tcg_seg(ss(&match seg { Some(v) if online => tcg_seg(v), _ => "!!!!".to_string() }));
        store.set_tcg_ok(online && !self.running && up.starts_with("OK"));
        store.set_tcg_okall(online && !self.running && up.contains("OKALL"));
        store.set_tcg_ng(online && !self.running && up.starts_with("NG"));
        store.set_tcg_start(online && self.running);
        store.set_tcg_rev(online && !self.running && up.starts_with("REV"));
        store.set_tcg_dis(online && self.st("device/Tool Enabled", "") == "Disabled");
        if online {
            let num = |v: &str| v.trim().trim_start_matches('0').to_string();
            let or0 = |v: String, z: &str| if v.is_empty() || v == "—" { z.to_string() } else { v };
            let screw = self.metric("screw").0;
            let total = screw.split('/').nth(1).map(|t| t.trim().to_string()).unwrap_or_default();
            let short = match unit.to_ascii_lowercase().replace(['.', ' '], "").as_str() {
                "kgfcm" => "kgc",
                "kgfm" => "kgm",
                "nm" => "Nm",
                "lbfin" => "lbi",
                _ => "",
            };
            store.set_tcg_l1(ss(&format!("Job:{:>2} JS:{:>2} Time:{:>6}", or0(num(job), "0"), or0(num(seq), "0"),
                                        or0(self.metric("time").0, "0.000"))));
            store.set_tcg_l2(ss(&format!("TP :{:>2} TR:{:>2} Thread:{:>5}", or0(num(&self.st("program", "")), "0"),
                                        or0(num(&total), "0"), or0(self.metric("thread").0, "0.0"))));
            store.set_tcg_l3(ss(&format!("******{:>7} /{:>6}{}", seg.map(|v| format!("{:.2}", v)).unwrap_or_else(|| "0.00".into()), parse_float(&setp.0).map(|v| format!("{:.2}", v)).unwrap_or_else(|| "0.00".into()), short)));
            store.set_tcg_l4(ss(&format!("Status: {}", if self.running { "RUN".to_string() } else { up.clone() })));
        } else {
            store.set_tcg_l1(ss("Controller not connected"));
            store.set_tcg_l2(ss(""));
            store.set_tcg_l3(ss(""));
            store.set_tcg_l4(ss("Status: --"));
        }

        // live: part
        store.set_barcode(ss(&self.st("barcode", "")));
        let note = self.st("scan_note", "Scan a barcode to start a part.");
        let note = match note.strip_prefix("Logging →") {
            Some(rest) => format!("Recording to {}", rest.trim()),
            None => note,
        };
        let bad = note.starts_with("Scanned ") || ["needs", "must", "failed", "Cannot"].iter().any(|w| note.contains(w));
        store.set_scan_note(ss(&note));
        store.set_scan_bad(bad);
        store.set_io_state(ss(&self.st("io_state", "")));
        store.set_io_tone(ss(&self.st("io_tone", "ok")));
        let events: Vec<SharedString> = match self.st.get("io_events") {
            Some(Value::Array(a)) => a.iter().map(|v| ss(&text(v))).collect(),
            _ => Vec::new(),
        };
        if events.len() != self.io_events_n || events.first().map(|s| s.as_str()) != self.io_events_top.as_deref() {
            self.io_events_n = events.len();
            self.io_events_top = events.first().map(|s| s.to_string());
            store.set_io_events(ModelRc::new(VecModel::from(events)));
        }
        store.set_barcode_length(self.st("barcode_length", "0").parse::<f64>().unwrap_or(0.0) as i32);
        let screw = self.metric("screw");
        let parts: Vec<&str> = screw.0.split('/').map(str::trim).collect();
        let (mut total, mut done) = (0, 0);
        if parts.len() == 2 {
            if let (Ok(rem), Ok(t)) = (parts[0].parse::<i32>(), parts[1].parse::<i32>()) {
                if t > 0 && t <= 60 {
                    total = t;
                    done = (if screw.1 == "done" { rem } else { t - rem }).clamp(0, t);
                }
            }
        }
        store.set_screws_total(total);
        store.set_screws_done(done);
        let count = |k: &str| match self.st.get("counts") {
            Some(Value::Object(o)) => o.get(k).and_then(Value::as_i64).unwrap_or(0),
            _ => 0,
        };
        let (ok, ng, okall) = (count("OK"), count("NG"), count("OKALL"));
        store.set_ok_count(ok as i32);
        store.set_ng_count(ng as i32);
        store.set_okall_count(okall as i32);
        store.set_yield_text(ss(&if ok + ng > 0 {
            format!("{:.1} %", ok as f64 / (ok + ng) as f64 * 100.0)
        } else {
            "—".into()
        }));
        store.set_log_count(self.rows.row_count() as i32);
        let peak = self.curve.iter().map(|p| p.1).fold(f64::NEG_INFINITY, f64::max);
        store.set_peak_text(ss(&if self.curve.is_empty() { String::new() } else { format!("PEAK {:.3}", peak) }));

        self.push_driver(&store);
        self.push_chart(&store, lo, hi, target, (&lo_text, &hi_text, &setp.0));

        // results
        store.set_fails(self.fails as i32);
        store.set_rows_shown(if self.fail_only { self.failed.row_count() } else { self.rows.row_count() } as i32);
        store.set_autosave(self.st.get("csv_autosave") != Some(&Value::Bool(false)));

        // forms
        let tnote = self.st("torque/note", "Load the running step from the controller before changing it.");
        let ttone = if tnote.starts_with("Loaded") || tnote.starts_with("Write sent") {
            "good"
        } else if ["first", "Connect", "Waiting", "blocked"].iter().any(|w| tnote.contains(w)) {
            "bad"
        } else {
            ""
        };
        store.set_torque_note(ss(&tnote));
        store.set_torque_note_tone(ss(ttone));
        store.set_torque_target(ss(&self.st("torque/target", "Not loaded yet")));
        let num = |k: &str| self.drafts.get(&format!("torque/{}", k)).and_then(|v| parse_float(v));
        match (num("Set Torque"), num("HI Torque"), num("LO Torque")) {
            (Some(set), Some(hi), Some(lo)) if hi > lo => {
                store.set_band_shown(true);
                store.set_band_pos(((set - lo) / (hi - lo)).clamp(0.0, 1.0) as f32);
                store.set_band_ok(set >= lo && set <= hi);
            }
            _ => store.set_band_shown(false),
        }
        store.set_tool_limits(ss(&self.st("tool_limits", "").split("      ").collect::<Vec<_>>().join("  ·  ")));
        let device: Vec<Fact> = self.st.iter().filter(|(k, _)| k.starts_with("device/"))
            .map(|(k, v)| Fact { name: ss(&k[7..]), value: ss(&text(v)) }).collect();
        if device.len() != store.get_device().row_count()
            || device.iter().enumerate().any(|(i, f)| store.get_device().row_data(i).as_ref() != Some(f)) {
            store.set_device(ModelRc::new(VecModel::from(device)));
        }
        for (form, setter) in [("controller", 0), ("step", 1), ("program", 2), ("job", 3)] {
            let note = self.st(&format!("{}/note", form), "Read from the controller before writing.");
            let tone = if note.starts_with("Loaded") || note.starts_with("Formula read") || note.contains("acknowledged") {
                "good"
            } else {
                ""
            };
            match setter {
                0 => {
                    store.set_controller_note(ss(&note));
                    store.set_controller_note_tone(ss(tone));
                }
                1 => {
                    store.set_step_note(ss(&note));
                    store.set_step_note_tone(ss(tone));
                }
                2 => {
                    store.set_program_note(ss(&note));
                    store.set_program_note_tone(ss(tone));
                }
                _ => {
                    store.set_job_note(ss(&note));
                    store.set_job_note_tone(ss(tone));
                }
            }
        }
        store.set_step_unit_note(ss(&self.st("step/unit_note", "")));
    }
}

/// The dashed arc under the chuck (rx 40, ry 11 from 96,168 to 164,168), its dashes moving
/// with the turn: 10 on, 8 off.
fn arrow_dashes(offset: f64) -> String {
    let (cx, cy, rx, ry) = (130.0f64, 162.205f64, 40.0f64, 11.0f64);
    let (a0, a1) = (148.21f64.to_radians(), 31.79f64.to_radians());
    let n = 72;
    let pts: Vec<(f64, f64)> = (0..=n).map(|i| {
        let a = a0 + (a1 - a0) * i as f64 / n as f64;
        (cx + rx * a.cos(), cy + ry * a.sin())
    }).collect();
    let mut out = String::new();
    let mut dist = 0.0;
    let mut drawing = false;
    for i in 0..pts.len() {
        if i > 0 {
            let (dx, dy) = (pts[i].0 - pts[i - 1].0, pts[i].1 - pts[i - 1].1);
            dist += (dx * dx + dy * dy).sqrt();
        }
        let on = (dist + offset).rem_euclid(18.0) < 10.0;
        if on {
            out.push_str(&format!("{}{:.2} {:.2}", if drawing { "L" } else { "M" }, pts[i].0, pts[i].1));
        }
        drawing = on;
    }
    out
}

#[cfg(windows)]
fn system_dark() -> bool {
    #[link(name = "advapi32")]
    extern "system" {
        fn RegGetValueW(hkey: isize, sub_key: *const u16, value: *const u16, flags: u32, kind: *mut u32,
                        data: *mut core::ffi::c_void, len: *mut u32) -> i32;
    }
    const HKEY_CURRENT_USER: isize = 0x8000_0001u32 as i32 as isize;
    const RRF_RT_REG_DWORD: u32 = 0x0000_0010;
    let wide = |s: &str| s.encode_utf16().chain(std::iter::once(0)).collect::<Vec<u16>>();
    let sub = wide("Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize");
    let name = wide("AppsUseLightTheme");
    let mut data: u32 = 1;
    let mut len: u32 = 4;
    let r = unsafe {
        RegGetValueW(HKEY_CURRENT_USER, sub.as_ptr(), name.as_ptr(), RRF_RT_REG_DWORD, std::ptr::null_mut(),
                     &mut data as *mut u32 as *mut core::ffi::c_void, &mut len)
    };
    r == 0 && data == 0
}

#[cfg(not(windows))]
fn system_dark() -> bool {
    false
}

impl Gui {
    fn close(&mut self) {
        if self.closing {
            return;
        }
        self.closing = true;
        let _ = self.ui().hide();
        let _ = self.inbox.send(Inbox::Stop);
        // the service gets three seconds to close the link and flush its files
        slint::Timer::single_shot(Duration::from_secs(3), || {
            let _ = slint::quit_event_loop();
        });
    }

    fn service_stopped(&mut self) {
        if self.closing {
            let _ = slint::quit_event_loop();
        } else {
            self.handle(json!({"event": "fatal", "title": "Controller service stopped", "text": "Restart Smart Screw Driver."}));
            self.refresh();
        }
    }

    fn set_filter(&mut self, fail_only: bool) {
        self.fail_only = fail_only;
        let ui = self.ui();
        let store = ui.global::<Store>();
        store.set_fail_only(fail_only);
        let model = if fail_only { self.failed.clone() } else { self.rows.clone() };
        store.set_rows(ModelRc::from(model));
    }

    fn connect(&mut self, mode: &str, port: &str, baud: &str, host: &str, tcp: &str, auto: bool) {
        let values = json!({
            "conn_mode": if mode == "lan" { service::LAN } else { service::SERIAL },
            "conn_port": port.trim(), "conn_baud": baud.trim(), "conn_host": host.trim(),
            "conn_tcpport": tcp.trim(), "auto_connect": auto,
        });
        if let Value::Object(v) = &values {
            for (k, x) in v {
                self.connection.insert(k.clone(), x.clone());
            }
        }
        let ui = self.ui();
        let store = ui.global::<Store>();
        store.set_conn_mode(ss(mode));
        store.set_conn_port(ss(port.trim()));
        store.set_conn_baud(ss(baud.trim()));
        store.set_conn_host(ss(host.trim()));
        store.set_conn_tcpport(ss(tcp.trim()));
        store.set_conn_auto(auto);
        self.send(json!({"action": "connect", "values": values}));
    }

    fn change_password(&mut self, account: &str, current: &str, new: &str, again: &str) {
        if new != again {
            self.toast("Passwords differ", "Enter the same new password in both fields.", "error");
            return;
        }
        if new.chars().count() < 4 {
            self.toast("Password too short", "Use at least four characters.", "error");
            return;
        }
        self.send(json!({"action": "password", "role": account, "current": current, "password": new}));
    }

    fn preview(&mut self, theme: &str, motion: bool, scale: &str, margin: i32) {
        let mut p = Map::new();
        p.insert("theme".into(), Value::String(theme.to_string()));
        p.insert("ui_motion".into(), Value::Bool(motion));
        p.insert("ui_scale".into(), Value::String(Self::scale_value(scale)));
        p.insert("ui_margin".into(), Value::String(margin.to_string()));
        self.apply_appearance(&p);
    }
}

/// The look saved in the settings file, applied before the window first shows.
fn preset(ui: &AppWindow) -> bool {
    let cfg = config::load_config(&config::config_path(), &config::data_dir());
    let theme = config::text(&cfg, "theme");
    let dark = theme == "dark" || (theme != "light" && system_dark());
    let t = ui.global::<Theme>();
    t.set_dark(dark);
    t.set_motion(Gui::flag_of(cfg.get("ui_motion"), true));
    if let Some(s) = config::text(&cfg, "ui_scale").parse::<f32>().ok().filter(|s| (50.0..=250.0).contains(s)) {
        t.set_scale(s / 100.0);
    }
    if let Ok(m) = config::text(&cfg, "ui_margin").parse::<f32>() {
        t.set_edge(m.clamp(0.0, 80.0));
    }
    ui.global::<Store>().set_theme(ss(if theme.is_empty() { "system" } else { &theme }));
    dark
}

fn wire(ui: &AppWindow) {
    let store = ui.global::<Store>();
    store.on_go(|page| with_gui(move |g| g.go(&page)));
    store.on_sign_in(|role, password| with_gui(move |g| {
        if role.is_empty() {
            g.pending_page = None; // the dialog was cancelled
        } else {
            g.send(json!({"action": "sign_in", "role": role.as_str(), "password": password.as_str()}));
        }
    }));
    store.on_sign_out(|| with_gui(|g| g.send(json!({"action": "sign_out"}))));
    store.on_tcg_show_key(|k| with_gui(move |g| {
        let Some(ui) = g.ui.upgrade() else { return };
        let store = ui.global::<Store>();
        if k.is_empty() || store.get_tcg_key() == k {
            store.set_tcg_key(SharedString::new());
            return;
        }
        let (title, steps, tip) = tcg_guide(k.as_str());
        store.set_tcg_key(k.clone());
        store.set_tcg_guide_title(title.into());
        store.set_tcg_guide_steps(steps.into());
        store.set_tcg_guide_tip(tip.into());
    }));
    store.on_scan(|code| with_gui(move |g| {
        let code = code.trim().to_string();
        if !code.is_empty() {
            g.send(json!({"action": "scan", "code": code}));
        }
    }));
    store.on_global_key(|key| {
        let gui = GUI.with(|g| g.borrow().clone());
        let Some(gui) = gui else { return false };
        let Ok(mut g) = gui.try_borrow_mut() else { return false };
        let used = g.global_key(&key);
        used
    });
    store.on_answer(|ok| with_gui(move |g| {
        let id = g.confirm_id;
        g.send(json!({"action": "confirm", "id": id, "accept": ok}));
    }));
    store.on_act(|action| with_gui(move |g| match action.as_str() {
        "reset" => g.send(json!({"action": "reset"})),
        "clear" => g.send(json!({"action": "clear_results"})),
        "reset-part" => g.send(json!({"action": "reset_part"})),
        _ => {}
    }));
    store.on_ask_reset_part(|| with_gui(|g| g.ask_reset_part()));
    store.on_field_edited(|form, label, value| with_gui(move |g| {
        g.field_edited(&form, &label, &value);
        g.refresh();
    }));
    store.on_seq_edited(|index, which, value| with_gui(move |g| {
        let key = format!("job/Seq {:02} · {}", index + 1, which);
        g.drafts.insert(key, value.to_string());
    }));
    store.on_read_form(|form| with_gui(move |g| {
        let values = g.values(&form);
        g.send(json!({"action": "read", "form": form.as_str(), "values": values}));
    }));
    store.on_write_form(|form| with_gui(move |g| {
        let values = g.values(&form);
        g.send(json!({"action": "write", "form": form.as_str(), "values": values}));
    }));
    store.on_save_profile(|form, title| with_gui(move |g| g.save_profile(&form, &title)));
    store.on_load_profile(|form| with_gui(move |g| g.load_profile(&form)));
    store.on_read_limits(|| with_gui(|g| g.send(json!({"action": "limits"}))));
    store.on_export(|ext| with_gui(move |g| g.export(&ext)));
    store.on_set_autosave(|on| with_gui(move |g| g.send(json!({"action": "csv_autosave", "enabled": on}))));
    store.on_set_filter(|on| with_gui(move |g| {
        g.set_filter(on);
        g.refresh();
    }));
    store.on_list_ports(|| with_gui(|g| g.send(json!({"action": "list_ports"}))));
    store.on_connect(|mode, port, baud, host, tcp, auto| with_gui(move |g| g.connect(&mode, &port, &baud, &host, &tcp, auto)));
    store.on_disconnect(|| with_gui(|g| g.send(json!({"action": "disconnect"}))));
    store.on_console_send(|command, fields| with_gui(move |g| {
        g.send(json!({"action": "console", "command": command.as_str(), "fields": fields.as_str()}));
    }));
    store.on_console_options(|hide, pause, passive| with_gui(move |g| {
        g.send(json!({"action": "console_options", "hide": hide, "pause": pause, "passive": passive}));
    }));
    store.on_console_clear(|| with_gui(|g| g.lines.set_vec(Vec::new())));
    store.on_preview_appearance(|theme, motion, scale, margin| with_gui(move |g| {
        g.preview(&theme, motion, &scale, margin);
        g.refresh();
    }));
    store.on_save_prefs(|p| with_gui(move |g| g.save_prefs(p)));
    store.on_pick_folder(|start| with_gui(move |g| g.pick_folder(&start)));
    store.on_open_folder(|path| {
        let path = path.trim().to_string();
        if !path.is_empty() {
            let _ = std::process::Command::new("explorer.exe").arg(path).spawn();
        }
    });
    store.on_change_password(|account, current, new, again| with_gui(move |g| g.change_password(&account, &current, &new, &again)));
    store.on_toast(|title, body, level| with_gui(move |g| g.toast(&title, &body, &level)));
    store.on_dismiss(|id| with_gui(move |g| g.dismiss(id)));
    store.on_chart_size(|w, h| with_gui(move |g| {
        g.chart_size = (w as f64, h as f64);
        g.chart_key.clear();
        g.refresh();
    }));
    ui.window().on_close_requested(|| {
        with_gui(|g| g.close());
        slint::CloseRequestResponse::KeepWindowShown
    });
    // Windows switched between light and dark: follow it when the theme is "system"
    use slint::winit_030::{winit, EventResult, WinitWindowAccessor};
    ui.window().on_winit_window_event(|_, event| {
        if let winit::event::WindowEvent::ThemeChanged(_) = event {
            with_gui(|g| {
                let dark = system_dark();
                if dark != g.system_dark {
                    g.system_dark = dark;
                    let p = Map::new();
                    g.apply_appearance(&p);
                    g.refresh();
                }
            });
        }
        EventResult::Propagate
    });
}

pub fn run(overrides: Map<String, Value>) {
    let ui = match AppWindow::new() {
        Ok(ui) => ui,
        Err(e) => {
            message_box("Smart Screw Driver", &format!("Could not open the window: {}", e));
            return;
        }
    };
    let system = system_dark();
    preset(&ui);

    let queue = Arc::new(Queue { items: Mutex::new(Vec::new()), scheduled: AtomicBool::new(false) });
    let q = queue.clone();
    let out: Outbox = Box::new(move |event: Value| {
        q.items.lock().unwrap().push(event);
        if !q.scheduled.swap(true, Ordering::SeqCst) {
            let q2 = q.clone();
            let _ = slint::invoke_from_event_loop(move || drain(&q2));
        }
    });
    let mut studio = Studio::new(out, overrides, config::config_path(), config::data_dir());
    let inbox = studio.sender();

    let forms = Forms::new();
    let store = ui.global::<Store>();
    store.set_torque_fields(ModelRc::from(forms.torque.clone()));
    store.set_controller_main(ModelRc::from(forms.controller_main.clone()));
    store.set_controller_slots(ModelRc::from(forms.controller_slots.clone()));
    store.set_step_index(ModelRc::from(forms.step_index.clone()));
    store.set_step_main(ModelRc::from(forms.step_main.clone()));
    store.set_step_slots(ModelRc::from(forms.step_slots.clone()));
    store.set_program_index(ModelRc::from(forms.program_index.clone()));
    store.set_program_main(ModelRc::from(forms.program_main.clone()));
    store.set_program_slots(ModelRc::from(forms.program_slots.clone()));
    store.set_job_index(ModelRc::from(forms.job_index.clone()));
    store.set_job_main(ModelRc::from(forms.job_main.clone()));
    store.set_job_seqs_a(ModelRc::from(forms.seqs_a.clone()));
    store.set_job_seqs_b(ModelRc::from(forms.seqs_b.clone()));
    let rows = Rc::new(VecModel::default());
    let recent = Rc::new(VecModel::default());
    let lines = Rc::new(VecModel::default());
    let headers = Rc::new(VecModel::default());
    let toasts = Rc::new(VecModel::default());
    store.set_rows(ModelRc::from(rows.clone()));
    store.set_recent(ModelRc::from(recent.clone()));
    store.set_lines(ModelRc::from(lines.clone()));
    store.set_headers(ModelRc::from(headers.clone()));
    store.set_toasts(ModelRc::from(toasts.clone()));

    let gui = Gui {
        ui: ui.as_weak(),
        inbox: inbox.clone(),
        st: Map::new(),
        ready: false,
        shown: false,
        closing: false,
        order: Vec::new(),
        drafts: HashMap::new(),
        slots: HashMap::new(),
        forms,
        units: HashMap::new(),
        last_unit: "kgf.cm".into(),
        connection: Map::new(),
        preferences: Map::new(),
        pending_prefs: None,
        prefs_saved: true,
        system_dark: system,
        motion: ui.global::<Theme>().get_motion(),
        rows,
        failed: Rc::new(VecModel::default()),
        fail_only: false,
        fails: 0,
        recent,
        last: None,
        pulse: 0,
        lines,
        headers,
        curve: Vec::new(),
        running: false,
        run_torque: None,
        driver: Driver::new(),
        chart_size: (0.0, 0.0),
        reveal: 1.0,
        reveal_ms: 380.0,
        reveal_start: None,
        chart_first: String::new(),
        curve_key: String::new(),
        chart_key: String::new(),
        modeled: false,
        modeled_n: 0,
        io_events_n: 0,
        io_events_top: None,
        animator: slint::Timer::default(),
        toasts,
        toast_id: 0,
        page: "dashboard".into(),
        pending_page: None,
        signin_fails: 0,
        confirm_id: 0,
        scan_buffer: String::new(),
        scan_last: Instant::now(),
        scan_timer: slint::Timer::default(),
        parent: None,
    };
    GUI.with(|g| *g.borrow_mut() = Some(Rc::new(RefCell::new(gui))));
    wire(&ui);

    thread::Builder::new().name("kltcg-service".into()).spawn(move || {
        studio.run();
        let _ = slint::invoke_from_event_loop(|| with_gui(|g| g.service_stopped()));
    }).expect("service thread");

    // the clock, and the window even if the service never says it is ready
    let clock = slint::Timer::default();
    let weak = ui.as_weak();
    let tick = move || {
        if let Some(ui) = weak.upgrade() {
            ui.global::<Store>().set_clock(ss(&chrono::Local::now().format("%H:%M:%S").to_string()));
        }
    };
    tick();
    clock.start(slint::TimerMode::Repeated, Duration::from_millis(1000), tick);
    slint::Timer::single_shot(Duration::from_secs(4), || with_gui(|g| g.show_window()));
    // the looping effects' clock, 25 steps a second while animations are on
    let pulse = slint::Timer::default();
    let weak = ui.as_weak();
    let started = Instant::now();
    pulse.start(slint::TimerMode::Repeated, Duration::from_millis(40), move || {
        if let Some(ui) = weak.upgrade() {
            let theme = ui.global::<Theme>();
            if theme.get_motion() {
                theme.set_clock(started.elapsed().as_millis() as i64);
            }
        }
    });

    if let Err(e) = slint::run_event_loop_until_quit() {
        message_box("Smart Screw Driver", &format!("The window stopped: {}", e));
    }
    let _ = inbox.send(Inbox::Stop);
    GUI.with(|g| g.borrow_mut().take());
}
