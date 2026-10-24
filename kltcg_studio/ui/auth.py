"""Supervisor lock and password prompt."""

import customtkinter as ctk
import secrets
from .. import config
from .theme import BAD, FIELD, MUTED, PANEL, R_SM, TEXT, UI_FONT, ghost, icon, pill
from .widgets import Entry


class AuthMixin:
    """Supervisor lock and password prompt."""

    # ==================================================================
    #  Supervisor lock
    # ==================================================================
    def _toggle_lock(self):
        if self.unlocked:
            self.unlocked = False
            self._refresh_lock_ui()
            if self.nav_buttons.get(self._current_page, {}).get("locked"):
                self.show_page("Dashboard")
        else:
            self._prompt_password()

    def _refresh_lock_ui(self):
        show = self.sidebar_open and self._rail_width >= 200
        if self.unlocked:
            self.lock_btn.configure(image=icon("unlock", 34, bubble="#16A34A"),
                                    text="  Unlocked" if show else "",
                                    anchor="w" if show else "center")
        else:
            self.lock_btn.configure(image=icon("lock", 34, bubble="#6B7280"),
                                    text="  Locked" if show else "",
                                    anchor="w" if show else "center")

    def _prompt_password(self):
        dlg = ctk.CTkToplevel(self.root)
        dlg.title("Supervisor access")
        dlg.geometry("360x210")
        dlg.resizable(False, False)
        dlg.configure(fg_color=PANEL)
        dlg.transient(self.root)
        dlg.after(120, dlg.grab_set)

        frm = ctk.CTkFrame(dlg, fg_color="transparent")
        frm.pack(fill="both", expand=True, padx=22, pady=20)
        ctk.CTkLabel(frm, text="Supervisor password",
                     font=ctk.CTkFont(family=UI_FONT, size=15, weight="bold"),
                     text_color=TEXT).pack(anchor="w")
        ctk.CTkLabel(frm, text="Settings and Advanced are protected.",
                     font=ctk.CTkFont(family=UI_FONT, size=11),
                     text_color=MUTED).pack(anchor="w", pady=(2, 12))
        ent = Entry(frm, show="\u2022", height=36, corner_radius=R_SM,
                           fg_color=FIELD, border_color=FIELD)
        ent.pack(fill="x")
        ent.after(200, ent.focus_set)
        err = ctk.CTkLabel(frm, text="", font=ctk.CTkFont(family=UI_FONT, size=11),
                           text_color=BAD)
        err.pack(anchor="w", pady=(6, 0))

        result = {"ok": False}

        def attempt():
            if self._check_password(ent.get()):
                result["ok"] = True
                self.unlocked = True
                self._refresh_lock_ui()
                dlg.destroy()
            else:
                err.configure(text="Incorrect password.")
                ent.delete(0, "end")

        row = ctk.CTkFrame(frm, fg_color="transparent")
        row.pack(fill="x", pady=(14, 0))
        pill(row, text="Unlock", width=110, command=attempt).pack(side="right")
        ghost(row, text="Cancel", width=100, command=dlg.destroy).pack(side="right", padx=8)
        ent.bind("<Return>", lambda _e: attempt())
        self.root.wait_window(dlg)
        return result["ok"]

    def _check_password(self, pw):
        return config._hash_pw(pw or "", self.cfg["salt"]) == self.cfg["pw_hash"]

    def _set_password(self, new_pw):
        self.cfg["salt"] = secrets.token_hex(8)
        self.cfg["pw_hash"] = config._hash_pw(new_pw, self.cfg["salt"])
        return config.save_config(self.cfg)
