"""Exercise the WinUI service through the same JSON commands the window sends."""

import json
import os
from pathlib import Path
from queue import Empty, Queue
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from kltcg_studio import config
from kltcg_studio.desktop import Desktop
from kltcg_studio.protocol.constants import D100
from simulator import Controller


def available_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ReceiveTest(unittest.TestCase):
    def test_curve_ignores_the_end_marker_and_can_be_cleared(self):
        with TemporaryDirectory() as directory, patch.object(config, "DATA_DIR", directory), \
                patch.object(config, "CONFIG_PATH", os.path.join(directory, "settings.json")):
            app = Desktop(lambda *args, **kwargs: None, {})
            app._on_data101(["DATA101", "0.000", "0.00"])
            app._on_data101(["DATA101", "0.200", "2.12"])
            app._on_data101(["DATA101", "00.000", "000.00"])
            self.assertEqual(app.curve, [[0, 0], [0.2, 2.12]])
            app.request({"action": "clear_curve"})
            self.assertEqual(app.curve, [])
            self.assertFalse(app.curve_active)

    def test_truncated_result_and_same_count_on_two_controllers(self):
        with TemporaryDirectory() as directory, patch.object(config, "DATA_DIR", directory), \
                patch.object(config, "CONFIG_PATH", os.path.join(directory, "settings.json")):
            app = Desktop(lambda *args, **kwargs: None, {})
            app.csv_autosave.set(False)
            app.cfg["xml_enabled"] = False
            fields = ["DATA100"] + [""] * 27
            fields[D100["count"]] = "42"
            fields[D100["status"]] = "OK"
            fields[D100["devsn"]] = "ControllerA"
            fields[D100["torque"]] = "3.00"
            app._on_rx(",".join(fields), "DATA100", True)
            self.assertEqual(app.records, [])
            app._on_rx(",".join(fields), "DATA100", False)
            app._on_rx(",".join(fields), "DATA100", False)
            fields[D100["devsn"]] = "ControllerB"
            app._on_rx(",".join(fields), "DATA100", False)
            self.assertEqual(len(app.records), 2)
            self.assertEqual(app.counts["OK"], 2)


    def test_part_xml_matches_the_vendor_file(self):
        """<serial>.xml byte for byte like the vendor app's FIC00000001.xml; a second
        scan of the same serial appends to the same file."""
        with TemporaryDirectory() as directory, patch.object(config, "DATA_DIR", directory), \
                patch.object(config, "CONFIG_PATH", os.path.join(directory, "settings.json")):
            app = Desktop(lambda *args, **kwargs: None, {})
            app.csv_autosave.set(False)
            app.cfg.update(xml_dir=directory, barcode_len="11", barcode_prefix="FIC")
            app.scan("FIC00000001")
            path = os.path.join(directory, "FIC00000001.xml")
            self.assertEqual(app.xml_file_path, path)
            fields = ["DATA100"] + [""] * 27
            for key, value in dict(Y="2026", M="12", D="01", h="17", m="47", s="53",
                                   devid="001", toolsn="T00VE00001__________",
                                   devsn="C00Z-E00001_________", count="0000000101",
                                   job="01", seq="01", progunit="01", torque="0005.0200",
                                   tqunit="2", ftime="0003.1430", fthread="0013.6",
                                   screw="00/01", status="OKALL", toolstop="0").items():
                fields[D100[key]] = value
            app._on_rx(",".join(fields), "DATA100", False)
            expected = (
                "<LogEntries>\r\n<LogEntry>\r\n<User>Administrator</User>\r\n"
                "<Date_Time>2026-12-01 17:47:53</Date_Time>\r\n<Barcode>FIC00000001</Barcode>\r\n"
                "<Status>OKALL</Status>\r\n<Tool_SN>T00VE00001__________</Tool_SN>\r\n"
                "<Device_SN>C00Z-E00001_________</Device_SN>\r\n"
                "<Device_Count>0000000101</Device_Count>\r\n<Job>01</Job>\r\n"
                "<Sequence>01</Sequence>\r\n<Program_unit>01</Program_unit>\r\n"
                "<Torque>0005.0200</Torque>\r\n<Torque_unit>2</Torque_unit>\r\n"
                "<Fastening_time>0003.1430</Fastening_time>\r\n"
                "<Fastening_thread>0013.6</Fastening_thread>\r\n<Screw_count>00/01</Screw_count>\r\n"
                "<Tool_Stop_Status>0</Tool_Stop_Status>\r\n</LogEntry>\r\n</LogEntries>")
            self.assertEqual(Path(path).read_bytes(), expected.encode("ascii"))
            self.assertEqual(app.state["device_id"], "001")

            app.scan("FIC00000002")                      # another part: its own file
            app.scan("FIC00000001")                      # the first part again: appended
            fields[D100["count"]] = "0000000102"
            app._on_rx(",".join(fields), "DATA100", False)
            text = Path(path).read_bytes().decode("ascii")
            self.assertEqual(text.count("<LogEntry>"), 2)
            self.assertTrue(text.endswith("</LogEntry>\r\n</LogEntries>"))
            # no timestamped names, no empty file for the part that had no result
            self.assertEqual([f for f in os.listdir(directory) if f.endswith(".xml")],
                             ["FIC00000001.xml"])

    def test_hide_ng_exports(self):
        with TemporaryDirectory() as directory, patch.object(config, "DATA_DIR", directory),                 patch.object(config, "CONFIG_PATH", os.path.join(directory, "settings.json")):
            app = Desktop(lambda *args, **kwargs: None, {})
            app.csv_autosave.set(False)
            app.cfg.update(xml_enabled=False, xml_hide_ng=True)
            fields = ["DATA100"] + [""] * 27
            for n, status in enumerate(["OK___", "1NG-F", "OKALL"]):
                fields[D100["count"]] = str(500 + n)
                fields[D100["status"]] = status
                app._on_rx(",".join(fields), "DATA100", False)
            self.assertEqual(len(app.records), 3)
            out = os.path.join(directory, "out.csv")
            app.request({"action": "export_csv", "path": out})
            lines = Path(out).read_text(encoding="utf-8").splitlines()[1:]
            self.assertEqual([(line.split(",")[0], line.split(",")[8]) for line in lines],
                             [("1", "OK"), ("2", "OKALL")])
            out = os.path.join(directory, "out.xml")
            app.request({"action": "export_xml", "path": out})
            text = Path(out).read_text(encoding="utf-8")
            self.assertEqual(text.count("<LogEntry>"), 2)
            self.assertNotIn("NG", text)
            app.records = app.records[1:2]          # only the NG one left
            with self.assertRaisesRegex(ValueError, "hidden"):
                app.request({"action": "export_csv", "path": out})

    def test_multi_screw_part_file_holds_one_count_cycle(self):
        """Like the vendor's FIC00000003.xml: every screw of the count (OK___, 1NG-F, ...,
        OKALL at 00/08) with the raw status; a result after OKALL is the next part's."""
        with TemporaryDirectory() as directory, patch.object(config, "DATA_DIR", directory), \
                patch.object(config, "CONFIG_PATH", os.path.join(directory, "settings.json")):
            app = Desktop(lambda *args, **kwargs: None, {})
            app.csv_autosave.set(False)
            app.cfg.update(xml_dir=directory, barcode_len="11", barcode_prefix="FIC",
                           xml_unassigned=False, xml_hide_ng=False)
            app.scan("FIC00000003")
            cycle = [("OK___", "07/08"), ("1NG-F", "07/08")] + [
                ("OK___", f"{n:02d}/08") for n in range(6, 0, -1)] + [("OKALL", "00/08")]
            fields = ["DATA100"] + [""] * 27
            for number, (status, screw) in enumerate(cycle + [("OK___", "07/08")]):
                fields[D100["count"]] = f"{10512 + number:010d}"
                fields[D100["status"]], fields[D100["screw"]] = status, screw
                app._on_rx(",".join(fields), "DATA100", False)
            text = Path(directory, "FIC00000003.xml").read_bytes().decode("ascii")
            self.assertEqual(text.count("<LogEntry>"), 9)          # the cycle, not the 10th
            self.assertIn("<Status>OK___</Status>", text)
            self.assertIn("<Status>1NG-F</Status>", text)
            self.assertTrue(text.endswith(
                "<Screw_count>00/08</Screw_count>\r\n<Tool_Stop_Status></Tool_Stop_Status>\r\n"
                "</LogEntry>\r\n</LogEntries>"))
            self.assertEqual(app.state["barcode"], "")              # waiting for the next part
            # the 10th result had no scan: Barcode is on, so it is not saved
            self.assertTrue(app.state["scan_note"].startswith("Not saved to XML"))
            self.assertEqual(len(app.records), 10)                  # the data log keeps all

    def test_only_the_default_link_is_tried_and_bad_setup_stays_quiet(self):
        with TemporaryDirectory() as directory, patch.object(config, "DATA_DIR", directory), \
                patch.object(config, "CONFIG_PATH", os.path.join(directory, "settings.json")):
            app = Desktop(lambda *args, **kwargs: None, {})
            app.link_prefs.update(conn_mode="Ethernet (TCP)", conn_host="", conn_tcpport="",
                                  auto_connect=True)
            with patch("kltcg_studio.desktop.candidate_ports") as ports:
                result = app.open_controller(app.link_prefs.copy(), threading.Event())
            ports.assert_not_called()                    # LAN default: no COM port probing
            self.assertIsNone(result[0])
            self.assertFalse(result[4])                  # incomplete setup: no retry loop
            app.on_opened(app.link_id, *result)
            self.assertEqual(app.state["link"]["status"], "error")
            self.assertIn("Set up the connection", app.state["link"]["text"])
            self.assertEqual(app.timers, [])

    def test_set_point_is_asked_again_until_answered(self):
        with TemporaryDirectory() as directory, patch.object(config, "DATA_DIR", directory), \
                patch.object(config, "CONFIG_PATH", os.path.join(directory, "settings.json")):
            app = Desktop(lambda *args, **kwargs: None, {})
            asked = []
            app.engine.running = True
            app._refresh_setpoint = lambda: (asked.append(1), setattr(app, "_sp_asked", time.monotonic()))
            app._note_program("01")
            app._note_program("01")                      # unanswered, too soon: no repeat
            self.assertEqual(len(asked), 1)
            app._sp_asked -= 6
            app._note_program("01")                      # still unanswered after 5 s
            self.assertEqual(len(asked), 2)
            app.setpoint = {"torque": "5"}
            app._sp_asked -= 6
            app._note_program("01")                      # answered: no more reads
            self.assertEqual(len(asked), 2)


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = Path(self.temp.name) / "settings.json"
        self.port = available_port()
        self.controller = self.simulator(self.port)
        self.events = Queue()
        self.process = None

    def simulator(self, port):
        controller = Controller(0.7, "", quiet=True)
        thread = threading.Thread(target=controller.serve, args=(port,), daemon=True)
        thread.start()
        self.addCleanup(controller.stop)
        return controller

    def start(self, preferences):
        # results stay in the temp folder, never the line's network share
        preferences = dict(xml_dir=os.path.join(self.temp.name, "XMLFiles"), defaults_rev=1, **preferences)
        self.config.write_text(json.dumps(preferences), encoding="utf-8")
        env = dict(os.environ, KLTCG_CONFIG_PATH=str(self.config), KLTCG_DATA_DIR=self.temp.name,
                   PYTHONUTF8="1")
        self.process = subprocess.Popen(
            [sys.executable, "-m", "kltcg_studio.desktop"], env=env, text=True, encoding="utf-8",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self.stop)
        self.state = {}
        process = self.process
        events = self.events

        def receive():
            for line in process.stdout:
                events.put(json.loads(line))

        threading.Thread(target=receive, daemon=True).start()
        self.init = self.until(lambda event: event["event"] == "init")

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.stdin.close()
            self.process.wait(timeout=5)
        if self.process:
            self.process.stdin.close()
            self.process.stdout.close()
            self.process.stderr.close()

    def send(self, action, **arguments):
        self.process.stdin.write(json.dumps(dict(action=action, **arguments)) + "\n")
        self.process.stdin.flush()

    def until(self, condition, timeout=10, allow_error=False):
        expires = time.monotonic() + timeout
        while time.monotonic() < expires:
            try:
                event = self.events.get(timeout=0.2)
            except Empty:
                continue
            if event["event"] == "state":
                self.state.update(event["values"])
            if condition(event):
                return event
            if event["event"] == "notice" and event["level"] == "error" and not allow_error:
                self.fail(event)
        self.fail(f"Timed out waiting for event. Link: {self.state.get('link')}")

    def online(self, label=None):
        self.until(lambda e: self.state.get("link", {}).get("status") == "online"
                   and (label is None or label in self.state["link"]["text"]))

    def sign_in(self, role, password):
        self.send("sign_in", role=role, password=password)
        self.until(lambda e: self.state.get("role") == role)

    def form(self, name):
        return {f["label"]: self.state.get(f"{name}/{f['label']}", f["value"])
                for f in self.init["forms"][name]}

    def confirm(self):
        prompt = self.until(lambda e: e["event"] == "confirm")
        self.send("confirm", id=prompt["id"], accept=True)

    def wait_for_write(self, command):
        self.until(lambda e: e["event"] == "notice" and e.get("text") == command)

    def lan(self, port=None):
        return dict(conn_mode="Ethernet (TCP)", conn_host="127.0.0.1",
                    conn_tcpport=str(port or self.port), conn_port="", conn_baud="115200",
                    auto_connect=True)

    def test_lan_startup_write_ack_and_readback(self):
        self.start(self.lan())
        self.online()
        self.sign_in("operator", "1234")
        self.until(lambda e: bool(self.state.get("setpoint")))
        self.send("read", form="torque", values={})
        self.until(lambda e: "Loaded from the controller" in self.state.get("torque/note", ""))
        torque = self.form("torque")
        torque.update({"Unit": "lbf.in", "Set Torque": "2.83", "HI Torque": "3.47",
                       "LO Torque": "1.74", "RPM": "900"})
        self.send("write", form="torque", values=torque)
        self.confirm()
        self.wait_for_write("ANS103")
        self.wait_for_write("ANS121")
        self.until(lambda e: "900" == self.state.get("torque/RPM")
                   and "Loaded from the controller" in self.state.get("torque/note", ""))
        self.assertEqual(self.controller.settings["unit"], 3)
        self.assertEqual(int(self.controller.steps[1][1]), 900)
        self.assertAlmostEqual(float(self.controller.steps[1][5]), 3.26, places=2)

    def test_engineer_writes_over_lan(self):
        self.start(self.lan())
        self.online()
        self.sign_in("engineer", "admin")
        self.send("read", form="controller", values={})
        self.until(lambda e: self.state.get("controller/Output Select") == "RS232"
                   and "Loaded from controller" in self.state.get("controller/note", ""))
        controller = self.form("controller")
        controller["Buzzer"] = "OFF"
        self.send("write", form="controller", values=controller)
        self.confirm()
        self.wait_for_write("ANS103")
        self.assertEqual(self.controller.settings["buzzer"], 1)
        self.assertEqual(self.controller.settings["output"], 2)

        for form, field, value, ack in (("step", "RPM", "820", "ANS121"),
                                         ("program", "OK ALL Alarm Time", "3.0", "ANS122")):
            self.send("read", form=form, values={"Read index": "1"})
            note = "Formula read" if form == "program" else "Loaded from controller"
            self.until(lambda e: note in self.state.get(f"{form}/note", ""))
            values = self.form(form)
            values[field] = value
            self.send("write", form=form, values=values)
            self.confirm()
            self.wait_for_write(ack)
        self.assertEqual(self.controller.steps[1][1], "820")
        self.assertEqual(self.controller.programs[1][7], "3.0")
        self.assertEqual(self.controller.formula, ["164", "-164", "0"])

        self.send("read", form="job", values={"Job number": "1"})
        self.until(lambda e: "all 50 sequences" in self.state.get("job/note", ""))
        self.assertEqual(self.state["job/Seq 01 · Repeat"], "3")
        values = self.form("job")
        values.update({"Seq 01 · Repeat": "2", "Seq 26 · Program": "1", "Seq 26 · Repeat": "4"})
        self.send("write", form="job", values=values)
        self.confirm()
        self.wait_for_write("ANS123")
        self.wait_for_write("ANS123")
        self.assertEqual(self.controller.jobs[1]["tr"][0], 2)
        self.assertEqual(self.controller.jobs[1]["tp"][25], 1)
        self.assertEqual(self.controller.jobs[1]["tr"][25], 4)

    def test_serial_to_lan_switch_persists_and_reconnects(self):
        serial = dict(self.lan(), conn_mode="Serial (RS-232)",
                      conn_port=f"socket://127.0.0.1:{self.port}")
        self.start(serial)
        self.online("socket://")
        self.sign_in("engineer", "admin")
        lan_port = available_port()
        lan_controller = self.simulator(lan_port)
        selected = self.lan(lan_port)
        self.send("connect", values=selected)
        self.online(f"127.0.0.1:{lan_port}")
        self.assertEqual(json.loads(self.config.read_text())["conn_mode"], "Ethernet (TCP)")
        with lan_controller.lock:
            self.assertIsNotNone(lan_controller.conn)
            lan_controller.conn.shutdown(socket.SHUT_RDWR)
        self.until(lambda e: self.state.get("link", {}).get("status") == "error")
        self.online(f"127.0.0.1:{lan_port}")
        self.send("disconnect")
        self.until(lambda e: self.state.get("link", {}).get("status") == "off")

    def test_tcp_socket_alone_does_not_enable_writes(self):
        with socket.socket() as silent:
            silent.bind(("127.0.0.1", 0))
            silent.listen()
            self.start(self.lan(silent.getsockname()[1]))
            self.until(lambda e: self.state.get("link", {}).get("status") == "error")
            self.assertIn("No KL-TCG reply", self.state["link"]["text"])

    def scan_then_run(self, code, script):
        self.send("scan", code=code)
        self.until(lambda e: self.state.get("barcode") == code)
        self.controller.script = list(script)
        self.controller.tool_enabled = 1

    def test_hide_ng_keeps_ng_out_of_saved_files(self):
        """Settings > XML > Hide NG: NG results stay on screen and in the counters, but the
        part XML and the CSV auto-save hold OK results only, numbered without gaps."""
        self.controller.tool_enabled = 0            # no tightening until the part is scanned
        self.start(dict(self.lan(), xml_hide_ng=True, csv_autosave=True, barcode_enforce=False))
        self.assertIs(self.init["preferences"]["xml_hide_ng"], True)
        self.online()
        self.scan_then_run("PART-HIDE-1", [False, True, True, False, False])   # OK NG NG OK OKALL
        rows = []
        self.until(lambda e: e["event"] == "result" and rows.append(e["row"]) is None and len(rows) == 5,
                   timeout=30)
        statuses = [row[8] for row in rows]
        self.assertEqual(statuses, ["OK", "NG-F", "NG-F", "OK", "OKALL"])
        self.until(lambda e: self.state.get("counts", {}).get("NG") == 2)
        self.stop()
        xml = (Path(self.temp.name) / "XMLFiles" / "PART-HIDE-1.xml").read_bytes().decode("ascii")
        self.assertEqual(xml.count("<LogEntry>"), 3)
        self.assertNotIn("NG", xml)
        self.assertTrue(xml.endswith("</LogEntry>\r\n</LogEntries>"))
        csvs = sorted((Path(self.temp.name) / "logs").glob("kltcg_data_*.csv"))
        self.assertEqual(len(csvs), 1)
        lines = csvs[0].read_text(encoding="utf-8").splitlines()[1:]
        self.assertEqual([line.split(",")[0] for line in lines], ["1", "2", "3"])
        self.assertEqual([line.split(",")[8] for line in lines], ["OK", "OK", "OKALL"])

    def test_hide_ng_off_saves_ng_as_before(self):
        self.controller.tool_enabled = 0
        self.start(dict(self.lan(), csv_autosave=True, barcode_enforce=False, xml_hide_ng=False))
        self.assertIs(self.init["preferences"]["xml_hide_ng"], False)
        self.online()
        self.scan_then_run("PART-SHOW-1", [False, True])
        rows = []
        self.until(lambda e: e["event"] == "result" and rows.append(e["row"]) is None and len(rows) == 2,
                   timeout=30)
        self.stop()
        xml = (Path(self.temp.name) / "XMLFiles" / "PART-SHOW-1.xml").read_text(encoding="ascii")
        self.assertEqual(xml.count("<LogEntry>"), 2)
        self.assertIn("<Status>NG-F</Status>", xml)
        csv_text = next((Path(self.temp.name) / "logs").glob("kltcg_data_*.csv")).read_text(encoding="utf-8")
        self.assertIn(",NG-F,", csv_text)

    def test_curve_streams_before_the_result(self):
        """The window can only show the tool turning if each sample reaches it while the
        tool turns: the first sample of a tightening must arrive well before its result."""
        self.controller.script = [False, False, False]
        self.start(dict(self.lan(), csv_autosave=False, xml_enabled=False))
        self.online()
        runs = []
        first_sample = None

        def watch(event):
            nonlocal first_sample
            now = time.monotonic()
            if event["event"] == "curve" and event["points"] and first_sample is None:
                first_sample = now
            if event["event"] == "result":
                self.assertIsNotNone(first_sample, "a result arrived with no curve before it")
                runs.append(now - first_sample)
                first_sample = None
            return len(runs) == 3

        self.until(watch, timeout=30)
        # the simulator turns for 0.35-0.45 s; the first sample comes 1/10 into the run
        for lead in runs:
            self.assertGreater(lead, 0.2, runs)


if __name__ == "__main__":
    unittest.main()
