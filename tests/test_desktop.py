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


if __name__ == "__main__":
    unittest.main()
