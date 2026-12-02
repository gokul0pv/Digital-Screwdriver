//! Serial / TCP transport and the KL-TCG conversation (port of protocol/engine.py + transport.py).
//!
//! The ack is {CMD100,<PC Y,M,D,h,m,s,CHK,KEY>,1,1,} built from the PC clock, sent after
//! DATA100, REQ100, REQ101, ANS108, ANS116, ANS124, ANS155 and ANS156.

use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use crate::protocol::{build, pc_stamp};

const ACK_AFTER: [&str; 8] = ["DATA100", "REQ100", "REQ101", "ANS108", "ANS116", "ANS124", "ANS155", "ANS156"];
static NEXT_ENGINE_ID: AtomicU64 = AtomicU64::new(1);

#[derive(Debug, Clone)]
pub enum EngineEvent {
    Rx { body: String, hdr: String, truncated: bool },
    Tx { frame: String, source: String },
    Err(String),
    Lost(String),
}

enum Link {
    Serial(Box<dyn serialport::SerialPort>),
    Tcp(TcpStream),
}

impl Link {
    fn try_clone(&self) -> io::Result<Link> {
        Ok(match self {
            Link::Serial(port) => Link::Serial(port.try_clone().map_err(io::Error::from)?),
            Link::Tcp(sock) => Link::Tcp(sock.try_clone()?),
        })
    }
}

/// Readable text of an I/O error: the OS message without "(os error N)".
pub fn reason(error: &io::Error) -> String {
    let text = error.to_string();
    match text.rfind(" (os error ") {
        Some(i) => text[..i].to_string(),
        None => text,
    }
}

fn open_tcp(host: &str, port: u16) -> io::Result<TcpStream> {
    let mut last = io::Error::new(io::ErrorKind::NotFound, format!("Cannot resolve {}", host));
    for addr in (host, port).to_socket_addrs()? {
        match TcpStream::connect_timeout(&addr, Duration::from_secs(5)) {
            Ok(sock) => {
                sock.set_nodelay(true).ok();
                return Ok(sock);
            }
            Err(e) => last = e,
        }
    }
    Err(last)
}

struct Shared {
    running: AtomicBool,
    auto_ack: AtomicBool,
    writer: Mutex<Option<Link>>,
    raw: Mutex<Option<File>>,
    rx: AtomicU64,
    tx: AtomicU64,
    events: Mutex<Sender<EngineEvent>>,
}

impl Shared {
    fn put(&self, event: EngineEvent) {
        if let Ok(tx) = self.events.lock() {
            let _ = tx.send(event);
        }
    }

    fn raw(&self, text: &str) {
        let mut guard = match self.raw.lock() {
            Ok(g) => g,
            Err(p) => p.into_inner(),
        };
        if let Some(fh) = guard.as_mut() {
            let ts = chrono::Local::now().format("%Y-%m-%d %H:%M:%S%.3f");
            if let Err(error) = writeln!(fh, "[{}] {}", ts, text).and_then(|_| fh.flush()) {
                *guard = None;
                drop(guard);
                self.put(EngineEvent::Err(format!("Raw frame logging stopped: {}", reason(&error))));
            }
        }
    }

    fn send_frame(&self, frame: &str, source: &str) -> bool {
        let data: Vec<u8> = frame.chars().map(|c| if c.is_ascii() { c as u8 } else { b'?' })
            .chain(*b"\r\n").collect();
        let result = {
            let mut guard = match self.writer.lock() {
                Ok(g) => g,
                Err(p) => p.into_inner(),
            };
            match guard.as_mut() {
                None => {
                    drop(guard);
                    self.put(EngineEvent::Err(format!("[{}] not connected: {}", source, frame)));
                    return false;
                }
                Some(Link::Serial(port)) => port.write_all(&data).and_then(|_| port.flush()),
                Some(Link::Tcp(sock)) => sock.write_all(&data),
            }
        };
        if let Err(error) = result {
            if self.running.load(Ordering::SeqCst) || source != "auto-ack" {
                self.put(EngineEvent::Err(format!("[{}] send failed: {}", source, reason(&error))));
            }
            return false;
        }
        self.tx.fetch_add(1, Ordering::SeqCst);
        self.raw(&format!("TX [{}] {}", source, frame));
        self.put(EngineEvent::Tx { frame: frame.to_string(), source: source.to_string() });
        true
    }
}

pub struct Engine {
    pub id: u64,
    pub session_id: u64,
    pub kind: &'static str,
    shared: Arc<Shared>,
    events: Receiver<EngineEvent>,
    rx_thread: Option<JoinHandle<()>>,
    raw_path: Option<PathBuf>,
    session_rx: u64,
    log_dir: PathBuf,
}

impl Engine {
    pub fn new(log_dir: &Path) -> Engine {
        let (tx, rx) = mpsc::channel();
        Engine {
            id: NEXT_ENGINE_ID.fetch_add(1, Ordering::SeqCst),
            session_id: 0,
            kind: "",
            shared: Arc::new(Shared {
                running: AtomicBool::new(false),
                auto_ack: AtomicBool::new(true),
                writer: Mutex::new(None),
                raw: Mutex::new(None),
                rx: AtomicU64::new(0),
                tx: AtomicU64::new(0),
                events: Mutex::new(tx),
            }),
            events: rx,
            rx_thread: None,
            raw_path: None,
            session_rx: 0,
            log_dir: log_dir.to_path_buf(),
        }
    }

    pub fn running(&self) -> bool {
        self.shared.running.load(Ordering::SeqCst)
    }

    pub fn is_open(&self) -> bool {
        self.shared.writer.lock().map(|g| g.is_some()).unwrap_or(false)
    }

    pub fn set_ack(&self, enabled: bool) {
        self.shared.auto_ack.store(enabled, Ordering::SeqCst);
    }

    pub fn try_event(&self) -> Option<EngineEvent> {
        self.events.try_recv().ok()
    }

    pub fn event_timeout(&self, wait: Duration) -> Option<EngineEvent> {
        self.events.recv_timeout(wait).ok()
    }

    /// COM names, and pyserial-style socket://host:port URLs (a serial link carried over TCP).
    pub fn connect_serial(&mut self, port: &str, baud: u32) -> io::Result<()> {
        let link = if let Some(rest) = port.strip_prefix("socket://") {
            let rest = rest.trim_end_matches('/');
            let (host, p) = rest.rsplit_once(':').ok_or_else(|| {
                io::Error::new(io::ErrorKind::InvalidInput, "socket:// needs HOST:PORT")
            })?;
            let p: u16 = p.parse().map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "Bad socket port"))?;
            let sock = open_tcp(host.trim_matches(['[', ']']), p)?;
            sock.set_read_timeout(Some(Duration::from_millis(300)))?;
            Link::Tcp(sock)
        } else {
            // A short read timeout: reads and writes on one synchronous COM handle are
            // serialised by Windows, so a long blocking read would delay every ack.
            let mut serial = serialport::new(port, baud)
                .data_bits(serialport::DataBits::Eight)
                .parity(serialport::Parity::None)
                .stop_bits(serialport::StopBits::One)
                .flow_control(serialport::FlowControl::None)
                .timeout(Duration::from_millis(25))
                .open()
                .map_err(io::Error::from)?;
            // pyserial raises DTR and RTS on open; some adapters power the line from them
            let _ = serial.write_data_terminal_ready(true);
            let _ = serial.write_request_to_send(true);
            Link::Serial(serial)
        };
        self.kind = "serial";
        self.start(link)
    }

    pub fn connect_tcp(&mut self, host: &str, port: u16) -> io::Result<()> {
        let sock = open_tcp(host, port)?;
        sock.set_read_timeout(Some(Duration::from_millis(300)))?;
        self.kind = "tcp";
        self.start(Link::Tcp(sock))
    }

    fn start(&mut self, link: Link) -> io::Result<()> {
        let reader = match link.try_clone() {
            Ok(r) => r,
            Err(e) => return Err(e),
        };
        *self.shared.writer.lock().unwrap_or_else(|p| p.into_inner()) = Some(link);
        if let Err(e) = fs::create_dir_all(&self.log_dir) {
            self.disconnect();
            return Err(e);
        }
        let ts = chrono::Local::now().format("%Y%m%d_%H%M%S");
        let path = self.log_dir.join(format!("kltcg_raw_{}.log", ts));
        match OpenOptions::new().create(true).append(true).open(&path) {
            Ok(fh) => *self.shared.raw.lock().unwrap_or_else(|p| p.into_inner()) = Some(fh),
            Err(e) => {
                self.disconnect();
                return Err(e);
            }
        }
        self.raw_path = Some(path);
        self.session_rx = self.shared.rx.load(Ordering::SeqCst);
        self.shared.raw(&format!("=== session start ({}) ===", self.kind));
        self.shared.running.store(true, Ordering::SeqCst);
        let shared = Arc::clone(&self.shared);
        self.rx_thread = Some(thread::Builder::new().name("kltcg-rx".into())
            .spawn(move || rx_loop(shared, reader))?);
        Ok(())
    }

    pub fn send_frame(&self, frame: &str, source: &str) -> bool {
        self.shared.send_frame(frame, source)
    }

    pub fn disconnect(&mut self) {
        self.shared.running.store(false, Ordering::SeqCst);
        self.session_id += 1;
        let link = self.shared.writer.lock().unwrap_or_else(|p| p.into_inner()).take();
        if let Some(Link::Tcp(sock)) = &link {
            let _ = sock.shutdown(std::net::Shutdown::Both);
        }
        drop(link);
        if let Some(handle) = self.rx_thread.take() {
            let end = Instant::now() + Duration::from_millis(700);
            while !handle.is_finished() && Instant::now() < end {
                thread::sleep(Duration::from_millis(5));
            }
            if handle.is_finished() {
                let _ = handle.join();
            }
        }
        let had_log = self.shared.raw.lock().map(|g| g.is_some()).unwrap_or(false);
        if had_log {
            self.shared.raw("=== session end ===");
        }
        let fh = self.shared.raw.lock().unwrap_or_else(|p| p.into_inner()).take();
        if fh.is_some() {
            drop(fh);
            // Keep only sessions in which the controller spoke: a probe or retry that heard
            // nothing would leave a two-line file every few seconds while it is off.
            if self.shared.rx.load(Ordering::SeqCst) == self.session_rx {
                if let Some(path) = &self.raw_path {
                    let _ = fs::remove_file(path);
                }
            }
        }
    }
}

impl Drop for Engine {
    fn drop(&mut self) {
        if self.running() || self.is_open() {
            self.disconnect();
        }
    }
}

fn read_chunk(link: &mut Link, buf: &mut [u8]) -> io::Result<usize> {
    match link {
        Link::Serial(port) => match port.read(buf) {
            Ok(n) => Ok(n),
            Err(e) if e.kind() == io::ErrorKind::TimedOut => Ok(0),
            Err(e) => Err(e),
        },
        Link::Tcp(sock) => match sock.read(buf) {
            Ok(0) => Err(io::Error::new(io::ErrorKind::ConnectionAborted,
                                        "connection closed by the controller")),
            Ok(n) => Ok(n),
            Err(e) if matches!(e.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut) => Ok(0),
            Err(e) => Err(e),
        },
    }
}

fn find(hay: &[u8], needle: u8, from: usize) -> Option<usize> {
    hay.get(from..)?.iter().position(|&b| b == needle).map(|i| i + from)
}

fn ascii_lossy(bytes: &[u8]) -> String {
    bytes.iter().map(|&b| if b.is_ascii() { b as char } else { '\u{FFFD}' }).collect()
}

fn rx_loop(shared: Arc<Shared>, mut link: Link) {
    let mut buf: Vec<u8> = Vec::new();
    let mut chunk = [0u8; 4096];
    while shared.running.load(Ordering::SeqCst) {
        let n = match read_chunk(&mut link, &mut chunk) {
            Ok(n) => n,
            Err(error) => {
                // cable pulled, adapter removed or controller off
                if shared.running.swap(false, Ordering::SeqCst) {
                    shared.put(EngineEvent::Lost(reason(&error)));
                }
                return;
            }
        };
        if n == 0 {
            continue;
        }
        buf.extend_from_slice(&chunk[..n]);
        loop {
            let a = match find(&buf, b'{', 0) {
                Some(a) => a,
                None => {
                    buf.clear();
                    break;
                }
            };
            let b = match find(&buf, b'}', a) {
                Some(b) => b,
                None => {
                    if buf.len() - a <= 65536 {
                        buf.drain(..a);
                    } else {
                        buf.clear();
                    }
                    break;
                }
            };
            if let Some(next) = find(&buf, b'{', a + 1) {
                if next < b {
                    let body = ascii_lossy(&buf[a + 1..next]);
                    buf.drain(..next);
                    dispatch(&shared, body, true);
                    continue;
                }
            }
            let body = ascii_lossy(&buf[a + 1..b]);
            buf.drain(..b + 1);
            if shared.running.load(Ordering::SeqCst) {
                dispatch(&shared, body, false);
            }
        }
    }
}

fn dispatch(shared: &Shared, body: String, truncated: bool) {
    if body.is_empty() {
        return;
    }
    shared.rx.fetch_add(1, Ordering::SeqCst);
    shared.raw(&format!("RX {{{}}}{}", body, if truncated { "   <TRUNCATED>" } else { "" }));
    let hdr = body.split(',').next().unwrap_or("").to_string();
    let ack = !truncated && ACK_AFTER.contains(&hdr.as_str());
    shared.put(EngineEvent::Rx { body, hdr, truncated });
    if ack && shared.auto_ack.load(Ordering::SeqCst) {
        let mut fields = pc_stamp();
        fields.push("1".into());
        fields.push("1".into());
        shared.send_frame(&build("CMD100", &fields, true), "auto-ack");
    }
}

/// Serial ports to try: the last good one first, then USB adapters.
pub fn candidate_ports(preferred: &str) -> Vec<String> {
    let mut ports: Vec<(bool, bool, String)> = serialport::available_ports()
        .unwrap_or_default()
        .into_iter()
        .map(|p| {
            let usb = matches!(p.port_type, serialport::SerialPortType::UsbPort(_));
            (p.port_name != preferred, !usb, p.port_name)
        })
        .collect();
    ports.sort();
    ports.dedup_by(|a, b| a.2 == b.2);
    ports.into_iter().map(|p| p.2).collect()
}
