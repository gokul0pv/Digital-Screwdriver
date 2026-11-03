"""The start-up screen shown while the app finds and connects to the controller."""

import customtkinter as ctk
from .theme import ACCENT, ACCENT_FILL, BAD, BG, F, FAINT, GOOD, MUTED, R_LG, TEXT, card, ghost


class ConnectingMixin:
    """Start-up screen: covers the window while the app looks for the
    controller and closes by itself once it is connected. The operator can
    also carry on without a controller."""

    def _show_connecting(self):
        if getattr(self, "splash", None):
            return
        self.splash = ctk.CTkFrame(self.root, fg_color=BG, corner_radius=0)
        self.splash.place(relx=0, rely=0, relwidth=1, relheight=1)
        box = card(self.splash, corner_radius=R_LG)
        box.place(relx=0.5, rely=0.45, anchor="center")
        badge = ctk.CTkFrame(box, fg_color=ACCENT_FILL, width=64, height=64,
                             corner_radius=20)
        badge.pack(pady=(36, 14))
        badge.pack_propagate(False)
        ctk.CTkLabel(badge, text="KL", text_color="#FFFFFF",
                     font=F(22, "bold")).pack(expand=True)
        ctk.CTkLabel(box, text="KL-TCG Studio", font=F(22, "semibold"),
                     text_color=TEXT).pack(padx=60)
        self.splash_title = ctk.CTkLabel(box, text="Connecting to the screwdriver…",
                                         font=F(16, "semibold"), text_color=ACCENT)
        self.splash_title.pack(pady=(18, 4), padx=60)
        self.splash_detail = ctk.CTkLabel(box, text="Looking for the controller",
                                          font=F(12), text_color=MUTED,
                                          wraplength=380, justify="center")
        self.splash_detail.pack(padx=60)
        self.splash_bar = ctk.CTkProgressBar(box, mode="indeterminate", width=320,
                                             height=6, progress_color=ACCENT_FILL)
        self.splash_bar.pack(pady=(18, 18))
        self.splash_bar.start()
        ghost(box, text="Continue without controller", width=230,
              command=self._hide_connecting).pack(pady=(0, 32))
        self.splash.lift()

    def _splash_status(self, state, title, detail=""):
        """Mirror the link status on the start-up screen, if it is up."""
        if not getattr(self, "splash", None):
            return
        colour = {"ok": GOOD, "bad": BAD, "busy": ACCENT}.get(state, FAINT)
        self.splash_title.configure(text=title, text_color=colour)
        self.splash_detail.configure(text=detail)

    def _hide_connecting(self, delay=0):
        """Close the start-up screen (after `delay` ms, so "Connected" shows)."""
        if not getattr(self, "splash", None):
            return

        def close():
            self._jobs["splash"] = None
            if getattr(self, "splash", None):
                self.splash_bar.stop()
                self.splash.destroy()
                self.splash = None
                if self._current_page == "Dashboard":
                    self._focus_scan()
        self._cancel("splash")
        if delay:
            self._jobs["splash"] = self.root.after(delay, close)
        else:
            close()
