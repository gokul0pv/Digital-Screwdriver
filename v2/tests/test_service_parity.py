"""Run the 1.x controller-service tests against the 2.0 Rust service.

The Rust exe speaks the same JSON-lines contract as `python -m kltcg_studio.desktop`, so the
1.x tests (simulator over LAN and socket:// serial, writes, read-backs, reconnects) run
unchanged against it.

    python v2/tests/test_service_parity.py            (debug build)
    KLTCG_V2_EXE=path\\to\\SmartScrewDriver.exe python ...  (any build)
"""

import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from test_desktop import ServiceTest  # noqa: E402

EXE = Path(os.environ.get("KLTCG_V2_EXE") or ROOT / "v2" / "target" / "debug" / "SmartScrewDriver.exe")


class RustServiceTest(ServiceTest):
    def start(self, preferences):
        # results stay in the temp folder, never the line's network share
        # these tests feed results without a scan: Barcode off unless a test turns it on
        preferences = {"xml_dir": os.path.join(self.temp.name, "XMLFiles"), "defaults_rev": 1,
                       "barcode_required": False, **preferences}
        self.config.write_text(json.dumps(preferences), encoding="utf-8")
        env = dict(os.environ, KLTCG_CONFIG_PATH=str(self.config), KLTCG_DATA_DIR=self.temp.name)
        self.process = subprocess.Popen(
            [str(EXE), "--stdio"], env=env, text=True, encoding="utf-8",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self.stop)
        self.state = {}
        process, events = self.process, self.events

        def receive():
            for line in process.stdout:
                events.put(json.loads(line))

        threading.Thread(target=receive, daemon=True).start()
        self.init = self.until(lambda event: event["event"] == "init")

    def test_raw_log_and_csv_are_written(self):
        self.start(self.lan())
        self.online()
        self.until(lambda e: e["event"] == "result", timeout=15)
        logs = Path(self.temp.name, "logs")
        self.assertTrue(any(p.name.startswith("kltcg_raw_") for p in logs.iterdir()))
        csv = [p for p in logs.iterdir() if p.suffix == ".csv"]
        self.assertTrue(csv)
        self.assertTrue(csv[0].read_text(encoding="utf-8").startswith(
            "No,Recv Time,Device Count,Tool ID,Time,Torque,Unit,Thread,Status,"))

    def test_bad_requests_do_not_stop_the_service(self):
        self.start(dict(self.lan(), auto_connect=False))
        self.process.stdin.write("not json\n")
        self.process.stdin.flush()
        self.until(lambda e: e["event"] == "notice" and e["title"] == "Invalid request", allow_error=True)
        self.send("write", form="controller", values={})
        self.until(lambda e: e["event"] == "notice" and "Sign in" in e["text"], allow_error=True)
        self.send("no_such_action")
        self.until(lambda e: e["event"] == "notice" and "Unknown action" in e["text"], allow_error=True)
        self.send("sign_in", role="engineer", password="admin")
        self.until(lambda e: self.state.get("role") == "engineer")


del ServiceTest

if __name__ == "__main__":
    unittest.main(verbosity=2)
