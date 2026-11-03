"""Torque Setup page: the only settings an operator may change."""

import customtkinter as ctk
import tkinter as tk
from ..protocol.units import SETTING_UNITS, WIRE_UNIT, decimals, from_wire
from .theme import F, MUTED, PINK, SECTION_GAP, caption, ghost, pill, warn_button
from .widgets import FormRow

# the operator's fields, in screen order
OP_TORQUE_FIELDS = ("Set Torque", "HI Torque", "LO Torque")


class OperatorMixin:
    """Torque Setup page: set / HI / LO torque, torque unit and RPM of the
    step the controller is running. Load reads them, Write sends them."""

    def _build_operator(self, parent):
        scroll = ctk.CTkScrollableFrame(parent, fg_color="transparent")
        scroll.pack(fill="both", expand=True)
        _, body = self._section(
            scroll, "Torque Setup",
            "The torque, unit and speed of the step the controller is running",
            accent=PINK)
        self.op_target = ctk.CTkLabel(body, text="Press Load to read the running step",
                                      font=F(15, "semibold"), anchor="w")
        self.op_target.pack(anchor="w", pady=(0, 12))

        self._op_shown_unit = WIRE_UNIT
        self.op_unit_var = tk.StringVar(value=WIRE_UNIT)
        grid = ctk.CTkFrame(body, fg_color="transparent")
        grid.pack(fill="x")
        for c in range(3):
            grid.grid_columnconfigure(c, weight=1, uniform="op")
        self.op_vars = {}
        unit_dec = lambda: decimals(self._op_unit())               # noqa: E731
        unit_hi = lambda: round(from_wire(499.99, self._op_unit()), 4)  # noqa: E731
        for i, label in enumerate(OP_TORQUE_FIELDS):
            var = tk.StringVar(value="")
            FormRow(grid, label, var, "float", spec=unit_dec, lo=0, hi=unit_hi
                    ).grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 9, 9),
                           pady=9)
            self.op_vars[label] = var
        units = {name: name for name in SETTING_UNITS.values()}
        FormRow(grid, "Torque Unit", self.op_unit_var, "choice", units).grid(
            row=1, column=0, sticky="ew", padx=(0, 9), pady=9)
        self.op_vars["RPM"] = tk.StringVar(value="")
        FormRow(grid, "RPM", self.op_vars["RPM"], "int", spec=0, lo=1, hi=99999).grid(
            row=1, column=1, sticky="ew", padx=9, pady=9)
        self.op_unit_var.trace_add("write", self._op_unit_changed)

        self.op_unit_lbl = caption(body, f"Torque values are in {WIRE_UNIT}")
        self.op_unit_lbl.pack(anchor="w", pady=(6, 0))
        caption(body, "Changing the unit keeps the same torque and converts the "
                      "numbers. The unit is written to the controller with the values."
                ).pack(anchor="w")

        row = ctk.CTkFrame(body, fg_color="transparent")
        row.pack(fill="x", pady=(16, 0))
        pill(row, text="Load from controller", width=200,
             command=self._op_load).pack(side="left")
        warn_button(row, text="Write to controller", width=200,
                    command=self._op_write).pack(side="left", padx=8)
        # the unit comes first in the file, so loading sets it before the values
        profile = {"Torque Unit": self.op_unit_var, **self.op_vars}
        ghost(row, text="Save Profile", width=130,
              command=lambda: self._save_profile("Torque Setup", profile)
              ).pack(side="left", padx=(8, 4))
        ghost(row, text="Load Profile", width=130,
              command=lambda: self._load_profile("Torque Setup", profile)
              ).pack(side="left")
        self.op_note = ctk.CTkLabel(body, text="", font=F(12), text_color=MUTED,
                                    anchor="w", justify="left")
        self.op_note.pack(anchor="w", fill="x", pady=(10, SECTION_GAP))
