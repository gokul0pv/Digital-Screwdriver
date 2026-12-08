"""The WinUI controller service, connected to the desktop over private stdio."""

import argparse
import heapq
import hmac
import itertools
import json
import os
from pathlib import Path
import queue
import sys
import threading
import time

from . import config
from .logic.commands import CommandsMixin
from .logic.receiver import ReceiverMixin
from .logic.recording import RecordingMixin
from .logic.torque import TorqueMixin
from .protocol.constants import (CTRL_MAP, CTRL_SLOT_NAMES, CTRL_TEMPLATE, DIR_CHOICES,
                                 JS_SEQ_COUNT, TP_MAP, TP_TEMPLATE, TS_MAP, TS_TEMPLATE)
from .protocol.detect import candidate_ports
from .protocol.engine import ProtocolEngine
from .protocol.frames import fnum, g, pc_stamp, validate_field
from .protocol.units import SETTING_CODES, WIRE_UNIT, decimals, from_wire, to_wire

SERIAL = "Serial (RS-232)"
LAN = "Ethernet (TCP)"
CONNECTION = dict(conn_mode=SERIAL, conn_port="", conn_baud="115200",
                  conn_host=config.DEFAULT_HOST, conn_tcpport=config.DEFAULT_TCP_PORT, auto_connect=True)
PREFERENCES = ("barcode_len", "barcode_prefix", "barcode_enforce", "barcode_upper", "barcode_required",
               "xml_dir", "xml_enabled", "xml_unassigned", "xml_hide_ng", "csv_autosave", "theme",
               "window_blur")
PREFERENCE_DEFAULTS = dict(csv_autosave=True, window_blur=True, xml_hide_ng=True, barcode_required=True)
DEVICE_FIELDS = ("Device Time", "Device SN", "Tool SN", "Device ID", "Device Type",
                 "Operation Mode", "Tool Connected", "Tool Enabled", "Firmware",
                 "Tool Firmware", "Tool Stop Status", "Screw Count", "Job",
                 "Sequence", "Program Unit", "Torque Unit")


class Value:
    """Value interface used by the shared handlers."""

    def __init__(self, value, publish=lambda value: None):
        self.value, self.publish = value, publish

    def get(self):
        return self.value

    def set(self, value, detail=None):
        if detail is not None:
            value = f"{value}  ·  {detail}" if value else detail
        if self.value != value:
            self.value = value
            self.publish(value)

    def configure(self, *, text, **options):
        self.set(text)


class Desktop(CommandsMixin, ReceiverMixin, RecordingMixin, TorqueMixin):
    COLUMNS = ["No", "Recv Time", "Device Count", "Tool ID", "Time", "Torque",
               "Unit", "Thread", "Status", "Screw Count", "Inc/Dec",
               "Barcode", "Job", "Seq", "Program"]
    kpi_tiles = ()

    def __init__(self, send, overrides):
        self.send = send
        self.cfg = config.load_config()
        self.inbox = queue.Queue()
        self.timers, self.cancelled, self._jobs = [], set(), {}
        self.counter = itertools.count()
        self.root = self  # shared command delays use after and after_cancel
        self.link_id = 0
        self.opening = False
        self.link_cancel = threading.Event()
        self.log_dir = os.path.join(config.DATA_DIR, "logs")
        self.engine = ProtocolEngine(queue.Queue(), self.log_dir)
        self.link_prefs = {key: self.cfg.get(key, val) for key, val in CONNECTION.items()}
        self.link_prefs.update(overrides)
        self.last_serial_port = self.cfg.get("last_serial_port", "")
        self.confirmation = None
        self.role = ""
        self.records = []
        self.counts = {"OK": 0, "NG": 0, "OKALL": 0}
        self.last_device_count = None
        self.barcode = ""
        self.curve, self.curve_active, self.curve_dirty = [], False, False
        self.xml_fh, self.xml_file_path = None, ""
        self.csv_autosave = Value(self.cfg.get("csv_autosave", True))
        self.last_message_at = None
        self.ack_mode = "CMD100"
        self.pause_var, self.hide_hb = Value(False), Value(True)
        self.state, self.dirty, self.frames, self.headers, self.forms = {}, {}, [], {}, {}
        self.op_unit_var = self.add_field("torque", "Unit", WIRE_UNIT, SETTING_CODES)
        self.op_vars = {name: self.add_field("torque", name) for name in
                        ("Set Torque", "HI Torque", "LO Torque", "RPM")}
        self.ctrl_vals = {name: self.field(f"device/{name}", "—") for name in DEVICE_FIELDS}
        self.ctrl_w = self.fields_for("controller", CTRL_MAP, CTRL_TEMPLATE)
        self.ctrl_raw = [self.add_field("controller", f"Slot {i} · {CTRL_SLOT_NAMES[i]}", val)
                         for i, val in enumerate(CTRL_TEMPLATE)]
        self.ts_ui = self.param_form("step", "Tightening step", TS_MAP, TS_TEMPLATE, "1", "CMD121", 13)
        self.tp_ui = self.param_form("program", "Program", TP_MAP, TP_TEMPLATE, "2", "CMD122", 12)
        self.js_vars = {
            "job": self.add_field("job", "Job number", "1"),
            "dir": self.add_field("job", "Retract direction", next(reversed(DIR_CHOICES)), DIR_CHOICES),
            "force": self.add_field("job", "Retract force (0–9)", "5"),
            "rpm": self.add_field("job", "Retract RPM", "500"),
            "tp": [], "tr": [],
        }
        for i in range(1, JS_SEQ_COUNT + 1):
            self.js_vars["tp"].append(self.add_field("job", f"Seq {i:02d} · Program", "0"))
            self.js_vars["tr"].append(self.add_field("job", f"Seq {i:02d} · Repeat", "0"))
        for name, key in {
            "t_unit": "unit", "t_set": "setpoint", "t_torque": "torque",
            "t_time": "time", "t_thread": "thread", "t_prog": "program",
            "t_devid": "device_id", "t_jobseq": "jobseq", "t_screw": "screw",
            "op_unit_lbl": "torque/unit_note", "op_target": "torque/target",
            "op_note": "torque/note", "ctrl_note": "controller/note",
            "js_note": "job/note", "lim_lbl": "tool_limits", "scan_state": "scan_note",
            "ts_unit_note": "step/unit_note",
        }.items():
            setattr(self, name, self.field(key))
        self.banner = self
        self.reset_controller()
        self._refresh_counts()
        self.update("csv_autosave", self.csv_autosave.get())
        self.refresh_barcode_rule()

    def field(self, key, value=""):
        self.update(key, value)
        return Value(value, lambda new: self.update(key, new))

    def update(self, key, value):
        if self.state.get(key) != value:
            self.state[key] = value
            self.dirty[key] = value

    def add_field(self, form, label, value="", choices=()):
        self.forms.setdefault(form, []).append(dict(label=label, value=value, choices=list(choices)))
        return self.field(f"{form}/{label}", value)

    def fields_for(self, form, mapping, template):
        fields = {}
        for label, index, kind, choices, *_ in mapping:
            value = template[index]
            if choices:
                value = next((name for name, code in choices.items() if code == value), next(iter(choices)))
            fields[label] = self.add_field(form, label, value, choices or ())
        return fields

    def param_form(self, key, title, mapping, template, rtype, command, last):
        idx = self.add_field(key, "Read index", "1")
        return dict(title=title, idx=idx, vars=self.fields_for(key, mapping, template),
                    map=mapping, template=template, rtype=rtype, wcmd=command,
                    readback=None, read_safe=(1, last), note=self.field(f"{key}/note"),
                    preview=Value(""))

    def reset_controller(self):
        self._pending_read = self._sp_wait = self.formula = self.tool_limits = None
        self.dev_fw = 0
        self.tool_name = ""
        self.ctrl_unit = self.controller_output = None
        self.shown_unit = self._op_shown_unit = WIRE_UNIT
        self.ctrl_loaded = self._op_loading = self.op_loaded = False
        self.active_prog = self.active_step = self.setpoint = self.read_job = None
        self.ts_ui["readback"] = self.tp_ui["readback"] = None
        self.job_loaded = set()
        for field in (self.t_set, self.t_unit, self.t_prog, self.t_devid, self.t_jobseq,
                      self.lim_lbl, self.op_target, self.op_note,
                      self.ctrl_note, self.ts_ui["note"], self.tp_ui["note"], self.js_note, self.ts_unit_note):
            field.set("")
        for field in self.ctrl_vals.values():
            field.set("—")

    def after(self, ms, callback):
        key = next(self.counter)
        heapq.heappush(self.timers, (time.monotonic() + ms / 1000, key, callback))
        return key

    def after_cancel(self, key):
        self.cancelled.add(key)

    def _cancel(self, name):
        key = self._jobs.pop(name, None)
        if key is not None:
            self.after_cancel(key)

    def start(self):
        units = {unit: dict(to_wire=to_wire(1, unit), from_wire=from_wire(1, unit),
                            decimals=decimals(unit)) for unit in SETTING_CODES}
        self.send("init", connection=self.link_prefs, forms=self.forms, units=units,
                  preferences={k: self.cfg.get(k, PREFERENCE_DEFAULTS.get(k, "system"))
                               for k in PREFERENCES})
        if self.link_prefs["auto_connect"]:
            self.connect()
        else:
            self.link("off", "Disconnected")

    def link(self, status, text):
        self.update("link", {"status": status, "text": text})
        self._cons(text)


    def disconnect(self):
        self.link_id += 1
        self.link_cancel.set()
        self.confirmation = None
        self.last_message_at = None
        self.timers.clear()
        self.cancelled.clear()
        self._jobs.clear()
        self.engine.disconnect()
        self._close_csv()
        while not self.engine.q.empty():
            self.engine.q.get_nowait()
        self.reset_controller()
        self.link("off", "Disconnected")

    def connect(self):
        if self.opening or self.engine.running:
            return
        settings = self.link_prefs.copy()
        self.link_cancel = cancel = threading.Event()
        generation = self.link_id
        self.opening = True
        self.link("searching", "Connecting to LAN…" if settings["conn_mode"] == LAN
                  else "Looking for the RS-232 controller…")

        def open_link():
            engine, endpoint, initial, error, retry = self.open_controller(settings, cancel)
            self.inbox.put(("opened", generation, engine, endpoint, initial, error, retry))

        threading.Thread(target=open_link, daemon=True).start()

    def open_controller(self, settings, cancel):
        try:
            if settings["conn_mode"] == LAN:
                host, port = settings["conn_host"], int(settings["conn_tcpport"])
                if not host or not 1 <= port <= 65535:
                    raise ValueError("Enter the LAN controller address and TCP port.")
                targets = [(f"{host}:{port}", lambda e: e.connect_tcp(host, port))]
            else:
                baud = int(settings["conn_baud"])
                if baud <= 0:
                    raise ValueError("Enter a positive serial baud rate.")
                ports = ([settings["conn_port"]] if settings["conn_port"] else
                         candidate_ports(self.last_serial_port))
                targets = [(port, lambda e, port=port: e.connect_serial(port, baud))
                           for port in ports]
                if not targets:
                    raise OSError("No RS-232 ports were found.")
        except ValueError as exc:
            # The saved default is incomplete (no LAN address, bad baud rate): retrying
            # cannot help, so stay quiet until someone changes the default.
            return None, "", (), f"Set up the connection · {exc}", False
        except OSError as exc:
            return None, "", (), str(exc), True

        error = ""
        for label, open_transport in targets:
            if cancel.is_set():
                break
            engine = ProtocolEngine(queue.Queue(), self.log_dir)
            try:
                open_transport(engine)
                initial = self.wait_for_controller(engine, cancel)
                return engine, label, initial, "", True
            except (OSError, ValueError, RuntimeError) as exc:
                # "[WinError 10061] No connection could be made…" -> the readable part only.
                reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
                error = f"{label} · {reason}"
                engine.disconnect()
        return None, "", (), error, True

    @staticmethod
    def wait_for_controller(engine, cancel):
        minimum = {"REQ100": 25, "DATA100": 27, "REQ101": 13}
        events = []
        # Give the controller time to speak before sending anything on a COM port.
        for delay in (1.2, 2.2):
            end = time.monotonic() + delay
            while not cancel.is_set() and time.monotonic() < end:
                try:
                    item = engine.q.get(timeout=0.1)
                except queue.Empty:
                    continue
                events.append(item)
                if item[0] == "lost":
                    raise ConnectionError(item[1])
                if item[0] == "rx" and not item[3] and item[2] in minimum:
                    if len(item[1].split(",")) >= minimum[item[2]]:
                        return events
            if cancel.is_set():
                break
            if delay == 1.2:
                engine.send_frame(ProtocolEngine.build("CMD100", pc_stamp() + ["1", "1"]),
                                  source="handshake")
        raise ConnectionError("No KL-TCG reply.")

    def on_opened(self, generation, engine, endpoint, initial, error, retry=True):
        self.opening = False
        if generation != self.link_id:
            if engine:
                engine.disconnect()
            if self.state["link"]["status"] == "searching":
                self.connect()
            return
        if engine and engine.running:
            self.engine = engine
            self.engine.ack_mode = self.ack_mode
            if self.link_prefs["conn_mode"] == SERIAL:
                self.last_serial_port = endpoint
                if not self.link_prefs["conn_port"] and self.cfg.get("last_serial_port") != endpoint:
                    try:
                        self.save_preferences({"last_serial_port": endpoint})
                    except OSError as exc:
                        self._cons(f"Could not remember serial port: {exc}", "err")
            self.last_message_at = time.monotonic()
            self.link("online", f"Connected · {endpoint}")
            for item in initial:
                self.on_engine_event(item)
            self._send_later(650, "tool_limits", "CMD116", ["1", "1"], False)
            if self.ctrl_unit is None and not self.active_prog:
                self._send_later(350, "load_settings", "CMD108", ["1", "1"], False)
            return
        if engine:
            engine.disconnect()
        self.link("error", error or "Controller disconnected.")
        if self.link_prefs["auto_connect"] and retry:
            self.after(3000, self.connect)

    def on_engine_event(self, item):
        kind = item[0]
        if kind == "rx":
            if not item[3]:
                self.last_message_at = time.monotonic()
                self.headers[item[2]] = self.headers.get(item[2], 0) + 1
            self._on_rx(*item[1:])
            if not item[3] and item[2] in ("ANS103", "ANS121", "ANS122", "ANS123"):
                self.update("write_status", f"{item[2]} acknowledged")
                if item[2] == "ANS121" and self.op_loaded:
                    self._op_loading = True
                    self.op_note.set("Step acknowledged. Reading settings back…")
                self.send("notice", title="Controller acknowledged", text=item[2], level="success")
        elif kind == "tx" and not self.pause_var.get():
            if not (self.hide_hb.get() and item[2] == "auto-ack"):
                self._cons(f"TX [{item[2]}] {item[1]}", "tx")
        elif kind == "err":
            self._cons(item[1], "err")
            self.send("notice", title="Controller service", text=item[1], level="error")
        elif kind == "lost":
            self.disconnect()
            self.link("error", f"Connection lost · {item[1]}")
            if self.link_prefs["auto_connect"]:
                self.after(2000, self.connect)

    def _cons(self, text, tag="info"):
        self.frames.append(f"{time.strftime('%H:%M:%S')}  {text}")

    def _update_headers(self):
        # The service counts headers from its own event queue.
        pass

    def _refresh_counts(self):
        self.update("counts", self.counts.copy())

    def _publish_result(self, row, parts, status):
        self.send("result", row=row)

    def _on_data101(self, parts):
        time_sample, torque = fnum(g(parts, 1)), fnum(g(parts, 2))
        if self.curve_active and self.curve and time_sample == torque == 0:
            return  # The controller terminates the curve with a zero pair.
        if not self.curve_active:
            self.curve = []
            self.curve_active = True
        if len(self.curve) == 800:
            self.curve.pop(0)
        self.curve.append([time_sample, torque])
        self.curve_dirty = True

    def set_status(self, text, detail):
        self.update("verdict", text)
        self.update("verdict_detail", detail)

    def _show_part(self, code, title):
        self.update("barcode", code)
        self.update("part_file", os.path.basename(self.xml_file_path))

    def _show_part_done(self, code):
        self.update("barcode", "")
        self.update("part_file", "")
        self.update("scan_note", f"{code} complete · scan the next part")

    def refresh_barcode_rule(self):
        try:
            minimum = int(self.cfg.get("barcode_len") or 0) if self.cfg.get("barcode_enforce", True) else 0
        except (TypeError, ValueError):
            minimum = 0
        self.update("barcode_length", minimum)

    def scan(self, value):
        code = value.strip()
        if self.cfg.get("barcode_upper", True):
            code = code.upper()
        if not code:
            return
        if self.cfg.get("barcode_enforce", True):
            length = int(self.cfg.get("barcode_len") or 0)
            prefix = self.cfg.get("barcode_prefix", "").strip()
            if length and len(code) != length:
                raise ValueError(f"Barcode needs {length} characters. Received {len(code)}.")
            if prefix and not code.startswith(prefix):
                raise ValueError(f"Barcode must start with {prefix}.")
        if code != self.barcode or not self.xml_fh:
            self._open_xml(code)
            self.barcode = code
            self._show_part(code, "Active part")
        self.update("scan_note", f"Active part · {code}")

    def _op_fill(self):
        super()._op_fill()
        self.op_loaded = True

    def _apply_job_readback(self, payload):
        if len(payload) < 5 or not g(payload, 1).isdigit() or int(payload[1]) != self.read_job:
            return
        super()._apply_job_readback(payload)
        if self.dev_fw and self.dev_fw <= 1.011:
            self.job_loaded.update((0, 1))
        else:
            self.job_loaded.add(1 if payload[3] == "26" else 0)
        if len(self.job_loaded) == 2:
            self.js_note.set(f"Loaded job {self.read_job} · all 50 sequences.")

    def _output_warning(self, output):
        if output != self.controller_output:
            return "Changing Output Select can interrupt the controller connection.\n\n"
        return ""

    def _on_ans108(self, parts):
        super()._on_ans108(parts)
        self.controller_output = self.ctrl_raw[7].get()

    def _confirm_write(self, title, text, send, **options):
        token = next(self.counter)
        self.confirmation = (token, self.link_id, self.role, send)
        self.send("confirm", id=token, title=title, text=text)

    def _write_error(self, title, text):
        self.send("notice", title=title, text=text, level="error")


    def apply_connection(self, request):
        values = {key: request[key] for key in CONNECTION}
        if values["conn_mode"] not in (SERIAL, LAN):
            raise ValueError("Choose RS-232 or LAN.")
        for key in ("conn_port", "conn_baud", "conn_host", "conn_tcpport"):
            values[key] = str(values[key]).strip()
        if values["conn_mode"] == LAN:
            host, port = values["conn_host"], values["conn_tcpport"]
            if not host or not port.isdigit() or not 1 <= int(port) <= 65535:
                raise ValueError("Enter the controller address and a TCP port from 1 to 65535.")
        else:
            baud = values["conn_baud"]
            if not baud.isdigit() or not 1 <= int(baud) <= 4000000:
                raise ValueError("Enter a valid RS-232 baud rate.")
        self.save_preferences(values)
        self.disconnect()
        self.link_prefs.update(values)
        if self.opening:
            self.link("searching", "Switching connection…")
        else:
            self.connect()

    def save_preferences(self, changes):
        new = dict(self.cfg, **changes)
        ok, path = config.save_config(new)
        if not ok:
            raise OSError(path)
        self.cfg = new

    def verify_password(self, role, password):
        salt, digest = ("op_salt", "op_hash") if role == "operator" else ("salt", "pw_hash")
        return hmac.compare_digest(config._hash_pw(password, self.cfg[salt]), self.cfg[digest])

    def require(self, role):
        if self.role != "engineer" and self.role != role:
            raise ValueError(f"Sign in as {role} to use this feature.")

    def require_connected(self):
        if not self.engine.running or self.state["link"]["status"] != "online":
            raise ValueError("Connect to the controller first.")

    @staticmethod
    def set_values(fields, values):
        for label, field in fields.items():
            if label in values:
                field.set(str(values[label]).strip())

    def controller_action(self, form, action, values):
        self.require("operator" if form == "torque" else "engineer")
        self.require_connected()
        if action == "write" and any(key in self._jobs for key in ("op_step", "job_write")):
            raise ValueError("The previous write is still in progress.")

        if form == "torque":
            if action == "read":
                self.op_loaded = False
                self._op_load()
                return
            if not self.op_loaded:
                raise ValueError("Load the active step from the controller first.")
            unit = values["Unit"]
            if unit not in SETTING_CODES:
                raise ValueError("Select a torque unit.")
            self.op_unit_var.set(unit)
            self._op_shown_unit = unit
            self.set_values(self.op_vars, values)
            self._op_write()
        elif form == "controller":
            self.controller_settings(action, values)
        elif form in ("step", "program"):
            self.step_or_program(form, action, values)
        elif form == "job":
            self.job_settings(action, values)

    def controller_settings(self, action, values):
        if action == "read":
            self._send_simple("CMD108", ["1", "1"], False)
            return
        if not self.ctrl_loaded:
            raise ValueError("Read the controller settings before writing.")
        for label, index, kind, choices, spec, lo, hi in CTRL_MAP:
            value = values[label]
            error = validate_field(value, kind, lo, hi)
            if error or (choices and value not in choices):
                raise ValueError(f"{label} · {error or 'Select a value.'}")
        for i, field in enumerate(self.ctrl_raw):
            key = f"Slot {i} · {CTRL_SLOT_NAMES[i]}"
            if key in values and not str(values[key]).isdigit():
                raise ValueError(f"Controller slot {i} needs a whole number.")
        self.set_values(self.ctrl_w, values)
        self.set_values({f"Slot {i} · {CTRL_SLOT_NAMES[i]}": field
                         for i, field in enumerate(self.ctrl_raw)}, values)
        self._write_ctrl()

    def step_or_program(self, form, action, values):
        ui = self.ts_ui if form == "step" else self.tp_ui
        if action == "read":
            index = values["Read index"]
            if not index.isdigit() or not 1 <= int(index) <= (250 if form == "step" else 99):
                raise ValueError("Enter a valid read index.")
            ui["readback"] = None
            if form == "program":
                self.formula = None
            ui["note"].set(f"Reading {form} {index}…")
            ui["idx"].set(index)
            self._read_params(ui)
            return
        index = values["Step" if form == "step" else "Program"]
        if not ui["readback"] or not index.isdigit() or int(index) != int(ui["readback"][1]):
            raise ValueError(f"Read this {form} from the controller before writing.")
        for label, _, kind, choices, *_ in ui["map"]:
            value = values[label].strip()
            if kind == "choice" and value not in choices:
                raise ValueError(f"{label} · Select a value.")
            if kind == "text" and (not value.isascii() or not value.isprintable() or
                                   any(c in value for c in ",{}")):
                raise ValueError(f"{label} · Use ASCII letters, numbers or spaces.")
        self.set_values(ui["vars"], values)
        self._write_params(ui)

    def job_settings(self, action, values):
        job = values["Job number"]
        if not job.isdigit() or not 1 <= int(job) <= 50:
            raise ValueError("Enter a job number from 1 to 50.")
        self.js_vars["job"].set(job)
        if action == "read":
            self.job_loaded.clear()
            self.read_job = int(job)
            self._read_js()
            return
        if len(self.job_loaded) != 2 or self.read_job != int(job):
            raise ValueError("Read both halves of this job from the controller first.")
        rpm = values["Retract RPM"]
        if not rpm.isdigit() or not 1 <= int(rpm) <= 99999:
            raise ValueError("Enter a retract RPM from 1 to 99999.")
        self.set_values({f"Seq {i + 1:02d} · {label}": field
                         for key, label in (("tp", "Program"), ("tr", "Repeat"))
                         for i, field in enumerate(self.js_vars[key])}, values)
        self.set_values({"Retract direction": self.js_vars["dir"],
                         "Retract force (0–9)": self.js_vars["force"],
                         "Retract RPM": self.js_vars["rpm"]}, values)
        self._write_js(self.js_vars["job"], self.js_vars["tp"], self.js_vars["dir"],
                       self.js_vars["force"], self.js_vars["rpm"])

    def request(self, msg):
        action = msg["action"]
        if action == "sign_in":
            role = msg["role"]
            if role not in ("operator", "engineer") or not self.verify_password(role, msg["password"]):
                raise ValueError("Invalid role or password.")
            self.role = role
            self.update("role", role)
        elif action == "sign_out":
            self.role = ""
            self.op_loaded = False
            self.confirmation = None
            self.update("role", "")
        elif action in ("connect", "disconnect"):
            self.require("engineer")
            if action == "connect":
                self.apply_connection(msg["values"])
            else:
                self.disconnect()
        elif action in ("read", "write"):
            self.controller_action(msg["form"], action, msg["values"])
        elif action == "confirm":
            pending, self.confirmation = self.confirmation, None
            if pending and pending[:3] == (msg["id"], self.link_id, self.role) and msg["accept"]:
                self.require_connected()
                pending[3]()
        elif action == "scan":
            self.scan(msg["code"])
        elif action == "clear_curve":
            self.curve.clear()
            self.curve_active = False
            self.curve_dirty = True
        elif action == "reset":
            self.counts = dict.fromkeys(self.counts, 0)
            self._refresh_counts()
        elif action == "clear_results":
            self.records.clear()
            self.send("clear_results")
        elif action in ("export_csv", "export_xml"):
            if not self.records:
                raise ValueError("No results to export yet.")
            if not self._saved_rows():
                raise ValueError("Every result is NG and NG results are hidden from saved files.")
            (self._save_csv if action == "export_csv" else self._save_xml)(msg["path"])
            self.send("notice", title="Export complete", text=msg["path"], level="success")
        elif action == "csv_autosave":
            self.set_csv_autosave(bool(msg["enabled"]))
        elif action == "appearance":
            theme = msg["theme"]
            if theme not in ("light", "dark", "system"):
                raise ValueError("Choose System, Light or Dark.")
            self.save_preferences({"theme": theme})
            self.update("theme", theme)
        elif action == "preferences":
            self.require("engineer")
            changes = {key: msg["values"][key] for key in PREFERENCES if key in msg["values"]}
            if not str(changes.get("barcode_len", self.cfg["barcode_len"])).isdigit():
                raise ValueError("Barcode length must be a whole number.")
            self.save_preferences(changes)
            self.set_csv_autosave(self.cfg.get("csv_autosave", True))
            self.refresh_barcode_rule()
            self.update("theme", self.cfg.get("theme", "system"))
            if not self.cfg.get("xml_enabled", True) or "xml_dir" in changes:
                self._close_xml()
            self.send("notice", title="Preferences saved", text="", level="success")
        elif action == "password":
            self.require("engineer")
            role = msg["role"]
            if role not in ("engineer", "operator"):
                raise ValueError("Select an account.")
            if role == "engineer" and not self.verify_password("engineer", msg["current"]):
                raise ValueError("Enter the current engineer password.")
            password = msg["password"]
            if len(password) < 4:
                raise ValueError("Use at least four characters.")
            salt = config.secrets.token_hex(8)
            keys = ("op_salt", "op_hash") if role == "operator" else ("salt", "pw_hash")
            self.save_preferences({keys[0]: salt, keys[1]: config._hash_pw(password, salt)})
            self.send("notice", title="Password updated", text="", level="success")
        elif action == "limits":
            self.require("engineer")
            self.require_connected()
            self._send_simple("CMD116", ["1", "1"], False)
        elif action == "console":
            self.require("engineer")
            self.require_connected()
            cmd = msg["command"].strip()
            fields = msg["fields"].strip()
            if not cmd or not cmd.isascii() or not cmd.isalnum() or any(c in fields for c in "{}\r\n"):
                raise ValueError("Enter a command header and comma-separated fields.")
            frame = ProtocolEngine.build(cmd, fields.split(",") if fields else [])
            self._confirm_write("Send raw frame", frame,
                                lambda: self.engine.send_frame(frame, source="console"))
        elif action == "console_options":
            self.require("engineer")
            self.pause_var.set(msg["pause"])
            self.hide_hb.set(msg["hide"])
            self.ack_mode = "none" if msg["passive"] else "CMD100"
            self.engine.ack_mode = self.ack_mode
        else:
            raise ValueError(f"Unknown action: {action}")


    def set_csv_autosave(self, enabled):
        self.csv_autosave.set(enabled)
        self.update("csv_autosave", enabled)
        if not enabled:
            self._close_csv()

    def run(self):
        self.start()
        try:
            while True:
                try:
                    item = self.inbox.get(timeout=0.025)
                except queue.Empty:
                    item = None
                try:
                    if item and item[0] == "stop":
                        return
                    if item and item[0] == "request":
                        self.request(item[1])
                    elif item and item[0] == "opened":
                        self.on_opened(*item[1:])
                    elif item:
                        self._write_error("Invalid request", item[1])
                    for _ in range(256):
                        try:
                            event = self.engine.q.get_nowait()
                        except queue.Empty:
                            break
                        self.on_engine_event(event)
                    if self.last_message_at and time.monotonic() - self.last_message_at >= 15:
                        self.on_engine_event(("lost", "No controller frames received for 15 seconds."))
                    while self.timers and self.timers[0][0] <= time.monotonic():
                        _, key, callback = heapq.heappop(self.timers)
                        if key in self.cancelled:
                            self.cancelled.discard(key)
                        else:
                            callback()
                except (KeyError, TypeError, ValueError, OSError, OverflowError) as exc:
                    self._write_error("Action failed", str(exc))
                if self.dirty:
                    self.send("state", values=self.dirty)
                    self.dirty.clear()
                if self.frames:
                    self.send("frames", lines=self.frames, headers=self.headers)
                    self.frames.clear()
                if self.curve_dirty:
                    self.send("curve", points=self.curve)
                    self.curve_dirty = False
        finally:
            self.disconnect()
            self._close_xml()


def main():
    parser = argparse.ArgumentParser(description="KL-TCG Studio")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--tcp", metavar="HOST:PORT")
    modes.add_argument("--port")
    parser.add_argument("--baud")
    parser.add_argument("--connect", action="store_true")
    args = parser.parse_args()
    if "KLTCG_DATA_DIR" not in os.environ:
        config.DATA_DIR = str(Path(os.environ.get("LOCALAPPDATA", Path.home())) / "KltcgStudio")
    overrides = {}
    if args.tcp:
        host, sep, port = args.tcp.rpartition(":")
        if not sep or not host or not port.isdigit() or not 1 <= int(port) <= 65535:
            parser.error("--tcp needs HOST:PORT")
        overrides.update(conn_mode=LAN, conn_host=host.strip("[]"), conn_tcpport=port, auto_connect=True)
    if args.port:
        overrides.update(conn_mode=SERIAL, conn_port=args.port, auto_connect=True)
    if args.baud:
        overrides["conn_baud"] = args.baud
    if args.connect:
        overrides["auto_connect"] = True

    def send(event, **data):
        print(json.dumps(dict(event=event, **data), ensure_ascii=True), flush=True)

    studio = Desktop(send, overrides)

    def read_requests():
        for line in sys.stdin:
            try:
                studio.inbox.put(("request", json.loads(line)))
            except ValueError as exc:
                studio.inbox.put(("error", str(exc)))
        studio.inbox.put(("stop",))

    threading.Thread(target=read_requests, daemon=True).start()
    studio.run()


if __name__ == "__main__":
    main()
