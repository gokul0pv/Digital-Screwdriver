"""Tests for the fixed kltcg_studio.py (KL-TCG Studio).

Part 1 checks each protocol fix against the frame layouts.
Part 2 drives the real UI like a tester: every button A→Z and Z→A
(disconnected and connected to the simulator) and every screen size.

    python -m unittest tests.test_studio -v      (from the repository root)
"""

import os
import queue
import shutil
import sys
import tempfile
import unittest
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
import customtkinter as ctk  # noqa: E402

import uikit as K  # noqa: E402

TMP = tempfile.mkdtemp(prefix="kltcg_t4_")
_cwd = os.getcwd()
os.chdir(TMP)                 # kltcg_studio writes logs/ and XMLFiles/ relative to cwd
from kltcg_studio import config  # noqa: E402
from kltcg_studio.app import KLTCGStudio  # noqa: E402
from kltcg_studio.protocol import constants, detect, engine, frames, units  # noqa: E402
from kltcg_studio.ui import theme, widgets  # noqa: E402
config.CONFIG_PATH = os.path.join(TMP, "kltcg_studio.json")
config.DATA_DIR = TMP
os.chdir(_cwd)

REQ101 = ("REQ101,2023,12,16,09,27,36,2123,7561,30439E07-000--00,202108170005,"
          "19264949,t20230302u0,1,")


def body(frame: str) -> list:
    return frame[1:-1].split(",")


def payload(frame: str) -> list:
    """Fields after Y,M,D,h,m,s,CHK,KEY (what the code calls payload)."""
    return body(frame)[9:]


class Protocol(unittest.TestCase):
    def test_pc_stamp_checksum_and_key(self):
        s = frames.pc_stamp(datetime(2023, 12, 16, 9, 27, 32))
        self.assertEqual(s, ["2023", "12", "16", "09", "27", "32", "2119", "7557"])

    def test_ack_is_cmd100_with_pc_time(self):
        eng = engine.ProtocolEngine(queue.Queue(), log_dir=os.path.join(TMP, "logs"))
        sent = []
        eng.send_frame = lambda f, source="": sent.append(f)
        old = ("REQ100,2001,01,01,01,01,01,2006,7444," + ",".join(["0"] * 18))
        for hdr in ("REQ100", "DATA100", "REQ101", "ANS108", "ANS116", "ANS124"):
            eng._dispatch(old.replace("REQ100", hdr))
        eng._dispatch(old.replace("REQ100", "REQ105"))
        eng._dispatch("DATA101,00.021,000.00,2230,")
        self.assertEqual(len(sent), 6)               # REQ105 / DATA101: no ack
        for f in sent:
            b = body(f)
            self.assertEqual(b[0], "CMD100")
            self.assertTrue(f.endswith(",1,1,}"))
            self.assertNotEqual(b[1], "2001")         # not an echo
            self.assertEqual(int(b[8]), int(b[7]) + 5438)
            self.assertEqual(int(b[7]), sum(int(x) for x in b[1:7]))

    def test_barcode_with_comma(self):
        p = REQ101.split(",")
        self.assertEqual(frames.req101_barcode(REQ101, p, "19264949"),
                         "30439E07-000--00,202108170005")
        self.assertEqual(frames.req101_barcode(REQ101, p, ""),
                         "30439E07-000--00,202108170005")

    def test_maps_match_decompiled_layouts(self):
        ctrl = {label: slot for label, slot, *_ in constants.CTRL_MAP}
        self.assertEqual(ctrl["Torque Unit"], 2)
        self.assertEqual(ctrl["Output Select"], 7)
        self.assertEqual(ctrl["Start Signal"], 14)
        prog = {label: slot for label, slot, *_ in constants.TP_MAP}
        self.assertEqual((prog["Reverse Parameter"], prog["First Step"],
                          prog["Fifth Step"], prog["OK ALL Stop"],
                          prog["NG Stop"]), (3, 4, 8, 11, 12))


class Units(unittest.TestCase):
    """Step torque is kgf.cm on the wire whatever unit the controller shows."""

    def test_round_trip_in_every_unit(self):
        for unit, shown in (("kgf.cm", "3.06"), ("lbf.in", "2.66"),
                            ("N.m", "0.300"), ("kgf.m", "0.0306")):
            self.assertEqual(units.wire_to_display("3.06", unit), shown, unit)
            self.assertEqual(units.display_to_wire(shown, unit), "3.06", unit)

    def test_convert_keeps_the_physical_torque(self):
        self.assertEqual(units.convert_display("3.06", "kgf.cm", "lbf.in"), "2.66")
        self.assertEqual(units.convert_display("2.66", "lbf.in", "kgf.cm"), "3.06")

    def test_unit_code_orders(self):
        # settings (CMD103/ANS108) and DATA100 number the units differently
        for d100, name in constants.TORQUE_UNITS.items():
            self.assertEqual(units.SETTING_UNITS[units.DATA100_TO_SETTING[d100]], name)


class AppCase(unittest.TestCase):
    """Builds the real KL-TCG Studio window."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kltcg_t4ui_")
        self.cwd = os.getcwd()
        os.chdir(self.tmp)
        config.CONFIG_PATH = os.path.join(self.tmp, "kltcg_studio.json")
        config.DATA_DIR = self.tmp
        self.dialogs = K.Dialogs(self.tmp).__enter__()
        ctk.set_widget_scaling(1.0)
        self.root = ctk.CTk()
        self.app = KLTCGStudio(self.root)
        self.app.unlocked = True          # supervisor pages without the prompt
        self.errors = K.Errors(self.root)
        self.sent = []
        real = self.app.engine.send_frame

        def capture(frame, source="manual"):
            self.sent.append(frame)
            return real(frame, source)
        self.app.engine.send_frame = capture
        self.sim = None
        K.pump(self.root, 0.4)

    def tearDown(self):
        try:
            self.app.on_close()
        except Exception:
            pass
        if self.sim:
            self.sim.stop()
        self.dialogs.__exit__()
        ctk.set_widget_scaling(1.0)
        os.chdir(self.cwd)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def connect(self, interval=1.0):
        self.sim, port = K.start_sim(interval)
        self.app.mode_var.set("Ethernet (TCP)")
        self.app._sync_mode()
        self.app.host_var.set("127.0.0.1")
        self.app.tcpport_var.set(str(port))
        self.app._connect()
        self.assertTrue(self.app.engine.tp.is_open)
        K.pump(self.root, 2.5)

    def writes(self, cmd):
        return [f for f in self.sent if f.startswith("{" + cmd + ",")]

    def assertNoErrors(self):
        self.assertEqual(self.errors.items, [], "\n".join(self.errors.items))


class Fixes(AppCase):
    def test_settings_readback_then_write_keeps_each_value_in_place(self):
        # ANS108 layout (decompiled ANS108): [9] barcode, [10] batch, [11] id,
        # [12] unit, [13] gate, [14] op, [15] start signal, [19] OKALL signal,
        # [22] output, [23] buzzer, [24] lang, [25] auto zero, [26] LED, [27] start
        ans = ["ANS108", "2026", "10", "23", "12", "00", "00", "2071", "7509",
               "1", "1", "7", "3", "2", "1", "1", "0", "0", "IO", "1", "TSN",
               "DSN", "2", "1", "0", "1", "2", "1", ""]
        self.app._on_ans108(ans)
        self.app.engine.tp.kind = "tcp"            # pretend a link for the write
        self.app.engine.tp.sock = object()
        self.app.engine.tp.write = lambda data: None
        self.app._write_ctrl()
        frame = self.writes("CMD103")[-1]
        p = payload(frame)
        # const, id, unit, gate, op, okall, batch, output, buzzer, lang, autoz,
        # led, start, barcode, start-signal (inverted), feed
        self.assertEqual(p[:16], ["1", "7", "3", "2", "1", "1", "1", "2", "1",
                                  "0", "1", "2", "1", "1", "0", "1"])
        self.assertNoErrors()

    def test_output_not_rs232_warns(self):
        self.app.ctrl_w["Output Select"].set("LAN")
        self.app.engine.tp.kind, self.app.engine.tp.sock = "tcp", object()
        self.app.engine.tp.write = lambda data: None
        self.dialogs.calls.clear()
        self.app._write_ctrl()
        self.assertEqual(self.dialogs.calls[0][0], "askyesno")
        frame = self.writes("CMD103")[-1]
        self.assertEqual(payload(frame)[7], "1")

    def _fake_link(self):
        self.app.engine.tp.kind, self.app.engine.tp.sock = "tcp", object()
        self.app.engine.tp.write = lambda data: None

    def test_program_write_layout_formula_and_rec(self):
        self._fake_link()
        ui = self.app.tp_ui
        self.app.dev_fw = 2.010
        # without the formula the write is blocked
        self.app._write_params(ui)
        self.assertEqual(self.writes("CMD122"), [])
        self.assertIn("showerror", [c[0] for c in self.dialogs.calls])
        # read-back: program 3, name, rev 9, steps 1-5, alarms, stops, REC
        self.app._pending_read = ui
        self.app._apply_readback(["2", "3", "PRG3", "9", "11", "12", "13", "14",
                                  "15", "2.5", "3.5", "1", "7", "10101", "1", ""])
        self.app._apply_readback(["4", "200", "-150", "5"])
        self.app._write_params(ui)
        p = payload(self.writes("CMD122")[-1])
        self.assertEqual(p[3:13], ["9", "11", "12", "13", "14", "15", "2.5",
                                   "3.5", "1", "7"])
        self.assertEqual(p[13:17], ["200", "-150", "5", "10101"])
        # older firmware: no REC slot
        self.app.dev_fw = 2.0
        self.app._write_params(ui)
        p = payload(self.writes("CMD122")[-1])
        self.assertEqual(p[13:17], ["200", "-150", "5", "1"])
        self.assertNoErrors()

    def test_step_write_no_crash_and_keeps_kp_ki(self):
        self._fake_link()
        ui = self.app.ts_ui
        self.app._pending_read = ui
        rb = ["1", "4", "STEPX", "800", "2", "0.000", "999.9", "3.06", "1",
              "0.8", "999.9", "0.0", "4.00", "2.00", "0", "33", "44", "55", "66",
              ""]
        self.app._apply_readback(rb)
        self.app._write_params(ui)                  # used to raise KeyError
        frames = self.writes("CMD121")
        self.assertEqual(len(frames), 1)
        p = payload(frames[-1])
        self.assertEqual(p[14:18], ["33", "44", "55", "66"])
        self.assertTrue(ui["preview"].get().startswith("{CMD121,"))
        self.assertNoErrors()

    def test_job_sequence_two_frames_with_repeats(self):
        self._fake_link()
        jv = self.app.js_vars
        for i in range(50):
            jv["tp"][i].set(str((i % 9) + 1))
            jv["tr"][i].set("2")
        jv["dir"].set("CCW  (code 0)")
        jv["force"].set("6")
        jv["rpm"].set("700")
        jv["job"].set("4")
        self.app._write_js(jv["job"], jv["tp"], jv["dir"], jv["force"], jv["rpm"])
        K.pump(self.root, 1.4)
        frames = self.writes("CMD123")
        self.assertEqual(len(frames), 2)
        a, b = payload(frames[0]), payload(frames[1])
        self.assertEqual(a[:5], ["1", "4", "0", "1", "2"])
        self.assertEqual(b[:5], ["1", "4", "1", str((25 % 9) + 1), "2"])
        self.assertEqual(a[53:57], ["0", "6", "700", "1"])
        self.assertTrue(frames[0].endswith(",}"))
        self.assertNoErrors()

    def test_job_readback_decoded(self):
        trip = []
        for i in range(25):
            trip += [str(i + 26), "3", "0"]
        self.app._apply_readback(["3", "5", "30", "26"] + trip + ["1", "4", "650",
                                                                   "1", ""])
        jv = self.app.js_vars
        self.assertEqual(jv["tp"][25].get(), "26")
        self.assertEqual(jv["tr"][49].get(), "3")
        self.assertEqual(jv["dir"].get(), "CW  (code 1)")
        self.assertEqual((jv["force"].get(), jv["rpm"].get()), ("4", "650"))

    def test_counters_and_clear_table(self):
        line = ("DATA100,2023,12,16,09,27,47,2134,7572,4,001,19264949,t2023,"
                "0000000007,01,01,01,******,01,0002.7400,0,0000.3920,0005.0,"
                "00/03,1,OKALL,0,")
        self.app._on_rx(line, "DATA100", False)
        self.assertEqual(self.app.counts, {"OK": 1, "NG": 0, "OKALL": 1})
        self.app._clear_table()
        self.app._on_rx(line, "DATA100", False)     # controller re-send
        self.assertEqual(len(self.app.records), 0)
        ng = line.replace("0000000007", "0000000008").replace("OKALL", "1NG-F")
        self.app._on_rx(ng, "DATA100", False)
        self.assertEqual(self.app.counts["NG"], 1)
        self.assertNoErrors()

    def test_req101_barcode_reaches_ui(self):
        self.app.ctrl_vals["Tool SN"].set("19264949")
        self.app._on_rx(REQ101, "REQ101", False)
        self.assertEqual(self.app.barcode, "30439E07-000--00,202108170005")


class TorqueUnits(AppCase):
    STEP = ["1", "4", "STEPX", "800", "2", "0.000", "999.9", "3.06", "1",
            "0.8", "999.9", "0.0", "4.00", "2.00", "0", "33", "44", "55", "66", ""]

    def _fake_link(self):
        self.app.engine.tp.kind, self.app.engine.tp.sock = "tcp", object()
        self.app.engine.tp.write = lambda data: None

    def test_step_read_and_write_in_lbf_in(self):
        """The bug: in lbf.in the form showed kgf.cm numbers and sent the
        typed lbf.in numbers as kgf.cm."""
        self._fake_link()
        self.app._on_ans108(["ANS108"] + ["0"] * 8 + ["1", "0", "1", "3"] + ["0"] * 15)
        self.assertEqual(self.app.ctrl_unit, "lbf.in")
        ui = self.app.ts_ui
        ui["idx"].set("4")
        self.app._pending_read = ui
        self.app._apply_readback(list(self.STEP))
        v = ui["vars"]
        self.assertEqual((v["Torque condition"].get(), v["HI Torque"].get(),
                          v["LO Torque"].get()), ("2.66", "3.47", "1.74"))
        v["Torque condition"].set("3.00")             # 3.00 lbf.in = 3.46 kgf.cm
        self.app._write_params(ui)
        p = payload(self.writes("CMD121")[-1])
        self.assertEqual((p[7], p[12], p[13]), ("3.46", "4.00", "2.00"))
        self.assertEqual(v["Torque condition"].get(), "3.00")   # form keeps lbf.in
        self.assertNoErrors()

    def test_unit_change_converts_the_step_form(self):
        ui = self.app.ts_ui
        ui["vars"]["Torque condition"].set("3.06")
        self.app._learn_unit("1")                     # N.m
        self.assertEqual(ui["vars"]["Torque condition"].get(), "0.300")
        self.assertEqual(self.app.t_unit.var.get(), "N.m")
        self.assertNoErrors()

    def test_data100_unit_is_learned(self):
        line = ("DATA100,2026,10,24,10,00,00,2070,7508,4,001,T01,D01,0000000007,01,"
                "01,01,******,01,0002.6600,2,0000.4000,0005.0,02/03,1,OK,0,")
        self.app._on_rx(line, "DATA100", False)
        self.assertEqual(self.app.ctrl_unit, "lbf.in")
        self.assertEqual(self.app.t_unit.var.get(), "lbf.in")

    def test_operator_changes_torque_and_unit_on_the_controller(self):
        self.connect(interval=60)                   # no tightenings: quiet link
        K.pump(self.root, 2.5)                      # REQ100 -> program -> step
        self.assertEqual(self.app.active_step, 1)
        self.assertEqual(self.app.t_set.var.get(), "3.06")
        self.assertEqual(self.app.t_unit.var.get(), "kgf.cm")
        self.app.role = "operator"
        self.app.show_page("Torque Setup")
        self.app._op_load()
        K.pump(self.root, 1.5)
        ov = self.app.op_vars
        self.assertEqual((ov["Set Torque"].get(), ov["HI Torque"].get(),
                          ov["LO Torque"].get(), ov["RPM"].get()),
                         ("3.06", "4.00", "2.00", "980"))
        self.app.op_unit_var.set("lbf.in")          # same torque, new numbers
        self.assertEqual(ov["Set Torque"].get(), "2.66")
        ov["Set Torque"].set("3.00")
        ov["RPM"].set("900")
        self.app._op_write()
        K.pump(self.root, 2.0)
        ctrl = payload(self.writes("CMD103")[-1])
        step = payload(self.writes("CMD121")[-1])
        self.assertEqual(ctrl[2], "3")                         # Lb-in
        self.assertEqual(ctrl[7], "2")                         # still RS232
        self.assertEqual((step[1], step[3], step[7]), ("1", "900", "3.46"))
        self.assertEqual(self.sim.settings["unit"], 3)
        # read back from the controller and shown in the new unit
        self.assertEqual(self.app.ctrl_unit, "lbf.in")
        self.assertEqual(self.app.t_unit.var.get(), "lbf.in")
        self.assertEqual(self.app.t_set.var.get(), "3.00")
        self.assertNoErrors()

    def test_operator_write_blocked_until_loaded(self):
        self.connect(interval=60)
        self.app.setpoint = None
        self.app._op_write()
        self.assertEqual(self.writes("CMD121"), [])
        self.assertIn("Load", self.app.op_note.cget("text"))


class AutoConnect(AppCase):
    """Start-up: find the port, connect, close the Connecting screen."""

    DEAD = "socket://127.0.0.1:1"            # nothing listens here

    def pump_until(self, cond, seconds):
        for _ in range(int(seconds / 0.1)):
            if cond():
                return True
            K.pump(self.root, 0.1)
        return cond()

    def test_probe_finds_the_controller_only(self):
        self.sim, port = K.start_sim(60)
        url = f"socket://127.0.0.1:{port}"
        self.assertFalse(detect.probe(self.DEAD, 115200))
        self.assertEqual(detect.find_controller([self.DEAD, url], 115200), url)

    def test_automatic_connect_never_changes_the_default(self):
        self.sim, port = K.start_sim(60)
        before = config.load_config().get("conn_mode", "Serial (RS-232)")
        self.app.mode_var.set("Ethernet (TCP)")          # e.g. python main.py --tcp
        self.app._sync_mode()
        self.app.host_var.set("127.0.0.1")
        self.app.tcpport_var.set(str(port))
        self.app._auto_connect()
        self.assertTrue(self.pump_until(lambda: self.app.engine.running, 8))
        self.assertEqual(config.load_config().get("conn_mode", "Serial (RS-232)"), before)
        self.app._disconnect()
        self.app._connect()                              # the Connect button saves it
        self.assertEqual(config.load_config()["conn_mode"], "Ethernet (TCP)")
        self.assertNoErrors()

    def test_finds_port_connects_and_closes_the_start_screen(self):
        self.sim, port = K.start_sim(60)
        url = f"socket://127.0.0.1:{port}"
        self.app._show_connecting()
        self.assertTrue(self.app.splash.winfo_exists())
        self.app._auto_connect(ports=[self.DEAD, url])
        self.assertTrue(self.pump_until(lambda: self.app.engine.running, 8))
        self.assertIn("Connected", self.app.conn_lbl.cget("text"))
        self.assertTrue(self.pump_until(lambda: self.app.splash is None, 2))
        self.assertEqual(self.app.port_var.get(), url)
        self.assertEqual(config.load_config()["conn_port"], url)   # tried first next time
        self.assertNoErrors()

    def test_not_found_keeps_trying(self):
        self.app._show_connecting()
        self.app._auto_connect(ports=[self.DEAD])
        self.assertTrue(self.pump_until(lambda: not self.app._detecting, 5))
        self.assertEqual(self.app.conn_lbl.cget("text"), "Controller not found")
        self.assertEqual(self.app.splash_title.cget("text"), "Controller not found")
        self.assertTrue(self.app._jobs.get("autoconn"))            # retry scheduled
        self.app._hide_connecting()                                # carry on offline
        self.assertIsNone(self.app.splash)
        self.app._disconnect()                                     # stops retrying
        self.assertFalse(self.app._jobs.get("autoconn"))
        self.assertNoErrors()

    def test_lost_link_reconnects(self):
        self.connect(interval=60)
        self.assertIn("Connected", self.app.conn_lbl.cget("text"))
        self.sim.drop_client()                                     # cable pulled
        self.assertTrue(self.pump_until(
            lambda: self.app.conn_lbl.cget("text") == "Connection lost", 3))
        self.assertTrue(self.pump_until(lambda: self.app.engine.running, 6))
        self.assertIn("Connected", self.app.conn_lbl.cget("text"))
        self.assertNoErrors()

    def test_connection_settings_left_the_top_bar(self):
        self.app.show_page("Dashboard")
        K.pump(self.root, 0.2)
        self.assertFalse(self.app.btn_conn.winfo_viewable())
        self.assertTrue(self.app.status_pill.winfo_viewable())
        self.app._open_connection_settings()
        K.pump(self.root, 0.2)
        self.assertEqual(self.app.set_tabs.get(), "Connection")
        self.assertTrue(self.app.btn_conn.winfo_viewable())

    def test_operator_profile_save_and_load(self):
        ov = self.app.op_vars
        self.app.op_unit_var.set("lbf.in")
        for k, v in (("Set Torque", "2.66"), ("HI Torque", "3.47"),
                     ("LO Torque", "1.74"), ("RPM", "900")):
            ov[k].set(v)
        profile = {"Torque Unit": self.app.op_unit_var, **ov}
        self.app._save_profile("Torque Setup", profile)
        self.app.op_unit_var.set("kgf.cm")
        for k in ov:
            ov[k].set("")
        self.app._load_profile("Torque Setup", profile)
        self.assertEqual(self.app.op_unit_var.get(), "lbf.in")
        self.assertEqual((ov["Set Torque"].get(), ov["RPM"].get()), ("2.66", "900"))
        texts = [K.label(b) for b in K.all_buttons(self.app.pages["Torque Setup"])]
        self.assertIn("Save Profile", texts)
        self.assertIn("Load Profile", texts)


class Roles(AppCase):
    def test_default_passwords(self):
        self.assertTrue(self.app._check_password("1234", "operator"))
        self.assertTrue(self.app._check_password("admin", "engineer"))
        self.assertFalse(self.app._check_password("admin", "operator"))
        self.assertFalse(self.app._check_password("1234", "engineer"))

    def test_operator_sees_torque_setup_only(self):
        self.app.role = "operator"
        self.app._prompt_password = lambda need=None: False   # cancel any prompt
        for page, allowed in (("Dashboard", True), ("Data Log", True),
                              ("Torque Setup", True), ("Settings", False),
                              ("Advanced", False)):
            self.app.show_page("Dashboard")
            self.app.show_page(page)
            self.assertEqual(self.app._current_page == page, allowed, page)

    def test_nobody_signed_in_cannot_open_torque_setup(self):
        self.app.role = None
        self.app._prompt_password = lambda need=None: False
        self.app.show_page("Torque Setup")
        self.assertEqual(self.app._current_page, "Dashboard")

    def test_engineer_sets_operator_password(self):
        self.app.op_pw_new.insert(0, "5678")
        self.app.op_pw_new2.insert(0, "5678")
        self.app._set_operator_password()
        self.assertTrue(self.app._check_password("5678", "operator"))
        self.assertFalse(self.app._check_password("1234", "operator"))
        self.assertEqual(config.load_config()["op_hash"], self.app.cfg["op_hash"])


class Tester(AppCase):
    PAGES = ["Dashboard", "Data Log", "Torque Setup", "Settings", "Advanced"]
    TABS = ["Connection", "Device", "Tightening Step", "Program", "Job Sequence",
            "Security"]
    # Find controller would probe this PC's real serial ports
    SKIP = ("Connect", "Disconnect", "Find controller")

    def views(self):
        for page in self.PAGES:
            if page == "Settings":
                for tab in self.TABS:
                    yield page, tab
            else:
                yield page, None

    def show(self, page, tab):
        self.app.show_page(page)
        if tab:
            self.app.set_tabs.set(tab)
        K.pump(self.root, 0.15)
        # the lock button would open a modal password prompt; skip it by
        # identity (its caption is only an icon on small screens)
        return [b for b in K.all_buttons(self.root)
                if b.winfo_ismapped() and b is not self.app.lock_btn]

    def click_everything(self, order):
        clicked = []
        for page, tab in self.views():
            clicked += K.click_all(self.root, self.show(page, tab), order,
                                   skip=self.SKIP, settle=0.05)
        return clicked

    def test_all_buttons_disconnected_az_za(self):
        clicked = self.click_everything("az") + self.click_everything("za")
        self.assertNoErrors()
        for must in ("Export CSV", "Read from controller", "Write to controller",
                     "Save Profile", "Read Tool Limits", "Send"):
            self.assertIn(must, clicked)

    def test_all_buttons_connected_az_za(self):
        self.connect()
        clicked = self.click_everything("az") + self.click_everything("za")
        K.pump(self.root, 2.5)
        self.assertNoErrors()
        self.assertTrue(self.app.engine.tp.is_open)
        self.assertIn("Write to controller", clicked)
        sent = list(self.sim.received)
        heads = {s[1:7] for s in sent}
        for h in ("CMD100", "CMD103", "CMD108", "CMD116", "CMD121", "CMD123",
                  "CMD124"):
            self.assertIn(h, heads)
        bad = [s for s in sent if s.startswith("{CMD") and not K.valid_frame(s)
               and not s.startswith("{CMD151")]   # console frame has no stamp
        self.assertEqual(bad, [], bad[:3])
        self.assertTrue(self.app.records, "no results recorded while connected")

    def test_every_screen_size(self):
        sizes = [(760, 520), (860, 560), (1024, 768), (1280, 720), (1366, 768),
                 (1920, 1080), (2560, 1440), (3840, 2160)]
        report = {}
        for w, h in sizes:
            self.root.geometry(f"{w}x{h}+0+0")
            K.pump(self.root, 0.3)
            self.app.autoscale.apply()
            self.app._relayout()
            K.pump(self.root, 0.6)
            cut = {}
            for page, tab in self.views():
                bad = K.overflow(self.root, self.show(page, tab))
                if bad:
                    cut[f"{page}/{tab}"] = bad
            self.show("Dashboard", None)
            # the operator essentials are on screen at every size
            for name in ("scan_entry", "banner", "kpi_box", "count_card"):
                self.assertTrue(getattr(self.app, name).winfo_ismapped(),
                                f"{name} hidden at {w}x{h}")
            b = self.app.theme_btn
            report[(w, h)] = (b.winfo_width(), b.winfo_height(),
                              self.app.autoscale.current, self.app.layout, cut)
        self.assertNoErrors()
        self.size_report = report
        small, big = report[(1024, 768)], report[(3840, 2160)]
        self.assertGreater(big[0], small[0] * 1.8, report)
        self.assertGreater(big[1], small[1], report)
        self.assertEqual(report[(1920, 1080)][3], "wide", report)
        self.assertEqual(report[(760, 520)][3], "medium", report)
        cut_any = {s: r[4] for s, r in report.items() if r[4]}
        self.assertEqual(cut_any, {}, f"buttons cut off: {cut_any}")


class Redesign(AppCase):
    """The operator page: scanning without clicks, layout, chart fix."""

    def key(self, widget, ch=None, keysym=None):
        from types import SimpleNamespace
        self.app._global_key(SimpleNamespace(widget=widget, char=ch or "",
                                             keysym=keysym or ch))

    def test_scan_bar_on_dashboard_opens_session(self):
        self.app.show_page("Dashboard")
        K.pump(self.root, 0.3)
        self.assertTrue(self.app.scan_entry.winfo_ismapped())
        self.app.scan_entry.insert(0, "fic12345678")      # forced to upper case
        self.app._on_scan()
        self.assertEqual(self.app.barcode, "FIC12345678")
        self.assertEqual(self.app.session_lbl.cget("text"), "ACTIVE PART")
        self.assertEqual(self.app.bc_lbl.cget("text"), "FIC12345678")
        # named by serial only; written when the first result arrives
        self.assertEqual(os.path.basename(self.app.xml_file_path), "FIC12345678.xml")
        self.assertEqual(self.app.scan_entry.get(), "")    # cleared for the next
        self.app.scan_entry.insert(0, "WRONG")
        self.app._on_scan()
        self.assertIn("Rejected", self.app.scan_state.cget("text"))
        self.assertEqual(self.app.barcode, "FIC12345678")  # session kept
        self.assertNoErrors()

    def test_scanner_works_on_any_page_without_a_click(self):
        self.app.show_page("Data Log")
        K.pump(self.root, 0.3)
        target = self.app.tree                             # focus on a table
        for ch in "FIC87654321":
            self.key(target, ch)
        self.key(target, keysym="Return")
        self.assertEqual(self.app.barcode, "FIC87654321")
        # typing into a real input is left alone
        entry = self.app.scan_entry._entry
        self.key(entry, "X")
        self.assertEqual(self.app.scan_buffer, "")
        self.assertNoErrors()

    def test_scan_field_rearms_itself(self):
        self.app.show_page("Dashboard")
        self.app.tree.focus_set()
        K.pump(self.root, 1.4)                             # _keep_armed runs
        self.assertIs(self.root.focus_get(), self.app.scan_entry._entry)

    def test_curve_end_marker_is_not_drawn(self):
        for t, q in ((0.05, 0.1), (0.2, 1.5), (0.4, 3.0), (0.0, 0.0)):
            self.app._on_data101(["DATA101", f"{t:06.3f}", f"{q:06.2f}", "1"])
        self.assertEqual(self.app.chart.points[-1], (0.4, 3.0))
        self.assertEqual(len(self.app.chart.points), 3)

    def test_counters_card_and_recent_results(self):
        base = ("DATA100,2023,12,16,09,27,47,2134,7572,4,001,T01,DEV,{n},01,01,01,"
                "******,01,0002.7400,0,0000.3920,0005.0,00/03,1,{s},0,")
        for n, s in ((11, "OK"), (12, "1NG-F"), (13, "OKALL")):
            self.app._on_rx(base.format(n=f"{n:010d}", s=s), "DATA100", False)
        self.assertEqual([self.app.count_lbls[k].cget("text")
                          for k in ("OK", "NG", "OKALL")], ["2", "1", "1"])
        rows = [self.app.recent.item(i, "values")[1]
                for i in self.app.recent.get_children()]
        self.assertEqual(rows, ["OKALL", "1NG-F", "OK"])   # newest first
        self.assertIn("OKALL", self.app.banner.var.get())
        self.app._reset_counts()
        self.assertEqual(self.app.count_lbls["NG"].cget("text"), "0")
        self.assertNoErrors()

    def test_layout_modes(self):
        for (w, h), mode in (((1280, 800), "wide"), ((800, 600), "medium")):
            self.root.geometry(f"{w}x{h}+0+0")
            K.pump(self.root, 0.3)
            self.app.autoscale.apply()
            self.app._relayout()
            K.pump(self.root, 0.4)
            self.assertEqual(self.app.layout, mode)
            info = self.app.banner.grid_info()
            self.assertEqual(int(info["columnspan"]), 1 if mode == "wide" else 2)
        self.app.layout = ""
        self.app.autoscale.current = 1.6                   # e.g. 150 % DPI laptop
        self.app._relayout()
        self.assertEqual(self.app.layout, "narrow")
        # small screens start with the sidebar closed: icons only
        self.assertFalse(self.app.sidebar_open)
        self.assertEqual(self.app.nav_buttons["Dashboard"]["button"].cget("text"), "")

    def test_light_and_dark_theme(self):
        import customtkinter as ctk
        self.app._set_theme("dark")
        K.pump(self.root, 0.3)
        self.assertEqual(ctk.get_appearance_mode(), "Dark")
        self.assertEqual(self.app.cfg["theme"], "dark")       # remembered
        self.assertEqual(self.app.chart.canvas.cget("bg"), theme.CARD[1])
        from tkinter import ttk
        self.assertEqual(ttk.Style().lookup("KL.Treeview", "background"), theme.CARD[1])
        self.assertEqual(self.app.theme_btn.cget("text"), "☀")
        self.app._set_theme("light")
        K.pump(self.root, 0.3)
        self.assertEqual(self.app.chart.canvas.cget("bg"), theme.CARD[0])
        self.assertNoErrors()

    def test_font_is_windows_ui_font(self):
        # Segoe UI Variable on Windows 11, Segoe UI on Windows 10
        self.assertIn(theme.UI_FONT, ("Segoe UI Variable Display",
                                      "Segoe UI Variable Text", "Segoe UI"))
        self.assertTrue(theme.SEMI_FONT[0].startswith(theme.UI_FONT))


class Round6(AppCase):
    """Collapsible sidebar, scanning without Enter, readable colours."""

    def wide(self):
        self.root.geometry("1280x900+0+0")
        K.pump(self.root, 0.3)
        self.app.autoscale.apply()
        self.app._relayout()
        K.pump(self.root, 0.4)
        self.assertEqual(self.app.layout, "wide")

    def type_scan(self, code):
        """Feed keystrokes the way a scanner does (no Enter)."""
        from types import SimpleNamespace
        e = self.app.scan_entry
        for ch in code:
            ev = SimpleNamespace(keysym=ch, char=ch)
            self.app._scan_keypress(ev)
            e.insert("end", ch)
            self.app._scan_keyrelease(ev)
        K.pump(self.root, theme.SCAN_IDLE_MS / 1000 + 0.4)

    # ---- sidebar ----------------------------------------------------
    def test_menu_button_opens_and_closes_sidebar(self):
        self.wide()
        dash = self.app.nav_buttons["Dashboard"]["button"]
        # hidden at start, even on a wide screen, until the menu button is pressed
        self.assertFalse(self.app.sidebar_open)
        self.assertEqual(self.app.rail.winfo_manager(), "")
        self.app.menu_btn.invoke()                       # open
        K.pump(self.root, 0.5)
        self.assertTrue(self.app.sidebar_open)
        self.assertEqual(self.app.rail.winfo_manager(), "pack")
        self.assertEqual(int(self.app._rail_width), 230)
        self.assertEqual(dash.cget("text").strip(), "Dashboard")
        self.assertIn("Engineer", self.app.lock_btn.cget("text"))
        # the icon keeps its full size
        img = [c for c in dash.winfo_children() if c.winfo_class() == "Label"][0]
        self.assertGreaterEqual(img.winfo_width(), 30)
        self.app.menu_btn.invoke()                       # hide again
        K.pump(self.root, 0.5)
        self.assertFalse(self.app.sidebar_open)
        self.assertEqual(self.app.rail.winfo_manager(), "")
        # navigation still works after opening it again
        self.app.menu_btn.invoke()
        K.pump(self.root, 0.5)
        self.app.nav_buttons["Data Log"]["button"].invoke()
        self.assertEqual(self.app._current_page, "Data Log")
        self.assertNoErrors()

    # ---- scanning ---------------------------------------------------
    def test_scan_starts_without_enter(self):
        self.app.show_page("Dashboard")
        self.type_scan("FIC11112222")
        self.assertEqual(self.app.barcode, "FIC11112222")
        self.assertEqual(self.app.scan_entry.get(), "")   # ready for the next
        self.assertEqual(self.app.bc_lbl.cget("text"), "FIC11112222")
        self.assertNoErrors()

    def test_new_scan_replaces_the_old_one(self):
        import time
        self.app.show_page("Dashboard")
        self.type_scan("FIC11112222")
        first = self.app.xml_file_path
        # leftover text in the field (typed by hand, then forgotten)
        self.app.scan_entry.insert(0, "FIC99")
        self.app._scan_last = time.monotonic() - 5
        self.app._cancel("scan")
        self.type_scan("FIC33334444")
        self.assertEqual(self.app.barcode, "FIC33334444")
        self.assertNotEqual(self.app.xml_file_path, first)
        self.assertEqual(self.app.bc_lbl.cget("text"), "FIC33334444")
        self.assertNoErrors()

    def test_same_part_scanned_twice_keeps_its_log(self):
        self.app.show_page("Dashboard")
        self.type_scan("FIC11112222")
        path = self.app.xml_file_path
        self.type_scan("FIC11112222")
        self.assertEqual(self.app.xml_file_path, path)
        self.assertIn("already the active part", self.app.scan_state.cget("text"))

    def test_tab_suffix_scanner(self):
        self.app.show_page("Dashboard")
        self.app.scan_entry.insert(0, "FIC55556666")
        self.assertEqual(self.app._scan_tab(), "break")   # focus stays here
        self.assertEqual(self.app.barcode, "FIC55556666")

    def test_bad_scan_is_rejected_and_cleared(self):
        self.app.show_page("Dashboard")
        self.type_scan("FIC11112222")
        self.type_scan("ABC")
        K.pump(self.root, theme.SCAN_HAND_S + 0.6)   # short code: waits, then rejects
        self.assertEqual(self.app.barcode, "FIC11112222")
        self.assertEqual(self.app.scan_entry.get(), "")
        self.assertIn("Rejected", self.app.scan_state.cget("text"))

    # ---- bug fixes --------------------------------------------------
    def test_reset_counters_asks_first(self):
        self.app.counts = {"OK": 5, "NG": 2, "OKALL": 1}
        self.dialogs.answer_yes = False
        self.app._reset_counts()
        self.assertEqual(self.app.counts["OK"], 5)
        self.dialogs.answer_yes = True
        self.app._reset_counts()
        self.assertEqual(self.app.counts["OK"], 0)

    def test_record_counters_stay_in_step(self):
        line = ("DATA100,2023,12,16,09,27,47,2134,7572,4,001,T01,DEV,0000000031,01,"
                "01,01,******,01,0002.7400,0,0000.3920,0005.0,00/03,1,OK,0,")
        self.app._on_rx(line, "DATA100", False)
        self.assertTrue(self.app.rec_lbl.cget("text").startswith("1 records"))
        self.assertTrue(self.app.sess_lbl.cget("text").startswith("1 records"))
        self.app._clear_table()
        self.assertTrue(self.app.sess_lbl.cget("text").startswith("0 records"))
        self.assertEqual(self.app.recent.get_children(), ())

    def test_logs_go_next_to_the_app(self):
        self.app.scan_entry.insert(0, "FIC77778888")
        self.app._on_scan()
        self.assertTrue(os.path.abspath(self.app.xml_file_path).startswith(
            os.path.abspath(config.DATA_DIR)))

    def test_entry_border_visible_when_scaled_down(self):
        ctk.set_widget_scaling(0.83)
        e = widgets.Entry(self.root, height=54, corner_radius=27, border_width=2)
        e.pack()
        K.pump(self.root, 0.3)
        inner = e._entry
        bottom = inner.winfo_y() + inner.winfo_height()
        self.assertLessEqual(bottom, e._canvas.winfo_height() - 2)

    # ---- readable text ----------------------------------------------
    def test_all_text_readable_in_both_themes(self):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import contrast_audit as CA
        self.connect(interval=0.8)
        K.pump(self.root, 2.0)
        views = [("Dashboard", None), ("Data Log", None), ("Torque Setup", None),
                 ("Settings", "Device"),
                 ("Settings", "Program"), ("Settings", "Job Sequence"),
                 ("Advanced", None)]
        bad = []
        for mode in ("light", "dark"):
            self.app._set_theme(mode)
            for open_ in (True, False):
                self.app.sidebar_open = open_
                self.app._apply_sidebar(animate=False)
                for page, tab in views:
                    self.app.show_page(page)
                    if tab:
                        self.app.set_tabs.set(tab)
                    K.pump(self.root, 0.3)
                    bad += [(mode, page, tab) + b[:5] for b in CA.audit(self.root)]
        self.assertEqual(bad, [], "\n".join(map(str, bad[:15])))


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
