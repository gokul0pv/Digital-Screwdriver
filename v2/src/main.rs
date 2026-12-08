//! Smart Screw Driver 2.0 (formerly KL-TCG Studio) — data logger and programmer for Kilews KL-TCG torque controllers.
//!
//!   SmartScrewDriver.exe                       the window
//!   SmartScrewDriver.exe --tcp HOST:PORT       connect to a LAN endpoint for this launch
//!   SmartScrewDriver.exe --port COM6 [--baud]  use this serial port for this launch
//!   SmartScrewDriver.exe --stdio               headless service: JSON lines on stdin/stdout

#![cfg_attr(all(windows, not(debug_assertions)), windows_subsystem = "windows")]

mod config;
mod engine;
mod protocol;
mod record;
mod service;
mod gui;

use std::io::{BufRead, Write};

use serde_json::{Map, Value};

const HELP: &str = "Smart Screw Driver 2.0 (by Gokul PV)

Usage: SmartScrewDriver [--tcp HOST:PORT | --port PORT] [--baud BAUD] [--connect] [--stdio]

  --tcp HOST:PORT   connect to this LAN endpoint for this launch only
  --port PORT       use this serial port (COM6, socket://host:port) for this launch only
  --baud BAUD       serial baud rate for this launch only
  --connect         connect at start even when automatic connection is off
  --stdio           run the controller service without a window (JSON lines on stdin/stdout)

Environment: KLTCG_CONFIG_PATH (settings file), KLTCG_DATA_DIR (logs and XML files).";

struct Args {
    overrides: Map<String, Value>,
    stdio: bool,
}

fn fail(message: &str) -> ! {
    gui::message_box("Smart Screw Driver", &format!("{}\n\n{}", message, HELP));
    eprintln!("error: {}\n\n{}", message, HELP);
    std::process::exit(2);
}

fn parse_args() -> Args {
    let mut overrides = Map::new();
    let mut stdio = false;
    let mut args = std::env::args().skip(1);
    let mut mode_set = false;
    while let Some(arg) = args.next() {
        let (name, inline) = match arg.split_once('=') {
            Some((n, v)) if n.starts_with("--") => (n.to_string(), Some(v.to_string())),
            _ => (arg.clone(), None),
        };
        let mut value = |what: &str| inline.clone().or_else(|| args.next())
            .unwrap_or_else(|| fail(&format!("{} needs {}", name, what)));
        match name.as_str() {
            "--help" | "-h" | "/?" => {
                gui::message_box("Smart Screw Driver", HELP);
                println!("{}", HELP);
                std::process::exit(0);
            }
            "--stdio" => stdio = true,
            "--connect" => {
                overrides.insert("auto_connect".into(), Value::Bool(true));
            }
            "--tcp" => {
                if mode_set {
                    fail("use either --tcp or --port");
                }
                mode_set = true;
                let v = value("HOST:PORT");
                let (host, port) = v.rsplit_once(':').unwrap_or_else(|| fail("--tcp needs HOST:PORT"));
                let ok = !host.is_empty() && port.parse::<u32>().map(|p| (1..=65535).contains(&p)).unwrap_or(false);
                if !ok {
                    fail("--tcp needs HOST:PORT");
                }
                overrides.insert("conn_mode".into(), Value::String(service::LAN.into()));
                overrides.insert("conn_host".into(), Value::String(host.trim_matches(['[', ']']).into()));
                overrides.insert("conn_tcpport".into(), Value::String(port.into()));
                overrides.insert("auto_connect".into(), Value::Bool(true));
            }
            "--port" => {
                if mode_set {
                    fail("use either --tcp or --port");
                }
                mode_set = true;
                let v = value("a port name");
                overrides.insert("conn_mode".into(), Value::String(service::SERIAL.into()));
                overrides.insert("conn_port".into(), Value::String(v));
                overrides.insert("auto_connect".into(), Value::Bool(true));
            }
            "--baud" => {
                let v = value("a baud rate");
                overrides.insert("conn_baud".into(), Value::String(v));
            }
            other => fail(&format!("unknown option {}", other)),
        }
    }
    Args { overrides, stdio }
}

fn run_stdio(overrides: Map<String, Value>) {
    let out: service::Outbox = Box::new(|event: Value| {
        let stdout = std::io::stdout();
        let mut lock = stdout.lock();
        let _ = writeln!(lock, "{}", event);
        let _ = lock.flush();
    });
    let mut studio = service::Studio::new(out, overrides, config::config_path(), config::data_dir());
    let inbox = studio.sender();
    std::thread::spawn(move || {
        let stdin = std::io::stdin();
        for line in stdin.lock().lines() {
            let line = match line {
                Ok(l) => l,
                Err(_) => break,
            };
            if line.trim().is_empty() {
                continue;
            }
            let item = match serde_json::from_str::<Value>(&line) {
                Ok(v) => service::Inbox::Request(v),
                Err(e) => service::Inbox::Invalid(e.to_string()),
            };
            if inbox.send(item).is_err() {
                return;
            }
        }
        let _ = inbox.send(service::Inbox::Stop);
    });
    studio.run();
}

fn main() {
    let args = parse_args();
    if args.stdio {
        run_stdio(args.overrides);
    } else {
        gui::run(args.overrides);
    }
}
