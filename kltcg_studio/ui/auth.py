"""Sign-in: operator and engineer, each with their own password."""

import customtkinter as ctk
import secrets
from .. import config
from .theme import BAD, FIELD, MUTED, PANEL, R_SM, SECONDARY, SECONDARY_H, SELECTED, TEXT, UI_FONT, F, ghost, icon, pill
from .widgets import Entry

ROLES = {"Operator": "operator", "Engineer": "engineer"}
# config keys of each role's salt and password hash
_PW_KEYS = {"operator": ("op_salt", "op_hash"), "engineer": ("salt", "pw_hash")}


class AuthMixin:
    """Sign-in: operator and engineer, each with their own password.

    Operator: Dashboard, Data Log and Torque Setup (set / HI / LO torque,
    torque unit, RPM). Engineer: everything, including Settings and Advanced.
    """

    @property
    def unlocked(self):
        """Engineer access (kept as a flag for the tests and older code)."""
        return self.role == "engineer"

    @unlocked.setter
    def unlocked(self, value):
        self.role = "engineer" if value else None

    def _has_access(self, need):
        if need is None:
            return True
        if need == "operator":
            return self.role in ("operator", "engineer")
        return self.role == need

    # ==================================================================
    #  Sign in / out
    # ==================================================================
    def _toggle_lock(self):
        if self.role:
            self.role = None
            self._refresh_lock_ui()
            if self.nav_buttons.get(self._current_page, {}).get("access"):
                self.show_page("Dashboard")
        else:
            self._prompt_password()

    def _refresh_lock_ui(self):
        show = self.sidebar_open and self._rail_width >= 200
        if self.role == "engineer":
            img, text = icon("unlock", 34, bubble="#16A34A"), "Engineer"
        elif self.role == "operator":
            img, text = icon("unlock", 34, bubble="#2563EB"), "Operator"
        else:
            img, text = icon("lock", 34, bubble="#6B7280"), "Sign in"
        self.lock_btn.configure(image=img, text=f"  {text}" if show else "",
                                anchor="w" if show else "center")

    def _prompt_password(self, need=None):
        """Ask who is signing in and their password. `need` is the role the
        page asks for; an operator cannot open an engineer page."""
        dlg = ctk.CTkToplevel(self.root)
        dlg.title("Sign in")
        dlg.geometry("380x270")
        dlg.resizable(False, False)
        dlg.configure(fg_color=PANEL)
        dlg.transient(self.root)
        dlg.after(120, dlg.grab_set)

        frm = ctk.CTkFrame(dlg, fg_color="transparent")
        frm.pack(fill="both", expand=True, padx=22, pady=20)
        ctk.CTkLabel(frm, text="Sign in",
                     font=ctk.CTkFont(family=UI_FONT, size=15, weight="bold"),
                     text_color=TEXT).pack(anchor="w")
        hint = ("Settings and Advanced need an engineer." if need == "engineer"
                else "Operators can change torque, unit and RPM.")
        ctk.CTkLabel(frm, text=hint, font=ctk.CTkFont(family=UI_FONT, size=11),
                     text_color=MUTED).pack(anchor="w", pady=(2, 12))
        role_var = ctk.StringVar(value="Engineer" if need == "engineer" else "Operator")
        ctk.CTkSegmentedButton(
            frm, values=list(ROLES), variable=role_var, font=F(13, "semibold"),
            fg_color=SECONDARY, selected_color=SELECTED,
            selected_hover_color=SELECTED, unselected_color=SECONDARY,
            unselected_hover_color=SECONDARY_H, text_color=TEXT
        ).pack(fill="x", pady=(0, 10))
        ent = Entry(frm, show="•", height=36, corner_radius=R_SM,
                    fg_color=FIELD, border_color=FIELD, placeholder_text="password")
        ent.pack(fill="x")
        ent.after(200, ent.focus_set)
        err = ctk.CTkLabel(frm, text="", font=ctk.CTkFont(family=UI_FONT, size=11),
                           text_color=BAD)
        err.pack(anchor="w", pady=(6, 0))

        result = {"ok": False}

        def attempt():
            role = ROLES[role_var.get()]
            if not self._check_password(ent.get(), role):
                err.configure(text="Incorrect password.")
                ent.delete(0, "end")
                return
            self.role = role
            self._refresh_lock_ui()
            if not self._has_access(need):
                err.configure(text="Signed in, but this page needs an engineer.")
                ent.delete(0, "end")
                return
            result["ok"] = True
            dlg.destroy()

        row = ctk.CTkFrame(frm, fg_color="transparent")
        row.pack(fill="x", pady=(14, 0))
        pill(row, text="Sign in", width=110, command=attempt).pack(side="right")
        ghost(row, text="Cancel", width=100, command=dlg.destroy).pack(side="right", padx=8)
        ent.bind("<Return>", lambda _e: attempt())
        self.root.wait_window(dlg)
        return result["ok"]

    def _check_password(self, pw, role="engineer"):
        salt, key = _PW_KEYS[role]
        return config._hash_pw(pw or "", self.cfg[salt]) == self.cfg[key]

    def _set_password(self, new_pw, role="engineer"):
        salt, key = _PW_KEYS[role]
        self.cfg[salt] = secrets.token_hex(8)
        self.cfg[key] = config._hash_pw(new_pw, self.cfg[salt])
        return config.save_config(self.cfg)
