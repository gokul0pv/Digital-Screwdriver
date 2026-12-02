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
        let mut body = HEAD.to_string();
        match fs::read(&self.path) {
            Ok(bytes) => {
                let text = String::from_utf8(bytes)
                    .map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "the part file is not UTF-8 text"))?;
                if text.starts_with("<LogEntries>") {
                    if let Some(end) = text.rfind(TAIL) {
                        body = text[..end].to_string();
                    }
                }
            }
            Err(e) if e.kind() == io::ErrorKind::NotFound => {}
            Err(e) => return Err(e),
        }
        let text = format!("{}<LogEntry>\r\n{}</LogEntry>\r\n{}", body, fields, TAIL);
        let mut temp = self.path.clone().into_os_string();
        temp.push(".tmp");
        let temp = PathBuf::from(temp);
        fs::write(&temp, text.as_bytes())?;
        fs::rename(&temp, &self.path)
    }
}

pub fn xesc(v: &str) -> String {
    v.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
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
}

impl CsvLog {
    pub fn open(dir: &Path) -> io::Result<CsvLog> {
        fs::create_dir_all(dir)?;
        let ts = chrono::Local::now().format("%Y%m%d_%H%M%S_%6f");
        let path = dir.join(format!("kltcg_data_{}.csv", ts));
        let mut file = fs::OpenOptions::new().create(true).write(true).truncate(true).open(&path)?;
        file.write_all(csv_row(&COLUMNS).as_bytes())?;
        file.flush()?;
        Ok(CsvLog { file })
    }

    pub fn write(&mut self, row: &[Value]) -> io::Result<()> {
        let cells: Vec<String> = row.iter().map(cell).collect();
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
}
