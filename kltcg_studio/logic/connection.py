"""Connect / disconnect handling."""

import tkinter as tk
from tkinter import messagebox
from ..ui.theme import ACCENT_FILL, FAINT, SECONDARY


class ConnectionMixin:
    """Connect / disconnect handling."""

    # ==================================================================
    #  Connection
    # ==================================================================
    def _connect(self):
        try:
            if self.mode_var.get().startswith("Serial"):
                self.engine.connect_serial(self.port_var.get(), int(self.baud_var.get()))
                label = f"{self.port_var.get()} @ {self.baud_var.get()}"
            else:
                self.engine.connect_tcp(self.host_var.get(), int(self.tcpport_var.get()))
                label = f"{self.host_var.get()}:{self.tcpport_var.get()}"
        except Exception as exc:
            messagebox.showerror("Connection failed", str(exc))
            return
        self._set_ack(getattr(self, "ack_var", tk.StringVar(value="CMD100")).get())
        self._set_conn_state(True, label)
        if hasattr(self, "rail_note"):
            self.rail_note.configure(text=f"Connected\n{label}\nAck {self.engine.ack_mode}")
        self.btn_conn.configure(state="disabled", fg_color=SECONDARY,
                                text_color_disabled=FAINT)
        self.btn_disc.configure(state="normal")
        if self.csv_autosave.get():
            self._open_csv()
        self._cons(f"Connected ({label}). Ack mode: {self.engine.ack_mode}.", "info")

    def _disconnect(self):
        self.engine.disconnect()
        self._close_csv()
        self._set_conn_state(False, "Disconnected")
        if hasattr(self, "rail_note"):
            self.rail_note.configure(text="Not connected")
        self.btn_conn.configure(state="normal", fg_color=ACCENT_FILL)
        self.btn_disc.configure(state="disabled")
        self._cons("Disconnected.", "info")
