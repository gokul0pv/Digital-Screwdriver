#!/usr/bin/env python3
"""
Fake KL-TCG controller for testing without hardware.

Listens on TCP; connect the app to  socket://127.0.0.1:7001  (pyserial URL).
Behaves like the controller described in docs/PROTOCOL.md:
  * sends REQ100 status every 2 s
  * every --interval seconds runs a tightening: DATA101 curve, then DATA100
    re-sent every 0.3 s until the PC answers CMD100 (max 10 copies)
  * sometimes sends a REQ101 barcode first
  * answers CMD116 / CMD108 / CMD124 reads and CMD121/122/123/103 writes
  * CMD151 enable / disable / clear / confirm / reset

    python simulator.py [--port 7001] [--interval 4] [--error E]
"""

import argparse
import random
import re
import socket
import threading
import time
from datetime import datetime

KEY = 5438
# step torque is kgf.cm on the wire; results come in the unit set by CMD103
# (settings code -> DATA100 unit code, kgf.cm -> unit factor)
DATA100_UNIT = {0: 3, 1: 1, 2: 0, 3: 2}
FROM_KGFCM = {0: 0.01, 1: 0.0980392156, 2: 1.0, 3: 0.86805}


def ts():
    n = datetime.now()
    chk = n.year + n.month + n.day + n.hour + n.minute + n.second
    return (f"{n.year:04d},{n.month:02d},{n.day:02d},{n.hour:02d},"
            f"{n.minute:02d},{n.second:02d},{chk},{chk + KEY}")


def fr(hdr, *payload):
    return "{" + hdr + "," + ts() + "," + ",".join(str(p) for p in payload) + ",}"


class Controller:
    def __init__(self, interval, error, quiet=False):
        self.interval = interval
        self.error = error
        self.quiet = quiet
        self.running = True
        self.srv = None
        self.received: list[str] = []      # every frame the PC sent
        self.lock = threading.Lock()
        self.conn = None
        self.count = 100
        self.tool_enabled = 1
        self.screw_total = 3
        self.screw_left = 3
        self.job, self.seq, self.program = 1, 1, 1
        self.tool_sn, self.dev_sn = "T01VE00170", "t20230302u0"
        self.pending = None            # DATA100 waiting for CMD100
        # the real controller answers one query at a time: a read that arrives while it is still
        # sending a two-frame job reply is dropped (line log 2026-12-18 11:26:26)
        self.busy_until = 0.0
        self.dropped: list[str] = []
        self.settings = dict(barcode=1, batch=0, id=1, unit=2, gate=0, op=0,
                             startsig=0, okall=0, output=2, buzzer=0, lang=0,
                             autoz=0, led=1, start=0)
        self.steps = {1: ["Step1", 980, 2, "0.000", "999.9", "3.06", 1, "0.8",
                          "999.9", "0.0", "4.00", "2.00", 10, 10, 0, 0]}
        self.programs = {1: ["Prog1", 0, 1, 0, 0, 0, 0, "1.0", "9.9", 0, 0,
                             "11111"]}
        self.jobs = {1: {"tp": [1] + [0] * 49, "tr": [3] + [0] * 49,
                         "dir": 0, "power": 5, "rpm": 500}}
        self.formula = ["164", "-164", "0"]
        # tests: a fixed list of NG (True) / OK (False) results, used before random ones;
        # while it lasts there are no REQ101 barcode frames
        self.script: list[bool] = []
        # like the real controller: curve samples go out while the tool turns, not afterwards
        self.stream = True
        # "before" (default), "after" the result, or "none"
        self.curve_when = "before"
        # every curve starts at the same sample with the same number of points, as real ones may
        self.fixed = False
        self.samples = 10
        self.telnet = False
        self.telnet_replies = []

    # ---------------------------------------------------------------
    def send(self, line):
        with self.lock:
            if self.conn:
                try:
                    self.conn.sendall((line + "\r\n").encode("ascii"))
                    if not self.quiet:
                        print("TX", line[:110])
                except OSError:
                    self.conn = None

    def req100(self):
        err = self.error or "0"
        return fr("REQ100", 0, 0, self.settings["id"], self.tool_sn,
                  self.dev_sn, self.settings["op"], 0, f"{self.job:02d}",
                  f"{self.seq:02d}", 1, f"{self.program:02d}", 0, "00000000",
                  "2.010", "1.005", self.tool_enabled, err,
                  f"{self.screw_left}/{self.screw_total}", 1)  # screw count as the real heartbeat sends it

    def tightening(self):
        if not self.tool_enabled or self.error:
            return
        scripted = bool(self.script)
        if not scripted and random.random() < 0.3:
            self.send(fr("REQ101", f"SN{random.randint(10000, 99999)}-A",
                         self.tool_sn, self.dev_sn, 1))
            time.sleep(0.3)
        ng = self.script.pop(0) if scripted else random.random() < 0.15
        torque = random.uniform(2.6, 3.2) if not ng else random.uniform(0, 1)
        n = self.samples
        t = random.uniform(0.35, 0.45) if n <= 10 else n * 0.004
        if self.fixed:
            samples = ["{DATA101,00.004,000.00,0,}"] + [
                f"{{DATA101,{0.004 + 0.04 * i:06.3f},{torque * (i / 10) ** 3:06.2f},0,}}" for i in range(1, 11)]
        else:
            samples = [f"{{DATA101,{t * i / n:06.3f},{torque * (i / n) ** 3:06.2f},"
                       f"{random.randint(1000, 9999)},}}" for i in range(1, n + 1)]
        curve_after = self.curve_when == "after"
        if self.curve_when != "before":
            time.sleep(t)
        elif self.stream:
            for sample in samples:
                time.sleep(t / len(samples))
                self.send(sample)
            self.send("{DATA101,00.000,000.00}")
        else:
            self.send("".join(samples) + "{DATA101,00.000,000.00}")
        if ng:
            status = "NG-F"
        else:
            self.screw_left -= 1
            status = "OKALL" if self.screw_left == 0 else "OK"
        self.count += 1
        screw = f"{self.screw_left:02d}/{self.screw_total:02d}"
        line = fr("DATA100", 4, f"{self.settings['id']:03d}", self.tool_sn,
                  self.dev_sn, f"{self.count:010d}", f"{self.job:02d}",
                  f"{self.seq:02d}", f"{self.program:02d}", "******", "01",
                  f"{torque * FROM_KGFCM[self.settings['unit']]:09.4f}",
                  DATA100_UNIT[self.settings["unit"]], f"{t:09.4f}",
                  f"{random.uniform(4, 6):06.1f}", screw, 1, status, 0)
        if self.screw_left == 0:
            self.screw_left = self.screw_total
        self.pending = line
        if curve_after:
            self.send(line)
            time.sleep(0.25)
            self.send("".join(samples) + "{DATA101,00.000,000.00}")
        for _ in range(10):
            if self.pending != line:
                break
            self.send(line)
            time.sleep(0.3)

    # ---------------------------------------------------------------
    def handle(self, line):
        self.received.append(line.strip())
        if not self.quiet:
            print("RX", line[:110])
        f = line.strip().split(",")
        hdr = f[0].lstrip("{")
        p = f[9:]   # payload after TS/CHK/KEY
        if hdr in ("CMD108", "CMD116", "CMD124") and time.time() < self.busy_until:
            self.dropped.append(line.strip())
            return
        if hdr == "CMD100":
            self.pending = None
        elif hdr == "CMD116":
            self.send(fr("ANS116", "36.0", 0, 0, 200, 1000, "0.50", "5.00"))
        elif hdr == "CMD108":
            s = self.settings
            self.send(fr("ANS108", s["barcode"], s["batch"], s["id"], s["unit"],
                         s["gate"], s["op"], s["startsig"], 0, 0, "0000",
                         s["okall"], self.tool_sn, self.dev_sn, s["output"],
                         s["buzzer"], s["lang"], s["autoz"], s["led"],
                         s["start"]))
        elif hdr == "CMD124":
            self.read_block(int(p[1]), int(p[2]))
        elif hdr == "CMD121":
            self.steps[int(p[1])] = p[2:18]
            # the real controller starts its screw count again after a step write (line log 2026-12-07)
            self.screw_left = self.screw_total
            self.send(fr("ANS121", 1))
        elif hdr == "CMD122":
            n = int(p[1])
            # p[16] is the REC bit string only when the frame carries it
            self.programs[n] = p[2:13] + [p[16] if len(p) > 18 else "11111"]
            self.formula = p[13:16]
            self.send(fr("ANS122", 1))
        elif hdr == "CMD123":
            n, half = int(p[1]), int(p[2])
            job = self.jobs.setdefault(n, {"tp": [0] * 50, "tr": [0] * 50})
            for i in range(25):
                job["tp"][25 * half + i] = int(p[3 + 2 * i])
                job["tr"][25 * half + i] = int(p[4 + 2 * i])
            job["dir"], job["power"], job["rpm"] = p[53], p[54], p[55]
            if n == self.job:
                self.follow_job()
            self.send(fr("ANS123", 1))
        elif hdr == "CMD103":
            keys = ["id", "unit", "gate", "op", "okall", "batch", "output",
                    "buzzer", "lang", "autoz", "led", "start", "barcode"]
            for k, v in zip(keys, p[1:14]):
                self.settings[k] = int(v)
            self.settings["startsig"] = 0 if p[14] == "1" else 1
            self.send(fr("ANS103", 1))
        elif hdr == "CMD104":
            self.job, self.seq = int(p[1]), int(p[2])
            self.follow_job()
        elif hdr == "CMD151":
            a = p[1:4]
            if a[0] == "1":
                self.screw_left = self.screw_total
            elif a[0] == "2":
                self.tool_enabled = 1
            elif a[0] == "3":
                self.tool_enabled = 0
            elif a[1] == "1":
                self.error = ""
            self.send(self.req100())

    def move_to(self, seq):
        """Go on to another sequence of the running job. The total is set before the sequence, so
        no heartbeat names the new sequence with the old sequence's total."""
        job = self.jobs.get(self.job)
        if job and 1 <= seq <= 50 and int(job["tr"][seq - 1]) > 0:
            self.screw_total = self.screw_left = int(job["tr"][seq - 1])
        self.seq = seq

    def follow_job(self):
        """The running sequence's screw count (its repeat in the job) is the heartbeat's total;
        a new count starts from the first screw."""
        job = self.jobs.get(self.job)
        if job and 1 <= self.seq <= 50 and int(job["tr"][self.seq - 1]) > 0:
            self.screw_total = self.screw_left = int(job["tr"][self.seq - 1])

    def read_block(self, sel, n):
        if sel == 1:
            s = self.steps.get(n, self.steps[1])
            self.send(fr("ANS124", 1, n, *s[:12], 0, *s[12:16]))
        elif sel == 2:
            pr = self.programs.get(n, self.programs[1])
            self.send(fr("ANS124", 2, n, *pr))
        elif sel == 3:
            j = self.jobs.get(n, self.jobs[1])
            count = sum(1 for x in j["tp"] if int(x))
            # real layout: count, then (sequence no, program, repeat) triplets,
            # then tool SN, device SN, reverse dir/power/rpm
            halves = []
            for half in (0, 1):
                trip = []
                for i in range(25 * half, 25 * half + 25):
                    trip += [i + 1, j["tp"][i], j["tr"][i]]
                halves.append(fr("ANS124", 3, n, f"{count:02d}", *trip, self.tool_sn,
                                 self.dev_sn, j["dir"], j["power"], j["rpm"], 1))
            # the real controller sends the second half ~0.45 s after the first
            self.busy_until = time.time() + 0.5
            self.send(halves[0])
            threading.Timer(0.45, self.send, args=(halves[1],)).start()
        elif sel == 4:
            self.send(fr("ANS124", 4, *self.formula))

    # ---------------------------------------------------------------
    def stop(self):
        """Close the listener and any client (used by the tests)."""
        self.running = False
        self.drop_client()
        try:
            self.srv.close()
        except (OSError, AttributeError):
            pass

    def drop_client(self):
        """Simulate a cable pull: close the current connection."""
        with self.lock:
            if self.conn:
                try:
                    self.conn.shutdown(socket.SHUT_RDWR)
                    self.conn.close()
                except OSError:
                    pass
                self.conn = None

    def serve(self, port):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", port))
        srv.listen(1)
        self.srv = srv
        self.running = True
        if not self.quiet:
            print(f"KL-TCG simulator on socket://127.0.0.1:{port}")
        threading.Thread(target=self._status_loop, daemon=True).start()
        threading.Thread(target=self._work_loop, daemon=True).start()
        while self.running:
            try:
                conn, addr = srv.accept()
            except OSError:
                return
            if not self.quiet:
                print("client", addr)
            with self.lock:
                self.conn = conn
                if self.telnet:
                    # like a serial-to-LAN module's Telnet port: ask for options first
                    conn.sendall(bytes([255, 253, 1, 255, 251, 3]))
            buf = b""
            while True:
                try:
                    data = conn.recv(4096)
                except OSError:
                    break
                if not data:
                    break
                if self.telnet:
                    replies = re.findall(rb"\xff[\xfb-\xfe].", data, re.S)
                    if replies:
                        self.telnet_replies.extend(replies)
                        if not self.quiet:
                            print("telnet replies", replies)
                    data = re.sub(rb"\xff[\xfb-\xfe].", b"", data, flags=re.S)
                buf += data
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    if raw.strip():
                        try:
                            self.handle(raw.decode("ascii", "replace"))
                        except Exception as exc:   # a bad frame must not kill us
                            if not self.quiet:
                                print("bad frame ignored:", exc)
            with self.lock:
                if self.conn is conn:
                    self.conn = None
            conn.close()
            if not self.quiet:
                print("client gone")

    def _status_loop(self):
        while self.running:
            time.sleep(2)
            if self.conn:
                self.send(self.req100())

    def _work_loop(self):
        while self.running:
            time.sleep(self.interval)
            if self.conn:
                self.tightening()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=7001)
    ap.add_argument("--interval", type=float, default=4.0)
    ap.add_argument("--error", default="", help="error code to report, e.g. 3")
    ap.add_argument("--burst", action="store_true",
                    help="send each curve all at once after the run (some controllers do)")
    ap.add_argument("--curve", choices=["before", "after", "none"], default="before",
                    help="when the curve is sent: before the result (default), after it, or never")
    ap.add_argument("--fixed", action="store_true",
                    help="every curve starts at the same point with the same length")
    ap.add_argument("--telnet", action="store_true",
                    help="send Telnet option requests on connect, like a port-23 LAN module")
    ap.add_argument("--screws", type=int, default=3, help="screws per part (the controller's screw count)")
    ap.add_argument("--samples", type=int, default=10,
                    help="samples per curve; a LAN controller streams hundreds (4 ms apart)")
    a = ap.parse_args()
    c = Controller(a.interval, a.error)
    c.stream = not a.burst
    c.curve_when = a.curve
    c.fixed = a.fixed
    c.samples = max(1, a.samples)
    c.screw_total = c.screw_left = max(1, a.screws)
    c.jobs[1]["tr"][0] = c.screw_total  # job 1, sequence 1 runs: its count is the screw count
    c.telnet = a.telnet
    c.serve(a.port)


if __name__ == "__main__":
    main()
