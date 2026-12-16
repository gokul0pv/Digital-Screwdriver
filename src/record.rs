//! Result files: the vendor-format part XML, CSV rows and exports (port of logic/recording.py).

use std::fs;
use std::io::{self, Write};
use std::path::{Path, PathBuf};

use serde_json::Value;

pub const COLUMNS: [&str; 15] = ["No", "Recv Time", "Device Count", "Tool ID", "Time", "Torque",
    "Unit", "Thread", "Status", "Screw Count", "Inc/Dec", "Barcode", "Job", "Seq", "Program"];

/// <serial>.xml exactly like the vendor app writes it: no declaration, no indent, CRLF line
/// ends, no newline after </LogEntries>. The whole file is rewritten through a temporary file
/// on every result, so it is complete and well-formed at all times.
pub struct PartXml {
    pub path: PathBuf,
}

const HEAD: &str = "<LogEntries>\r\n";
const TAIL: &str = "</LogEntries>";

impl PartXml {
    pub fn append(&self, fields: &str) -> io::Result<()> {
        self.append_many(&[fields.to_string()])
    }

    /// The fields of every <LogEntry> in a part file, oldest first (a missing file has none).
    pub fn entries(path: &Path) -> io::Result<Vec<String>> {
        let bytes = match retry(|| fs::read(path)) {
            Ok(b) => b,
            Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(Vec::new()),
            Err(e) => return Err(e),
        };
        let text = String::from_utf8(bytes)
            .map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "the part file is not UTF-8 text"))?;
        let mut out = Vec::new();
        let mut rest = text.as_str();
        while let Some(a) = rest.find("<LogEntry>\r\n") {
            let from = a + "<LogEntry>\r\n".len();
            let Some(b) = rest[from..].find("</LogEntry>") else { break };
            out.push(rest[from..from + b].to_string());
            rest = &rest[from + b + "</LogEntry>".len()..];
        }
        Ok(out)
    }

    /// Adds entries in one rewrite: all of them reach the file, or none.
    pub fn append_many(&self, entries: &[String]) -> io::Result<()> {
        let mut body = HEAD.to_string();
        match retry(|| fs::read(&self.path)) {
            Ok(bytes) => {
                let text = String::from_utf8(bytes)
                    .map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "the part file is not UTF-8 text"))?;
                // a BOM or a blank line in front (file touched by another program) is still ours
                let lead = text.trim_start_matches('\u{feff}').trim_start();
                match lead.rfind(TAIL).filter(|_| lead.starts_with("<LogEntries>")) {
                    Some(end) => body = lead[..end].to_string(),
                    None if lead.is_empty() => {}
                    None => {
                        // not a part file we can extend: keep it aside instead of writing over it
                        let mut aside = self.path.clone().into_os_string();
                        aside.push(format!(".damaged-{}", chrono::Local::now().format("%Y%m%d-%H%M%S")));
                        retry(|| fs::rename(&self.path, &aside))?;
                    }
                }
            }
            Err(e) if e.kind() == io::ErrorKind::NotFound => {}
            Err(e) => return Err(e),
        }
        for fields in entries {
            body.push_str(&format!("<LogEntry>\r\n{}</LogEntry>\r\n", fields));
        }
        let text = format!("{}{}", body, TAIL);
        let mut temp = self.path.clone().into_os_string();
        temp.push(".tmp");
        let temp = PathBuf::from(temp);
        fs::write(&temp, text.as_bytes())?;
        // a share file the pick-up program has open for a moment refuses the swap: try again
        retry(|| fs::rename(&temp, &self.path)).map_err(|e| {
            let _ = fs::remove_file(&temp);
            e
        })
    }
}

/// A file the pick-up program holds open for a moment: access denied (5), sharing (32) or lock
/// (33) violation. Rust reports 32/33 as an uncategorised error, so the raw code is checked.
fn busy(e: &io::Error) -> bool {
    matches!(e.raw_os_error(), Some(5) | Some(32) | Some(33)) || e.kind() == io::ErrorKind::PermissionDenied
}

/// Tries `op` up to 11 times, 100 ms apart, while the file is busy.
fn retry<T>(mut op: impl FnMut() -> io::Result<T>) -> io::Result<T> {
    let mut tries = 0;
    loop {
        match op() {
            Err(e) if tries < 10 && busy(&e) => {
                tries += 1;
                std::thread::sleep(std::time::Duration::from_millis(100));
            }
            r => return r,
        }
    }
}

pub fn xesc(v: &str) -> String {
    v.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

const STATUS: usize = 8;

/// NG exactly like the counters: not OK / OKALL, and an N in the status.
pub fn is_ng(status: &str) -> bool {
    let up = status.trim_end_matches('_').to_uppercase();
    !up.contains("OKALL") && up != "OK" && up.contains('N')
}

/// The rows that go into a saved file. With NG hidden the No. column is renumbered, so the
/// file shows no gaps where NG results were.
pub fn saved_rows(records: &[Vec<Value>], hide_ng: bool) -> Vec<Vec<Value>> {
    if !hide_ng {
        return records.to_vec();
    }
    records.iter()
        .filter(|row| !is_ng(&row.get(STATUS).map(cell).unwrap_or_default()))
        .enumerate()
        .map(|(i, row)| {
            let mut row = row.clone();
            if let Some(no) = row.first_mut() {
                *no = Value::from(i + 1);
            }
            row
        })
        .collect()
}

pub fn cell(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Null => String::new(),
        other => other.to_string(),
    }
}

/// One CSV line like Python's csv.writer (minimal quoting, CRLF).
pub fn csv_row<S: AsRef<str>>(fields: &[S]) -> String {
    let mut out = Vec::with_capacity(fields.len());
    for f in fields {
        let f = f.as_ref();
        if f.contains([',', '"', '\r', '\n']) || (fields.len() == 1 && f.is_empty()) {
            out.push(format!("\"{}\"", f.replace('"', "\"\"")));
        } else {
            out.push(f.to_string());
        }
    }
    out.join(",") + "\r\n"
}

pub fn save_csv(path: &Path, records: &[Vec<Value>]) -> io::Result<()> {
    let mut text = csv_row(&COLUMNS);
    for row in records {
        let cells: Vec<String> = row.iter().map(cell).collect();
        text.push_str(&csv_row(&cells));
    }
    write_atomic(path, text.as_bytes())
}

pub fn save_xml(path: &Path, records: &[Vec<Value>]) -> io::Result<()> {
    let nl = if cfg!(windows) { "\r\n" } else { "\n" };
    let keys: Vec<String> = COLUMNS.iter().map(|c| c.replace([' ', '/'], "_")).collect();
    let mut text = format!("<?xml version=\"1.0\" encoding=\"UTF-8\"?>{nl}<LogEntries>{nl}");
    for row in records {
        text.push_str(&format!("  <LogEntry>{nl}"));
        for (k, v) in keys.iter().zip(row) {
            text.push_str(&format!("    <{k}>{}</{k}>{nl}", xesc(&cell(v))));
        }
        text.push_str(&format!("  </LogEntry>{nl}"));
    }
    text.push_str(&format!("</LogEntries>{nl}"));
    write_atomic(path, text.as_bytes())
}

fn write_atomic(path: &Path, bytes: &[u8]) -> io::Result<()> {
    let mut fh = fs::File::create(path)?;
    fh.write_all(bytes)?;
    fh.flush()
}

/// An open auto-save CSV file.
pub struct CsvLog {
    file: fs::File,
    rows: usize,
}

impl CsvLog {
    pub fn open(dir: &Path) -> io::Result<CsvLog> {
        fs::create_dir_all(dir)?;
        let ts = chrono::Local::now().format("%Y%m%d_%H%M%S_%6f");
        let path = dir.join(format!("kltcg_data_{}.csv", ts));
        let mut file = fs::OpenOptions::new().create(true).write(true).truncate(true).open(&path)?;
        file.write_all(csv_row(&COLUMNS).as_bytes())?;
        file.flush()?;
        Ok(CsvLog { file, rows: 0 })
    }

    /// One result. `renumber` (NG hidden) makes the No. column count this file's rows.
    pub fn write(&mut self, row: &[Value], renumber: bool) -> io::Result<()> {
        self.rows += 1;
        let mut cells: Vec<String> = row.iter().map(cell).collect();
        if renumber && !cells.is_empty() {
            cells[0] = self.rows.to_string();
        }
        self.file.write_all(csv_row(&cells).as_bytes())?;
        self.file.flush()
    }
}

/// Keep only letters, digits, '-' and '_' for a file name.
pub fn safe_name(code: &str) -> String {
    let s: String = code.chars().filter(|c| c.is_alphanumeric() || *c == '-' || *c == '_').collect();
    if s.is_empty() { "SESSION".into() } else { s }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn csv_quoting() {
        assert_eq!(csv_row(&["a", "b,c", "d\"e"]), "a,\"b,c\",\"d\"\"e\"\r\n");
        assert_eq!(safe_name("AB/12 x"), "AB12x");
        assert_eq!(safe_name("///"), "SESSION");
    }

    #[test]
    fn part_file_with_bom_is_extended_and_a_foreign_file_is_kept_aside() {
        let dir = std::env::temp_dir().join(format!("kltcg_rec_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        let path = dir.join("P1.xml");
        fs::write(&path, "\u{feff}\r\n<LogEntries>\r\n<LogEntry>\r\nA</LogEntry>\r\n</LogEntries>").unwrap();
        PartXml { path: path.clone() }.append("B").unwrap();
        assert_eq!(fs::read_to_string(&path).unwrap(),
                   "<LogEntries>\r\n<LogEntry>\r\nA</LogEntry>\r\n<LogEntry>\r\nB</LogEntry>\r\n</LogEntries>");
        let other = dir.join("P2.xml");
        fs::write(&other, "not a part file").unwrap();
        PartXml { path: other.clone() }.append("C").unwrap();
        assert_eq!(fs::read_to_string(&other).unwrap(), "<LogEntries>\r\n<LogEntry>\r\nC</LogEntry>\r\n</LogEntries>");
        let kept: Vec<_> = fs::read_dir(&dir).unwrap().filter_map(|e| e.ok())
            .filter(|e| e.file_name().to_string_lossy().starts_with("P2.xml.damaged-")).collect();
        assert_eq!(kept.len(), 1);
        assert_eq!(fs::read_to_string(kept[0].path()).unwrap(), "not a part file");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn ng_is_the_counters_rule() {
        for ok in ["OK", "OK___", "OKALL", "okall", ""] {
            assert!(!is_ng(ok), "{ok}");
        }
        for ng in ["NG-F", "1NG-F", "NG", "ng-t"] {
            assert!(is_ng(ng), "{ng}");
        }
    }

    #[test]
    fn hidden_ng_rows_are_dropped_and_renumbered() {
        let row = |n: i64, status: &str| -> Vec<Value> {
            let mut r: Vec<Value> = (0..15).map(|_| Value::from("x")).collect();
            r[0] = Value::from(n);
            r[STATUS] = Value::from(status);
            r
        };
        let records = vec![row(1, "OK"), row(2, "1NG-F"), row(3, "OK"), row(4, "OKALL")];
        assert_eq!(saved_rows(&records, false), records);
        let kept = saved_rows(&records, true);
        let summary: Vec<(String, String)> = kept.iter().map(|r| (cell(&r[0]), cell(&r[STATUS]))).collect();
        assert_eq!(summary, vec![("1".into(), "OK".into()), ("2".into(), "OK".into()), ("3".into(), "OKALL".into())]);
    }
}
