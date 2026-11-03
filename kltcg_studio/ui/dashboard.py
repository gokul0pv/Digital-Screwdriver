"""Operator dashboard: scan bar, result card, key figures, chart."""

import customtkinter as ctk
import tkinter as tk
from tkinter import ttk
from .theme import ACCENT, ACCENT_FILL, BAD, BAD_SOFT, BUBBLE_BLUE, BUBBLE_ORANGE, BUBBLE_PINK, BUBBLE_PURPLE, BUBBLE_TEAL, CARD_ALT, F, FAINT, FIELD, GOOD, GOOD_SOFT, MUTED, NG_FILL, OKALL_FILL, OK_FILL, ORANGE, PINK, PURPLE, R_MD, SECTION_GAP, TEAL, TEAL_SOFT, TEXT, TINT_BLUE, TINT_ORANGE, TINT_PINK, TINT_PURPLE, TINT_TEAL, card, col, ghost, h2
from .widgets import Entry, StatusBanner, Tile, TorqueChart


class DashboardMixin:
    """Operator dashboard: scan bar, result card, key figures, chart."""

    # ---- Dashboard: the one page an operator needs -------------------
    # Four calm rows: scan + active part / result + counters / key figures /
    # torque curve + recent results. Controller details live on Data Log.
    def _build_dashboard(self, parent):
        scroll = ctk.CTkScrollableFrame(parent, fg_color="transparent")
        scroll.pack(fill="both", expand=True)
        self.dash = ctk.CTkFrame(scroll, fg_color="transparent")
        self.dash.pack(fill="both", expand=True, padx=(0, 6))
        self.dash.grid_columnconfigure(0, weight=2, uniform="dash")
        self.dash.grid_columnconfigure(1, weight=1, uniform="dash")

        self.scan_card = self._build_scan_bar(self.dash)
        self.banner = StatusBanner(self.dash)

        # OK / NG / OK ALL counters, each in its own colour
        self.count_card = card(self.dash)
        head = ctk.CTkFrame(self.count_card, fg_color="transparent")
        head.pack(fill="x", padx=24, pady=(20, 10))
        h2(head, "Counters").pack(side="left")
        ghost(head, text="Reset", width=76, height=30, font=F(12, "semibold"),
              command=self._reset_counts).pack(side="right")
        self.count_lbls = {}
        for key, label, fill, soft, fg in (
                ("OK", "OK", OK_FILL, GOOD_SOFT, GOOD),
                ("NG", "NG", NG_FILL, BAD_SOFT, BAD),
                ("OKALL", "OK ALL", OKALL_FILL, TEAL_SOFT, TEAL)):
            row = ctk.CTkFrame(self.count_card, fg_color=soft, corner_radius=R_MD)
            row.pack(fill="x", padx=18, pady=(5, 18 if key == "OKALL" else 5))
            dot = ctk.CTkFrame(row, fg_color=fill, corner_radius=7, width=14, height=14)
            dot.pack(side="left", padx=(18, 10), pady=16)
            dot.pack_propagate(False)
            ctk.CTkLabel(row, text=label, font=F(15, "semibold"),
                         text_color=fg).pack(side="left")
            n = ctk.CTkLabel(row, text="0", font=F(28, "semibold"), text_color=fg)
            n.pack(side="right", padx=20)
            self.count_lbls[key] = n

        # what the tool is set to, next to the key figures of the last tightening
        self.kpi_box = ctk.CTkFrame(self.dash, fg_color="transparent")
        self.t_set = Tile(self.kpi_box, "Set torque", BUBBLE_PINK, TINT_PINK,
                          glyph="target", ink=PINK)
        self.t_unit = Tile(self.kpi_box, "Torque unit", BUBBLE_PINK, TINT_PINK,
                           glyph="swap", ink=PINK)
        self.t_torque = Tile(self.kpi_box, "Torque", BUBBLE_BLUE, TINT_BLUE,
                             glyph="rotate", ink=ACCENT)
        self.t_screw = Tile(self.kpi_box, "Screw count", BUBBLE_PURPLE, TINT_PURPLE,
                            glyph="screw", ink=PURPLE)
        self.t_time = Tile(self.kpi_box, "Time", BUBBLE_TEAL, TINT_TEAL,
                           glyph="clock", ink=TEAL)
        self.t_thread = Tile(self.kpi_box, "Thread", BUBBLE_ORANGE, TINT_ORANGE,
                             glyph="wave", ink=ORANGE)
        self.kpi_tiles = [self.t_torque, self.t_screw, self.t_time, self.t_thread]
        self.kpi_grid = [self.t_set, self.t_torque, self.t_unit,
                         self.t_screw, self.t_time, self.t_thread]

        self.chart = TorqueChart(self.dash)

        # the last results, newest first
        self.recent_card = card(self.dash)
        h2(self.recent_card, "Recent results").pack(anchor="w", padx=24, pady=(20, 10))
        wrapr = ctk.CTkFrame(self.recent_card, fg_color="transparent")
        wrapr.pack(fill="both", expand=True, padx=16, pady=(0, 20))
        cols = ("Time", "Status", "Torque", "Part")
        self.recent = ttk.Treeview(wrapr, columns=cols, show="headings",
                                   style="KL.Treeview", height=6)
        for c, w in zip(cols, (60, 64, 60, 100)):
            self.recent.heading(c, text=c)
            self.recent.column(c, width=w, minwidth=50, anchor="center",
                               stretch=True)
        self.recent.pack(fill="both", expand=True)
        self._tag_rows(self.recent)

    def _build_scan_bar(self, parent):
        """Always-armed barcode field: a wedge scanner types and sends Enter,
        which opens the part's log file. No click is ever needed. The active
        part is shown on the right of the same card."""
        c = card(parent)
        c.grid_columnconfigure(2, weight=1)
        # coloured icon bubble with a small barcode drawn inside
        self.scan_bubble = ctk.CTkFrame(c, fg_color=ACCENT_FILL, corner_radius=18,
                                        width=56, height=56)
        self.scan_bubble.pack_propagate(False)
        self.scan_icon = tk.Canvas(self.scan_bubble, width=34, height=26,
                                   highlightthickness=0, bg=col(ACCENT))
        self.scan_icon.place(relx=0.5, rely=0.5, anchor="center")
        self._draw_scan_icon()
        self.scan_titles = ctk.CTkFrame(c, fg_color="transparent")
        ctk.CTkLabel(self.scan_titles, text="Scan part", font=F(18, "semibold"),
                     text_color=TEXT, anchor="w").pack(anchor="w")
        self.scan_hint = ctk.CTkLabel(self.scan_titles,
                                      text="●  Scanner ready — no click needed",
                                      font=F(12), text_color=GOOD, anchor="w")
        self.scan_hint.pack(anchor="w")
        self.scan_entry = Entry(
            c, height=54, corner_radius=27, fg_color=FIELD, border_color=ACCENT,
            border_width=2, text_color=TEXT, font=F(20, "semibold"),
            placeholder_text="Waiting for a barcode…",
            placeholder_text_color=FAINT)
        # a scanner types then sends Enter; that alone drives the whole flow
        self.scan_entry.bind("<Return>", lambda _e: self._on_scan())
        self.scan_entry.bind("<KP_Enter>", lambda _e: self._on_scan())
        # scanners set to send Tab after the code: commit, keep the focus here
        self.scan_entry.bind("<Tab>", self._scan_tab)
        # no Enter needed: a scan is taken as soon as the scanner stops typing,
        # and a new scan replaces whatever was left in the field
        self.scan_entry.bind("<KeyPress>", self._scan_keypress, add="+")
        self.scan_entry.bind("<KeyRelease>", self._scan_keyrelease, add="+")
        # active part block
        self.session_chip = ctk.CTkFrame(c, fg_color=CARD_ALT, corner_radius=R_MD)
        self.session_lbl = ctk.CTkLabel(self.session_chip, text="NO PART YET",
                                        font=F(11, "semibold"), text_color=FAINT,
                                        anchor="w")
        self.session_lbl.pack(fill="x", padx=18, pady=(12, 0))
        self.bc_lbl = ctk.CTkLabel(self.session_chip, text="Scan to start",
                                   font=F(18, "semibold"), text_color=MUTED, anchor="w")
        self.bc_lbl.pack(fill="x", padx=18)
        self.part_file = ctk.CTkLabel(self.session_chip, text="", font=F(11),
                                      text_color=FAINT, anchor="w")
        self.part_file.pack(fill="x", padx=18, pady=(0, 12))
        self.scan_state = ctk.CTkLabel(c, text="", font=F(12), text_color=MUTED,
                                       anchor="w")
        return c

    def _draw_scan_icon(self):
        icon = self.scan_icon
        icon.configure(bg=col(ACCENT))
        icon.delete("all")
        x = 2
        for wbar in (3, 1, 2, 1, 3, 1, 1, 2, 1, 3, 2):
            icon.create_rectangle(x, 2, x + wbar, 24, fill="#FFFFFF", outline="")
            x += wbar + 2

    def _layout_scan(self, mode):
        for w in (self.scan_bubble, self.scan_titles, self.scan_entry,
                  self.session_chip, self.scan_state):
            w.grid_forget()
        self.scan_bubble.grid(row=0, column=0, padx=(24, 16), pady=(24, 8))
        if mode == "wide":
            self.scan_titles.grid(row=0, column=1, sticky="w", padx=(0, 20), pady=(24, 8))
            self.scan_entry.grid(row=0, column=2, sticky="ew", pady=(24, 8))
            self.session_chip.grid(row=0, column=3, rowspan=2, sticky="nsew",
                                   padx=(20, 24), pady=24)
            self.scan_state.grid(row=1, column=1, columnspan=2, sticky="ew",
                                 pady=(0, 20))
        else:
            self.scan_titles.grid(row=0, column=1, columnspan=3, sticky="w",
                                  pady=(24, 8))
            self.scan_entry.grid(row=1, column=0, columnspan=4, sticky="ew",
                                 padx=24, pady=(4, 10))
            self.session_chip.grid(row=2, column=0, columnspan=4, sticky="ew",
                                   padx=24)
            self.scan_state.grid(row=3, column=0, columnspan=4, sticky="ew",
                                 padx=24, pady=(6, 20))

    def _layout_dashboard(self, mode):
        """Wide: two columns. Medium / narrow: one column, operator items
        first (scan, result, counters, figures)."""
        cards = (self.scan_card, self.banner, self.count_card, self.kpi_box,
                 self.chart, self.recent_card)
        for w in cards:
            w.grid_forget()
        gap = SECTION_GAP
        if mode == "wide":
            self.scan_card.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, gap))
            self.banner.grid(row=1, column=0, sticky="nsew", padx=(0, gap // 2),
                             pady=(0, gap))
            self.count_card.grid(row=1, column=1, sticky="nsew", padx=(gap // 2, 0),
                                 pady=(0, gap))
            self.kpi_box.grid(row=2, column=0, columnspan=2, sticky="nsew",
                              pady=(0, gap))
            self.chart.grid(row=3, column=0, sticky="nsew", padx=(0, gap // 2),
                            pady=(0, gap))
            self.recent_card.grid(row=3, column=1, sticky="nsew", padx=(gap // 2, 0),
                                  pady=(0, gap))
        else:
            for r, w in enumerate(cards):
                w.grid(row=r, column=0, columnspan=2, sticky="nsew", pady=(0, gap))
        per = 2 if mode == "narrow" else 3
        for col_i in range(3):
            self.kpi_box.grid_columnconfigure(col_i, weight=1 if col_i < per else 0,
                                              uniform="kpi" if col_i < per else "")
        for i, t in enumerate(self.kpi_grid):
            r, col_i = divmod(i, per)
            t.grid(row=r, column=col_i, sticky="nsew",
                   padx=(0 if col_i == 0 else gap // 2,
                         0 if col_i == per - 1 else gap // 2),
                   pady=(0 if r == 0 else gap, 0))
