"""Window shell: theme, scaling, sidebar, page switching, shutdown."""

import customtkinter as ctk
import tkinter as tk
from tkinter import ttk
import queue
import os
from datetime import datetime
from .. import config
from ..protocol.engine import ProtocolEngine
from ..protocol.units import WIRE_UNIT
from .theme import ACCENT, ACCENT_SOFT, BG, BORDER, BUBBLE_BLUE, BUBBLE_ORANGE, BUBBLE_PINK, BUBBLE_PURPLE, BUBBLE_TEAL, CARD, CARD_ALT, F, MUTED, SECONDARY, SEMI_FONT, SIDEBAR, SIDEBAR_SEL, TEXT, UI_FONT, col, icon, setup_fonts
from .widgets import AutoScale, NavButton


RAIL_OPEN, RAIL_CLOSED = 230, 0      # sidebar width; closed = hidden


class _Jobs(dict):
    """Named after() ids. Rescheduling a name cancels the job it replaces, so on_close
    can cancel everything still pending (an overwritten id used to fire after destroy:
    'invalid command name ..._focus_scan')."""

    def __init__(self, root):
        super().__init__()
        self._root = root

    def __setitem__(self, name, job):
        old = self.get(name)
        if old and old != job:
            try:
                self._root.after_cancel(old)
            except Exception:
                pass
        super().__setitem__(name, job)


class ShellMixin:
    """Window shell: theme, scaling, sidebar, page switching, shutdown."""

    def __init__(self, root):
        self.root = root
        setup_fonts(root)
        root.title("KL-TCG Studio")
        # open at a size that fits this screen (any resolution)
        dpi = ctk.ScalingTracker.get_window_scaling(root)
        sw = int(root.winfo_screenwidth() / dpi)
        sh = int(root.winfo_screenheight() / dpi)
        w, h = min(1360, sw - 40), min(880, sh - 80)
        root.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 3)}")
        root.minsize(min(760, w), min(520, h))
        root.resizable(True, True)
        root.configure(fg_color=BG)
        self.layout = ""             # wide | medium | narrow
        self._jobs = _Jobs(root)     # pending after() ids, cancelled on close
        self._last_key = 0.0         # time of the last scanner keystroke

        self.q = queue.Queue()
        self.engine = ProtocolEngine(self.q, log_dir=os.path.join(config.DATA_DIR, "logs"))

        self.records = []
        self.last_device_count = None
        self.counts = {"OK": 0, "NG": 0, "OKALL": 0}
        self.barcode = ""
        self.curve_active = False
        self.autoscroll = tk.BooleanVar(value=True)
        self.csv_autosave = tk.BooleanVar(value=True)
        self.csv_path = None
        self._pending_read = None
        self._pending_job = None
        self.formula = None          # (slope, intercept, offset) from CMD124 sel 4
        self.dev_fw = 0.0            # device firmware from REQ100 [22]
        self.tool_limits = None        # RPM lo/hi, torque lo/hi (kgf.cm) from ANS116
        self.tool_name = ""
        self.ctrl_unit = None          # the controller's torque unit, once known
        self.shown_unit = WIRE_UNIT    # the unit the step form shows
        self.ctrl_loaded = False       # ANS108 seen: settings can be written back
        self.active_prog = None        # program the controller is running
        self.active_step = None        # its last step: the final torque
        self.setpoint = None           # that step's torque / HI / LO / RPM
        self._sp_wait = None           # ("2", prog) or ("1", step) being read
        self._op_loading = False
        self._detecting = False        # a port search is running
        self._manual_off = False       # Disconnect pressed: no auto-reconnect
        self.splash = None             # the start-up "Connecting" screen
        self.xml_fh = None
        self.xml_file_path = ""
        self.cfg = config.load_config()
        self.role = None               # None | "operator" | "engineer"
        self.scan_buffer = ""
        self._scan_last = 0.0          # time of the last key in the scan field
        self._table_scale = 1.0
        # light / dark theme, remembered between runs
        ctk.set_appearance_mode(self.cfg.get("theme", "light"))

        self._build()
        self.autoscale = AutoScale(root, 1360, 880, on_change=self._on_scale)
        root.bind("<Configure>", self._on_resize, add="+")
        # barcode scanners type like a keyboard: listen on every page
        root.bind_all("<Key>", self._global_key, add="+")
        self._pump()
        self._clock()
        self._keep_armed()
        self._jobs["layout"] = root.after(200, self._relayout)

    def _on_scale(self, f):
        """ttk tables and the canvas chart are not CustomTkinter widgets, so
        scale them by hand, then re-check the layout."""
        self._style_tables(f)
        self.chart.scale = f
        self.chart.redraw()
        self.layout = ""             # force a re-layout at the new scale
        self._relayout()

    def _style_tables(self, f=None):
        f = self._table_scale if f is None else f
        self._table_scale = f
        st = ttk.Style()
        st.theme_use("clam")
        st.configure("KL.Treeview", background=col(CARD), fieldbackground=col(CARD),
                     foreground=col(TEXT), rowheight=int(38 * f), borderwidth=0,
                     font=(UI_FONT, max(8, int(11 * f))))
        st.configure("KL.Treeview.Heading", background=col(CARD_ALT),
                     foreground=col(MUTED),
                     font=(SEMI_FONT[0], max(8, int(11 * f)), SEMI_FONT[1]),
                     borderwidth=0, relief="flat", padding=(6, int(10 * f)))
        st.map("KL.Treeview", background=[("selected", col(ACCENT_SOFT))],
               foreground=[("selected", col(TEXT))])
        st.map("KL.Treeview.Heading", background=[("active", col(SECONDARY))])
        st.layout("KL.Treeview", [("KL.Treeview.treearea", {"sticky": "nswe"})])

    # ------------------------------------------------------------------
    # light / dark theme
    # ------------------------------------------------------------------
    def _toggle_theme(self):
        self._set_theme("light" if ctk.get_appearance_mode() == "Dark" else "dark")

    def _set_theme(self, mode):
        """CustomTkinter widgets follow the colour pairs by themselves; the
        tables, chart, barcode icon and console colours are redrawn here."""
        ctk.set_appearance_mode(mode)
        self.cfg["theme"] = mode
        config.save_config(self.cfg)
        self._style_tables()
        for tree in (self.tree, self.recent):
            self._tag_rows(tree)
        self.chart.redraw()
        self._draw_scan_icon()
        self._style_console()
        self.theme_btn.configure(text="☀" if mode == "dark" else "☾")

    # ------------------------------------------------------------------
    # responsive layout: wide (two columns), medium (one column) and
    # narrow (one column, icon-only sidebar), measured in design pixels
    # ------------------------------------------------------------------
    def _logical_width(self):
        dpi = ctk.ScalingTracker.get_window_scaling(self.root)
        scale = getattr(getattr(self, "autoscale", None), "current", 1.0)
        return self.root.winfo_width() / (dpi * scale)

    def _on_resize(self, event):
        if event.widget is not self.root:
            return
        if self._jobs.get("layout"):
            self.root.after_cancel(self._jobs["layout"])
        self._jobs["layout"] = self.root.after(200, self._relayout)

    def _relayout(self):
        self._jobs["layout"] = None
        lw = self._logical_width()
        mode = "wide" if lw >= 1150 else ("medium" if lw >= 900 else "narrow")
        if mode == self.layout:
            return
        self.layout = mode
        self._layout_sidebar(mode)
        self._layout_topbar(mode)
        self._layout_scan(mode)
        self._layout_dashboard(mode)

    # ------------------------------------------------------------------
    def _build(self):
        self._style_tables()
        self._build_topbar()

        body = ctk.CTkFrame(self.root, fg_color="transparent")
        body.pack(fill="both", expand=True)

        self.rail = ctk.CTkFrame(body, fg_color=SIDEBAR, corner_radius=0, width=230)
        self.rail.pack(side="left", fill="y")
        self.rail.pack_propagate(False)

        content = ctk.CTkFrame(body, fg_color=BG, corner_radius=0)
        content.pack(side="left", fill="both", expand=True)
        self._content = content

        self.page_host = ctk.CTkFrame(content, fg_color="transparent")
        self.page_host.pack(fill="both", expand=True, padx=(6, 24), pady=(4, 20))

        self.pages, self.nav_buttons = {}, {}
        self.rail_sections = []
        # The sidebar starts hidden; the menu button opens it.
        self.sidebar_open = False
        self._rail_width = RAIL_CLOSED
        self.rail.configure(width=RAIL_OPEN)
        # who may open each page: None = everyone, else the role needed
        nav = [
            ("Dashboard", "dashboard", BUBBLE_BLUE, None, self._build_dashboard),
            ("Data Log",  "datalog",   BUBBLE_TEAL, None, self._build_datalog),
            ("Torque Setup", "torque", BUBBLE_PINK, "operator", self._build_operator),
            ("Settings",  "settings",  BUBBLE_ORANGE, "engineer", self._build_settings),
            ("Advanced",  "advanced",  BUBBLE_PURPLE, "engineer", self._build_advanced),
        ]
        self.rail_sections.append(self._rail_section("OPERATOR", (22, 6)))
        for i, (name, glyph, colour, access, builder) in enumerate(nav):
            if i == 3:
                self.rail_sections.append(self._rail_section("ENGINEER", (18, 6)))
            page = ctk.CTkFrame(self.page_host, fg_color="transparent")
            self.pages[name] = page
            builder(page)
            self._add_nav_item(name, glyph, colour, access)
        self._refresh_unit_views()

        # sign-in button, styled like a navigation item, pinned to the bottom
        self.lock_btn = NavButton(
            self.rail, text="", image=icon("lock", 34, bubble="#6B7280"),
            compound="left", anchor="w", width=48, height=52, corner_radius=26,
            fg_color="transparent", hover_color=SECONDARY, text_color=TEXT,
            font=F(15), command=self._toggle_lock)
        self.lock_btn.pack(side="bottom", fill="x", padx=14, pady=(6, 22))
        self.rail_rule = ctk.CTkFrame(self.rail, fg_color=BORDER, height=1)
        self.rail_rule.pack(side="bottom", fill="x", padx=22, pady=(0, 6))
        self._apply_sidebar(animate=False)
        self.show_page("Dashboard")

    def _rail_section(self, text, pady):
        lbl = ctk.CTkLabel(self.rail, text=text, font=F(11, "semibold"),
                           text_color=MUTED, anchor="w")
        lbl.pack(fill="x", padx=28, pady=pady)
        lbl.caption_text = text
        return lbl

    def _add_nav_item(self, name, glyph, colour, access):
        b = NavButton(
            self.rail, text=f"  {name}", image=icon(glyph, 34, bubble=colour),
            compound="left", anchor="w", width=48, height=52, corner_radius=26,
            fg_color="transparent", hover_color=SECONDARY, text_color=TEXT,
            font=F(15), command=lambda n=name: self.show_page(n))
        b.pack(fill="x", padx=14, pady=3)
        self.nav_buttons[name] = dict(button=b, name=name, colour=colour,
                                      access=access)

    # ---- collapsible sidebar -------------------------------------------
    def _toggle_sidebar(self):
        """Menu button: show or hide the sidebar. It always starts hidden."""
        self.sidebar_open = not self.sidebar_open
        self._apply_sidebar(animate=True)

    def _apply_sidebar(self, animate=True):
        target = RAIL_OPEN if self.sidebar_open else RAIL_CLOSED
        self.menu_btn.configure(image=icon("close" if self.sidebar_open else "menu",
                                           20, fg=TEXT))
        if not self.sidebar_open:
            self._sidebar_labels(False)     # hide text before it gets squeezed
        elif not self.rail.winfo_manager():
            self.rail.pack(side="left", fill="y", before=self._content)
        if self._jobs.get("rail"):
            self.root.after_cancel(self._jobs["rail"])
            self._jobs["rail"] = None
        if not animate:
            self._set_rail_width(target)
            self._sidebar_labels(self.sidebar_open)
            return
        start, steps = self._rail_width, 7

        def step(i=1):
            t = i / steps
            ease = 1 - (1 - t) ** 3          # ease-out
            self._set_rail_width(start + (target - start) * ease)
            if i < steps:
                self._jobs["rail"] = self.root.after(16, lambda: step(i + 1))
            else:
                self._jobs["rail"] = None
                self._sidebar_labels(self.sidebar_open)
        step()

    def _set_rail_width(self, w):
        # CustomTkinter applies the window scaling itself: pass design pixels
        self._rail_width = w
        if w <= RAIL_CLOSED:
            self.rail.pack_forget()          # hidden, not a sliver
        else:
            self.rail.configure(width=max(int(w), 1))

    def _sidebar_labels(self, show):
        for item in self.nav_buttons.values():
            item["button"].configure(text=f"  {item['name']}" if show else "",
                                     anchor="w" if show else "center")
        for sec in self.rail_sections:
            sec.configure(text=sec.caption_text if show else "")
        self._refresh_lock_ui()

    def _layout_sidebar(self, mode):
        """Keep the operator's choice on wide screens; a smaller layout closes the
        sidebar so the dashboard gets the room (the menu button still opens it)."""
        if mode != "wide":
            self.sidebar_open = False
        self._apply_sidebar(animate=False)

    def show_page(self, name):
        if name not in self.pages:
            return
        need = self.nav_buttons[name]["access"]
        if not self._has_access(need) and not self._prompt_password(need):
            return
        for p in self.pages.values():
            p.pack_forget()
        self.pages[name].pack(fill="both", expand=True)
        self._current_page = name
        for n, item in self.nav_buttons.items():
            sel = (n == name)
            item["button"].configure(fg_color=SIDEBAR_SEL if sel else "transparent",
                                     text_color=ACCENT if sel else TEXT,
                                     font=F(15, "semibold" if sel else "normal"))
        # the scan field owns the keyboard whenever the operator page is up
        if name == "Dashboard":
            self._jobs["focus"] = self.root.after(60, self._focus_scan)

    def _clock(self):
        self.clock_lbl.configure(text=datetime.now().strftime("%a %d %b  %H:%M:%S"))
        self._refresh_session_lbl()
        self._jobs["clock"] = self.root.after(1000, self._clock)

    def _refresh_session_lbl(self):
        s = self.engine.stats
        csv_name = os.path.basename(self.csv_path) if self.csv_path else "—"
        self.sess_lbl.configure(
            text=f"{len(self.records)} records  ·  {s['rx']} frames in  ·  "
                 f"{s['tx']} out\nCSV  {csv_name}")

    def on_close(self):
        try:
            self.engine.disconnect()
            self._close_csv()
            self._close_xml()
        except Exception:
            pass
        # FIX: cancel our timers so Tk does not print "invalid command" on exit
        for job in list(self._jobs.values()) + [getattr(self.autoscale, "_job", None),
                                                getattr(self.autoscale, "_zoom_job", None)]:
            if job:
                try:
                    self.root.after_cancel(job)
                except Exception:
                    pass
        try:
            self.root.unbind_all("<Key>")
        except Exception:
            pass
        self.root.destroy()
