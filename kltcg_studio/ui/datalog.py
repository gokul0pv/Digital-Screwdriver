"""Data Log page: results table and controller details."""

import customtkinter as ctk
from tkinter import ttk
from .theme import ACCENT, ACCENT_FILL, BAD, BAD_SOFT, CARD, F, GOOD, MUTED, PINK, PURPLE, SECONDARY_H, SECTION_GAP, TEAL, TEAL_SOFT, TEXT, TINT_BLUE, TINT_PINK, TINT_PURPLE, card, col, ghost, pill
from .widgets import Tile


class DataLogMixin:
    """Data Log page: results table and controller details."""

    def _build_datalog(self, parent):
        # ---- toolbar ---------------------------------------------------
        bar = card(parent)
        bar.pack(fill="x", pady=(0, SECTION_GAP))
        r = ctk.CTkFrame(bar, fg_color="transparent")
        r.pack(fill="x", padx=22, pady=16)
        pill(r, text="Export CSV", width=124, height=40,
             command=self._export_csv).pack(side="left", padx=(0, 10))
        ghost(r, text="Export XML", width=124, height=40,
              command=self._export_xml).pack(side="left", padx=(0, 10))
        ghost(r, text="Clear table", width=124, height=40,
              command=self._clear_table).pack(side="left")
        ctk.CTkCheckBox(r, text="Auto-scroll", variable=self.autoscroll, fg_color=ACCENT_FILL,
                        border_color=SECONDARY_H, text_color=TEXT, font=F(13),
                        corner_radius=8).pack(side="left", padx=(24, 14))
        ctk.CTkCheckBox(r, text="Auto-save CSV", variable=self.csv_autosave,
                        fg_color=ACCENT_FILL, border_color=SECONDARY_H, text_color=TEXT,
                        font=F(13), corner_radius=8).pack(side="left")
        self.rec_lbl = ctk.CTkLabel(r, text="0 records", font=F(14, "semibold"),
                                    text_color=TEXT)
        self.rec_lbl.pack(side="right")

        # ---- controller context (moved off the operator page) -----------
        ctrl = card(parent)
        ctrl.pack(fill="x", pady=(0, SECTION_GAP))
        row = ctk.CTkFrame(ctrl, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(16, 6))
        self.t_prog = Tile(row, "Program", PINK, TINT_PINK, compact=True, ink=PINK)
        self.t_devid = Tile(row, "Device ID", ACCENT, TINT_BLUE, compact=True, ink=ACCENT)
        self.t_jobseq = Tile(row, "Job / Seq", PURPLE, TINT_PURPLE, compact=True, ink=PURPLE)
        for i, t in enumerate((self.t_prog, self.t_devid, self.t_jobseq)):
            row.grid_columnconfigure(i, weight=1, uniform="ctl")
            t.grid(row=0, column=i, sticky="ew", padx=6)
        self.sess_lbl = ctk.CTkLabel(ctrl, text="", justify="left", anchor="w",
                                     font=F(12), text_color=MUTED)
        self.sess_lbl.pack(fill="x", padx=24, pady=(4, 16))

        # ---- records table ---------------------------------------------
        outer = card(parent)
        outer.pack(fill="both", expand=True)
        inner = ctk.CTkFrame(outer, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=16, pady=16)

        self.tree = ttk.Treeview(inner, columns=self.COLUMNS, show="headings",
                                 style="KL.Treeview")
        widths = {"No": 50, "Recv Time": 150, "Device Count": 105, "Tool ID": 110,
                  "Time": 90, "Torque": 95, "Unit": 70, "Thread": 80, "Status": 90,
                  "Screw Count": 95, "Inc/Dec": 70, "Barcode": 130, "Job": 50,
                  "Seq": 50, "Program": 80}
        for c in self.COLUMNS:
            self.tree.heading(c, text=c)
            self.tree.column(c, width=widths.get(c, 90), anchor="center")
        vsb = ctk.CTkScrollbar(inner, orientation="vertical", command=self.tree.yview)
        hsb = ctk.CTkScrollbar(inner, orientation="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        inner.grid_rowconfigure(0, weight=1)
        inner.grid_columnconfigure(0, weight=1)
        self._tag_rows(self.tree)

    @staticmethod
    def _tag_rows(tree):
        """Results read by their status text colour; failures get a soft wash.
        Called again on a theme change (ttk needs plain colours)."""
        tree.tag_configure("ok", foreground=col(GOOD), background=col(CARD))
        tree.tag_configure("okall", foreground=col(TEAL), background=col(TEAL_SOFT))
        tree.tag_configure("ng", foreground=col(BAD), background=col(BAD_SOFT))
