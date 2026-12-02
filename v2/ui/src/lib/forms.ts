// Controller forms: field values live in app.drafts["form/label"]; the service overwrites
// them when it reads the controller, the person edits them before a write.

import { app, toast } from "./store.svelte";
import { host, send } from "./bridge";

export function fields(form: string) {
  return app.forms[form] ?? [];
}

export function values(form: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const f of fields(form)) out[f.label] = app.drafts[`${form}/${f.label}`] ?? "";
  return out;
}

export function read(form: string) {
  send({ action: "read", form, values: values(form) });
}

export function write(form: string) {
  send({ action: "write", form, values: values(form) });
}

/** Same torque, other unit: convert the typed numbers like the controller's own software. */
export function convertTorque(form: string, labels: string[], from: string, to: string) {
  const a = app.units[from], b = app.units[to];
  if (!a || !b || from === to) return;
  for (const label of labels) {
    const key = `${form}/${label}`;
    const v = parseFloat(app.drafts[key] ?? "");
    if (Number.isFinite(v)) app.drafts[key] = (v * a.to_wire * b.from_wire).toFixed(b.decimals);
  }
}

export async function saveProfile(form: string, title: string) {
  const data = values(form);
  if ("Unit" in data) {
    data["Torque Unit"] = data["Unit"]; // 1.x profiles use this key
    delete data["Unit"];
  }
  for (const k of Object.keys(data)) if (k === "Read index") delete data[k];
  const reply = await host({ host: "profile_save", ext: "json", name: title.replace(/\s+/g, "-"), values: data });
  if (reply.error) toast("Profile not saved", String(reply.error), "error");
  else if (reply.path) toast("Profile saved", String(reply.path), "success");
}

export async function loadProfile(form: string) {
  const reply = await host({ host: "profile_load", ext: "json" });
  if (reply.error) {
    toast("Profile could not be opened", String(reply.error), "error");
    return;
  }
  const data = reply.values as Record<string, unknown> | undefined;
  if (!data) return;
  const labels = new Set(fields(form).map((f) => f.label));
  let applied = 0;
  // the unit first, so the torque numbers that follow are read in it
  const entries = Object.entries(data).sort(([a], [b]) => (a.includes("Unit") ? -1 : b.includes("Unit") ? 1 : 0));
  for (const [k, v] of entries) {
    const label = k === "Torque Unit" && labels.has("Unit") ? "Unit" : k;
    if (labels.has(label) && label !== "Read index") {
      app.drafts[`${form}/${label}`] = String(v ?? "");
      applied++;
    }
  }
  toast(applied ? "Profile loaded" : "Nothing loaded", applied ? `${String(reply.path)} · ${applied} values. Press Write to send them.` : "The file has no values for this form.", applied ? "success" : "warning");
}
