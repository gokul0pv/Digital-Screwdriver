"""Controller-service tests: drive the service through the JSON-lines commands the window sends,
against simulator.py over LAN and socket:// serial. test_service_parity.py runs them on the Rust exe."""

import json
import os
from pathlib import Path
from queue import Empty, Queue
import socket
from tempfile import TemporaryDirectory
import threading
import time
import unittest

from simulator import Controller


def available_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]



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
        raise NotImplementedError("test_service_parity.py starts the Rust service")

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

    def op_load(self, screws):
        self.send("read", form="torque", values={})
        self.until(lambda e: self.state.get("torque/Screws") == screws
                   and "Loaded from the controller" in self.state.get("torque/note", ""))

    def op_write(self, **changes):
        values = self.form("torque")
        values.update(changes)
        before = len(self.controller.received)
        self.send("write", form="torque", values=values)
        return before

    def blocked(self, words):
        notice = self.until(lambda e: e["event"] == "notice" and e["level"] == "error", allow_error=True)
        self.assertIn(words, notice.get("text", "") + notice.get("detail", "") + json.dumps(notice))

    def screws_written(self, new):
        self.until(lambda e: e["event"] == "notice" and e.get("title") == "Screw count"
                   and e.get("level") == "success" and f"→ {new} " in e.get("text", ""), timeout=15)

    def heartbeat(self, jobseq, total):
        self.until(lambda e: self.state.get("jobseq") == jobseq, timeout=8)
        self.assertEqual(self.controller.screw_total, total)

    def test_screw_count_operator_engineer_and_back(self):
        """Operator Torque setup and the engineer's Job sequence change the same screw count."""
        self.start(self.lan())
        self.online()
        self.heartbeat("01 / 01", 3)

        # A. operator: Load shows the running sequence's count, Write changes it on the controller
        self.sign_in("operator", "1234")
        self.until(lambda e: bool(self.state.get("setpoint")))
        before_load = len(self.controller.received)
        self.op_load("3")
        self.assertIn("Job 1  ·  Sequence 1", self.state.get("torque/target", ""))
        time.sleep(1.5)
        # Load takes the count from the heartbeat: no job read next to the step read
        self.assertFalse([f for f in self.controller.received[before_load:]
                          if f.startswith("{CMD124") and f.split(",")[10:11] == ["3"]])
        self.op_write(Screws="5")
        self.confirm()
        self.wait_for_write("ANS121")
        self.wait_for_write("ANS123")
        self.wait_for_write("ANS123")
        self.screws_written(5)
        self.assertEqual(self.controller.jobs[1]["tr"][0], 5)
        self.assertEqual(self.controller.jobs[1]["tp"][0], 1, "program kept")
        self.assertEqual(self.controller.screw_total, 5)
        self.assertEqual(self.state.get("torque/Screws"), "5")

        # unchanged count: the step is written, the job is not
        before = self.op_write()
        self.confirm()
        self.wait_for_write("ANS121")
        self.until(lambda e: "Loaded from the controller" in self.state.get("torque/note", ""))
        time.sleep(2.5)
        self.assertFalse([f for f in self.controller.received[before:] if f.startswith("{CMD123")])

        # B. engineer sees the operator's count in Job sequence, then changes it
        self.sign_in("engineer", "admin")
        # the operator's Load already read this job: wait for this read's own two halves
        replies = []
        self.send("read", form="job", values={"Job number": "1"})
        self.until(lambda e: e["event"] == "frames" and replies.extend(
            l for l in e["lines"] if "RX {ANS124," in l and l.split(",")[9:10] == ["3"]) is None
            and len(replies) >= 2)
        time.sleep(0.3)
        self.assertEqual(self.state["job/Seq 01 · Repeat"], "5")
        values = self.form("job")
        values["Seq 01 · Repeat"] = "7"
        values.update({"Seq 02 · Program": "1", "Seq 02 · Repeat": "4"})
        self.send("write", form="job", values=values)
        self.confirm()
        self.wait_for_write("ANS123")
        self.wait_for_write("ANS123")
        self.heartbeat("01 / 01", 7)

        # cross: the operator's Load shows the engineer's count
        self.sign_in("operator", "1234")
        self.op_load("7")

        # the controller moves to sequence 2: Load shows and Write changes sequence 2 only
        self.controller.move_to(2)
        self.heartbeat("01 / 02", 4)
        self.op_load("4")
        self.assertIn("Sequence 2", self.state.get("torque/target", ""))
        self.op_write(Screws="6")
        self.confirm()
        self.wait_for_write("ANS123")
        self.wait_for_write("ANS123")
        self.screws_written(6)
        self.assertEqual(self.controller.jobs[1]["tr"][:2], [7, 6])
        self.heartbeat("01 / 02", 6)

        # refused: out of range, and a sequence that moved on after Load
        for bad in ("0", "100"):
            before = self.op_write(Screws=bad)
            self.blocked("Screw count")
        self.op_load("6")
        self.controller.move_to(1)
        self.heartbeat("01 / 01", 7)
        before = self.op_write(Screws="9")
        self.blocked("another sequence")
        time.sleep(1.5)
        self.assertFalse([f for f in self.controller.received[before:] if f.startswith(("{CMD121", "{CMD123"))])
        self.assertEqual(self.controller.jobs[1]["tr"][:2], [7, 6])
        # every query was answered: none arrived while the controller was still sending
        self.assertEqual(self.controller.dropped, [])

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

    def test_new_scan_after_a_complete_part_restarts_the_live_count(self):
        """A barcode scanned after the part's XML is complete starts the live screw count again
        on the controller (step written back as read) and in the app. The screws per sequence
        (the job's count) are not touched."""
        self.controller.tool_enabled = 0
        self.start(dict(self.lan(), barcode_required=True, scan_reset_screws=True, csv_autosave=False))
        self.online()
        self.until(lambda e: bool(self.state.get("setpoint")))
        self.scan_then_run("FIC00000101", [False, False, False])
        rows = []
        self.until(lambda e: e["event"] == "result" and rows.append(e["row"]) is None and len(rows) == 3,
                   timeout=30)
        self.until(lambda e: self.state.get("barcode") == "", timeout=10)   # part A's XML is complete
        xml = Path(self.temp.name) / "XMLFiles" / "FIC00000101.xml"
        self.assertEqual(xml.read_text(encoding="ascii").count("<LogEntry>"), 3)
        # the controller's live count did not come back to the start (e.g. a screw driven off-part)
        self.controller.tool_enabled = 0
        self.controller.screw_left = 1
        tr_before = list(self.controller.jobs[1]["tr"])
        before = len(self.controller.received)
        self.send("scan", code="FIC00000102")
        self.until(lambda e: self.state.get("barcode") == "FIC00000102")
        self.until(lambda e: self.controller.screw_left == self.controller.screw_total, timeout=8)
        sent = self.controller.received[before:]
        self.assertTrue([f for f in sent if f.startswith("{CMD121")], "step written back on the scan")
        self.assertFalse([f for f in sent if f.startswith("{CMD123")], "screws per sequence untouched")
        self.assertEqual(self.controller.jobs[1]["tr"], tr_before)
        self.assertEqual(self.controller.screw_total, 3)
        self.assertTrue(self.state.get("screw", "").startswith("3 / 3"), self.state.get("screw"))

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
