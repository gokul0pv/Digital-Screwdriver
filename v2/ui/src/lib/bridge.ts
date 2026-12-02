// Page <-> exe. Inside the app, window.ipc carries JSON to Rust and Rust calls
// window.__studio([events]). Opened in a plain browser, a built-in demo plays the controller.

import {
  app, log, live, toast, text, toRow, MAX_CONSOLE, MAX_ROWS, type Page, type Field, type Unit,
} from "./store.svelte";
import { applyAppearance } from "./appearance";

declare global {
  interface Window {
    ipc?: { postMessage(message: string): void };
    __studio?: (events: unknown[]) => void;
  }
}

type Message = Record<string, unknown>;
const isLive = () => typeof window.ipc?.postMessage === "function";
let demo: { request(msg: Message): void; host(msg: Message): Message } | null = null;

export function send(msg: Message) {
  if (isLive()) window.ipc!.postMessage(JSON.stringify(msg));
  else demo?.request(msg);
}

let nextId = 1;
const waiting = new Map<number, (reply: Message) => void>();

/** Window chores (file pickers, profiles); resolves with the host's reply. */
export function host(msg: Message): Promise<Message> {
  const id = nextId++;
  return new Promise((resolve) => {
    if (!isLive()) {
      resolve(demo ? demo.host(msg) : { cancelled: true });
      return;
    }
    waiting.set(id, resolve);
    window.ipc!.postMessage(JSON.stringify({ ...msg, id }));
  });
}

export function hostNotify(msg: Message) {
  if (isLive()) window.ipc!.postMessage(JSON.stringify(msg));
}

function applyState(values: Record<string, unknown>) {
  for (const [key, value] of Object.entries(values)) {
    app.st[key] = value;
    if (key in app.drafts) app.drafts[key] = text(value);
    if (key === "theme") applyAppearance({ theme: text(value) });
  }
}

function addResult(cells: unknown[]) {
  const row = toRow(cells);
  log.rows.push(row);
  if (log.rows.length > MAX_ROWS) log.rows.splice(0, log.rows.length - MAX_ROWS);
  app.resultVersion++;
  app.recent = [row, ...app.recent].slice(0, 8);
  app.last = row;
  app.pulse++;
}

export function handle(events: unknown[]) {
  for (const raw of events) {
    const e = raw as Message;
    try {
      switch (e.event) {
        case "init": {
          app.forms = e.forms as Record<string, Field[]>;
          app.units = e.units as Record<string, Unit>;
          app.connection = e.connection as Record<string, unknown>;
          app.preferences = e.preferences as Record<string, unknown>;
          app.version = text(e.version);
          const drafts: Record<string, string> = {};
          for (const [form, fields] of Object.entries(app.forms))
            for (const f of fields) drafts[`${form}/${f.label}`] = text(app.st[`${form}/${f.label}`] ?? f.value);
          app.drafts = drafts;
          applyAppearance(app.preferences);
          app.ready = true;
          app.fatal = false;
          // two frames: the dashboard is laid out and painted before the window appears
          requestAnimationFrame(() => requestAnimationFrame(() => {
            document.documentElement.classList.add("ready");
            hostNotify({ host: "show" });
          }));
          break;
        }
        case "state":
          applyState(e.values as Record<string, unknown>);
          break;
        case "snapshot": {
          applyState(e.values as Record<string, unknown>);
          log.rows = [];
          app.recent = [];
          for (const cells of (e.results as unknown[][]) ?? []) addResult(cells);
          app.pulse = 0;
          live.curve = (e.curve as [number, number][]) ?? [];
          app.headers = (e.headers as Record<string, number>) ?? {};
          break;
        }
        case "result":
          addResult(e.row as unknown[]);
          break;
        case "clear_results":
          log.rows = [];
          app.recent = [];
          app.last = null;
          app.resultVersion++;
          break;
        case "curve":
          live.curve = e.points as [number, number][];
          break;
        case "frames": {
          for (const line of e.lines as string[]) log.console.push(line);
          if (log.console.length > MAX_CONSOLE) log.console.splice(0, log.console.length - MAX_CONSOLE);
          app.headers = e.headers as Record<string, number>;
          app.consoleVersion++;
          break;
        }
        case "confirm":
          app.confirm = { id: Number(e.id), title: text(e.title), text: text(e.text) };
          break;
        case "notice": {
          const title = text(e.title);
          const body = text(e.text);
          if (title === "Sign-in failed" || body === "Invalid role or password.") app.pendingPage = null;
          if (title === "Preferences saved" && pendingPrefs) {
            app.preferences = { ...app.preferences, ...pendingPrefs };
            applyAppearance(app.preferences);
            pendingPrefs = null;
          }
          toast(title, body, (text(e.level) || "info") as "error" | "success" | "info");
          break;
        }
        case "ports":
          app.ports = (e.ports as string[]) ?? [];
          break;
        case "fatal":
          app.fatal = true;
          toast(text(e.title), text(e.text), "error");
          break;
        case "host_reply": {
          const done = waiting.get(Number(e.id));
          waiting.delete(Number(e.id));
          done?.(e);
          break;
        }
      }
    } catch (error) {
      console.error(error);
      toast("Display error", String(error), "warning");
    }
  }
}

let pendingPrefs: Record<string, unknown> | null = null;
export function savePreferences(values: Record<string, unknown>) {
  pendingPrefs = values;
  send({ action: "preferences", values });
}

export async function start() {
  window.__studio = handle;
  const params = new URLSearchParams(location.search);
  if (isLive()) {
    window.ipc!.postMessage(JSON.stringify({ host: "ready" }));
    return;
  }
  const { createDemo } = await import("./demo");
  demo = createDemo(handle, params);
  const page = params.get("page") as Page | null;
  if (page) app.page = page;
}
