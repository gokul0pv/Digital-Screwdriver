"""Colours, fonts, icons and small widget-style helpers."""

import customtkinter as ctk
import tkinter as tk
import os
import math


# ---------------------------------------------------------------------------
# Theme - Samsung One UI-inspired: vivid accents, big rounded cards and
# plenty of air. Every colour is a (light, dark) pair, so the whole app
# follows the Light / Dark switch. CustomTkinter widgets take the pairs
# directly; canvas / table / text-tag colours go through col().
# ---------------------------------------------------------------------------
BG = ("#F2F4F8", "#0B0C10")           # app canvas
SIDEBAR = BG                          # navigation sidebar blends into canvas
SIDEBAR_SEL = ("#E3ECFF", "#1A2440")  # selected nav item
PANEL = BG                            # header blends into canvas
CARD = ("#FFFFFF", "#16181E")
CARD_ALT = ("#F3F5FA", "#20232B")     # inset areas
FIELD = ("#EEF1F7", "#242730")        # input fields
BORDER = ("#E4E7EF", "#2A2D36")       # hairline separators
TEXT = ("#111318", "#F2F3F7")
MUTED = ("#525866", "#A6ABB8")
FAINT = ("#636A79", "#8F95A5")     # still >= 4.5:1 on every surface

ACCENT = ("#1F5FD9", "#7FA6FF")       # blue for text, icons and marks
ACCENT_FILL = ("#2563EB", "#3366E0")  # blue button fill (white text)
ACCENT_H = ("#1D4FC4", "#2A57C8")
ACCENT_SOFT = ("#E6EEFF", "#1B2846")
GOOD = ("#0A7139", "#4ADE80")         # text-safe green
GOOD_H = ("#0B6E37", "#3CC46E")
GOOD_MARK = "#22C55E"                 # marks / dots
GOOD_SOFT = ("#E3F7EA", "#0F2A1C")
BAD = ("#C21F2E", "#FF7A80")
BAD_FILL = ("#D42A37", "#C8232F")     # red button fill (white text)
BAD_H = ("#B01D29", "#A91D28")
BAD_MARK = "#F43F5E"
BAD_SOFT = ("#FDE7EA", "#34151B")
WARN = ("#B23C08", "#FDA65F")
WARN_FILL = ("#C2410C", "#C2410C")    # orange button fill (white text)
WARN_H = ("#A3360A", "#A3360A")
WARN_MARK = "#F59E0B"
WARN_SOFT = ("#FFF1E3", "#33230F")
PURPLE = ("#6D28D9", "#B49CFC")
PURPLE_SOFT = ("#F0EAFF", "#241A40")
TEAL = ("#0A7268", "#2DD4BF")
TEAL_SOFT = ("#E0F6F3", "#0E2B28")
PINK = ("#B81D63", "#F472B6")
PINK_SOFT = ("#FDE8F2", "#35172A")
ORANGE = ("#B53F0A", "#FDA65F")
ORANGE_SOFT = ("#FFEDE2", "#33200F")
SECONDARY = ("#E8EBF2", "#272A33")    # secondary button fill
SECONDARY_H = ("#DCE0E9", "#323642")
SELECTED = ("#FFFFFF", "#33384A")     # selected segment

# solid "result" colours: bold fills with white text, same in both themes
OK_FILL = "#15803D"
OKALL_FILL = "#0F766E"
NG_FILL = "#DC2626"
REV_FILL = "#F59E0B"

# aliases used by tiles / tints
TINT_BLUE, TINT_GREEN, TINT_RED = ACCENT_SOFT, GOOD_SOFT, BAD_SOFT
TINT_YELLOW, TINT_PURPLE, TINT_TEAL = WARN_SOFT, PURPLE_SOFT, TEAL_SOFT
TINT_ORANGE, TINT_PINK = ORANGE_SOFT, PINK_SOFT
WARN_TEXT = "#FFFFFF"
# icon bubbles (white glyph inside): deep enough for >= 3:1 in both themes
BUBBLE_BLUE, BUBBLE_TEAL = "#2563EB", "#0F766E"
BUBBLE_ORANGE, BUBBLE_PURPLE = "#EA580C", "#7C3AED"
BUBBLE_PINK = "#BE185D"


def col(c):
    """Resolve a (light, dark) colour pair for plain Tk / ttk widgets."""
    if isinstance(c, (tuple, list)):
        return c[1] if ctk.get_appearance_mode() == "Dark" else c[0]
    return c

# Fonts are chosen at start-up by setup_fonts(): Windows 11's Segoe UI
# Variable when it is installed, otherwise Windows 10's Segoe UI. Both come
# with Windows, so nothing is bundled.
UI_FONTS = ("Segoe UI Variable Display", "Segoe UI Variable Text", "Segoe UI",
            "Helvetica Neue", "Arial")
UI_FONT = "Segoe UI"
SEMI_FONT = ("Segoe UI Semibold", "normal")    # family, weight for semibold
MONO = "Consolas" if os.name == "nt" else "DejaVu Sans Mono"

R_LG, R_MD, R_SM = 24, 16, 12  # One UI-style generous rounding


def setup_fonts(root):
    """Pick the UI font once a Tk root exists and make it the default."""
    global UI_FONT, SEMI_FONT, MONO
    from tkinter import font as tkfont
    fams = set(tkfont.families(root))
    UI_FONT = next((f for f in UI_FONTS if f in fams), "TkDefaultFont")
    # Windows lists the semibold face as its own family; long names are cut
    # at 31 characters ("Segoe UI Variable Display Semib")
    semi = next((f for f in sorted(fams)
                 if f.startswith(UI_FONT + " Semib")), None)
    SEMI_FONT = (semi, "normal") if semi else (UI_FONT, "bold")
    MONO = next((f for f in ("Cascadia Mono", "Consolas", "Courier New")
                 if f in fams), "TkFixedFont")
    ctk.ThemeManager.theme["CTkFont"]["family"] = UI_FONT


def F(size=13, weight="normal"):
    """UI font: weight is 'normal', 'semibold' or 'bold'."""
    if weight == "semibold":
        return ctk.CTkFont(family=SEMI_FONT[0], size=size, weight=SEMI_FONT[1])
    return ctk.CTkFont(family=UI_FONT, size=size, weight=weight)


def pill(master, **kw):
    d = dict(corner_radius=20, height=40, font=F(13, "semibold"),
             fg_color=ACCENT_FILL, hover_color=ACCENT_H, text_color="#FFFFFF")
    d.update(kw)
    return ctk.CTkButton(master, **d)


def ghost(master, **kw):
    """Secondary button: soft tinted fill, dark text."""
    d = dict(fg_color=SECONDARY, hover_color=SECONDARY_H, text_color=TEXT,
             border_width=0)
    d.update(kw)
    return pill(master, **d)


def danger(master, **kw):
    d = dict(fg_color=BAD_FILL, hover_color=BAD_H)
    d.update(kw)
    return pill(master, **d)


def warn_button(master, **kw):
    """Orange 'this writes to hardware' button."""
    d = dict(fg_color=WARN_FILL, hover_color=WARN_H, text_color=WARN_TEXT)
    d.update(kw)
    return pill(master, **d)


# Scanning without Enter: a scanner types a whole code in a few tens of ms.
SCAN_IDLE_MS = 350    # no key for this long = the scan is complete
SCAN_GAP_S = 0.8      # a pause this long before a key = a new scan starts
SCAN_HAND_S = 2.5     # a too-short code gets this long to be finished by hand

FIELD_H = 38          # every input is exactly this tall
SECTION_GAP = 20      # vertical rhythm between cards


def h1(master, text, **kw):
    return ctk.CTkLabel(master, text=text, font=F(19, "semibold"),
                        text_color=TEXT, **kw)


def h2(master, text, **kw):
    return ctk.CTkLabel(master, text=text, font=F(16, "semibold"),
                        text_color=TEXT, **kw)


def caption(master, text, **kw):
    return ctk.CTkLabel(master, text=text, font=F(12), text_color=MUTED, **kw)


def field_label(master, text, **kw):
    return ctk.CTkLabel(master, text=text.upper(), font=F(10, "semibold"),
                        text_color=FAINT, **kw)


def card(master, **kw):
    """A big rounded surface, no outline (One UI style). Cards sit on the
    page background; saying so explicitly keeps the rounded corners right in
    both themes (inside scroll areas CustomTkinter cannot work it out)."""
    d = dict(corner_radius=R_LG, fg_color=CARD, border_width=0, border_color=BORDER,
             bg_color=BG)
    d.update(kw)
    return ctk.CTkFrame(master, **d)


def chip(master, text, fg, bg, size=10):
    """Small rounded status/label chip."""
    f = ctk.CTkFrame(master, fg_color=bg, corner_radius=9, height=20)
    f.pack_propagate(False)
    ctk.CTkLabel(f, text=text, text_color=fg, font=F(size, "semibold")
                 ).pack(padx=9, pady=1)
    return f


_ICONS = {}


def _draw_glyph(d, name, box, fg, sw):
    """Draw one line icon into box=(x0, y0, x1, y1) with stroke width sw."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    clear = (0, 0, 0, 0)
    if name == "dashboard":                       # 2 x 2 rounded tiles
        g = w * 0.42
        for ox in (x0, x1 - g):
            for oy in (y0, y1 - g):
                d.rounded_rectangle([ox, oy, ox + g, oy + g], radius=g * 0.3, fill=fg)
    elif name == "datalog":                       # list: dots + lines
        for i in range(3):
            y = y0 + h * (0.15 + 0.35 * i)
            r = sw * 0.75
            d.ellipse([x0, y - r, x0 + 2 * r, y + r], fill=fg)
            d.line([x0 + w * 0.3, y, x1, y], fill=fg, width=sw)
    elif name == "settings":                      # sliders
        for i, knob in enumerate((0.28, 0.72, 0.45)):
            y = y0 + h * (0.08 + 0.42 * i)
            d.line([x0, y, x1, y], fill=fg, width=max(1, sw * 2 // 3))
            kx, r = x0 + w * knob, sw * 1.15
            d.ellipse([kx - r, y - r, kx + r, y + r], fill=fg)
    elif name == "advanced":                      # terminal  >_
        d.line([x0 + w * 0.05, y0 + h * 0.15, x0 + w * 0.45, cy - h * 0.05,
                x0 + w * 0.05, y1 - h * 0.25], fill=fg, width=sw, joint="curve")
        d.line([x0 + w * 0.55, y1 - h * 0.12, x1, y1 - h * 0.12], fill=fg, width=sw)
    elif name in ("lock", "unlock"):              # padlock
        bw = w * 0.8
        bx0 = cx - bw / 2
        d.rounded_rectangle([bx0, cy - h * 0.05, bx0 + bw, y1], radius=w * 0.12, fill=fg)
        sx0, sx1 = cx - w * 0.28, cx + w * 0.28
        if name == "unlock":
            sx0, sx1 = sx0 + w * 0.3, sx1 + w * 0.3
        d.arc([sx0, y0, sx1, cy + h * 0.25], 180, 360, fill=fg, width=sw)
        d.line([sx0 + sw / 2 - 1, y0 + h * 0.27, sx0 + sw / 2 - 1, cy], fill=fg, width=sw)
        if name == "lock":
            d.line([sx1 - sw / 2, y0 + h * 0.27, sx1 - sw / 2, cy], fill=fg, width=sw)
        r = sw * 0.8
        d.ellipse([cx - r, cy + h * 0.2 - r, cx + r, cy + h * 0.2 + r], fill=clear)
    elif name == "torque":                        # gauge with a needle
        d.arc([x0, y0 + h * 0.1, x1, y1 + h * 0.5], 190, 350, fill=fg, width=sw)
        d.line([cx, cy + h * 0.3, x1 - w * 0.22, y0 + h * 0.3], fill=fg, width=sw)
        r = sw * 1.1
        d.ellipse([cx - r, cy + h * 0.3 - r, cx + r, cy + h * 0.3 + r], fill=fg)
    elif name == "target":                        # set point: rings + dot
        d.ellipse([x0, y0, x1, y1], outline=fg, width=sw)
        r = w * 0.24
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=fg, width=sw)
        r = sw * 0.9
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fg)
    elif name == "rotate":                        # turning: arc + arrowhead
        r = w * 0.42
        d.arc([cx - r, cy - r, cx + r, cy + r], 30, 300, fill=fg, width=sw)
        a = math.radians(300)
        ex, ey = cx + r * math.cos(a), cy + r * math.sin(a)
        tx, ty = -math.sin(a), math.cos(a)        # clockwise tangent
        nx, ny = math.cos(a), math.sin(a)         # radial
        k = w * 0.2
        d.polygon([(ex + tx * k, ey + ty * k), (ex + nx * k, ey + ny * k),
                   (ex - nx * k, ey - ny * k)], fill=fg)
    elif name == "swap":                          # unit: two opposite arrows
        k = w * 0.2
        for y, (xa, xb) in ((y0 + h * 0.3, (x0, x1)), (y0 + h * 0.7, (x1, x0))):
            dx = 1 if xb > xa else -1
            d.line([xa, y, xb - dx * k * 0.6, y], fill=fg, width=sw)
            d.polygon([(xb, y), (xb - dx * k, y - k), (xb - dx * k, y + k)], fill=fg)
    elif name == "screw":                         # head, threaded shank, tip
        d.rounded_rectangle([x0 + w * 0.12, y0, x1 - w * 0.12, y0 + h * 0.24],
                            radius=h * 0.08, fill=fg)
        sx = w * 0.14
        d.rectangle([cx - sx, y0 + h * 0.2, cx + sx, y0 + h * 0.78], fill=fg)
        d.polygon([(cx - sx, y0 + h * 0.78), (cx + sx, y0 + h * 0.78), (cx, y1)], fill=fg)
        for f in (0.36, 0.52, 0.68):              # thread ridges
            y = y0 + h * f
            d.line([cx - w * 0.28, y + h * 0.05, cx + w * 0.28, y - h * 0.05],
                   fill=fg, width=max(1, sw * 2 // 3))
    elif name == "clock":                         # time: face + hands
        d.ellipse([x0, y0, x1, y1], outline=fg, width=sw)
        d.line([cx, cy, cx, y0 + h * 0.22], fill=fg, width=sw)
        d.line([cx, cy, cx + w * 0.22, cy + h * 0.1], fill=fg, width=sw)
        r = sw * 0.7
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fg)
    elif name == "wave":                          # thread / turns: three waves
        for f in (0.2, 0.5, 0.8):
            pts = [(x0 + w * i / 16,
                    y0 + h * f + h * 0.09 * math.sin(i / 16 * 3 * math.pi))
                   for i in range(17)]
            d.line(pts, fill=fg, width=sw, joint="curve")
    elif name == "menu":                          # hamburger
        for f in (0.2, 0.5, 0.8):
            y = y0 + h * f
            d.line([x0, y, x1, y], fill=fg, width=sw)
    elif name == "barcode":
        x = x0
        for bar in (3, 1, 2, 1, 3, 1, 1, 2, 1, 3):
            bw = w * bar / 30
            d.rectangle([x, y0, x + bw, y1], fill=fg)
            x += bw + w / 30
    elif name == "close":                         # collapse arrow  <<
        for off in (0.0, 0.4):
            d.line([x0 + w * (0.45 + off), y0 + h * 0.15, x0 + w * (0.1 + off), cy,
                    x0 + w * (0.45 + off), y1 - h * 0.15], fill=fg, width=sw,
                   joint="curve")


def icon(name, size=20, fg="#FFFFFF", bubble=None):
    """A crisp CTkImage icon. fg may be a (light, dark) pair; with `bubble`
    the icon sits white on a rounded coloured square (One UI style)."""
    # CTkImage keeps Tk photo images, which belong to one Tk window: key the
    # cache by that window so a second window never reuses dead images
    key = (id(tk._default_root), name, size, str(fg), bubble)
    if key in _ICONS:
        return _ICONS[key]
    from PIL import Image, ImageDraw

    def render(colour):
        S = size * 4
        img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        pad = S * 0.18
        if bubble:
            d.rounded_rectangle([0, 0, S - 1, S - 1], radius=S * 0.32, fill=bubble)
            pad = S * 0.27
        _draw_glyph(d, name, (pad, pad, S - pad, S - pad), colour,
                    max(2, round(S * (0.07 if bubble else 0.09))))
        return img.resize((size * 2, size * 2), Image.LANCZOS)

    light = render(fg[0] if isinstance(fg, tuple) else fg)
    dark = render(fg[1] if isinstance(fg, tuple) else fg)
    img = ctk.CTkImage(light_image=light, dark_image=dark, size=(size, size))
    _ICONS[key] = img
    return img


def menu_style():
    """Shared look for option menus / combo boxes (grey field, dark arrow)."""
    return dict(corner_radius=R_SM, fg_color=FIELD, button_color=FIELD,
                button_hover_color=SECONDARY_H, text_color=TEXT,
                dropdown_fg_color=CARD, dropdown_text_color=TEXT,
                dropdown_hover_color=ACCENT_SOFT, font=F(13), dropdown_font=F(13))
