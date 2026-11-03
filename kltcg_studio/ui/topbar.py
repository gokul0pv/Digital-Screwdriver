"""Top bar: brand, clock, connection status and the theme switch."""

import customtkinter as ctk
from .theme import ACCENT, ACCENT_FILL, ACCENT_SOFT, BAD, BAD_SOFT, CARD, F, FAINT, GOOD, GOOD_SOFT, MUTED, PANEL, SECONDARY, TEXT, ghost, icon

# status pill colours: (pill fill, dot and text colour)
LINK_STYLES = {
    "ok": (GOOD_SOFT, GOOD),        # connected
    "busy": (ACCENT_SOFT, ACCENT),  # searching / connecting
    "bad": (BAD_SOFT, BAD),         # not found / connection lost
    "off": (CARD, MUTED),           # disconnected on purpose
}


class TopbarMixin:
    """Top bar: brand, clock, connection status and the theme switch.

    The connection is made automatically at start-up; its settings live on
    the Settings > Connection tab. The status pill always shows the link and
    opens that tab when clicked."""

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

        # theme switch, status pill and clock pinned right
        dark = ctk.get_appearance_mode() == "Dark"
        self.theme_btn = ghost(top, text="☀" if dark else "☾", width=42,
                               height=42, corner_radius=21, font=F(18),
                               command=self._toggle_theme)
        self.theme_btn.pack(side="right", padx=(8, 24))
        self.status_pill = ctk.CTkFrame(top, fg_color=CARD, corner_radius=21,
                                        height=42, cursor="hand2")
        self.status_pill.pack(side="right", padx=(8, 0))
        self.dot = ctk.CTkLabel(self.status_pill, text="●", font=F(12),
                                text_color=FAINT, cursor="hand2")
        self.dot.pack(side="left", padx=(16, 6), pady=8)
        self.conn_lbl = ctk.CTkLabel(self.status_pill, text="Disconnected",
                                     font=F(12, "semibold"), text_color=MUTED,
                                     cursor="hand2")
        self.conn_lbl.pack(side="left", padx=(0, 18))
        for w in (self.status_pill, self.dot, self.conn_lbl):
            w.bind("<Button-1>", lambda _e: self._open_connection_settings())
        self.clock_lbl = ctk.CTkLabel(top, text="", font=F(12), text_color=FAINT)
        self.clock_lbl.pack(side="right", padx=(0, 6))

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
        if mode == "narrow":
            self.brand.pack_forget()
        elif not self.brand.winfo_ismapped():
            self.brand.pack(side="left", padx=(0, 18), after=self.badge)

    def _set_link_status(self, state, text):
        """state: ok | busy | bad | off (see LINK_STYLES)."""
        fill, ink = LINK_STYLES[state]
        self.status_pill.configure(fg_color=fill)
        self.dot.configure(text_color=ink)
        self.conn_lbl.configure(text=text, text_color=ink)

    def _open_connection_settings(self):
        self.show_page("Settings")
        if self._current_page == "Settings":
            self.set_tabs.set("Connection")
