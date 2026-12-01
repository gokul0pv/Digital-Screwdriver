"""Connecting: automatic port detection, connect / disconnect, reconnect."""

import threading
import tkinter as tk
from tkinter import messagebox
from .. import config
from ..protocol.detect import candidate_ports, find_controller
from ..ui.connection_tab import SERIAL, TCP
from ..ui.theme import ACCENT_FILL, FAINT, SECONDARY

RETRY_MS = 5000          # wait between searches while no controller answers
RECONNECT_MS = 2000      # wait after a lost link before searching again


class ConnectionMixin:
    """Connecting: automatic port detection, connect / disconnect, reconnect.

    At start-up the app looks for the controller on every serial port (the
    last one that worked first), connects to the port it answers on and
    keeps retrying until it does. A dropped link is reconnected the same
    way. Pressing Disconnect stops that until Connect or Find is pressed."""

    def start_auto_connect(self):
        """Called once at start-up by main()."""
        if not self.auto_var.get():
            self._set_link_status("off", "Not connected")
            return
        self._show_connecting()
        self._auto_connect()

    def _auto_connect(self, ports=None):
        """Connect without asking: TCP straight away, serial after finding the
        port. `ports` overrides the port list (the tests use it)."""
        self._jobs["autoconn"] = None
        if self.engine.running or self._detecting:
            return
        if self.mode_var.get() == TCP:
            label = f"{self.host_var.get()}:{self.tcpport_var.get()}"
            self._link_busy(f"Connecting to {label}…")
            if not self._connect(quiet=True):
                self._not_found(f"No answer from {label}.")
            return
        if ports is None:
            ports = candidate_ports(self.cfg.get("conn_port", ""))
        if not ports:
            self._not_found("No serial port on this PC. Plug in the controller cable.")
            return
        self._detecting = True
        self._link_busy("Searching for the controller…")
        baud = int(self.baud_var.get() or 115200)

        def search():                    # serial I/O only; results go via the queue
            found = find_controller(ports, baud,
                                    on_try=lambda p: self.q.put(("detect_try", p)))
            self.q.put(("detect", found, ports))
        threading.Thread(target=search, daemon=True).start()

    def _on_detect_try(self, port):
        self._link_busy(f"Looking on {port}…")

    def _on_detect(self, found, ports):
        self._detecting = False
        if self._manual_off:
            return
        if not found:
            self._not_found("No controller answered on " + ", ".join(ports) +
                            ". Check the cable and that the controller is on.")
            return
        self.mode_var.set(SERIAL)
        self.port_var.set(found)
        if not self._connect(quiet=True):
            self._not_found(f"Found the controller on {found} but could not open it.")
        elif self.cfg.get("conn_mode", SERIAL) == SERIAL and self.cfg.get("conn_port") != found:
            # remember the port that answered so the next search tries it first;
            # the default connection type is left as the user set it
            self.cfg["conn_port"] = found
            config.save_config(self.cfg)

    def _find_controller(self):
        """Find controller button: search every serial port now."""
        if self.engine.running:
            self._disconnect(user=False)
        self._manual_off = False
        self.mode_var.set(SERIAL)
        self._sync_mode()
        self._auto_connect()

    def _link_busy(self, detail):
        self._set_link_status("busy", detail)
        self.link_lbl.configure(text=detail)
        self._splash_status("busy", "Connecting to the screwdriver…", detail)

    def _not_found(self, detail):
        retry = self.auto_var.get() and not self._manual_off
        self._set_link_status("bad", "Controller not found")
        self.link_lbl.configure(text=f"Controller not found. {detail}")
        self._splash_status("bad", "Controller not found",
                            detail + (" Trying again…" if retry else ""))
        if retry:
            self._cancel("autoconn")
            self._jobs["autoconn"] = self.root.after(RETRY_MS, self._auto_connect)

    def _on_lost(self, reason):
        """The link dropped (cable pulled, controller off)."""
        self._cons(f"Connection lost: {reason}", "err")
        self._disconnect(user=False)
        self._set_link_status("bad", "Connection lost")
        self.link_lbl.configure(text=f"Connection lost ({reason}). Reconnecting…")
        if self.auto_var.get() and not self._manual_off:
            self._cancel("autoconn")
            self._jobs["autoconn"] = self.root.after(RECONNECT_MS, self._auto_connect)

    # ==================================================================
    #  Connect / disconnect
    # ==================================================================
    def _connect(self, quiet=False, remember=None):
        """Open the link in the Connection tab. Returns True when connected.

        Only the Connect button (remember=None and not quiet) saves the link as the
        default. Automatic connects and command-line overrides used to save it too,
        so a one-off --tcp test or a port search silently replaced the station's
        default and the next start tried a link nobody had chosen."""
        if remember is None:
            remember = not quiet
        if self.engine.running:
            return True
        try:
            if self.mode_var.get().startswith("Serial"):
                self.engine.connect_serial(self.port_var.get(), int(self.baud_var.get()))
                label = self.port_var.get()
            else:
                self.engine.connect_tcp(self.host_var.get(), int(self.tcpport_var.get()))
                label = f"{self.host_var.get()}:{self.tcpport_var.get()}"
        except Exception as exc:
            if not quiet:
                messagebox.showerror("Connection failed", str(exc))
            return False
        self._manual_off = False
        self._cancel("autoconn")
        self._set_ack(getattr(self, "ack_var", tk.StringVar(value="CMD100")).get())
        self._set_link_status("ok", f"Connected · {label}")
        self.link_lbl.configure(text=f"Connected to the controller on {label}")
        self._splash_status("ok", "Connected", label)
        self._hide_connecting(delay=700)
        self.btn_conn.configure(state="disabled", fg_color=SECONDARY,
                                text_color_disabled=FAINT)
        self.btn_disc.configure(state="normal")
        if remember:
            self._save_conn_prefs()
        if self.csv_autosave.get():
            self._open_csv()
        self._cons(f"Connected ({label}). Ack mode: {self.engine.ack_mode}.", "info")
        return True

    def _disconnect(self, user=True):
        """user=True (the Disconnect button) also stops automatic reconnects."""
        if user:
            self._manual_off = True
            self._cancel("autoconn")
        self.engine.disconnect()
        self._close_csv()
        self._set_link_status("off", "Disconnected")
        self.link_lbl.configure(text="Not connected")
        self.btn_conn.configure(state="normal", fg_color=ACCENT_FILL)
        self.btn_disc.configure(state="disabled")
        self._cons("Disconnected.", "info")

    def _save_conn_prefs(self):
        """Remember the link that worked, so the next start tries it first."""
        self.cfg.update({
            "conn_mode": self.mode_var.get(), "conn_port": self.port_var.get(),
            "conn_baud": self.baud_var.get(), "conn_host": self.host_var.get(),
            "conn_tcpport": self.tcpport_var.get(), "auto_connect": self.auto_var.get(),
        })
        config.save_config(self.cfg)
