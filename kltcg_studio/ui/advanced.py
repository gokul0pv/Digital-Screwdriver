"""Advanced page: raw frame console."""

import customtkinter as ctk
import tkinter as tk
from tkinter import ttk
from tkinter import messagebox
from datetime import datetime
from ..protocol.engine import ProtocolEngine
from .theme import ACCENT, ACCENT_FILL, BAD, BORDER, CARD_ALT, FIELD, GOOD, MONO, MUTED, R_MD, R_SM, TEXT, WARN, caption, card, col, field_label, ghost, h2, menu_style, pill
from .widgets import Entry


class AdvancedMixin:
    """Advanced page: raw frame console."""

    # ---- Advanced --------------------------------------------------
    def _build_advanced(self, parent):
        top = card(parent)
        top.pack(fill="x", pady=(0, 10))
        r = ctk.CTkFrame(top, fg_color="transparent")
        r.pack(fill="x", padx=16, pady=14)
        field_label(r, "Ack mode").pack(side="left", padx=(0, 8))
        self.ack_var = tk.StringVar(value="CMD100")
        ctk.CTkOptionMenu(r, values=["CMD100", "none"], variable=self.ack_var,
                          command=self._set_ack, width=110, height=34,
                          **menu_style()).pack(side="left", padx=(0, 24))
        caption(r, "CMD100 (fresh PC timestamp) is what the vendor app sends; "
                   "\"none\" is passive listen-only for sniffing.").pack(side="left")

        send = card(parent)
        send.pack(fill="x", pady=(0, 10))
        sr = ctk.CTkFrame(send, fg_color="transparent")
        sr.pack(fill="x", padx=16, pady=14)
        field_label(sr, "Command").pack(side="left", padx=(0, 8))
        self.cons_cmd = tk.StringVar(value="CMD151")
        Entry(sr, textvariable=self.cons_cmd, width=100, height=34, corner_radius=R_SM,
                     fg_color=FIELD, border_color=FIELD).pack(side="left")
        field_label(sr, "Fields").pack(side="left", padx=(16, 8))
        self.cons_fields = tk.StringVar()
        Entry(sr, textvariable=self.cons_fields, corner_radius=R_SM, height=34,
                     fg_color=FIELD, border_color=FIELD
                     ).pack(side="left", fill="x", expand=True, padx=(0, 10))
        pill(sr, text="Send", width=90, command=self._console_send).pack(side="left")

        body = ctk.CTkFrame(parent, fg_color="transparent")
        body.pack(fill="both", expand=True)
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=3)
        body.grid_rowconfigure(0, weight=1)

        hcard = card(body)
        hcard.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        h2(hcard, "Frame Headers").pack(anchor="w", padx=16, pady=(14, 6))
        tw = ctk.CTkFrame(hcard, fg_color="transparent")
        tw.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.htree = ttk.Treeview(tw, columns=("Header", "Count"), show="headings",
                                   style="KL.Treeview")
        self.htree.heading("Header", text="Header")
        self.htree.heading("Count", text="Count")
        self.htree.column("Header", width=110, anchor="center")
        self.htree.column("Count", width=60, anchor="center")
        self.htree.pack(fill="both", expand=True)

        lcard = card(body)
        lcard.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        h = ctk.CTkFrame(lcard, fg_color="transparent")
        h.pack(fill="x", padx=16, pady=(14, 6))
        h2(h, "Live Frames").pack(side="left")
        self.pause_var = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(h, text="Pause", variable=self.pause_var,
                         fg_color=ACCENT_FILL, border_color=BORDER).pack(side="right", padx=8)
        ghost(h, text="Clear", width=90, height=32,
              command=lambda: self.cons.delete("1.0", "end")).pack(side="right", padx=4)
        self.hide_hb = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(h, text="Hide heartbeats", variable=self.hide_hb,
                         fg_color=ACCENT_FILL, border_color=BORDER).pack(side="right", padx=8)

        self.cons = ctk.CTkTextbox(lcard, corner_radius=R_MD, fg_color=CARD_ALT,
                                    text_color=TEXT, border_width=0,
                                    font=ctk.CTkFont(family=MONO, size=11))
        self.cons.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        self._style_console()
        self._cons("Connect to begin. Every frame is also written to a raw log file.", "info")

    def _console_send(self):
        cmd = self.cons_cmd.get().strip()
        ftxt = self.cons_fields.get().strip()
        fields = ftxt.split(",") if ftxt else []
        frame = ProtocolEngine.build(cmd, fields)
        if messagebox.askyesno("Send to controller", f"Send this frame?\n\n{frame}"):
            self.engine.send_frame(frame, source="console")

    def _style_console(self):
        """Text-tag colours for the live frame log (plain Tk colours)."""
        for tag, colour in (("tx", ACCENT), ("rx", GOOD), ("err", BAD),
                            ("info", MUTED), ("warn", WARN)):
            self.cons.tag_config(tag, foreground=col(colour))

    def _cons(self, text, tag="info"):
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        self.cons.insert("end", f"[{ts}] {text}\n", tag)
        if self.autoscroll.get():
            self.cons.see("end")

    def _set_ack(self, val):
        self.engine.ack_mode = val
        self.engine.auto_ack = (val != "none")
