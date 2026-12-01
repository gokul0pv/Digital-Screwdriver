"""Protocol engine: reads frames, acknowledges them, sends commands."""

import threading
import queue
import os
from datetime import datetime
from .frames import pc_stamp
from .transport import Transport


# ===========================================================================
#  Protocol engine
# ===========================================================================
class ProtocolEngine:
    """
    Implements the KL-TCG conversation.

    FIX (from the decompiled vendor app, TCG_Tick / TCG_CMD0): the ack is
        {CMD100,<PC Y,M,D,h,m,s,CHK,KEY>,1,1,}
    built from the PC clock, sent after DATA100, REQ100, REQ101, ANS108,
    ANS116, ANS124, ANS155 and ANS156. The captured "CMD116 echo" was the
    vendor's read-tool-info request during its start-up load sequence; it
    only looked like an echo because both clocks agreed. REQ105 is not
    acknowledged by the vendor app.
    """

    ACK_AFTER = ("DATA100", "REQ100", "REQ101", "ANS108", "ANS116", "ANS124",
                 "ANS155", "ANS156")

    def __init__(self, out_queue: queue.Queue, log_dir="logs"):
        self.q = out_queue
        self.tp = Transport()
        self.running = False
        self.rx_thread = None
        self.buf = b""

        self.ack_mode = "CMD100"     # CMD100 | none
        self.auto_ack = True

        os.makedirs(log_dir, exist_ok=True)
        self.log_dir = log_dir
        self.raw_fh = None
        self.raw_path = None
        self.raw_lock = threading.Lock()
        self.session_id = 0

        self.stats = {"rx": 0, "tx": 0}
        self.headers_seen = {}

    # ---- lifecycle ----------------------------------------------------
    def connect_serial(self, port, baud):
        self.tp.open_serial(port, baud)
        self._start_or_close()

    def connect_tcp(self, host, port):
        self.tp.open_tcp(host, port)
        self._start_or_close()

    def _start_or_close(self):
        try:
            self._start()
        except Exception:
            self.disconnect()
            raise

    def _start(self):
        self.buf = b""
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.raw_path = os.path.join(self.log_dir, f"kltcg_raw_{ts}.log")
        self.raw_fh = open(self.raw_path, "a", encoding="utf-8")
        self._session_rx = self.stats["rx"]
        self._raw(f"=== session start ({self.tp.kind}) ===")
        self.running = True
        self.rx_thread = threading.Thread(target=self._loop, daemon=True)
        self.rx_thread.start()

    def disconnect(self):
        self.running = False
        self.session_id += 1
        self.tp.close()
        if self.rx_thread and self.rx_thread is not threading.current_thread():
            self.rx_thread.join(timeout=0.7)
        if self.raw_fh:
            self._raw("=== session end ===")
        with self.raw_lock:
            if self.raw_fh:
                self.raw_fh.close()
                self.raw_fh = None
                # A port probe or a retry that heard nothing leaves a 2-line file every few
                # seconds while the controller is off (150+ files a day). Keep only sessions
                # in which the controller spoke.
                if self.stats["rx"] == getattr(self, "_session_rx", -1):
                    try:
                        os.remove(self.raw_path)
                    except OSError:
                        pass

    def _raw(self, text):
        with self.raw_lock:
            if self.raw_fh:
                ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                try:
                    self.raw_fh.write(f"[{ts}] {text}\n")
                    self.raw_fh.flush()
                except OSError as error:
                    try:
                        self.raw_fh.close()
                    except OSError:
                        pass
                    self.raw_fh = None
                    self.q.put(("err", f"Raw frame logging stopped: {error}"))

    # ---- frame IO --------------------------------------------------------
    def send_frame(self, frame: str, source="manual"):
        if not self.tp.is_open:
            self.q.put(("err", f"[{source}] not connected: {frame}"))
            return False
        try:
            self.tp.write((frame + "\r\n").encode("ascii", errors="replace"))
        except Exception as exc:
            if self.running or source != "auto-ack":
                self.q.put(("err", f"[{source}] send failed: {exc}"))
            return False
        self.stats["tx"] += 1
        self._raw(f"TX [{source}] {frame}")
        self.q.put(("tx", frame, source))
        return True

    @staticmethod
    def build(cmd, fields, trailing_comma=True):
        body = cmd
        if fields:
            body += "," + ",".join(str(f) for f in fields)
        if trailing_comma and not body.endswith(","):
            body += ","
        return "{" + body + "}"

    def _ack(self, parts):
        """CMD100 ack with a fresh PC timestamp, as the vendor app does."""
        if not self.auto_ack or self.ack_mode == "none":
            return
        self.send_frame(self.build("CMD100", pc_stamp() + ["1", "1"]),
                        source="auto-ack")

    def _loop(self):
        while self.running:
            try:
                chunk = self.tp.read()
            except Exception as exc:
                # cable pulled, adapter removed or controller off: tell the
                # app, which reconnects as soon as the controller is back
                if self.running:
                    self.running = False
                    self.q.put(("lost", str(exc)))
                return
            if not chunk:
                continue
            self.buf += chunk
            while True:
                a = self.buf.find(b"{")
                if a == -1:
                    self.buf = b""
                    break
                b = self.buf.find(b"}", a)
                if b == -1:
                    self.buf = self.buf[a:] if len(self.buf) - a <= 65536 else b""
                    break
                nxt = self.buf.find(b"{", a + 1)
                if nxt != -1 and nxt < b:
                    body = self.buf[a + 1:nxt].decode("ascii", "replace")
                    self.buf = self.buf[nxt:]
                    self._dispatch(body, truncated=True)
                    continue
                body = self.buf[a + 1:b].decode("ascii", "replace")
                self.buf = self.buf[b + 1:]
                if self.running:
                    self._dispatch(body)

    def _dispatch(self, body, truncated=False):
        if not body:
            return
        self.stats["rx"] += 1
        self._raw(f"RX {{{body}}}" + ("   <TRUNCATED>" if truncated else ""))
        parts = body.split(",")
        hdr = parts[0]
        self.headers_seen[hdr] = self.headers_seen.get(hdr, 0) + 1
        self.q.put(("rx", body, hdr, truncated))

        if truncated:
            return
        if hdr in self.ACK_AFTER:
            self._ack(parts)
