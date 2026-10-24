"""Top bar: connection mode, port list, connect button."""

import customtkinter as ctk
import tkinter as tk
from .theme import ACCENT_FILL, BAD, CARD, F, FAINT, FIELD, GOOD, GOOD_SOFT, MUTED, PANEL, R_SM, SECONDARY, TEXT, ghost, icon, menu_style, pill
from .widgets import Entry
from ..protocol.transport import serial


class TopbarMixin:
    """Top bar: connection mode, port list, connect button."""

    # ==================================================================
    #  Top bar - now also carries the connection controls
    # ==================================================================
    def _build_topbar(self):
        top = ctk.CTkFrame(self.root, corner_radius=0, fg_color=PANEL, height=78)
        top.pack(fill="x")
        top.pack_propagate(False)

        # menu button: open / collapse the sidebar at any time
        self.menu_btn = ghost(top, text="", image=icon("menu", 20, fg=TEXT), width=44,
                              height=44, corner_radius=22, fg_color="transparent",
                              hover_color=SECONDARY, command=self._toggle_sidebar)
        self.menu_btn.pack(side="left", padx=(18, 6))
        badge = ctk.CTkFrame(top, fg_color=ACCENT_FILL, width=42, height=42, corner_radius=14)
        badge.pack(side="left", padx=(4, 12))
        self.badge = badge
        badge.pack_propagate(False)
        ctk.CTkLabel(badge, text="KL", text_color="#FFFFFF",
                     font=F(15, "bold")).pack(expand=True)

        self.brand = ctk.CTkFrame(top, fg_color="transparent")
        self.brand.pack(side="left", padx=(0, 18))
        ctk.CTkLabel(self.brand, text="KL-TCG Studio", font=F(17, "semibold"),
                     text_color=TEXT).pack(anchor="w")
        self.brand_sub = ctk.CTkLabel(self.brand, text="Kilews torque controller",
                                      font=F(11), text_color=FAINT)
        self.brand_sub.pack(anchor="w")

        # ---- connection controls, grouped in one soft panel ------------
        self.mode_var = tk.StringVar(value="Serial (RS-232)")
        ports = self._ports()
        self.port_var = tk.StringVar(value=ports[0])
        self.baud_var = tk.StringVar(value="115200")
        self.host_var = tk.StringVar(value="192.168.0.7")
        self.tcpport_var = tk.StringVar(value="23")

        conn = ctk.CTkFrame(top, fg_color=CARD, corner_radius=26)
        conn.pack(side="left", pady=14)
        ctk.CTkOptionMenu(conn, values=["Serial (RS-232)", "Ethernet (TCP)"],
                          variable=self.mode_var, command=lambda _: self._sync_mode(),
                          width=150, height=36, **menu_style()
                          ).pack(side="left", padx=(8, 6), pady=7)
        self.dynamic_area = ctk.CTkFrame(conn, fg_color="transparent")
        self.dynamic_area.pack(side="left")
        ghost(conn, text="\u21bb", width=36, height=36, corner_radius=18,
              command=self._refresh_ports).pack(side="left", padx=6)
        self.btn_conn = pill(conn, text="Connect", width=108, height=36,
                             command=self._connect)
        self.btn_conn.pack(side="left", padx=(2, 6))
        self.btn_disc = ghost(conn, text="Disconnect", width=112, height=36,
                              text_color=BAD, state="disabled", command=self._disconnect)
        self.btn_disc.pack(side="left", padx=(0, 8))

        # theme switch, status pill and clock pinned right
        dark = ctk.get_appearance_mode() == "Dark"
        self.theme_btn = ghost(top, text="\u2600" if dark else "\u263e", width=42,
                               height=42, corner_radius=21, font=F(18),
                               command=self._toggle_theme)
        self.theme_btn.pack(side="right", padx=(8, 24))
        self.status_pill = ctk.CTkFrame(top, fg_color=CARD, corner_radius=21,
                                        height=42)
        self.status_pill.pack(side="right", padx=(8, 0))
        self.dot = ctk.CTkLabel(self.status_pill, text="\u25cf", font=F(12),
                                text_color=FAINT)
        self.dot.pack(side="left", padx=(16, 6), pady=8)
        self.conn_lbl = ctk.CTkLabel(self.status_pill, text="Disconnected",
                                     font=F(12, "semibold"), text_color=MUTED)
        self.conn_lbl.pack(side="left", padx=(0, 18))
        self.clock_lbl = ctk.CTkLabel(top, text="", font=F(12), text_color=FAINT)
        self.clock_lbl.pack(side="right", padx=(0, 6))

        self._sync_mode()

    def _layout_topbar(self, mode):
        """Hide the brand subtitle and the clock when space is short."""
        if mode == "wide":
            if not self.brand_sub.winfo_ismapped():
                self.brand_sub.pack(anchor="w")
            if not self.clock_lbl.winfo_ismapped():
                self.clock_lbl.pack(side="right", padx=(0, 6))
        else:
            self.brand_sub.pack_forget()
            self.clock_lbl.pack_forget()
        if mode != "wide":
            self.brand.pack_forget()
            self.conn_lbl.pack_forget()          # status dot only
        else:
            if not self.brand.winfo_ismapped():
                self.brand.pack(side="left", padx=(0, 18), after=self.badge)
            if not self.conn_lbl.winfo_ismapped():
                self.conn_lbl.pack(side="left", padx=(0, 18))

    def _set_conn_state(self, connected, label):
        if connected:
            self.status_pill.configure(fg_color=GOOD_SOFT)
            self.dot.configure(text_color=GOOD)
            self.conn_lbl.configure(text=label, text_color=GOOD)
        else:
            self.status_pill.configure(fg_color=CARD)
            self.dot.configure(text_color=FAINT)
            self.conn_lbl.configure(text=label, text_color=MUTED)

    def _sync_mode(self):
        for w in self.dynamic_area.winfo_children():
            w.destroy()
        if self.mode_var.get().startswith("Serial"):
            self.port_menu = ctk.CTkComboBox(
                self.dynamic_area, values=self._ports(), variable=self.port_var,
                width=126, height=34, border_color=FIELD, **menu_style())
            self.port_menu.pack(side="left", padx=(0, 6))
            ctk.CTkOptionMenu(self.dynamic_area, values=["115200", "9600"],
                              variable=self.baud_var, width=96, height=34,
                              **menu_style()).pack(side="left")
        else:
            Entry(self.dynamic_area, textvariable=self.host_var, width=126,
                         height=34, corner_radius=R_SM, fg_color=FIELD,
                         border_color=FIELD, font=F(13)).pack(side="left", padx=(0, 6))
            Entry(self.dynamic_area, textvariable=self.tcpport_var, width=78,
                         height=34, corner_radius=R_SM, fg_color=FIELD,
                         border_color=FIELD, font=F(13)).pack(side="left")

    def _ports(self):
        if serial is None:
            return ["(pyserial missing)"]
        p = [x.device for x in serial.tools.list_ports.comports()]
        return p or ["(type a port)"]

    def _refresh_ports(self):
        if not self.mode_var.get().startswith("Serial"):
            return
        p = self._ports()
        self.port_menu.configure(values=p)
        if self.port_var.get() not in p:
            self.port_var.set(p[0])
