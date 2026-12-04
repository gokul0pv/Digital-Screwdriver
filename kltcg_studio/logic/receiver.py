"""Turns incoming frames into UI and log updates."""

import queue
from ..protocol.constants import ANS108_START_SIGNAL, ANS108_TO_CMD103, CTRL_MAP, D100, INCDEC, OPERATION_MODE, R100, TOOL_STOP, TORQUE_UNITS, TS_TORQUE_FIELDS
from ..protocol.frames import clean_sn, fnum, g, req101_barcode
from ..protocol.units import DATA100_TO_SETTING, wire_to_display
from .feedback import GOOD
from .recording import is_ng


class ReceiverMixin:
    """Turns incoming frames into UI and log updates."""

    # ==================================================================
    #  Frame handling
    # ==================================================================
    def _pump(self):
        try:
            while True:
                item = self.q.get_nowait()
                kind = item[0]
                if kind == "rx":
                    _, body, hdr, trunc = item
                    self._on_rx(body, hdr, trunc)
                elif kind == "tx":
                    _, frame, src = item
                    if not self.pause_var.get():
                        if not (self.hide_hb.get() and src == "auto-ack"):
                            self._cons(f"TX [{src}] {frame}", "tx")
                elif kind == "err":
                    self._cons(item[1], "err")
                elif kind == "detect_try":
                    self._on_detect_try(item[1])
                elif kind == "detect":
                    self._on_detect(item[1], item[2])
                elif kind == "lost":
                    self._on_lost(item[1])
        except queue.Empty:
            pass
        self._jobs["pump"] = self.root.after(60, self._pump)

    def _on_rx(self, body, hdr, truncated):
        if not self.pause_var.get():
            hb = hdr in ("REQ100",) or (hdr == "DATA100" and self._is_repeat(body))
            if not (self.hide_hb.get() and hb):
                tag = "warn" if truncated else "rx"
                suffix = "   <TRUNCATED FRAME>" if truncated else ""
                self._cons(f"RX {{{body}}}{suffix}", tag)
        self._update_headers()

        if truncated:
            return
        parts = body.split(",")
        if len(parts) < {"REQ100": 25, "DATA100": 26, "DATA101": 3}.get(hdr, 1):
            return
        if hdr == "REQ100":
            self._on_req100(parts)
        elif hdr == "DATA100":
            self._on_data100(parts)
        elif hdr == "DATA101":
            self._on_data101(parts)
        elif hdr == "REQ101":
            self._on_req101(parts, body)
        elif hdr == "ANS151":
            self._on_ans151(parts)
        elif hdr == "ANS124":
            self._apply_readback(parts[9:])
        elif hdr == "ANS116":
            self._on_ans116(parts)
        elif hdr == "ANS108":
            self._on_ans108(parts)
        elif hdr.startswith("ANS"):
            self._cons(f"{hdr} acknowledged", "info")
            self._after_write_ack(hdr)

    def _is_repeat(self, body):
        parts = body.split(",")
        return self._result_key(parts) == self.last_device_count

    @staticmethod
    def _result_key(parts):
        return (clean_sn(g(parts, D100["devsn"])), g(parts, D100["devid"]),
                g(parts, D100["count"]))

    def _update_headers(self):
        for h, n in self.engine.headers_seen.copy().items():
            if self.htree.exists(h):
                self.htree.item(h, values=(h, n))
            else:
                self.htree.insert("", "end", iid=h, values=(h, n))

    # ---- REQ100 : controller status heartbeat --------------------------
    def _on_req100(self, p):
        v = self.ctrl_vals
        v["Device Time"].set(f"{g(p,R100['Y'])}/{g(p,R100['M'])}/{g(p,R100['D'])} "
                              f"{g(p,R100['h'])}:{g(p,R100['m'])}:{g(p,R100['s'])}")
        v["Device SN"].set(clean_sn(g(p, R100["devsn"])) or "--")
        v["Tool SN"].set(clean_sn(g(p, R100["toolsn"])) or "--")
        v["Device ID"].set(g(p, R100["devid"]) or "--")
        v["Operation Mode"].set(OPERATION_MODE.get(g(p, R100["opmode"]), g(p, R100["opmode"])) or "--")
        # FIX: REQ100 [21] is the controller's I/O state, not "tool connected"
        # (it showed "No" while the tool was working). A tool serial number in
        # the heartbeat means a tool is attached.
        v["Tool Connected"].set("Yes" if clean_sn(g(p, R100["toolsn"])) else "No")
        v["Tool Enabled"].set("Enabled" if g(p, R100["toolen"]) == "1" else "Disabled")
        v["Tool Stop Status"].set(TOOL_STOP.get(g(p, R100["toolstop"]), g(p, R100["toolstop"])) or "--")
        v["Job"].set(g(p, R100["job"]) or "--")
        v["Sequence"].set(g(p, R100["seq"]) or "--")
        v["Program Unit"].set(g(p, R100["progunit"]) or "--")
        self._note_program(g(p, R100["progunit"]))
        fw = g(p, R100["devver"])
        if fw:
            v["Firmware"].set(fw)
            self.dev_fw = fnum(fw)
        if g(p, R100["toolver"]):
            v["Tool Firmware"].set(g(p, R100["toolver"]))

        self.t_devid.set(g(p, R100["devid"]))
        self.t_jobseq.set(f"{g(p,R100['job'])} / {g(p,R100['seq'])}")

    # ---- DATA100 : a completed tightening ------------------------------
    def _on_data100(self, p):
        count = g(p, D100["count"])
        unit = TORQUE_UNITS.get(g(p, D100["tqunit"]), g(p, D100["tqunit"]))
        status = g(p, D100["status"]).rstrip("_")
        torque = g(p, D100["torque"])
        ftime = g(p, D100["ftime"])
        thread = g(p, D100["fthread"])
        screw = g(p, D100["screw"])
        prog = g(p, D100["progunit"])

        self.banner.set_status(
            status, f"{fnum(torque):.3f} {unit}  ·  {fnum(ftime):.3f} s  ·  "
                    f"screw {screw}  ·  {g(p, D100['h'])}:{g(p, D100['m'])}:"
                    f"{g(p, D100['s'])}")
        self.t_torque.set(f"{fnum(torque):.4f}", unit)
        self.t_time.set(f"{fnum(ftime):.3f}", "seconds")
        self.t_thread.set(f"{fnum(thread):.1f}", "turns")
        self.t_prog.set(prog)
        self.t_devid.set(g(p, D100["devid"]))
        self.t_jobseq.set(f"{g(p,D100['job'])} / {g(p,D100['seq'])}")
        incdec = INCDEC.get(g(p, D100["incdec"]), "")
        try:
            rem, tot = screw.split("/")
            self.t_screw.set(f"{int(rem)} / {int(tot)}",
                             {"DEC": "remaining", "INC": "done"}.get(incdec, ""))
        except Exception:
            self.t_screw.set(screw)

        # BUG FIX: DATA100 also carries device time, ID, job, sequence,
        # program unit and tool-stop status. Previously only three fields
        # were read, so Device Info sat mostly on "--" whenever the
        # controller was in its DATA100 repeat loop and never sent REQ100.
        v = self.ctrl_vals
        v["Torque Unit"].set(unit)
        self._learn_unit(DATA100_TO_SETTING.get(g(p, D100["tqunit"])))
        self._note_program(prog)
        v["Tool SN"].set(clean_sn(g(p, D100["toolsn"])) or "--")
        v["Device SN"].set(clean_sn(g(p, D100["devsn"])) or "--")
        v["Device ID"].set(g(p, D100["devid"]) or "--")
        # A station plugged into a controller that is busy repeating results may never
        # see a REQ100 heartbeat; every result frame carries the same identity.
        self.t_devid.set(g(p, D100["devid"]))
        self.t_jobseq.set(f"{g(p, D100['job'])} / {g(p, D100['seq'])}")
        v["Job"].set(g(p, D100["job"]) or "--")
        v["Sequence"].set(g(p, D100["seq"]) or "--")
        v["Program Unit"].set(prog or "--")
        v["Tool Stop Status"].set(
            TOOL_STOP.get(g(p, D100["toolstop"]), g(p, D100["toolstop"])) or "--")
        v["Device Time"].set(
            f"{g(p,D100['Y'])}/{g(p,D100['M'])}/{g(p,D100['D'])} "
            f"{g(p,D100['h'])}:{g(p,D100['m'])}:{g(p,D100['s'])}")
        v["Device Type"].set("TCG" if g(p, D100["devtype"]) == "4"
                             else g(p, D100["devtype"]) or "--")
        # A frame arriving at all proves the tool is talking to us
        v["Tool Connected"].set("Yes")
        v["Screw Count"].set(screw or "--")

        # only a NEW device count is a genuinely new tightening record
        key = self._result_key(p)
        if key == self.last_device_count:
            return
        self.last_device_count = key
        self.curve_active = False

        up = status.upper()
        # FIX: count exactly like the vendor app (DATA100()): an OKALL is
        # also an OK, "OK" must match exactly, and NG is any status with "N".
        if "OKALL" in up:
            self.counts["OKALL"] += 1
            self.counts["OK"] += 1
        elif up == "OK":
            self.counts["OK"] += 1
        elif "N" in up:
            self.counts["NG"] += 1
        self._refresh_counts()
        for _t in self.kpi_tiles:
            _t.flash()

        row = [
            len(self.records) + 1,
            f"{g(p,D100['Y'])}/{g(p,D100['M'])}/{g(p,D100['D'])} "
            f"{g(p,D100['h'])}:{g(p,D100['m'])}:{g(p,D100['s'])}",
            count, clean_sn(g(p, D100["toolsn"])), ftime, torque, unit, thread,
            status, screw, INCDEC.get(g(p, D100["incdec"]), g(p, D100["incdec"])),
            self.barcode, g(p, D100["job"]), g(p, D100["seq"]), prog,
        ]
        self.records.append(row)
        self._publish_result(row, p, up)

        try:
            if self.csv_autosave.get():
                self._write_csv_row(row)
        except OSError as error:
            self._close_csv()
            self._scan_error(f"CSV logging failed: {error}")
        try:
            # Settings > XML > Hide NG: an NG result is shown but never saved
            if not (self._hide_ng() and is_ng(status)):
                self._append_xml(self._vendor_entry(p))
        except OSError as error:
            self._close_xml()
            self._scan_error(f"XML logging failed: {error}")
        if "OKALL" in up and self.barcode:
            self._part_complete()

    def _publish_result(self, row, p, up):
        tag = ("okall" if "OKALL" in up else "ok" if up == "OK"
               else "ng" if "N" in up else "")
        self.tree.insert("", "end", values=row, tags=(tag,))
        if self.autoscroll.get():
            self.tree.yview_moveto(1.0)
        self.rec_lbl.configure(text=f"{len(self.records)} records")
        self._refresh_session_lbl()       # keep both counters in step
        # dashboard: newest result on top, last 8 kept
        self.recent.insert("", 0, tags=(tag,), values=(
            f"{g(p, D100['h'])}:{g(p, D100['m'])}:{g(p, D100['s'])}", row[8],
            f"{fnum(row[5]):.3f}", self.barcode or "–"))
        for old in self.recent.get_children()[8:]:
            self.recent.delete(old)

    # ---- DATA101 : live torque curve samples ---------------------------
    def _on_data101(self, p):
        t = fnum(g(p, 1))
        tq = fnum(g(p, 2))
        if not self.curve_active:
            self.chart.clear()
            self.curve_active = True
        self.chart.add_point(t, tq)
        self.chart.redraw()

    def _on_req101(self, p, body=""):
        tool_sn = self.ctrl_vals["Tool SN"].get()
        tool_sn = "" if tool_sn == "--" else tool_sn
        bc = req101_barcode(body or ",".join(p), p, tool_sn).rstrip("_").strip()
        if bc:
            if bc != self.barcode or not self.xml_fh or self.xml_fh.closed:
                self._open_xml(bc)
            self.barcode = bc
            self._show_part(bc, "ACTIVE PART · FROM CONTROLLER")
            self.scan_state.configure(text=f"Part {bc} received from the controller",
                                      text_color=GOOD)

    def _on_ans151(self, p):
        tool, dev = g(p, 9), g(p, 10)
        self._cons(f"ANS151 -> tool={tool} device={dev}", "info")
        if tool:
            self.ctrl_vals["Tool SN"].set(tool)
        if dev:
            self.ctrl_vals["Device SN"].set(dev)

    def _on_ans116(self, p):
        """Tool capability: ...,16,ToolSN,DevSN,minRPM,maxRPM,minTorque,maxTorque,1"""
        try:
            lo_r, hi_r = fnum(g(p, 12)), fnum(g(p, 13))
            lo_t, hi_t = fnum(g(p, 14)), fnum(g(p, 15))
        except Exception:
            return
        if hi_r <= 0 and hi_t <= 0:
            return
        # the torque range is kgf.cm, like every step torque on the wire
        self.tool_limits = (lo_r, hi_r, lo_t, hi_t)
        self.tool_name = g(p, 10)
        self._show_tool_limits()
        self._cons(f"Tool limits: RPM {lo_r:g}-{hi_r:g}, torque {lo_t:g}-{hi_t:g} kgf.cm",
                   "info")

    # ---- BUG FIX: {ANS108} (controller-settings read-back) uses a
    # DIFFERENT field layout than {CMD103} (controller-settings write).
    # Real captures show ANS108 carrying 21 fields including a bit-string
    # and both serial numbers - positions do not line up with CMD103's
    # 16 plain fields. Auto-filling the write form from it would silently
    # inject the wrong values into a future write. So: show it raw, don't
    # touch the form or its template.
    # FIX: the old handler copied ANS108 into the CMD103 raw grid by position,
    # but the layouts differ (e.g. ANS108[9] is Barcode Enable, CMD103 slot 1
    # is Device ID), so Read-then-Write scrambled the settings. Now each
    # value goes to its own CMD103 slot (decompiled ANS108 / TCG_CMD103).
    def _on_ans108(self, p):
        payload = ",".join(p[9:])
        slots = {slot: g(p, idx) for slot, idx in ANS108_TO_CMD103.items()}
        start_sig = g(p, ANS108_START_SIGNAL)
        if start_sig in ("0", "1"):
            slots[14] = "1" if start_sig == "0" else "0"
        if hasattr(self, "ctrl_raw"):
            for slot, val in slots.items():
                if val.isdigit():
                    self.ctrl_raw[slot].set(val)
        if hasattr(self, "ctrl_w"):
            for label, pidx, kind, choices, *_ in CTRL_MAP:
                val = slots.get(pidx, "")
                if not val.isdigit():
                    continue
                if kind == "choice":
                    inv = {code: name for name, code in choices.items()}
                    if val in inv:
                        self.ctrl_w[label].set(inv[val])
                else:
                    self.ctrl_w[label].set(val)
        self.ctrl_loaded = True
        self._learn_unit(slots.get(2))
        self._cons(f"Controller settings read back: {payload}", "info")
        self.ctrl_note.configure(
            text="Loaded from controller. Change what you need, then Write.")

    # ---- BUG FIX: only copy the specific fields this app understands
    # from {ANS124} onto the form. The full answer has extra trailing
    # fields (serial numbers, etc.) that the write command {CMD121}/
    # {CMD122} does not use - adopting the whole thing as the new write
    # template would put a serial number where a numeric code belongs.
    def _apply_readback(self, payload):
        rtype = payload[0] if payload else ""
        if rtype == "4":                       # calibration formula
            self.formula = (g(payload, 1), g(payload, 2), g(payload, 3))
            if hasattr(self, "tp_ui"):
                self.tp_ui["note"].configure(
                    text=f"Formula read: slope {self.formula[0]}, intercept "
                         f"{self.formula[1]}, offset {self.formula[2]} "
                         "(written back unchanged).")
            return
        if rtype == "3":                       # job sequence block
            self._apply_job_readback(payload)
            return
        # the answer may be for the dashboard set point, for a form, or both
        num = int(fnum(g(payload, 1), -1))
        ui = self._pending_read
        mine = (bool(ui) and ui["rtype"] == rtype
                and num == ui.get("requested_index", num))
        wait = self._sp_wait
        auto = bool(wait) and (rtype, num) == wait
        if auto and rtype == "2":
            self._setpoint_program(payload)
        if rtype == "1" and self.active_step and (auto or num == self.active_step):
            self._setpoint_step(payload)
        if not mine:
            return
        for label, pidx, kind, choices, spec, _lo, _hi in ui["map"]:
            if pidx >= len(payload):
                continue
            raw = payload[pidx]
            if kind == "choice":
                inv = {vv: kk for kk, vv in choices.items()}
                raw = inv.get(raw, raw)
            elif rtype == "1" and label in TS_TORQUE_FIELDS:
                raw = wire_to_display(raw, self.shown_unit)   # kgf.cm on the wire
            ui["vars"][label].set(raw)
        lo, hi = ui.get("read_safe", (1, 0))
        ui["readback"] = list(payload)
        ui["note"].configure(
            text=f"Loaded from controller. Fields {lo}\u2013{hi} are carried straight "
                 f"back into the next write, so values this form does not show are "
                 f"preserved instead of being reset to a default.")
        self._pending_read = None
