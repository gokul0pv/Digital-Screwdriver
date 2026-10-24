"""Builds and sends write/read commands for controller settings."""

from tkinter import messagebox
from tkinter import filedialog
import json
from ..protocol.constants import CTRL_MAP, DIR_CHOICES, JS_HALF, JS_RETRACT_DIR, JS_SEQ_COUNT, OUTPUT_RS232, REC_FIRMWARE, TP_FORMULA_SLOTS, TP_REC_SLOT, TS_READ_EXTRA, TS_TORQUE_FIELDS
from ..protocol.engine import ProtocolEngine
from ..protocol.frames import fmt_field, fnum, g, pc_stamp, validate_field
from ..protocol.units import decimals, display_to_wire, to_wire, wire_to_display


class CommandsMixin:
    """Builds and sends write/read commands for controller settings."""

    # ==================================================================
    #  Parameter read / write actions
    # ==================================================================
    def _stamp(self):
        return pc_stamp()

    def _send_simple(self, cmd, extra, tc=True):
        self.engine.send_frame(
            ProtocolEngine.build(cmd, self._stamp() + extra, trailing_comma=tc),
            source="query")

    @staticmethod
    def _carry_readback(payload, rb, rtype, read_safe):
        """Copy the controller's own values into a write payload, so fields
        the form does not show are kept instead of reset to a default."""
        lo, hi = read_safe
        for i in range(lo, min(hi + 1, len(payload), len(rb))):
            payload[i] = rb[i]
        # FIX: keep the controller's KP/KI/torque-increase/slope instead
        # of resetting them to template defaults on every step write.
        if rtype == "1":
            for w, r in TS_READ_EXTRA.items():
                if r < len(rb) and w < len(payload) and rb[r] != "":
                    payload[w] = rb[r]

    def _compose(self, ui):
        payload = list(ui["template"])
        rb = ui.get("readback")
        if rb:
            self._carry_readback(payload, rb, ui["rtype"], ui.get("read_safe", (1, 0)))
        if ui["rtype"] == "2":
            # FIX: formula from the controller, REC bits only on FW >= 2.004
            if self.formula:
                for slot, val in zip(TP_FORMULA_SLOTS, self.formula):
                    payload[slot] = val
            if rb and len(rb) > 13 and rb[13]:
                payload[TP_REC_SLOT] = rb[13]
            if self.dev_fw and self.dev_fw < REC_FIRMWARE:
                del payload[TP_REC_SLOT]
        for label, pidx, kind, choices, spec, _lo, _hi in ui["map"]:
            raw = ui["vars"][label].get().strip()
            if kind == "choice":
                raw = choices.get(raw, raw)
            elif ui["rtype"] == "1" and label in TS_TORQUE_FIELDS:
                # shown in the controller's unit, sent in kgf.cm
                ui["vars"][label].set(fmt_field(raw, kind, decimals(self.shown_unit)))
                raw = display_to_wire(raw, self.shown_unit)
            else:
                raw = fmt_field(raw, kind, spec)
                ui["vars"][label].set(raw)
            while len(payload) <= pidx:
                payload.append("0")
            payload[pidx] = raw
        if payload and payload[-1] == "":
            payload = payload[:-1]
            tc = True
        else:
            tc = False
        return payload, tc

    def _read_params(self, ui):
        idx = fmt_field(ui["idx"].get() or "1", "int", 0)
        ui["idx"].set(idx)
        self._pending_read = ui
        self._send_simple("CMD124", ["1", ui["rtype"], idx, "1"])
        if ui["rtype"] == "2":   # program writes need the calibration formula
            self._cancel("formula")
            self._jobs["formula"] = self.root.after(300, lambda: self._send_simple(
                "CMD124", ["1", "4", "0", "1"]))
        self._cons(f"Read requested: {ui['title']} #{idx}", "info")

    def _check_limits(self, ui):
        if not self.tool_limits:
            return []
        lo_r, hi_r, lo_t, hi_t = self.tool_limits
        problems = []
        v = ui["vars"]
        if "RPM" in v:
            r = fnum(v["RPM"].get(), -1)
            if r >= 0 and not (lo_r <= r <= hi_r):
                problems.append(f"RPM {r:g} is outside this tool's range {lo_r:g}-{hi_r:g}")
        unit = self.shown_unit
        for name in TS_TORQUE_FIELDS:
            if name in v:
                t = fnum(v[name].get(), -1)
                if t > 0 and not (lo_t <= to_wire(t, unit) <= hi_t):
                    problems.append(
                        f"{name} {t:g} {unit} is outside this tool's range "
                        f"{wire_to_display(lo_t, unit)}-{wire_to_display(hi_t, unit)} {unit}")
        return problems

    def _write_params(self, ui):
        # Validate EVERY field first. The controller appears to accept or
        # reject a frame as a whole, so a single malformed value means the
        # write silently does nothing - which reads as "it only wrote some
        # of my changes".
        problems = []
        for label, _pidx, kind, _ch, spec, lo, hi in ui["map"]:
            if kind == "choice":
                continue
            value = ui["vars"][label].get()
            if ui["rtype"] == "1" and label in TS_TORQUE_FIELDS:
                # the limits are kgf.cm: check the value that will be sent
                ui["vars"][label].set(fmt_field(value, kind, decimals(self.shown_unit)))
                value = display_to_wire(ui["vars"][label].get(), self.shown_unit)
            else:
                ui["vars"][label].set(fmt_field(value, kind, spec))
                value = ui["vars"][label].get()
            err = validate_field(value, kind, lo, hi)
            if err and ui["rtype"] == "1" and label in TS_TORQUE_FIELDS:
                err += " kgf.cm"
            if err:
                problems.append(f"\u2022 {label}: {err}")
        problems += [f"\u2022 {p}" for p in self._check_limits(ui)]
        if ui["rtype"] == "2" and not self.formula:
            problems.append("\u2022 Press 'Read from controller' first: a program "
                            "write also carries the calibration formula, which "
                            "must be the controller's own values")

        payload, tc = self._compose(ui)
        frame = ProtocolEngine.build(ui["wcmd"], self._stamp() + payload,
                                      trailing_comma=tc)
        ui["preview"].set(frame)

        if problems:
            messagebox.showerror(
                "Write blocked",
                "These values would make the controller reject the whole "
                "frame, so nothing would change:\n\n" + "\n".join(problems))
            return

        if messagebox.askyesno(
                "Write to controller",
                f"Send this to the REAL controller?\n\n{frame}\n\n"
                "Every value above is shown exactly as it will be transmitted."):
            self.engine.send_frame(frame, source="write")

    def _js_payloads(self, job_var, seq_vars, retdir_var, force_var, rpm_var):
        """FIX: two CMD123 payloads (halves) with TP/TR pairs - see JS notes."""
        job = fmt_field(job_var.get() or "1", "int", 0)
        tail = [DIR_CHOICES.get(retdir_var.get(), "0"),
                fmt_field(force_var.get() or "5", "int", 0),
                fmt_field(rpm_var.get() or "500", "int", 0), "1"]
        rep_vars = self.js_vars["tr"]
        out = []
        for half in (0, 1):
            payload = ["1", job, str(half)]
            for i in range(half * JS_HALF, half * JS_HALF + JS_HALF):
                payload += [fmt_field(seq_vars[i].get() or "0", "int", 0),
                            fmt_field(rep_vars[i].get() or "0", "int", 0)]
            out.append(payload + tail)
        return out

    def _write_js(self, job_var, seq_vars, retdir_var, force_var, rpm_var):
        problems = []
        for i in range(JS_SEQ_COUNT):
            for name, var, hi in (("program", seq_vars[i], 99),
                                  ("repeat", self.js_vars["tr"][i], 99)):
                err = validate_field(var.get() or "0", "int", 0, hi)
                if err:
                    problems.append(f"\u2022 Seq {i + 1} {name}: {err}")
        err = validate_field(force_var.get() or "5", "int", 0, 9)
        if err:
            problems.append(f"\u2022 Retract force: {err}")
        if problems:
            messagebox.showerror("Write blocked", "\n".join(problems[:15]))
            return
        frames = [ProtocolEngine.build("CMD123", self._stamp() + p)
                  for p in self._js_payloads(job_var, seq_vars, retdir_var,
                                             force_var, rpm_var)]
        preview = frames[0] if len(frames[0]) < 260 else frames[0][:260] + " \u2026"
        if messagebox.askyesno(
                "Write Job Sequence",
                f"Send this job-sequence write (2 frames, 1 s apart)?\n\n{preview}\n\n"
                f"Reverse button direction will be set to "
                f"{retdir_var.get()} (field {JS_RETRACT_DIR} = "
                f"{DIR_CHOICES.get(retdir_var.get(),'0')})."):
            self.engine.send_frame(frames[0], source="write")

            def second_half():
                # rebuild so the timestamp is current, like the vendor's timer
                p = self._js_payloads(job_var, seq_vars, retdir_var,
                                      force_var, rpm_var)[1]
                self.engine.send_frame(
                    ProtocolEngine.build("CMD123", self._stamp() + p),
                    source="write")
            self.root.after(1000, second_half)

    def _read_js(self):
        job = fmt_field(self.js_vars["job"].get() or "1", "int", 0)
        self.js_vars["job"].set(job)
        self._send_simple("CMD124", ["1", "3", job, "1"])
        self._cons(f"Read requested: Job Sequence #{job}", "info")

    def _apply_job_readback(self, payload):
        """ANS124 sel 3: [1] job, [2] count, [3] block start (1 or 26), then
        (TP, TR, x) triplets; retract dir/force/rpm are the 5th-3rd last."""
        if not hasattr(self, "js_vars"):
            return
        count = int(fnum(g(payload, 2)))
        start = g(payload, 3)
        if self.dev_fw and self.dev_fw <= 1.011:
            base, n = 0, min(count, JS_SEQ_COUNT)
        else:
            base, n = (JS_HALF if start == "26" else 0), JS_HALF
        for k in range(n):
            tp, tr = g(payload, 4 + 3 * k), g(payload, 5 + 3 * k)
            if tp != "":
                self.js_vars["tp"][base + k].set(str(int(fnum(tp))))
                self.js_vars["tr"][base + k].set(str(int(fnum(tr))))
        if len(payload) >= 5:
            inv = {v: k for k, v in DIR_CHOICES.items()}
            self.js_vars["dir"].set(inv.get(payload[-5], self.js_vars["dir"].get()))
            self.js_vars["force"].set(payload[-4])
            self.js_vars["rpm"].set(payload[-3])
        self.js_note.configure(
            text=f"Loaded job {g(payload, 1)} from controller ({count} sequences).")

    def _write_ctrl(self):
        # start from the raw grid so untouched slots keep the controller's
        # own values, then overlay the two fields we can name confidently
        payload = [fmt_field(v.get() or "0", "int", 0) for v in self.ctrl_raw][:16]
        while len(payload) < 16:
            payload.append("0")
        for label, pidx, kind, choices, spec, _lo, _hi in CTRL_MAP:
            raw = self.ctrl_w[label].get().strip()
            if kind == "choice":
                raw = choices.get(raw, raw)
            else:
                raw = fmt_field(raw, kind, spec)
            payload[pidx] = raw
        frame = ProtocolEngine.build("CMD103", self._stamp() + payload,
                                      trailing_comma=False)
        warn = ""
        if payload[7] != OUTPUT_RS232:
            warn = ("WARNING: Output Select is not RS232. The controller will "
                    "stop talking on this cable after the write.\n\n")
        if messagebox.askyesno(
                "Write controller settings",
                f"{warn}Send this to the REAL controller?\n\n{frame}\n\n"
                "Press Read first so untouched fields keep the controller's "
                "own values.", icon="warning" if warn else "question"):
            self.engine.send_frame(frame, source="write")

    # ---- profiles (local JSON, unaffected by the read-back bug fixes) --
    def _save_profile(self, title, varmap):
        path = filedialog.asksaveasfilename(
            defaultextension=".json", filetypes=[("Profile", "*.json")],
            initialfile=title.replace(" ", "_") + ".json")
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            json.dump({k: v.get() for k, v in varmap.items()}, f, indent=2)
        messagebox.showinfo("Saved", f"Profile written to:\n{path}")

    def _load_profile(self, title, varmap):
        path = filedialog.askopenfilename(filetypes=[("Profile", "*.json")])
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as fh:   # FIX: file was left open
                data = json.load(fh)
        except Exception as exc:
            messagebox.showerror("Load failed", str(exc))
            return
        for k, v in data.items():
            if k in varmap:
                varmap[k].set(v)
