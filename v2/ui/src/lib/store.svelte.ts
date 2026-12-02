// All UI state, fed by service events (see handle()).

export type Field = { label: string; value: string; choices: string[] };
export type Unit = { to_wire: number; from_wire: number; decimals: number };
export type Level = "error" | "success" | "info" | "warning";
export type Toast = { id: number; title: string; text: string; level: Level };
export type Page = "dashboard" | "log" | "torque" | "connection" | "engineering" | "console" | "preferences";
export type Role = "" | "operator" | "engineer";
export type Ask = {
  title: string;
  text: string;
  icon: string;
  primary: string;
  danger?: boolean;
  mono?: boolean;
  resolve: (ok: boolean) => void;
};
export type Row = {
  no: string; time: string; count: string; tool: string; ftime: string; torque: string; unit: string;
  thread: string; status: string; screw: string; incdec: string; barcode: string; job: string; seq: string;
  prog: string; kind: Verdict; key: number;
};
export type Verdict = "pass" | "fail" | "batch" | "reverse" | "neutral";

export const MAX_ROWS = 50_000;
export const MAX_CONSOLE = 400;

export const app = $state({
  ready: false,
  fatal: false,
  version: "",
  forms: {} as Record<string, Field[]>,
  units: {} as Record<string, Unit>,
  connection: {} as Record<string, unknown>,
  preferences: {} as Record<string, unknown>,
  st: {} as Record<string, unknown>,
  drafts: {} as Record<string, string>,
  page: "dashboard" as Page,
  drawer: false,
  pendingPage: null as Page | null,
  signIn: null as null | { required: Role },
  confirm: null as null | { id: number; title: string; text: string },
  ask: null as Ask | null,
  toasts: [] as Toast[],
  ports: [] as string[],
  resultVersion: 0,
  consoleVersion: 0,
  pulse: 0,
  last: null as Row | null,
  recent: [] as Row[],
  headers: {} as Record<string, number>,
  dark: false,
  motion: true,
  // the screwdriver replays each tightening; the result panel follows it
  running: false,
  runTorque: null as number | null,
});

// Large, append-only lists stay outside the reactive proxy; a version number signals change.
export const log = { rows: [] as Row[], console: [] as string[] };
export const live = $state({ curve: [] as [number, number][] });

export function text(v: unknown): string {
  if (v === null || v === undefined) return "";
  if (typeof v === "string") return v;
  if (typeof v === "boolean") return v ? "True" : "False";
  return String(v);
}

export function st(key: string, fallback = ""): string {
  const v = text(app.st[key]);
  return v.length ? v : fallback;
}

/** "value  ·  detail" metrics from the service. */
export function metric(key: string): { value: string; detail: string } {
  const raw = st(key);
  const i = raw.indexOf("  ·  ");
  if (i >= 0) return { value: raw.slice(0, i) || "—", detail: raw.slice(i + 5) };
  return { value: raw || "—", detail: "" };
}

export function verdictOf(status: string): Verdict {
  const up = status.toUpperCase();
  if (!up) return "neutral";
  if (up.includes("OKALL")) return "batch";
  if (up.startsWith("REV")) return "reverse";
  if (up.startsWith("OK")) return "pass";
  if (up.includes("N")) return "fail";
  return "neutral";
}

export function verdictText(status: string): string {
  return status.toUpperCase() === "OKALL" ? "OK ALL" : status;
}

let rowKey = 0;
export function toRow(cells: unknown[]): Row {
  const c = cells.map(text);
  return {
    no: c[0], time: c[1], count: c[2], tool: c[3], ftime: c[4], torque: c[5], unit: c[6], thread: c[7],
    status: c[8], screw: c[9], incdec: c[10], barcode: c[11], job: c[12], seq: c[13], prog: c[14],
    kind: verdictOf(c[8] ?? ""), key: ++rowKey,
  };
}

let toastId = 0;
const timers = new Map<number, ReturnType<typeof setTimeout>>();

export function toast(title: string, body: string, level: Level = "info") {
  // the same message twice in a row is shown once
  const top = app.toasts[app.toasts.length - 1];
  if (top && top.title === title && top.text === body && top.level === level) return;
  const id = ++toastId;
  app.toasts = [...app.toasts.slice(-3), { id, title, text: body, level }];
  const ms = level === "error" ? 12000 : level === "warning" ? 8000 : 4500;
  timers.set(id, setTimeout(() => dismiss(id), ms));
}

export function dismiss(id: number) {
  clearTimeout(timers.get(id));
  timers.delete(id);
  app.toasts = app.toasts.filter((t) => t.id !== id);
}

export function ask(options: Omit<Ask, "resolve">): Promise<boolean> {
  return new Promise((resolve) => {
    if (app.ask) app.ask.resolve(false);
    app.ask = { ...options, resolve };
  });
}

export const ACCESS: Partial<Record<Page, Role>> = {
  torque: "operator",
  connection: "engineer",
  engineering: "engineer",
  console: "engineer",
  preferences: "engineer",
};

export function role(): Role {
  return st("role") as Role;
}

export function allowed(page: Page): boolean {
  const need = ACCESS[page];
  const r = role();
  return !need || r === "engineer" || r === need;
}

export function go(page: Page) {
  app.drawer = false;
  if (!app.ready && page !== "dashboard") return;
  if (!allowed(page)) {
    app.pendingPage = page;
    app.signIn = { required: ACCESS[page] ?? "" };
    return;
  }
  app.page = page;
}

export function linkStatus(): string {
  const link = app.st["link"] as { status?: string } | undefined;
  return link?.status ?? "searching";
}

export function linkText(): string {
  const link = app.st["link"] as { text?: string } | undefined;
  return link?.text ?? "Starting…";
}
