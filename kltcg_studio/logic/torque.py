"""Torque unit, the dashboard set point and the operator's torque setup."""

import time

from ..protocol.constants import TS_TEMPLATE, TS_TORQUE_FIELDS
from ..protocol.engine import ProtocolEngine
from ..protocol.frames import fmt_field, fnum, g
from ..protocol.units import SETTING_CODES, SETTING_UNITS, WIRE_UNIT, convert_display, decimals, display_to_wire, wire_to_display
from .feedback import BAD, GOOD, MUTED

# {CMD121} / {ANS124} step slots used by the operator's torque setup
STEP_NO, STEP_RPM, STEP_TORQUE, STEP_HI, STEP_LO = 1, 3, 7, 12, 13
# the step torque limits of the write frame, in kgf.cm
WIRE_MIN, WIRE_MAX = 0.01, 499.99


class TorqueMixin:
    """Torque unit, the dashboard set point and the operator's torque setup.

    The controller keeps step torque in kgf.cm on the wire whatever unit it
    is set to (see protocol/units.py). The app learns the controller's unit
    from {ANS108} and {DATA100}, and shows and takes every step torque in
    that unit, converting on the way in and out.
    """

    # ---- controller unit ---------------------------------------------
    def _learn_unit(self, setting_code):
        unit = SETTING_UNITS.get(setting_code)
        if not unit or unit == self.ctrl_unit:
            return
        self.ctrl_unit = unit
        # the engineer's step form follows the controller's unit
        if unit != self.shown_unit:
            for label in TS_TORQUE_FIELDS:
                var = self.ts_ui["vars"][label]
                var.set(convert_display(var.get(), self.shown_unit, unit))
            self.shown_unit = unit
        # the operator's form shows the controller's unit until they pick another
        self.op_unit_var.set(unit)
        self._refresh_unit_views()

    def _refresh_unit_views(self):
        unit = self.ctrl_unit
        self.t_unit.set(unit or "", "controller setting" if unit else "not read yet")
        self.ts_unit_note.configure(
            text=f"Torque values below are in {self.shown_unit}"
                 + ("" if self.ctrl_unit else
                    " (the controller's unit has not been read yet)"))
        self._show_tool_limits()
        self._show_setpoint()

    def _show_tool_limits(self):
        if not self.tool_limits:
            return
        lo_r, hi_r, lo_t, hi_t = self.tool_limits
        unit = self.shown_unit
        self.lim_lbl.configure(
            text=f"RPM {lo_r:g}–{hi_r:g}      Torque {wire_to_display(lo_t, unit)}–"
                 f"{wire_to_display(hi_t, unit)} {unit}      Tool {self.tool_name}",
            text_color=GOOD)

    # ---- set point: the step the running program uses -------------------
    def _note_program(self, prog):
        n = int(fnum(prog, 0))
        if n <= 0:
            return
        if n != self.active_prog:
            self.active_prog = n
            self.active_step = self.setpoint = None
            self._refresh_setpoint()
        elif self.setpoint is None and time.monotonic() - getattr(self, "_sp_asked", 0) > 5:
            # The set-point read used to be asked once, when the program number changed.
            # On a fresh plug-in the controller can miss that request (it is busy
            # repeating an unacknowledged result), and Set torque then stayed blank for
            # good. Every heartbeat or result now asks again until it is answered.
            self._refresh_setpoint()

    def _send_later(self, ms, key, cmd, extra, tc=True, source="query"):
        """Space commands out and keep each command on its original link."""
        self._cancel(key)
        engine = self.engine
        session = engine.session_id

        def send():
            self._jobs.pop(key, None)
            if engine is self.engine and engine.tp.is_open and session == engine.session_id:
                engine.send_frame(ProtocolEngine.build(cmd, self._stamp() + extra, tc),
                                  source=source)

        self._jobs[key] = self.root.after(ms, send)

    def _refresh_setpoint(self):
        """Read the running program to find its step, then read that step."""
        if not self.engine.running or not self.active_prog:
            return
        self._sp_asked = time.monotonic()
        delay = 0
        if self.ctrl_unit is None:
            self._send_simple("CMD108", ["1", "1"], tc=False)
            delay = 300
        self._sp_wait = ("2", self.active_prog)
        self._send_later(delay, "sp_prog", "CMD124",
                         ["1", "2", str(self.active_prog), "1"])

    def _setpoint_program(self, payload):
        """{ANS124} program: steps 1-5 are slots 4-8. The last step in use is
        the one that tightens to the final torque."""
        steps = [int(fnum(g(payload, i))) for i in range(4, 9)]
        steps = [s for s in steps if s > 0]
        self._sp_wait = None
        if not steps:
            return
        self.active_step = steps[-1]
        self._sp_wait = ("1", self.active_step)
        self._send_later(300, "sp_step", "CMD124",
                         ["1", "1", str(self.active_step), "1"])

    def _setpoint_step(self, payload):
        self.setpoint = dict(prog=self.active_prog, step=self.active_step,
                             rpm=g(payload, STEP_RPM), torque=g(payload, STEP_TORQUE),
                             hi=g(payload, STEP_HI), lo=g(payload, STEP_LO),
                             readback=list(payload))
        if self._sp_wait and self._sp_wait[0] == "1":
            self._sp_wait = None
        self._show_setpoint()
        if self._op_loading:
            self._op_loading = False
            self._op_fill()

    def _show_setpoint(self):
        sp = self.setpoint
        if not sp:
            return
        unit = self.shown_unit
        self.t_set.set(wire_to_display(sp["torque"], unit),
                       f"{unit}  ·  HI {wire_to_display(sp['hi'], unit)}  ·  "
                       f"LO {wire_to_display(sp['lo'], unit)}  ·  "
                       f"P{sp['prog']} step {sp['step']}")

    def _after_write_ack(self, hdr):
        """Re-read what was written so the screen shows the controller's values."""
        if hdr == "ANS103":                    # settings: the unit may have changed
            self._send_later(300, "ack_ctrl", "CMD108", ["1", "1"], tc=False)
        elif hdr == "ANS121" and self.active_step:
            self._sp_wait = ("1", self.active_step)
            self._send_later(600, "ack_step", "CMD124",
                             ["1", "1", str(self.active_step), "1"])
        elif hdr == "ANS122":
            self._refresh_setpoint()

    # ---- operator: torque setup ----------------------------------------
    def _op_unit(self):
        return self.op_unit_var.get() or WIRE_UNIT

    def _op_unit_changed(self, *_):
        """Picking another unit keeps the same physical torque on screen."""
        new = self._op_unit()
        for var in (self.op_vars["Set Torque"], self.op_vars["HI Torque"],
                    self.op_vars["LO Torque"]):
            var.set(convert_display(var.get(), self._op_shown_unit, new))
        self._op_shown_unit = new
        self.op_unit_lbl.configure(text=f"Torque values are in {new}")

    def _op_load(self):
        if not self.engine.running:
            self._op_note("Connect to the controller first.", BAD)
            return
        if not self.active_prog:
            self._op_note("Waiting for the controller to report the running "
                          "program. Try again in a few seconds.", BAD)
            return
        self._op_loading = True
        self._send_simple("CMD108", ["1", "1"], tc=False)
        self._sp_wait = ("2", self.active_prog)
        self._send_later(300, "sp_prog", "CMD124",
                         ["1", "2", str(self.active_prog), "1"])
        self._op_note("Loading from the controller…", MUTED)

    def _op_fill(self):
        sp = self.setpoint
        unit = self.ctrl_unit or WIRE_UNIT
        self.op_unit_var.set(unit)
        self._op_shown_unit = unit
        self.op_unit_lbl.configure(text=f"Torque values are in {unit}")
        self.op_vars["Set Torque"].set(wire_to_display(sp["torque"], unit))
        self.op_vars["HI Torque"].set(wire_to_display(sp["hi"], unit))
        self.op_vars["LO Torque"].set(wire_to_display(sp["lo"], unit))
        self.op_vars["RPM"].set(fmt_field(sp["rpm"], "int"))
        self.op_target.configure(
            text=f"Program {sp['prog']}  ·  Step {sp['step']}  (the step running now)")
        self._op_note("Loaded from the controller. Change what you need, then Write.",
                      GOOD)

    def _op_note(self, text, colour=MUTED):
        self.op_note.configure(text=text, text_color=colour)

    def _op_check(self):
        """Validate the operator's values; returns (problems, wire values)."""
        unit = self._op_unit()
        problems, wire = [], {}
        for label in ("Set Torque", "HI Torque", "LO Torque"):
            var = self.op_vars[label]
            var.set(fmt_field(var.get(), "float", decimals(unit)))
            try:
                wire[label] = float(display_to_wire(var.get(), unit))
            except ValueError:
                problems.append(f"• {label}: not a number")
                continue
            if not WIRE_MIN <= wire[label] <= WIRE_MAX:
                problems.append(
                    f"• {label}: must be {wire_to_display(WIRE_MIN, unit)}–"
                    f"{wire_to_display(WIRE_MAX, unit)} {unit}")
        rpm = fmt_field(self.op_vars["RPM"].get(), "int")
        self.op_vars["RPM"].set(rpm)
        if not rpm.isdigit() or not 1 <= int(rpm) <= 99999:
            problems.append("• RPM: must be a whole number 1–99999")
        if len(wire) == 3 and not (wire["LO Torque"] <= wire["Set Torque"]
                                   <= wire["HI Torque"]):
            problems.append("• Set Torque must lie between LO Torque and HI Torque")
        if self.tool_limits:
            lo_r, hi_r, lo_t, hi_t = self.tool_limits
            if rpm.isdigit() and not lo_r <= int(rpm) <= hi_r:
                problems.append(f"• RPM {rpm} is outside this tool's range "
                                f"{lo_r:g}–{hi_r:g}")
            t = wire.get("Set Torque")
            if t is not None and not lo_t <= t <= hi_t:
                problems.append(
                    f"• Set Torque is outside this tool's range "
                    f"{wire_to_display(lo_t, unit)}–{wire_to_display(hi_t, unit)} {unit}")
        return problems, wire, rpm

    def _op_write(self):
        sp = self.setpoint
        if not self.engine.running:
            self._op_note("Connect to the controller first.", BAD)
            return
        if not sp or sp["step"] != self.active_step or sp["prog"] != self.active_prog:
            self._op_note("Press Load first, so the rest of the step is kept.", BAD)
            return
        unit = self._op_unit()
        new_unit = unit != self.ctrl_unit
        if new_unit and not self.ctrl_loaded:
            self._op_note("Press Load first, so the controller settings are kept.", BAD)
            return
        problems, wire, rpm = self._op_check()
        if problems:
            self._write_error("Write blocked", "\n".join(problems))
            return

        payload = list(TS_TEMPLATE)
        self._carry_readback(payload, sp["readback"], "1", (1, 13))
        payload[STEP_NO] = str(sp["step"])
        payload[STEP_RPM] = rpm
        payload[STEP_TORQUE] = f"{wire['Set Torque']:.2f}"
        payload[STEP_HI] = f"{wire['HI Torque']:.2f}"
        payload[STEP_LO] = f"{wire['LO Torque']:.2f}"
        tc = payload[-1] == ""
        if tc:
            payload = payload[:-1]

        lines = [f"Set Torque   {self.op_vars['Set Torque'].get()} {unit}",
                 f"HI Torque    {self.op_vars['HI Torque'].get()} {unit}",
                 f"LO Torque    {self.op_vars['LO Torque'].get()} {unit}",
                 f"RPM          {rpm}"]
        if new_unit:
            lines.append(f"Torque unit  {self.ctrl_unit or '?'} → {unit}")
        settings = [fmt_field(v.get() or "0", "int") for v in self.ctrl_raw][:16]
        settings[2] = SETTING_CODES[unit]

        def send():
            if (self.active_prog, self.active_step) != (sp["prog"], sp["step"]):
                self._write_error("Write blocked", "The running step changed. Load it again before writing.")
                return
            if new_unit:
                ok = self.engine.send_frame(ProtocolEngine.build(
                    "CMD103", self._stamp() + settings, trailing_comma=False), source="write")
                if ok:
                    self._send_later(400, "op_step", "CMD121", payload, tc, source="write")
            else:
                ok = self.engine.send_frame(ProtocolEngine.build(
                    "CMD121", self._stamp() + payload, tc), source="write")
            if ok:
                self._op_note("Write sent. Waiting for controller read-back.", GOOD)

        self._confirm_write("Write to controller",
                            f"Program {sp['prog']}, step {sp['step']}:\n\n"
                            + "\n".join(lines), send)
