"""Reusable widgets: tiles, banner, torque chart, form rows, auto-scale."""

import customtkinter as ctk
import tkinter as tk
import math
from ..protocol.constants import TOOL_STOP
from ..protocol.frames import fmt_field, validate_field
from .theme import ACCENT, ACCENT_FILL, ACCENT_SOFT, BAD, BORDER, CARD, CARD_ALT, F, FAINT, FIELD, FIELD_H, MUTED, NG_FILL, OKALL_FILL, OK_FILL, REV_FILL, R_LG, R_MD, R_SM, SECONDARY_H, TEXT, TINT_BLUE, UI_FONT, caption, col, field_label, ghost, h2, icon, menu_style


# ===========================================================================
#  Reusable UI pieces
# ===========================================================================
def status_style(text):
    """(solid fill, text colour, icon) for a tightening status."""
    up = (text or "").strip().upper()
    if not up:
        return None, MUTED, "•"
    if "OKALL" in up:
        return OKALL_FILL, "#FFFFFF", "✓"
    if up == "OK" or (up.startswith("OK") and "N" not in up):
        return OK_FILL, "#FFFFFF", "✓"
    if "REV" in up:
        return REV_FILL, "#1F1300", "↺"
    if "N" in up or up.startswith("E") or up in TOOL_STOP.values():
        return NG_FILL, "#FFFFFF", "✕"
    return None, MUTED, "•"


class Entry(ctk.CTkEntry):
    """CTkEntry whose text box always stops above the bottom border. When
    the window is scaled below 100 % CustomTkinter rounds the border and
    the padding differently and the box hid the bottom edge."""

    def _create_grid(self):
        super()._create_grid()
        info = self._entry.grid_info()
        if info:
            border = self._apply_widget_scaling(self._border_width)
            top = max(1, math.ceil(border)) if self._border_width else 0
            self._entry.grid_configure(pady=(top, math.ceil(border) + 2))


class NavButton(ctk.CTkButton):
    """Sidebar button. CustomTkinter keeps a margin as wide as the corner
    radius on both sides, which crushed the icon to a sliver once the
    sidebar closed (text hidden). Icon-only buttons drop that margin."""

    def _create_grid(self):
        super()._create_grid()
        if not self._text:
            self.grid_columnconfigure(0, minsize=0)
            self.grid_columnconfigure(4, minsize=0)


class Tile(ctk.CTkFrame):
    """A colourful metric tile: icon bubble in the tile's colour on a soft
    tinted surface, caption, big value and unit. `compact=True` gives a
    smaller neutral variant for secondary information."""

    def __init__(self, master, title, accent=ACCENT_FILL, tint=TINT_BLUE,
                 compact=False, glyph=None, ink=ACCENT, **kw):
        kw.setdefault("corner_radius", R_MD if compact else R_LG)
        kw.setdefault("fg_color", CARD_ALT if compact else tint)
        kw.setdefault("border_width", 0)
        super().__init__(master, **kw)
        self._tint, self._accent, self._ink = tint, accent, ink
        self._rest = kw["fg_color"]
        pad = 16 if compact else 22

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=pad, pady=(14 if compact else 20, 0))
        if not compact:
            bubble = ctk.CTkFrame(top, fg_color=accent, corner_radius=18,
                                  width=36, height=36)
            bubble.pack(side="left", padx=(0, 10))
            bubble.pack_propagate(False)
            # a drawn icon, not a text symbol: symbols missing from the UI
            # font come from other fonts and sit unevenly in the bubble
            if glyph:
                ctk.CTkLabel(bubble, text="", image=icon(glyph, 20)).place(
                    relx=0.5, rely=0.5, anchor="center")
        ctk.CTkLabel(top, text=title, font=F(12 if compact else 14, "semibold"),
                     text_color=MUTED).pack(side="left")
        self.var = tk.StringVar(value="–")
        self.value_lbl = ctk.CTkLabel(
            self, textvariable=self.var, anchor="w",
            font=F(20 if compact else 34, "semibold"), text_color=FAINT)
        self.value_lbl.pack(anchor="w", fill="x", padx=pad,
                            pady=(4 if compact else 12, 0))
        self.sub = tk.StringVar(value="")
        self.sub_lbl = ctk.CTkLabel(self, textvariable=self.sub, font=F(12),
                                    text_color=MUTED, anchor="w")
        self.sub_lbl.pack(anchor="w", padx=pad, pady=(0, 12 if compact else 18))

    def flash(self):
        """Briefly highlight the value when it updates."""
        self.value_lbl.configure(text_color=self._ink)   # readable on the tint
        if getattr(self, "_flash_job", None):
            self.after_cancel(self._flash_job)

        def back():
            self._flash_job = None
            if self.winfo_exists():
                self.value_lbl.configure(text_color=TEXT)
        self._flash_job = self.after(600, back)

    def destroy(self):
        if getattr(self, "_flash_job", None):
            self.after_cancel(self._flash_job)
            self._flash_job = None
        super().destroy()

    def set(self, value, sub=None):
        empty = value in ("", None)
        self.var.set("–" if empty else str(value))
        self.value_lbl.configure(text_color=FAINT if empty else TEXT)
        if sub is not None:
            self.sub.set(sub)


class StatusBanner(ctk.CTkFrame):
    """The focal point: the last result as a bold solid card (green OK,
    teal OK ALL, red NG, amber reverse) with white text."""

    def __init__(self, master, **kw):
        kw.setdefault("corner_radius", R_LG)
        kw.setdefault("fg_color", CARD)
        kw.setdefault("border_width", 0)
        kw.pop("height", None)
        super().__init__(master, **kw)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure((0, 2), weight=1)
        # a fixed square frame keeps the status icon a true circle
        self.icon_box = ctk.CTkFrame(self, width=84, height=84, corner_radius=42,
                                     fg_color=CARD_ALT)
        self.icon_box.grid(row=0, column=0, rowspan=3, padx=(28, 22), pady=28)
        self.icon_box.grid_propagate(False)
        self.icon_box.pack_propagate(False)
        self.icon = ctk.CTkLabel(self.icon_box, text="•", fg_color="transparent",
                                 text_color=FAINT, font=F(36, "bold"))
        self.icon.place(relx=0.5, rely=0.5, anchor="center")
        self.cap = ctk.CTkLabel(self, text="LAST RESULT", font=F(12, "semibold"),
                                text_color=FAINT, anchor="w")
        self.cap.grid(row=0, column=1, sticky="sw", padx=(0, 24))
        self.var = tk.StringVar(value="Waiting for a tightening")
        self.lbl = ctk.CTkLabel(self, textvariable=self.var, anchor="w",
                                font=F(44, "semibold"), text_color=MUTED)
        self.lbl.grid(row=1, column=1, sticky="ew", padx=(0, 24))
        self.detail = ctk.CTkLabel(self, text="Results appear here as soon as the "
                                   "tool runs", anchor="w", font=F(14),
                                   text_color=MUTED)
        self.detail.grid(row=2, column=1, sticky="nw", padx=(0, 24), pady=(2, 6))

    def set_status(self, text, detail=None):
        t = (text or "").strip()
        self.var.set(t if t else "Waiting for a tightening")
        fill, fg, icon = status_style(t)
        if fill:
            self.configure(fg_color=fill)
            for w in (self.lbl, self.cap, self.detail):
                w.configure(text_color=fg)
            self.icon_box.configure(fg_color="#FFFFFF")
            self.icon.configure(text=icon, text_color=fill)
        else:
            self.configure(fg_color=CARD)
            self.lbl.configure(text_color=MUTED)
            self.cap.configure(text_color=FAINT)
            self.detail.configure(text_color=MUTED)
            self.icon_box.configure(fg_color=CARD_ALT)
            self.icon.configure(text=icon, text_color=FAINT)
        if detail is not None:
            self.detail.configure(text=detail)


class TorqueChart(ctk.CTkFrame):
    """Dependency-free canvas chart of the live torque curve: one series,
    soft area fill, hairline grid, hover read-out. Follows the theme."""

    def __init__(self, master, **kw):
        kw.setdefault("corner_radius", R_LG)
        kw.setdefault("fg_color", CARD)
        kw.setdefault("border_width", 0)
        super().__init__(master, **kw)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=24, pady=(20, 6))
        h2(head, "Torque curve").pack(side="left")
        self.info = caption(head, "waiting for data")
        self.info.pack(side="left", padx=12)
        self.clear_btn = ghost(head, text="Clear", width=76, height=30,
                               font=F(12, "semibold"), command=self.clear)
        self.clear_btn.pack(side="right")

        self.canvas = tk.Canvas(self, bg=col(CARD), highlightthickness=0, height=230)
        self.canvas.pack(fill="both", expand=True, padx=20, pady=(0, 20))
        self.points = []
        self.scale = 1.0
        self._geom = None
        self.canvas.bind("<Configure>", lambda e: self.redraw())
        self.canvas.bind("<Motion>", self._hover)
        self.canvas.bind("<Leave>", lambda e: self.canvas.delete("hover"))

    def add_point(self, t, torque):
        # FIX: {DATA101,00.000,000.00} ends every curve. It used to be drawn
        # as a real sample, so the line jumped from the peak back to zero.
        if t == 0 and torque == 0 and self.points:
            return
        self.points.append((t, torque))
        if len(self.points) > 2000:
            self.points = self.points[-2000:]

    def clear(self):
        self.points = []
        self.redraw()

    def _f(self, size):
        return (UI_FONT, max(7, int(size * self.scale)))

    def redraw(self):
        c = self.canvas
        c.configure(bg=col(CARD))
        c.delete("all")
        grid, axis, faint = col(BORDER), col(SECONDARY_H), col(FAINT)
        w = c.winfo_width() or 600
        h = c.winfo_height() or 230
        s = self.scale
        pad_l, pad_b, pad_t, pad_r = 48 * s, 26 * s, 10 * s, 14 * s
        pw, ph = max(w - pad_l - pad_r, 10), max(h - pad_t - pad_b, 10)

        if len(self.points) < 2:
            for i in range(5):
                y = pad_t + ph * i / 4
                c.create_line(pad_l, y, pad_l + pw, y, fill=grid)
            c.create_text(w / 2, h / 2, text="Waiting for a tightening…",
                          fill=faint, font=self._f(12))
            self._geom = None
            return

        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        x0, x1 = 0.0, max(xs) or 1.0
        y0, y1 = 0.0, (max(ys) or 1.0) * 1.15
        sx = lambda t: pad_l + pw * (t - x0) / (x1 - x0)          # noqa: E731
        sy = lambda v: pad_t + ph * (1 - (v - y0) / (y1 - y0))    # noqa: E731
        self._geom = (sx, sy, pad_l, pad_l + pw, pad_t, pad_t + ph)

        for i in range(5):
            val = y1 * i / 4
            y = sy(val)
            c.create_line(pad_l, y, pad_l + pw, y, fill=axis if i == 0 else grid)
            c.create_text(pad_l - 8 * s, y, text=f"{val:.2f}", anchor="e",
                          fill=faint, font=self._f(9))
            tv = x1 * i / 4
            c.create_text(sx(tv), pad_t + ph + 13 * s, text=f"{tv:.2f}s",
                          fill=faint, font=self._f(9))

        line = []
        for t, v in [(0.0, 0.0)] + self.points:
            line += [sx(t), sy(v)]
        area = line + [sx(self.points[-1][0]), sy(0), sx(0), sy(0)]
        c.create_polygon(*area, fill=col(ACCENT_SOFT), outline="")
        c.create_line(*line, fill=col(ACCENT), width=max(2, int(3 * s)),
                      capstyle="round", joinstyle="round")
        t, v = self.points[-1]
        r = 6 * s
        c.create_oval(sx(t) - r, sy(v) - r, sx(t) + r, sy(v) + r, fill=col(ACCENT),
                      outline=col(CARD), width=2)
        self.info.configure(text=f"{len(self.points)} samples · peak {max(ys):.3f}")

    def _hover(self, e):
        c = self.canvas
        c.delete("hover")
        if not self._geom:
            return
        sx, sy, xl, xr, yt, yb = self._geom
        if not xl <= e.x <= xr:
            return
        t, v = min(self.points, key=lambda p: abs(sx(p[0]) - e.x))
        x, y = sx(t), sy(v)
        c.create_line(x, yt, x, yb, fill=col(SECONDARY_H), tags="hover")
        c.create_oval(x - 6, y - 6, x + 6, y + 6, fill=col(ACCENT),
                      outline=col(CARD), width=2, tags="hover")
        left = x < (xl + xr) / 2
        tid = c.create_text(x + (12 if left else -12), yt + 12,
                            text=f"{t:.3f} s   {v:.3f}", anchor="w" if left else "e",
                            fill=col(TEXT), font=self._f(11), tags="hover")
        bx = c.bbox(tid)
        bg = c.create_rectangle(bx[0] - 8, bx[1] - 4, bx[2] + 8, bx[3] + 4,
                                fill=col(CARD_ALT), outline=col(BORDER), tags="hover")
        c.tag_lower(bg, tid)


class FormRow(ctk.CTkFrame):
    """One label+input. Numeric fields normalise themselves the moment they
    lose focus, exactly like the vendor app (type 3, see 3.00), so what is
    on screen is always what will be transmitted."""

    def __init__(self, master, label, var, kind="text", choices=None, width=None,
                 spec=None, lo=None, hi=None, on_change=None):
        super().__init__(master, fg_color="transparent")
        field_label(self, label).pack(anchor="w")
        if kind == "choice":
            ctk.CTkOptionMenu(self, values=list(choices.keys()), variable=var,
                              height=FIELD_H, **menu_style()
                              ).pack(fill="x", pady=(5, 0))
        else:
            ent = Entry(self, textvariable=var, corner_radius=R_SM,
                               height=FIELD_H, fg_color=FIELD, border_width=1,
                               border_color=FIELD, text_color=TEXT, font=F(13))
            ent.pack(fill="x", pady=(5, 0))
            self.entry = ent

            def _focus_in(_e):
                ent.configure(border_color=ACCENT, border_width=2)

            def _focus_out(_e):
                # spec / lo / hi may be callables: torque fields follow the unit
                now = [v() if callable(v) else v for v in (spec, lo, hi)]
                # normalise in place: "3" -> "3.00", "Three" -> "Three_"
                if kind in ("int", "float", "text"):
                    var.set(fmt_field(var.get(), kind, now[0]))
                err = validate_field(var.get(), kind, now[1], now[2])
                ent.configure(border_color=BAD if err else FIELD,
                              border_width=2 if err else 1)
                if on_change:
                    on_change()

            ent.bind("<FocusIn>", _focus_in)
            ent.bind("<FocusOut>", _focus_out)
            ent.bind("<Return>", _focus_out)


class AutoScale:
    """Scales every CustomTkinter widget (buttons, inputs, fonts) with the
    window, so the same UI works on a small panel PC and on a 4K monitor.
    The factor follows the window size relative to the design size and is
    applied 250 ms after resizing stops."""

    def __init__(self, root, design_w, design_h, lo=0.75, hi=2.0, on_change=None):
        self.root, self.dw, self.dh = root, design_w, design_h
        self.lo, self.hi, self.on_change = lo, hi, on_change
        self.current = 1.0
        self._job = self._zoom_job = None
        root.bind("<Configure>", self._on_configure, add="+")

    def factor(self, width=None, height=None):
        dpi = ctk.ScalingTracker.get_window_scaling(self.root)
        w = (width or self.root.winfo_width()) / dpi
        h = (height or self.root.winfo_height()) / dpi
        f = min(w / self.dw, h / self.dh)
        return round(max(self.lo, min(self.hi, f)) * 20) / 20   # 0.05 steps

    def _on_configure(self, event):
        if event.widget is not self.root:
            return
        if self._job:
            self.root.after_cancel(self._job)
        self._job = self.root.after(250, self.apply)

    def apply(self):
        self._job = None
        f = self.factor()
        if abs(f - self.current) < 0.05:
            return
        self.current = f
        zoomed = self.root.state() == "zoomed"
        # customtkinter re-applies geometry, minsize and maxsize to the window on every
        # scaling change. On a maximized window that can drop it to a normal window left at
        # the maximized position, with its title bar and left edge off screen.
        ctk.set_widget_scaling(f)
        if zoomed:
            def keep_zoomed():
                try:
                    if self.root.state() != "zoomed":
                        self.root.state("zoomed")
                except tk.TclError:
                    pass
            # customtkinter restores min/max size 1000 ms after a scaling change
            if self._zoom_job:
                self.root.after_cancel(self._zoom_job)
            self._zoom_job = self.root.after(1100, keep_zoomed)
        if self.on_change:
            self.on_change(f)
