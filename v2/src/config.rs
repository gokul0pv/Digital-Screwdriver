//! Persistent settings, shared with KL-TCG Studio 1.x (~/.kltcg_studio.json).

use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};

use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};

pub const DEFAULT_PASSWORD: &str = "admin";
pub const DEFAULT_OPERATOR_PASSWORD: &str = "1234";
/// The line's shared result folder and controller address.
pub const DEFAULT_XML_DIR: &str = r"\\srint131\F\CISCO_FATP_TORQUE DATA\XMLBarcode";
pub const DEFAULT_HOST: &str = "192.168.0.7";
/// the controller's LAN module port, as in the vendor's own program
pub const DEFAULT_TCP_PORT: &str = "23";

pub fn config_path() -> PathBuf {
    if let Some(p) = std::env::var_os("KLTCG_CONFIG_PATH").filter(|p| !p.is_empty()) {
        return PathBuf::from(p);
    }
    home().join(".kltcg_studio.json")
}

fn home() -> PathBuf {
    std::env::var_os("USERPROFILE").or_else(|| std::env::var_os("HOME"))
        .map(PathBuf::from).unwrap_or_else(|| PathBuf::from("."))
}

/// logs/ and XMLFiles/ live here: next to SmartScrewDriver.exe, wherever it was saved, so the raw
/// controller log is easy to find and copy. Only when that folder cannot be written (a plain
/// Program Files install without the setup's folder rights) does it fall back to
/// %LOCALAPPDATA%\KltcgStudio.
pub fn data_dir() -> PathBuf {
    if let Some(p) = std::env::var_os("KLTCG_DATA_DIR").filter(|p| !p.is_empty()) {
        return PathBuf::from(p);
    }
    static DIR: std::sync::OnceLock<PathBuf> = std::sync::OnceLock::new();
    DIR.get_or_init(|| {
        let beside_exe = std::env::current_exe().ok()
            .and_then(|exe| exe.parent().map(Path::to_path_buf))
            .filter(|dir| writable(&dir.join("logs")));
        beside_exe.unwrap_or_else(|| {
            std::env::var_os("LOCALAPPDATA").map(PathBuf::from).unwrap_or_else(home).join("KltcgStudio")
        })
    }).clone()
}

/// The folder exists (or can be made) and a file can be written in it.
fn writable(dir: &Path) -> bool {
    if fs::create_dir_all(dir).is_err() {
        return false;
    }
    let probe = dir.join(format!(".write-test-{}", token_hex(4)));
    let ok = fs::write(&probe, b"ok").is_ok();
    let _ = fs::remove_file(&probe);
    ok
}

pub fn hash_pw(pw: &str, salt: &str) -> String {
    let digest = Sha256::digest(format!("{}{}", salt, pw).as_bytes());
    digest.iter().map(|b| format!("{:02x}", b)).collect()
}

pub fn token_hex(bytes: usize) -> String {
    let mut buf = vec![0u8; bytes];
    if getrandom::getrandom(&mut buf).is_err() {
        let nanos = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_nanos()).unwrap_or(0);
        for (i, b) in buf.iter_mut().enumerate() {
            *b = (nanos >> ((i % 16) * 8)) as u8 ^ (i as u8).wrapping_mul(151);
        }
    }
    buf.iter().map(|b| format!("{:02x}", b)).collect()
}

/// Constant-time comparison for password hashes.
pub fn same(a: &str, b: &str) -> bool {
    let (a, b) = (a.as_bytes(), b.as_bytes());
    if a.len() != b.len() {
        return false;
    }
    a.iter().zip(b).fold(0u8, |acc, (x, y)| acc | (x ^ y)) == 0
}

pub fn load_config(path: &Path, data_dir: &Path) -> Map<String, Value> {
    let mut cfg = json!({
        "salt": "", "pw_hash": "", "barcode_len": "11", "barcode_prefix": "FIC",
        "barcode_enforce": true, "barcode_upper": true,
        "xml_dir": DEFAULT_XML_DIR, "xml_enabled": true, "conn_host": DEFAULT_HOST, "conn_tcpport": DEFAULT_TCP_PORT,
        "xml_unassigned": true, "xml_hide_ng": true, "barcode_required": true
    }).as_object().cloned().unwrap_or_default();
    if let Ok(text) = fs::read_to_string(path) {
        if let Ok(Value::Object(saved)) = serde_json::from_str::<Value>(text.trim_start_matches('\u{feff}')) {
            for (k, v) in saved {
                cfg.insert(k, v);
            }
        }
    }
    // Dec 2026 defaults: Hide NG on, the line's XML share and controller address. A settings
    // file saved before then gets them once; a folder or address someone chose is kept
    if cfg.get("defaults_rev").and_then(Value::as_u64).unwrap_or(0) < 1 {
        cfg.insert("xml_hide_ng".into(), Value::Bool(true));
        let old_dir = data_dir.join("XMLFiles").to_string_lossy().into_owned();
        let dir = text(&cfg, "xml_dir");
        if dir.trim().is_empty() || dir == old_dir {
            cfg.insert("xml_dir".into(), Value::String(DEFAULT_XML_DIR.into()));
        }
        if text(&cfg, "conn_host").trim().is_empty() {
            cfg.insert("conn_host".into(), Value::String(DEFAULT_HOST.into()));
        }
        cfg.insert("defaults_rev".into(), json!(1));
    }
    // the line controller answers commands on port 23 only (the vendor's program uses it); on
    // another port its results can still arrive while acks, screw resets and reads are ignored
    if cfg.get("defaults_rev").and_then(Value::as_u64).unwrap_or(0) < 2 {
        let port = text(&cfg, "conn_tcpport");
        if port.trim().is_empty() || text(&cfg, "conn_host").trim() == DEFAULT_HOST {
            cfg.insert("conn_tcpport".into(), Value::String(DEFAULT_TCP_PORT.into()));
        }
        cfg.insert("defaults_rev".into(), json!(2));
    }
    let empty = |cfg: &Map<String, Value>, k: &str| cfg.get(k).and_then(Value::as_str).unwrap_or("").is_empty();
    if empty(&cfg, "salt") || empty(&cfg, "pw_hash") {
        let salt = token_hex(8);
        cfg.insert("pw_hash".into(), Value::String(hash_pw(DEFAULT_PASSWORD, &salt)));
        cfg.insert("salt".into(), Value::String(salt));
    }
    if empty(&cfg, "op_salt") || empty(&cfg, "op_hash") {
        let salt = token_hex(8);
        cfg.insert("op_hash".into(), Value::String(hash_pw(DEFAULT_OPERATOR_PASSWORD, &salt)));
        cfg.insert("op_salt".into(), Value::String(salt));
    }
    cfg
}

/// Written through a temporary file, so a crash never leaves half a settings file.
pub fn save_config(path: &Path, cfg: &Map<String, Value>) -> Result<(), String> {
    let dir = path.parent().map(Path::to_path_buf).unwrap_or_else(|| PathBuf::from("."));
    let temp = dir.join(format!(".kltcg_studio.{}.tmp", token_hex(4)));
    let text = serde_json::to_string_pretty(cfg).map_err(|e| e.to_string())?;
    let result = (|| -> std::io::Result<()> {
        let mut fh = fs::File::create(&temp)?;
        fh.write_all(text.as_bytes())?;
        fh.sync_all()?;
        drop(fh);
        fs::rename(&temp, path)
    })();
    if result.is_err() {
        let _ = fs::remove_file(&temp);
    }
    result.map_err(|e| format!("{}: {}", path.display(), crate::engine::reason(&e)))
}

pub fn text(cfg: &Map<String, Value>, key: &str) -> String {
    value_text(cfg.get(key).unwrap_or(&Value::Null))
}

pub fn flag(cfg: &Map<String, Value>, key: &str, default: bool) -> bool {
    match cfg.get(key) {
        None | Some(Value::Null) => default,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64().map(|x| x != 0.0).unwrap_or(default),
        Some(Value::String(s)) => !s.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}

/// str(value) the way Python would print a JSON scalar.
pub fn value_text(v: &Value) -> String {
    match v {
        Value::Null => String::new(),
        Value::String(s) => s.clone(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        other => other.to_string(),
    }
}
