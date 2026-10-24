"""Text contrast checker for CustomTkinter apps.

Walks every visible text widget, works out the colour actually behind it
(walking up through transparent parents) and measures the WCAG contrast
ratio for the current light/dark mode. Normal text needs 4.5:1, large or
bold-large text (>= 18 px, or >= 14 px bold) needs 3:1.
"""

from __future__ import annotations

import customtkinter as ctk

TEXT_WIDGETS = (ctk.CTkLabel, ctk.CTkButton, ctk.CTkCheckBox, ctk.CTkRadioButton,
                ctk.CTkSwitch, ctk.CTkEntry, ctk.CTkOptionMenu, ctk.CTkComboBox)


def _pick(c):
    if isinstance(c, (tuple, list)):
        return c[1] if ctk.get_appearance_mode() == "Dark" else c[0]
    return c


def _rgb(root, colour):
    r, g, b = root.winfo_rgb(colour)
    return r / 65535, g / 65535, b / 65535


def _lum(rgb):
    def ch(v):
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(root, fg, bg):
    a, b = _lum(_rgb(root, fg)), _lum(_rgb(root, bg))
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def _bg(w):
    """Colour behind widget w: its own fill or the first filled ancestor."""
    node = w
    while node is not None:
        try:
            fg = node.cget("fg_color") if hasattr(node, "cget") else None
        except Exception:
            fg = None
        if fg not in (None, "transparent", ""):
            return _pick(fg)
        try:
            bg = node.cget("bg_color")
            if bg not in (None, "transparent", ""):
                return _pick(bg)
        except Exception:
            pass
        node = node.master
    return "#FFFFFF"


def _font_size(w):
    try:
        f = w.cget("font")
        if isinstance(f, ctk.CTkFont):
            return f.cget("size"), f.cget("weight") == "bold"
        if isinstance(f, tuple):
            return int(f[1]), "bold" in f[2:]
    except Exception:
        pass
    return 13, False


def _walk(w):
    for c in w.winfo_children():
        yield c
        yield from _walk(c)


def audit(root, label=""):
    """Return [(ratio, needed, text, fg, bg, widget path)] below the target."""
    bad = []
    for w in _walk(root):
        if not isinstance(w, TEXT_WIDGETS):
            continue
        try:
            if not w.winfo_ismapped() or not w.winfo_viewable():
                continue
            if isinstance(w, ctk.CTkEntry):
                text = w.get()
                if not text:
                    continue
                fg, bg = _pick(w.cget("text_color")), _pick(w.cget("fg_color"))
            else:
                text = str(w.cget("text")).strip()
                var = getattr(w, "_textvariable", None)
                if var is not None:          # label driven by a StringVar
                    text = str(var.get()).strip()
                if not text:
                    continue
                try:
                    state = w.cget("state")
                except Exception:
                    state = "normal"
                fg = None
                if state == "disabled":
                    try:
                        fg = _pick(w.cget("text_color_disabled"))
                    except Exception:
                        fg = None
                fg = fg or _pick(w.cget("text_color"))
                own = w.cget("fg_color") if isinstance(
                    w, (ctk.CTkButton, ctk.CTkOptionMenu)) else "transparent"
                bg = _pick(own) if own not in ("transparent", None) else _bg(w.master)
            if isinstance(w, ctk.CTkLabel):
                own = w.cget("fg_color")
                if own not in ("transparent", None):
                    bg = _pick(own)
            size, bold = _font_size(w)
            need = 3.0 if size >= 18 or (bold and size >= 14) else 4.5
            r = ratio(root, fg, bg)
            if r < need:
                bad.append((round(r, 2), need, text[:40], fg, bg, str(w)))
        except Exception:
            continue
    return bad
