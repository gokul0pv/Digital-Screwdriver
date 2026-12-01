"""Saving results: CSV auto-save, XML per barcode, exports."""

import csv
import os
from datetime import datetime
from .. import config
from .feedback import BAD, GOOD


class RecordingMixin:
    """Saving results: CSV auto-save, XML per barcode, exports."""

    def _browse_xml(self):
        from tkinter import filedialog

        d = filedialog.askdirectory(title="Select XML folder",
                                     initialdir=self.cfg.get("xml_dir") or ".")
        if d:
            self.xml_dir_var.set(d)

    def _open_xml(self, barcode):
        """Close any current file and start a fresh one for this barcode."""
        self._close_xml()
        self.xml_file_path = ""
        if not self.cfg.get("xml_enabled", True):
            return
        folder = self.cfg.get("xml_dir") or os.path.join(config.DATA_DIR, "XMLFiles")
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as exc:
            self._scan_error(f"Cannot create folder: {exc}")
            return
        safe = "".join(ch for ch in barcode if ch.isalnum() or ch in "-_") or "SESSION"
        name = f"{safe}_{datetime.now():%Y%m%d_%H%M%S_%f}"
        self.xml_file_path = os.path.join(folder, f"{name}.xml")
        try:
            self.xml_fh = open(self.xml_file_path, "x", encoding="utf-8")
        except OSError as exc:
            self.xml_fh = None
            self.xml_file_path = ""
            self._scan_error(f"Cannot open file: {exc}")
            return
        self.xml_fh.write('<?xml version="1.0" encoding="UTF-8"?>\n<LogEntries>\n')
        self.xml_fh.flush()

    def _scan_error(self, msg):
        if hasattr(self, "scan_state"):
            self.scan_state.configure(text=msg, text_color=BAD)

    def _close_xml(self):
        fh = getattr(self, "xml_fh", None)
        if fh and not fh.closed:
            try:
                fh.write("</LogEntries>\n")
                fh.close()
            except OSError:
                pass
        self.xml_fh = None

    @staticmethod
    def _xesc(v):
        return (str(v).replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace('"', "&quot;"))

    def _append_xml(self, rec):
        """rec is the same list used for the table row."""
        if not self.cfg.get("xml_enabled", True):
            return
        fh = getattr(self, "xml_fh", None)
        if not fh or fh.closed:
            # No session open. The original app dropped these on the floor;
            # optionally capture them into a catch-all file instead.
            if not self.cfg.get("xml_unassigned", True):
                return
            self._open_xml("NO-BARCODE")
            fh = getattr(self, "xml_fh", None)
            if not fh:
                return
        keys = [c.replace(" ", "_").replace("/", "_") for c in self.COLUMNS]
        fh.write("  <LogEntry>\n")
        for k, v in zip(keys, rec):
            fh.write(f"    <{k}>{self._xesc(v)}</{k}>\n")
        fh.write("  </LogEntry>\n")
        fh.flush()
        if hasattr(self, "scan_state") and self.xml_file_path:
            self.scan_state.configure(
                text=f"Logging \u2192 {os.path.basename(self.xml_file_path)}",
                text_color=GOOD)

    def _open_csv(self):
        logs = os.path.join(config.DATA_DIR, "logs")
        os.makedirs(logs, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        self.csv_path = os.path.join(logs, f"kltcg_data_{ts}.csv")
        self._csv_fh = open(self.csv_path, "w", newline="", encoding="utf-8")
        self._csv_w = csv.writer(self._csv_fh)
        self._csv_w.writerow(self.COLUMNS)
        self._csv_fh.flush()

    def _close_csv(self):
        fh = getattr(self, "_csv_fh", None)
        if fh:
            try:
                fh.close()
            except OSError:
                pass
        self._csv_fh = None

    def _export_csv(self):
        from tkinter import filedialog, messagebox

        if not self.records:
            messagebox.showinfo("Nothing to export", "No records captured yet.")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".csv", filetypes=[("CSV", "*.csv")],
            initialfile=f"kltcg_{datetime.now():%Y%m%d_%H%M%S}.csv")
        if not path:
            return
        self._save_csv(path)
        messagebox.showinfo("Exported", path)

    def _save_csv(self, path):
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(self.COLUMNS)
            w.writerows(self.records)

    def _export_xml(self):
        from tkinter import filedialog, messagebox

        if not self.records:
            messagebox.showinfo("Nothing to export", "No records captured yet.")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".xml", filetypes=[("XML", "*.xml")],
            initialfile=f"kltcg_{datetime.now():%Y%m%d_%H%M%S}.xml")
        if not path:
            return

        self._save_xml(path)
        messagebox.showinfo("Exported", path)

    def _save_xml(self, path):
        keys = [c.replace(" ", "_").replace("/", "_") for c in self.COLUMNS]
        with open(path, "w", encoding="utf-8") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n<LogEntries>\n')
            for row in self.records:
                f.write("  <LogEntry>\n")
                for k, val in zip(keys, row):
                    f.write(f"    <{k}>{self._xesc(val)}</{k}>\n")
                f.write("  </LogEntry>\n")
            f.write("</LogEntries>\n")
