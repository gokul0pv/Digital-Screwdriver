//! The native window: a WebView2 page served from inside the exe, wired to the service.
//!
//! Page -> host: `window.ipc.postMessage(json)`. Messages with "action" go to the service;
//! messages with "host" are window chores (file pickers, profiles, title-bar theme).
//! Host -> page: `window.__studio([events])`, batched once per event-loop turn.

use std::borrow::Cow;
use std::path::PathBuf;
use std::sync::mpsc::Sender;
use std::thread;
use std::time::Duration;

use serde_json::{json, Map, Value};
use tao::dpi::{LogicalSize, PhysicalPosition};
use tao::event::{Event, StartCause, WindowEvent};
use tao::event_loop::{ControlFlow, EventLoopBuilder, EventLoopProxy};
use tao::window::{Icon, Theme, Window, WindowBuilder};
use wry::http::{header::CONTENT_TYPE, Request, Response};
use wry::{WebContext, WebViewBuilder, WebViewBuilderExtWindows, WebViewExtWindows};

use crate::config;
use crate::service::{Inbox, Outbox, Studio};

const PAGE: &str = include_str!(concat!(env!("OUT_DIR"), "/ui.html"));
const DESIGN: (f64, f64) = (1380.0, 900.0);
const DARK_BG: (u8, u8, u8, u8) = (11, 20, 36, 255);
const LIGHT_BG: (u8, u8, u8, u8) = (228, 235, 245, 255);

enum UserEvent {
    Service(String),
    Host(Value),
    ServiceStopped,
    Show,
    ForceExit,
}

pub fn message_box(title: &str, text: &str) {
    let _ = rfd::MessageDialog::new().set_title(title).set_description(text)
        .set_level(rfd::MessageLevel::Info).show();
}

/// A window handle that can cross threads, for dialogs owned by the main window.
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

fn hwnd_of(window: &Window) -> isize {
    use tao::platform::windows::WindowExtWindows;
    window.hwnd() as isize
}

fn window_icon() -> Option<Icon> {
    // 32-bit BGRA image inside the embedded .ico (the largest PNG-less entry)
    let ico: &[u8] = include_bytes!("../assets/studio.ico");
    let count = u16::from_le_bytes([ico[4], ico[5]]) as usize;
    let mut best: Option<(u32, &[u8])> = None;
    for i in 0..count {
        let e = &ico[6 + 16 * i..6 + 16 * (i + 1)];
        let size = u32::from_le_bytes([e[8], e[9], e[10], e[11]]) as usize;
        let offset = u32::from_le_bytes([e[12], e[13], e[14], e[15]]) as usize;
        let data = ico.get(offset..offset + size)?;
        if data.starts_with(b"\x89PNG") || data.len() < 40 {
            continue;
        }
        let w = u32::from_le_bytes([data[4], data[5], data[6], data[7]]);
        let bits = u16::from_le_bytes([data[14], data[15]]);
        if bits == 32 && w <= 64 && best.map(|(bw, _)| w > bw).unwrap_or(true) {
            best = Some((w, data));
        }
    }
    let (w, data) = best?;
    let header = u32::from_le_bytes([data[0], data[1], data[2], data[3]]) as usize;
    let pixels = data.get(header..header + (w * w * 4) as usize)?;
    let mut rgba = vec![0u8; pixels.len()];
    for y in 0..w as usize {
        // DIB rows run bottom-up
        let src = &pixels[(w as usize - 1 - y) * w as usize * 4..][..w as usize * 4];
        let dst = &mut rgba[y * w as usize * 4..][..w as usize * 4];
        for x in 0..w as usize {
            dst[4 * x] = src[4 * x + 2];
            dst[4 * x + 1] = src[4 * x + 1];
            dst[4 * x + 2] = src[4 * x];
            dst[4 * x + 3] = src[4 * x + 3];
        }
    }
    Icon::from_rgba(rgba, w, w).ok()
}

/// WebView2 switches: nothing in the background, one renderer.
/// KLTCG_BROWSER_ARGS adds more (for example --disable-gpu on a PC with a broken driver).
fn browser_args() -> String {
    let mut args = String::from(
        "--disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection \
         --disable-background-networking --disable-component-update --disable-sync --no-first-run \
         --disable-default-apps --disable-breakpad --renderer-process-limit=1");
    if let Ok(extra) = std::env::var("KLTCG_BROWSER_ARGS") {
        args.push(' ');
        args.push_str(&extra);
    }
    args
}

/// The page with the saved look already on <html>, so the first frame has the right colours.
fn preset_page(dark: bool) -> String {
    let cfg = config::load_config(&config::config_path(), &config::data_dir());
    let motion = config::flag(&cfg, "ui_motion", true);
    let scale = config::text(&cfg, "ui_scale").parse::<f64>().ok().filter(|s| (50.0..=250.0).contains(s));
    let margin = config::text(&cfg, "ui_margin").parse::<f64>().ok().map(|m| m.clamp(0.0, 80.0)).unwrap_or(0.0);
    let mut style = format!("--edge:{}px;", margin);
    if let Some(s) = scale {
        style.push_str(&format!("--scale:{};", s / 100.0));
    }
    let tag = format!("<html lang=\"en\" data-theme=\"{}\" data-motion=\"{}\" style=\"{}\">",
                      if dark { "dark" } else { "light" }, if motion { "on" } else { "off" }, style);
    PAGE.replacen("<html lang=\"en\">", &tag, 1)
}

fn saved_theme() -> String {
    let cfg = config::load_config(&config::config_path(), &config::data_dir());
    config::text(&cfg, "theme")
}

fn theme_of(name: &str) -> Option<Theme> {
    match name {
        "dark" => Some(Theme::Dark),
        "light" => Some(Theme::Light),
        _ => None,
    }
}

fn spawn_dialog(proxy: EventLoopProxy<UserEvent>, parent: Parent, request: Value) {
    thread::spawn(move || {
        let id = request.get("id").cloned().unwrap_or(Value::Null);
        let kind = request.get("host").and_then(Value::as_str).unwrap_or("").to_string();
        let ext = request.get("ext").and_then(Value::as_str).unwrap_or("").to_string();
        let name = request.get("name").and_then(Value::as_str).unwrap_or("").to_string();
        let mut dialog = rfd::FileDialog::new().set_parent(&parent);
        if !ext.is_empty() {
            dialog = dialog.add_filter(format!("{} file", ext.to_uppercase()), &[ext.as_str()]);
        }
        if !name.is_empty() {
            dialog = dialog.set_file_name(format!("{}.{}", name, ext));
        }
        let reply = match kind.as_str() {
            "pick_save" => json!({"path": dialog.save_file().map(|p| p.to_string_lossy().into_owned())}),
            "pick_folder" => {
                let mut d = rfd::FileDialog::new().set_parent(&parent);
                if let Some(start) = request.get("start").and_then(Value::as_str).filter(|s| !s.is_empty()) {
                    d = d.set_directory(start);
                }
                json!({"path": d.pick_folder().map(|p| p.to_string_lossy().into_owned())})
            }
            "profile_save" => match dialog.save_file() {
                None => json!({"cancelled": true}),
                Some(path) => {
                    let values = request.get("values").cloned().unwrap_or(json!({}));
                    let text = serde_json::to_string_pretty(&values).unwrap_or_default();
                    match std::fs::write(&path, text) {
                        Ok(()) => json!({"path": path.to_string_lossy()}),
                        Err(e) => json!({"error": crate::engine::reason(&e)}),
                    }
                }
            },
            "profile_load" => match dialog.pick_file() {
                None => json!({"cancelled": true}),
                Some(path) => match std::fs::read_to_string(&path) {
                    Ok(text) => match serde_json::from_str::<Value>(text.trim_start_matches('\u{feff}')) {
                        Ok(Value::Object(values)) => json!({"path": path.to_string_lossy(), "values": values}),
                        Ok(_) => json!({"error": "The profile is not a JSON object."}),
                        Err(e) => json!({"error": e.to_string()}),
                    },
                    Err(e) => json!({"error": crate::engine::reason(&e)}),
                },
            },
            _ => json!({"error": "Unknown request"}),
        };
        let mut reply = reply.as_object().cloned().unwrap_or_default();
        reply.insert("event".into(), json!("host_reply"));
        reply.insert("id".into(), id);
        let _ = proxy.send_event(UserEvent::Service(Value::Object(reply).to_string()));
    });
}

pub fn run(overrides: Map<String, Value>) {
    let event_loop = EventLoopBuilder::<UserEvent>::with_user_event().build();
    let proxy = event_loop.create_proxy();

    let service_proxy = proxy.clone();
    let out: Outbox = Box::new(move |event: Value| {
        let _ = service_proxy.send_event(UserEvent::Service(event.to_string()));
    });
    let mut studio = Studio::new(out, overrides, config::config_path(), config::data_dir());
    let inbox: Sender<Inbox> = studio.sender();
    let stopped = proxy.clone();
    thread::Builder::new().name("kltcg-service".into()).spawn(move || {
        studio.run();
        let _ = stopped.send_event(UserEvent::ServiceStopped);
    }).expect("service thread");

    let theme = saved_theme();
    let background = if theme_of(&theme) == Some(Theme::Dark) { DARK_BG } else { LIGHT_BG };

    let mut builder = WindowBuilder::new()
        .with_title("KL-TCG Studio")
        .with_inner_size(LogicalSize::new(DESIGN.0, DESIGN.1))
        .with_min_inner_size(LogicalSize::new(360.0, 420.0))
        .with_visible(false)
        .with_theme(theme_of(&theme))
        .with_background_color(background);
    if let Some(icon) = window_icon() {
        builder = builder.with_window_icon(Some(icon));
    }
    let window = match builder.build(&event_loop) {
        Ok(w) => w,
        Err(e) => {
            message_box("KL-TCG Studio", &format!("Could not open the window: {}", e));
            return;
        }
    };
    // fit the design size into the screen; a small or overscanned panel opens maximized
    if let Some(monitor) = window.current_monitor() {
        let scale = monitor.scale_factor();
        let size = monitor.size().to_logical::<f64>(scale);
        let pos = monitor.position();
        if size.width < DESIGN.0 + 40.0 || size.height < DESIGN.1 + 80.0 {
            window.set_maximized(true);
        } else {
            let outer = window.outer_size();
            let x = pos.x + (monitor.size().width as i32 - outer.width as i32) / 2;
            let y = pos.y + (monitor.size().height as i32 - outer.height as i32) / 2 - (20.0 * scale) as i32;
            window.set_outer_position(PhysicalPosition::new(x, y.max(pos.y)));
        }
    }
    // "system" follows Windows: the window knows which one that is
    let start_dark = window.theme() == Theme::Dark;
    let background = if start_dark { DARK_BG } else { background };
    window.set_background_color(Some(background));
    let parent = Parent(hwnd_of(&window));

    let data = std::env::var_os("LOCALAPPDATA").map(PathBuf::from).unwrap_or_else(std::env::temp_dir)
        .join("KltcgStudio2").join("WebView2");
    let mut context = WebContext::new(Some(data));
    let ipc_proxy = proxy.clone();
    let ipc_inbox = inbox.clone();
    let webview = WebViewBuilder::with_web_context(&mut context)
        .with_custom_protocol("studio".into(), move |_id, request: Request<Vec<u8>>| {
            let path = request.uri().path();
            let (body, mime): (Cow<'static, [u8]>, &str) = if path == "/" || path == "/index.html" {
                (Cow::Owned(preset_page(start_dark).into_bytes()), "text/html; charset=utf-8")
            } else {
                (Cow::Borrowed(b"" as &[u8]), "text/plain")
            };
            let status = if body.is_empty() { 404 } else { 200 };
            Response::builder().status(status).header(CONTENT_TYPE, mime)
                .header("Cache-Control", "no-store")
                .body(body)
                .unwrap_or_else(|_| Response::new(Cow::Borrowed(b"" as &[u8])))
        })
        .with_url("studio://localhost/")
        .with_background_color(background)
        .with_devtools(cfg!(debug_assertions) || std::env::var_os("KLTCG_DEVTOOLS").is_some())
        .with_hotkeys_zoom(false)
        .with_browser_accelerator_keys(false)
        .with_additional_browser_args(browser_args())
        .with_navigation_handler(|url| url.starts_with("http://studio.localhost") || url.starts_with("studio://"))
        .with_new_window_req_handler(|_| false)
        .with_ipc_handler(move |request: Request<String>| {
            let message = match serde_json::from_str::<Value>(request.body()) {
                Ok(v) => v,
                Err(e) => {
                    let _ = ipc_inbox.send(Inbox::Invalid(e.to_string()));
                    return;
                }
            };
            if message.get("host").is_some() {
                let _ = ipc_proxy.send_event(UserEvent::Host(message));
            } else {
                let _ = ipc_inbox.send(Inbox::Request(message));
            }
        })
        .build(&window);
    let webview = match webview {
        Ok(w) => w,
        Err(e) => {
            let _ = inbox.send(Inbox::Stop);
            message_box("KL-TCG Studio", &format!(
                "KL-TCG Studio needs the Microsoft Edge WebView2 Runtime.\n\n{}\n\nRun KltcgStudio-Setup.exe again (it installs the runtime without internet), or install it from https://go.microsoft.com/fwlink/p/?LinkId=2124703, then start the app again.", e));
            return;
        }
    };

    // show the window even if the page never says it is ready
    let fallback = proxy.clone();
    thread::spawn(move || {
        thread::sleep(Duration::from_secs(4));
        let _ = fallback.send_event(UserEvent::Show);
    });

    let mut pending: Vec<String> = Vec::new();
    let mut init: Option<String> = None;
    let mut ready = false;
    let mut loaded_once = false;
    let mut shown = false;
    let mut closing = false;

    event_loop.run(move |event, _, control_flow| {
        *control_flow = ControlFlow::Wait;
        match event {
            Event::NewEvents(StartCause::Init) => {}
            Event::UserEvent(UserEvent::Service(json)) => {
                if json.starts_with("{\"event\":\"init\"") {
                    init = Some(json.clone());
                }
                pending.push(json);
            }
            Event::UserEvent(UserEvent::Host(message)) => {
                match message.get("host").and_then(Value::as_str).unwrap_or("") {
                    "ready" => {
                        if loaded_once {
                            // the page was reloaded: hand it everything again
                            pending.clear();
                            if let Some(i) = &init {
                                pending.push(i.clone());
                            }
                            let _ = inbox.send(Inbox::Request(json!({"action": "snapshot"})));
                        }
                        loaded_once = true;
                        ready = true;
                    }
                    "show" => {
                        if !shown {
                            shown = true;
                            window.set_visible(true);
                            window.set_focus();
                        }
                    }
                    "theme" => {
                        let name = message.get("theme").and_then(Value::as_str).unwrap_or("system");
                        window.set_theme(theme_of(name));
                        let dark = message.get("dark").and_then(Value::as_bool).unwrap_or(false);
                        let bg = if dark { DARK_BG } else { LIGHT_BG };
                        window.set_background_color(Some(bg));
                    }
                    "open_folder" => {
                        if let Some(path) = message.get("path").and_then(Value::as_str) {
                            let _ = std::process::Command::new("explorer.exe").arg(path).spawn();
                        }
                    }
                    "pick_save" | "pick_folder" | "profile_save" | "profile_load" => {
                        spawn_dialog(proxy.clone(), parent, message);
                    }
                    _ => {}
                }
            }
            Event::UserEvent(UserEvent::Show) => {
                if !shown {
                    shown = true;
                    window.set_visible(true);
                }
            }
            Event::UserEvent(UserEvent::ServiceStopped) | Event::UserEvent(UserEvent::ForceExit) => {
                if closing {
                    *control_flow = ControlFlow::Exit;
                } else {
                    // the service ended on its own: tell the page
                    pending.push(json!({"event": "fatal", "title": "Controller service stopped",
                                        "text": "Restart KL-TCG Studio."}).to_string());
                }
            }
            Event::WindowEvent { event: WindowEvent::CloseRequested, .. } => {
                if !closing {
                    closing = true;
                    window.set_visible(false);
                    let _ = inbox.send(Inbox::Stop);
                    let force = proxy.clone();
                    thread::spawn(move || {
                        thread::sleep(Duration::from_secs(3));
                        let _ = force.send_event(UserEvent::ForceExit);
                    });
                }
            }
            Event::WindowEvent { event: WindowEvent::Resized(size), .. } => {
                let level = if size.width == 0 || size.height == 0 {
                    wry::MemoryUsageLevel::Low
                } else {
                    wry::MemoryUsageLevel::Normal
                };
                let _ = webview.set_memory_usage_level(level);
            }
            Event::MainEventsCleared => {
                if ready && !pending.is_empty() {
                    let batch = format!("window.__studio && window.__studio([{}])", pending.join(","));
                    pending.clear();
                    let _ = webview.evaluate_script(&batch);
                }
            }
            _ => {}
        }
    });
}
