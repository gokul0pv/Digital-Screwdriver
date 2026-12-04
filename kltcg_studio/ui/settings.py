"""Settings page: security, device, tool/program/step, job sequence."""

import customtkinter as ctk
import tkinter as tk
from .. import config
from ..protocol.constants import CTRL_MAP, CTRL_SLOT_NAMES, CTRL_TEMPLATE, DIR_CHOICES, JS_SEQ_COUNT, TP_MAP, TP_TEMPLATE, TS_MAP, TS_TEMPLATE, TS_TORQUE_FIELDS
from ..protocol.units import decimals, from_wire
from .theme import ACCENT, ACCENT_FILL, BAD, BG, BORDER, F, FAINT, FIELD, GOOD, MONO, MUTED, ORANGE, PINK, PURPLE, R_LG, R_SM, SECONDARY, SECONDARY_H, SECTION_GAP, SELECTED, TEAL, TEXT, UI_FONT, WARN, caption, card, field_label, ghost, h1, pill, warn_button
from .widgets import Entry, FormRow


class SettingsMixin:
    """Settings page: security, device, tool/program/step, job sequence."""

    # ---- shared section header helper --------------------------------
    def _section(self, parent, title, subtitle=None, accent=ACCENT):
        c = card(parent)
        c.pack(fill="x", pady=(0, SECTION_GAP))
        head = ctk.CTkFrame(c, fg_color="transparent")
        head.pack(fill="x", padx=22, pady=(20, 4))
        h1(head, title).pack(anchor="w")
        if subtitle:
            caption(head, subtitle).pack(anchor="w")
        ctk.CTkFrame(c, fg_color=BORDER, height=1).pack(fill="x", padx=22, pady=(12, 0))
        body = ctk.CTkFrame(c, fg_color="transparent")
        body.pack(fill="x", padx=22, pady=(16, 22))
        return c, body

    def _grid_rows(self, body, rows, cols=4, specs=None, on_change=None):
        grid = ctk.CTkFrame(body, fg_color="transparent")
        grid.pack(fill="x")
        for c in range(cols):
            grid.grid_columnconfigure(c, weight=1)
        out = {}
        for i, (label, default, kind, choices) in enumerate(rows):
            rr, cc = divmod(i, cols)
            if kind == "choice":
                inv = {vv: kk for kk, vv in choices.items()}
                var = tk.StringVar(value=inv.get(default, list(choices)[0]))
            else:
                var = tk.StringVar(value=default)
            sp = (specs or {}).get(label, (None, None, None))
            FormRow(grid, label, var, kind, choices, spec=sp[0], lo=sp[1], hi=sp[2],
                    on_change=on_change).grid(
                row=rr, column=cc, sticky="ew", padx=(0 if cc == 0 else 9, 9), pady=9)
            out[label] = var
        return out

    def _build_settings(self, parent):
        """Tabbed, not one endless scroll."""
        self.set_tabs = ctk.CTkTabview(
            parent, corner_radius=R_LG, fg_color=BG,
            # Apple segmented control: grey track, white selected segment
            segmented_button_fg_color=SECONDARY,
            segmented_button_selected_color=SELECTED,
            segmented_button_selected_hover_color=SELECTED,
            segmented_button_unselected_color=SECONDARY,
            segmented_button_unselected_hover_color=SECONDARY_H,
            text_color=TEXT, border_width=0)
        self.set_tabs._segmented_button.configure(font=F(13, "semibold"), height=34)
        self.set_tabs.pack(fill="both", expand=True)
        for t in ("Connection", "Device", "Tightening Step", "Program", "Job Sequence",
                  "Security"):
            self.set_tabs.add(t)
        self.set_tabs.set("Device")
        conn = ctk.CTkScrollableFrame(self.set_tabs.tab("Connection"),
                                      fg_color="transparent")
        conn.pack(fill="both", expand=True)
        self._build_connection_tab(conn)

        dev = ctk.CTkScrollableFrame(self.set_tabs.tab("Device"), fg_color="transparent")
        dev.pack(fill="both", expand=True)
        step = ctk.CTkScrollableFrame(self.set_tabs.tab("Tightening Step"),
                                       fg_color="transparent")
        step.pack(fill="both", expand=True)
        prog = ctk.CTkScrollableFrame(self.set_tabs.tab("Program"), fg_color="transparent")
        prog.pack(fill="both", expand=True)
        job = ctk.CTkScrollableFrame(self.set_tabs.tab("Job Sequence"),
                                      fg_color="transparent")
        job.pack(fill="both", expand=True)
        sec = ctk.CTkScrollableFrame(self.set_tabs.tab("Security"), fg_color="transparent")
        sec.pack(fill="both", expand=True)

        self._build_device_tab(dev)
        self.ts_ui = self._param_section(
            step, "Tightening Step", "Read {CMD124} \u00b7 Write {CMD121}",
            TS_MAP, TS_TEMPLATE, "CMD121", "1", index_label="Step index",
            accent=ORANGE)
        self.ts_unit_note = caption(step, "")
        self.ts_unit_note.pack(anchor="w", padx=4, pady=(0, 6))
        caption(step,
                "Direction here is the TIGHTENING rotation. The reverse button is "
                "configured on the Job Sequence tab \u2014 setting this to CCW makes the "
                "tool drive backwards on the trigger."
                ).pack(anchor="w", padx=4, pady=(0, 12))
        self.tp_ui = self._param_section(
            prog, "Tightening Program", "Read {CMD124} \u00b7 Write {CMD122}",
            TP_MAP, TP_TEMPLATE, "CMD122", "2", index_label="Program index",
            accent=PINK)
        self._build_js_section(job)
        self._build_security_tab(sec)

    def _build_security_tab(self, scroll):
        # ---- security & scanning rules ------------------------------
        _, body = self._section(
            scroll, "Scanning Rules & Security",
            "Barcode format and the passwords are protected here",
            accent=BAD)
        grid = ctk.CTkFrame(body, fg_color="transparent")
        grid.pack(fill="x")
        for c in range(4):
            grid.grid_columnconfigure(c, weight=1)
        self.bl_var = tk.StringVar(value=str(self.cfg.get("barcode_len", "11")))
        self.bp_var = tk.StringVar(value=str(self.cfg.get("barcode_prefix", "FIC")))
        self.xml_dir_var = tk.StringVar(value=self.cfg.get("xml_dir", ""))
        FormRow(grid, "Required length (0 = any)", self.bl_var).grid(
            row=0, column=0, sticky="ew", padx=(0, 6), pady=6)
        FormRow(grid, "Required prefix (blank = any)", self.bp_var).grid(
            row=0, column=1, sticky="ew", padx=6, pady=6)
        chks = ctk.CTkFrame(grid, fg_color="transparent")
        chks.grid(row=0, column=2, columnspan=2, sticky="w", padx=6)
        self.b_enforce = tk.BooleanVar(value=self.cfg.get("barcode_enforce", True))
        self.b_upper = tk.BooleanVar(value=self.cfg.get("barcode_upper", True))
        self.x_enabled = tk.BooleanVar(value=self.cfg.get("xml_enabled", True))
        self.x_unassigned = tk.BooleanVar(value=self.cfg.get("xml_unassigned", True))
        self.x_hide_ng = tk.BooleanVar(value=self.cfg.get("xml_hide_ng", False))
        for txt, var in (("Enforce barcode format", self.b_enforce),
                         ("Force UPPERCASE", self.b_upper),
                         ("Write XML files", self.x_enabled),
                         ("Capture records with no barcode", self.x_unassigned),
                         ("Hide NG in saved XML and CSV (Excel) files", self.x_hide_ng)):
            ctk.CTkCheckBox(chks, text=txt, variable=var, fg_color=ACCENT_FILL,
                             border_color=BORDER, text_color=TEXT).pack(anchor="w", pady=2)

        ctk.CTkLabel(body, text="XML FOLDER",
                     font=ctk.CTkFont(family=UI_FONT, size=10, weight="bold"),
                     text_color=MUTED).pack(anchor="w", pady=(14, 4))
        prow = ctk.CTkFrame(body, fg_color="transparent")
        prow.pack(fill="x")
        Entry(prow, textvariable=self.xml_dir_var, corner_radius=R_SM, height=36,
                     fg_color=FIELD, border_color=FIELD
                     ).pack(side="left", fill="x", expand=True)
        ghost(prow, text="Browse", width=110,
              command=self._browse_xml).pack(side="left", padx=(8, 0))

        ctk.CTkFrame(body, fg_color=BORDER, height=1).pack(fill="x", pady=16)

        ctk.CTkLabel(body, text="CHANGE ENGINEER PASSWORD",
                     font=ctk.CTkFont(family=UI_FONT, size=10, weight="bold"),
                     text_color=MUTED).pack(anchor="w")
        pwrow = ctk.CTkFrame(body, fg_color="transparent")
        pwrow.pack(fill="x", pady=(6, 0))
        self.pw_old = Entry(pwrow, show="\u2022", width=190, height=36,
                                    corner_radius=R_SM, fg_color=FIELD,
                                    border_color=BORDER, placeholder_text="current")
        self.pw_old.pack(side="left", padx=(0, 8))
        self.pw_new = Entry(pwrow, show="\u2022", width=190, height=36,
                                    corner_radius=R_SM, fg_color=FIELD,
                                    border_color=BORDER, placeholder_text="new")
        self.pw_new.pack(side="left", padx=(0, 8))
        self.pw_new2 = Entry(pwrow, show="\u2022", width=190, height=36,
                                     corner_radius=R_SM, fg_color=FIELD,
                                     border_color=BORDER, placeholder_text="confirm new")
        self.pw_new2.pack(side="left", padx=(0, 8))
        pill(pwrow, text="Change", width=110,
             command=self._change_password).pack(side="left")
        self.pw_note = ctk.CTkLabel(body, text="", justify="left",
                                     font=ctk.CTkFont(family=UI_FONT, size=11),
                                     text_color=MUTED)
        self.pw_note.pack(anchor="w", pady=(8, 0))

        ctk.CTkLabel(body, text="SET OPERATOR PASSWORD",
                     font=ctk.CTkFont(family=UI_FONT, size=10, weight="bold"),
                     text_color=MUTED).pack(anchor="w", pady=(14, 0))
        oprow = ctk.CTkFrame(body, fg_color="transparent")
        oprow.pack(fill="x", pady=(6, 0))
        self.op_pw_new = Entry(oprow, show="\u2022", width=190, height=36,
                               corner_radius=R_SM, fg_color=FIELD,
                               border_color=BORDER, placeholder_text="new")
        self.op_pw_new.pack(side="left", padx=(0, 8))
        self.op_pw_new2 = Entry(oprow, show="\u2022", width=190, height=36,
                                corner_radius=R_SM, fg_color=FIELD,
                                border_color=BORDER, placeholder_text="confirm new")
        self.op_pw_new2.pack(side="left", padx=(0, 8))
        pill(oprow, text="Set", width=110,
             command=self._set_operator_password).pack(side="left")
        self.op_pw_note = ctk.CTkLabel(body, text="", justify="left",
                                       font=ctk.CTkFont(family=UI_FONT, size=11),
                                       text_color=MUTED)
        self.op_pw_note.pack(anchor="w", pady=(8, 0))

        srow = ctk.CTkFrame(body, fg_color="transparent")
        srow.pack(fill="x", pady=(14, 0))
        pill(srow, text="Save these settings", width=190,
             command=self._save_prefs).pack(side="left")
        self.pref_note = ctk.CTkLabel(srow, text="",
                                       font=ctk.CTkFont(family=UI_FONT, size=11),
                                       text_color=MUTED)
        self.pref_note.pack(side="left", padx=12)

    def _build_device_tab(self, scroll):
        # ---- device info (read-only, live) --------------------------
        _, body = self._section(scroll, "Device Info",
                                 "Reported live by the controller — nothing to configure here",
                                 accent=TEAL)
        info_rows = ["Device Time", "Device SN", "Tool SN", "Device ID",
                     "Device Type", "Operation Mode", "Tool Connected", "Tool Enabled",
                     "Firmware", "Tool Firmware", "Tool Stop Status", "Screw Count",
                     "Job", "Sequence", "Program Unit", "Torque Unit"]
        grid = ctk.CTkFrame(body, fg_color="transparent")
        grid.pack(fill="x")
        for c in range(4):
            grid.grid_columnconfigure(c, weight=1)
        self.ctrl_vals = {}
        for i, name in enumerate(info_rows):
            rr, cc = divmod(i, 4)
            cell = ctk.CTkFrame(grid, fg_color="transparent")
            cell.grid(row=rr, column=cc, sticky="ew", padx=(0 if cc == 0 else 9, 9), pady=9)
            field_label(cell, name).pack(anchor="w")
            v = tk.StringVar(value="--")
            ctk.CTkLabel(cell, textvariable=v,
                         font=ctk.CTkFont(family=UI_FONT, size=14, weight="bold"),
                         text_color=TEXT).pack(anchor="w")
            self.ctrl_vals[name] = v
        caption(body,
                "Operation Mode, Tool Enabled and firmware versions are only carried in "
                "{REQ100}; they populate once the controller leaves its DATA100 repeat "
                "loop, or immediately after Read Tool Limits.",
                wraplength=820, justify="left").pack(anchor="w", pady=(12, 0))

        # ---- controller settings -------------------------------------
        _, body = self._section(scroll, "Controller Settings",
                                 "Read {CMD108} · Write {CMD103}", accent=ACCENT)
        self.ctrl_w = self._grid_rows(
            body, [(l, CTRL_TEMPLATE[i], k, c)
                   for l, i, k, c, _s, _lo, _hi in CTRL_MAP], cols=4,
            specs={l: (sp, lo, hi) for l, _i, _k, _c, sp, lo, hi in CTRL_MAP})
        self.ctrl_template = list(CTRL_TEMPLATE)

        ctk.CTkFrame(body, fg_color=BORDER, height=1).pack(fill="x", pady=(14, 12))
        ctk.CTkLabel(body, text="RAW {CMD103} FIELDS",
                     font=ctk.CTkFont(family=UI_FONT, size=10, weight="bold"),
                     text_color=MUTED).pack(anchor="w")
        caption(body,
                "Every slot is identified. Read first so each slot holds the "
                "controller's own value; the named fields above overlay these on "
                "Write. Keep Output = RS232 (2) while connected by cable."
                ).pack(anchor="w", pady=(2, 8))
        rawgrid = ctk.CTkFrame(body, fg_color="transparent")
        rawgrid.pack(fill="x")
        for c in range(8):
            rawgrid.grid_columnconfigure(c, weight=1)
        self.ctrl_raw = []
        for i in range(16):
            r, c = divmod(i, 8)
            cell = ctk.CTkFrame(rawgrid, fg_color="transparent")
            cell.grid(row=r, column=c, sticky="ew", padx=3, pady=4)
            known = CTRL_SLOT_NAMES.get(i)
            ctk.CTkLabel(cell, text=f"{i}" + (f"\u00b7{known}" if known else ""),
                         font=ctk.CTkFont(family=UI_FONT, size=9),
                         text_color=ACCENT if known else FAINT).pack(anchor="w")
            v = tk.StringVar(value=CTRL_TEMPLATE[i])
            Entry(cell, textvariable=v, height=30, corner_radius=R_SM,
                         fg_color=FIELD, border_color=FIELD,
                         font=ctk.CTkFont(family=MONO, size=11)).pack(fill="x")
            self.ctrl_raw.append(v)

        btnrow = ctk.CTkFrame(body, fg_color="transparent")
        btnrow.pack(fill="x", pady=(14, 0))
        pill(btnrow, text="Read from controller", width=190,
             command=lambda: self._send_simple("CMD108", ["1", "1"], tc=False)).pack(side="left")
        warn_button(btnrow, text="Write to controller", width=190,
                    command=self._write_ctrl).pack(side="left", padx=8)
        self.ctrl_note = caption(body, "")
        self.ctrl_note.pack(anchor="w", pady=(8, 0))

        # ---- tool capability -------------------------------------------
        _, body = self._section(scroll, "Tool Capability",
                                 "Read {CMD116} — the safe RPM/torque range this tool reports",
                                 accent=GOOD)
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.pack(fill="x")
        pill(row, text="Read Tool Limits", width=180,
             command=lambda: self._send_simple("CMD116", ["1", "1"], tc=False)).pack(side="left")
        self.lim_lbl = caption(row, "unknown — press Read Tool Limits")
        self.lim_lbl.pack(side="left", padx=16)

    def _param_section(self, parent, title, subtitle, fmap, template, wcmd, rtype,
                       index_label, accent=ACCENT):
        c, body = self._section(parent, title, subtitle, accent=accent)
        idx_row = ctk.CTkFrame(body, fg_color="transparent")
        idx_row.pack(fill="x", pady=(0, 10))
        field_label(idx_row, index_label).pack(side="left", padx=(0, 8))
        idx_var = tk.StringVar(value="1")
        Entry(idx_row, textvariable=idx_var, width=70, height=32,
                     corner_radius=R_SM, fg_color=FIELD, border_color=FIELD
                     ).pack(side="left")

        specs = {l: (sp, lo, hi) for l, _i, _k, _c, sp, lo, hi in fmap}
        if rtype == "1":
            # torque is shown in the controller's unit; its limits are kgf.cm
            for l in TS_TORQUE_FIELDS:
                _sp, lo, hi = specs[l]
                specs[l] = (lambda: decimals(self.shown_unit),
                            lambda lo=lo: from_wire(lo, self.shown_unit),
                            lambda hi=hi: from_wire(hi, self.shown_unit))
        fields = self._grid_rows(
            body, [(l, template[i] if i < len(template) else "0", k, ch)
                   for l, i, k, ch, _s, _lo, _hi in fmap],
            cols=4, specs=specs)

        ui = dict(vars=fields, map=fmap, template=list(template), wcmd=wcmd,
                  rtype=rtype, idx=idx_var, title=title, readback=None,
                  read_safe=(1, 13) if rtype == "1" else (1, 12))

        btnrow = ctk.CTkFrame(body, fg_color="transparent")
        btnrow.pack(fill="x", pady=(10, 0))
        pill(btnrow, text="Read from controller", width=190,
             command=lambda u=ui: self._read_params(u)).pack(side="left")
        warn_button(btnrow, text="Write to controller", width=190,
                    command=lambda u=ui: self._write_params(u)).pack(side="left", padx=8)
        ghost(btnrow, text="Save Profile", width=130,
              command=lambda u=ui: self._save_profile(u["title"], u["vars"])).pack(side="left", padx=(8, 4))
        ghost(btnrow, text="Load Profile", width=130,
              command=lambda u=ui: self._load_profile(u["title"], u["vars"])).pack(side="left")

        note = caption(body, "")
        note.pack(anchor="w", pady=(8, 0))
        ui["note"] = note
        # FIX: _write_params sets ui["preview"], which was never created, so
        # every Step/Program write crashed with KeyError before sending.
        ui["preview"] = tk.StringVar(value="")
        ctk.CTkLabel(body, textvariable=ui["preview"], anchor="w", justify="left",
                     wraplength=900, font=ctk.CTkFont(family=MONO, size=10),
                     text_color=FAINT).pack(anchor="w", fill="x", pady=(4, 0))
        return ui

    def _build_js_section(self, parent):
        c, body = self._section(parent, "Job Sequence",
                                 "Write {CMD123} — which tightening Program runs at each step",
                                 accent=PURPLE)
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.pack(fill="x", pady=(0, 4))
        field_label(row, "Job").pack(side="left", padx=(0, 8))
        job_var = tk.StringVar(value="1")
        Entry(row, textvariable=job_var, width=70, height=32, corner_radius=R_SM,
                     fg_color=FIELD, border_color=FIELD).pack(side="left")

        caption(body, "Each sequence step: program to run (TP, 0 = unused) and how "
                      "many times to repeat it (TR)").pack(anchor="w", pady=(10, 6))
        grid = ctk.CTkFrame(body, fg_color="transparent")
        grid.pack(fill="x")
        for c2 in range(10):
            grid.grid_columnconfigure(c2, weight=1)
        seq_vars, rep_vars = [], []
        for i in range(JS_SEQ_COUNT):
            rr, cc = divmod(i, 10)
            cell = ctk.CTkFrame(grid, fg_color="transparent")
            cell.grid(row=rr, column=cc, sticky="ew", padx=3, pady=4)
            ctk.CTkLabel(cell, text=f"{i + 1}   TP / TR", font=ctk.CTkFont(size=9),
                         text_color=MUTED).pack(anchor="w")
            pair = ctk.CTkFrame(cell, fg_color="transparent")
            pair.pack(fill="x")
            pair.grid_columnconfigure((0, 1), weight=1)
            v = tk.StringVar(value="0")
            Entry(pair, textvariable=v, corner_radius=6, height=28, width=20,
                         fg_color=FIELD, border_color=FIELD,
                         font=ctk.CTkFont(size=11)).grid(row=0, column=0,
                                                         sticky="ew", padx=(0, 2))
            rv = tk.StringVar(value="0")
            Entry(pair, textvariable=rv, corner_radius=6, height=28, width=20,
                         fg_color=FIELD, border_color=FIELD,
                         font=ctk.CTkFont(size=11)).grid(row=0, column=1, sticky="ew")
            seq_vars.append(v)
            rep_vars.append(rv)

        ctk.CTkFrame(body, fg_color=BORDER, height=1).pack(fill="x", pady=16)
        ctk.CTkLabel(body, text="REVERSE / RETRACT BUTTON",
                     font=ctk.CTkFont(family=UI_FONT, size=10, weight="bold"),
                     text_color=MUTED).pack(anchor="w")
        caption(body,
                "This is what the reverse button does \u2014 it is a separate setting "
                "from the Tightening Step direction above."
                ).pack(anchor="w", pady=(2, 8))

        tail = ctk.CTkFrame(body, fg_color="transparent")
        tail.pack(fill="x")
        retdir_var = tk.StringVar(value="CCW")
        force_var = tk.StringVar(value="5")
        rpm_var = tk.StringVar(value="500")
        FormRow(tail, "Retract Direction", retdir_var, "choice",
                DIR_CHOICES).pack(side="left", padx=(0, 16))
        FormRow(tail, "Retract Force (0-9)", force_var).pack(side="left", padx=(0, 16))
        FormRow(tail, "Retract RPM", rpm_var).pack(side="left")

        self.js_vars = dict(job=job_var, tp=seq_vars, tr=rep_vars, dir=retdir_var,
                            force=force_var, rpm=rpm_var)
        btnrow = ctk.CTkFrame(body, fg_color="transparent")
        btnrow.pack(fill="x", pady=(14, 0))
        pill(btnrow, text="Read from controller", width=190,
             command=self._read_js).pack(side="left")
        warn_button(btnrow, text="Write to controller", width=190,
                    command=lambda: self._write_js(job_var, seq_vars, retdir_var,
                                            force_var, rpm_var)
                    ).pack(side="left", padx=8)

        self.js_note = caption(body, "Written as two frames (sequences 1-25, then "
                                     "26-50 one second later), like the vendor app.")
        self.js_note.pack(anchor="w", pady=(10, 0))

    def _save_prefs(self):
        self.cfg.update({
            "barcode_len": self.bl_var.get().strip(),
            "barcode_prefix": self.bp_var.get().strip(),
            "barcode_enforce": self.b_enforce.get(),
            "barcode_upper": self.b_upper.get(),
            "xml_dir": self.xml_dir_var.get().strip(),
            "xml_enabled": self.x_enabled.get(),
            "xml_unassigned": self.x_unassigned.get(),
            "xml_hide_ng": self.x_hide_ng.get(),
        })
        ok, where = config.save_config(self.cfg)
        self.pref_note.configure(
            text=(f"Saved to {where}" if ok else f"Could not save: {where}"),
            text_color=(MUTED if ok else BAD))

    def _change_password(self):
        cur, new, again = self.pw_old.get(), self.pw_new.get(), self.pw_new2.get()
        if not self._check_password(cur):
            self.pw_note.configure(text="Current password is incorrect.", text_color=BAD)
            return
        if len(new) < 4:
            self.pw_note.configure(text="New password must be at least 4 characters.",
                                   text_color=BAD)
            return
        if new != again:
            self.pw_note.configure(text="New passwords do not match.", text_color=BAD)
            return
        ok, where = self._set_password(new)
        for e in (self.pw_old, self.pw_new, self.pw_new2):
            e.delete(0, "end")
        self.pw_note.configure(
            text=("Password changed." if ok else f"Changed, but could not save: {where}"),
            text_color=(GOOD if ok else WARN))

    def _set_operator_password(self):
        """The engineer sets the operator password; the old one is not needed."""
        new, again = self.op_pw_new.get(), self.op_pw_new2.get()
        if len(new) < 4:
            self.op_pw_note.configure(text="New password must be at least 4 characters.",
                                      text_color=BAD)
            return
        if new != again:
            self.op_pw_note.configure(text="New passwords do not match.", text_color=BAD)
            return
        ok, where = self._set_password(new, "operator")
        for e in (self.op_pw_new, self.op_pw_new2):
            e.delete(0, "end")
        self.op_pw_note.configure(
            text=("Operator password set." if ok else f"Set, but could not save: {where}"),
            text_color=(GOOD if ok else WARN))
