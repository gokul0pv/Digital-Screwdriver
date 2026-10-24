"""Session counters, barcode and table actions."""

from tkinter import messagebox
from ..ui.theme import MUTED, TEXT


class SessionMixin:
    """Session counters, barcode and table actions."""

    # ==================================================================
    #  Misc actions
    # ==================================================================
    def _set_barcode(self):
        bc = getattr(self, "barcode", "")
        self.barcode = bc
        self.bc_lbl.configure(text=(bc if bc else "Scan to start"),
                              text_color=TEXT if bc else MUTED)

    def _refresh_counts(self):
        for key, lbl in self.count_lbls.items():
            lbl.configure(text=str(self.counts.get(key, 0)))

    def _reset_counts(self):
        # FIX: one accidental tap used to wipe the shift's counts
        if not messagebox.askyesno("Reset counters",
                                   "Set the OK, NG and OK ALL counters to 0?"):
            return
        self.counts = {"OK": 0, "NG": 0, "OKALL": 0}
        self._refresh_counts()

    def _clear_table(self):
        self.tree.delete(*self.tree.get_children())
        self.recent.delete(*self.recent.get_children())   # dashboard list too
        self.records = []
        # FIX: keep last_device_count - resetting it made the controller's
        # next re-send of the same result get logged again as a new row.
        self.rec_lbl.configure(text="0 records")
        self._refresh_session_lbl()
