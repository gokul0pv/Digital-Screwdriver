"""Settings > Connection tab: link type, port and automatic connection."""

import customtkinter as ctk
import tkinter as tk
from .theme import ACCENT_FILL, BAD, BORDER, F, FIELD, R_SM, TEAL, TEXT, caption, field_label, ghost, menu_style, pill
from .widgets import Entry
from ..protocol.transport import serial

SERIAL, TCP = "Serial (RS-232)", "Ethernet (TCP)"


class ConnectionTabMixin:
    """Settings > Connection tab: link type, port and automatic connection.

    Normally nothing needs changing here: at start-up the app finds the
    controller's port and connects by itself."""

    def _build_connection_tab(self, scroll):
        cfg = self.cfg
        self.mode_var = tk.StringVar(value=cfg.get("conn_mode", SERIAL))
        self.port_var = tk.StringVar(value=cfg.get("conn_port") or self._ports()[0])
        self.baud_var = tk.StringVar(value=cfg.get("conn_baud", "115200"))
        self.host_var = tk.StringVar(value=cfg.get("conn_host", "192.168.0.7"))
        self.tcpport_var = tk.StringVar(value=cfg.get("conn_tcpport", "23"))
        self.auto_var = tk.BooleanVar(value=cfg.get("auto_connect", True))

        _, body = self._section(
            scroll, "Connection",
            "At start-up the app finds the controller's port and connects by itself",
            accent=TEAL)
        self.link_lbl = ctk.CTkLabel(body, text="Not connected", font=F(16, "semibold"),
                                     text_color=TEXT, anchor="w")
        self.link_lbl.pack(anchor="w", pady=(0, 12))
        ctk.CTkCheckBox(body, text="Connect automatically (find the port at start-up "
                                   "and reconnect when the link drops)",
                        variable=self.auto_var, command=self._save_conn_prefs,
                        fg_color=ACCENT_FILL, border_color=BORDER, text_color=TEXT
                        ).pack(anchor="w", pady=(0, 14))

        row = ctk.CTkFrame(body, fg_color="transparent")
        row.pack(fill="x")
        box = ctk.CTkFrame(row, fg_color="transparent")
        box.pack(side="left")
        field_label(box, "Link").pack(anchor="w")
        ctk.CTkOptionMenu(box, values=[SERIAL, TCP], variable=self.mode_var,
                          command=lambda _: self._sync_mode(), width=170,
                          height=36, **menu_style()).pack(anchor="w", pady=(5, 0))
        self.dynamic_area = ctk.CTkFrame(row, fg_color="transparent")
        self.dynamic_area.pack(side="left", padx=(12, 0))

        btns = ctk.CTkFrame(body, fg_color="transparent")
        btns.pack(fill="x", pady=(16, 0))
        pill(btns, text="Find controller", width=160,
             command=self._find_controller).pack(side="left")
        self.btn_conn = pill(btns, text="Connect", width=120, command=self._connect)
        self.btn_conn.pack(side="left", padx=8)
        self.btn_disc = ghost(btns, text="Disconnect", width=120, text_color=BAD,
                              state="disabled", command=self._disconnect)
        self.btn_disc.pack(side="left")
        caption(body, "Find controller tries every serial port (the last one that "
                      "worked first) and connects to the one the screwdriver answers on."
                ).pack(anchor="w", pady=(10, 0))
        self._sync_mode()

    def _sync_mode(self):
        for w in self.dynamic_area.winfo_children():
            w.destroy()
        if self.mode_var.get().startswith("Serial"):
            for label, build in (("Port", self._port_box), ("Baud", self._baud_box)):
                cell = ctk.CTkFrame(self.dynamic_area, fg_color="transparent")
                cell.pack(side="left", padx=(0, 12))
                field_label(cell, label).pack(anchor="w")
                build(cell)
        else:
            for label, var, width in (("Host", self.host_var, 160),
                                      ("TCP port", self.tcpport_var, 90)):
                cell = ctk.CTkFrame(self.dynamic_area, fg_color="transparent")
                cell.pack(side="left", padx=(0, 12))
                field_label(cell, label).pack(anchor="w")
                Entry(cell, textvariable=var, width=width, height=36,
                      corner_radius=R_SM, fg_color=FIELD, border_color=FIELD,
                      font=F(13)).pack(anchor="w", pady=(5, 0))

    def _port_box(self, cell):
        line = ctk.CTkFrame(cell, fg_color="transparent")
        line.pack(anchor="w", pady=(5, 0))
        self.port_menu = ctk.CTkComboBox(
            line, values=self._ports(), variable=self.port_var, width=140,
            height=36, border_color=FIELD, **menu_style())
        self.port_menu.pack(side="left")
        ghost(line, text="↻", width=36, height=36, corner_radius=18,
              command=self._refresh_ports).pack(side="left", padx=(6, 0))

    def _baud_box(self, cell):
        ctk.CTkOptionMenu(cell, values=["115200", "9600"], variable=self.baud_var,
                          width=110, height=36, **menu_style()
                          ).pack(anchor="w", pady=(5, 0))

    def _ports(self):
        if serial is None:
            return ["(pyserial missing)"]
        p = [x.device for x in serial.tools.list_ports.comports()]
        return p or ["(no ports)"]

    def _refresh_ports(self):
        if not self.mode_var.get().startswith("Serial"):
            return
        p = self._ports()
        self.port_menu.configure(values=p)
        if self.port_var.get() not in p:
            self.port_var.set(p[0])
