"""Saving results: CSV auto-save, XML per barcode, exports."""

import csv
import os
from datetime import datetime
from .. import config
from .feedback import BAD, GOOD


class PartXml:
    """<serial>.xml exactly like the vendor app writes it: no declaration, no indent,
    CRLF line ends, no newline after </LogEntries>. The whole file is rewritten through
    a temporary file on every result, so it is complete and well-formed at all times
    (a crash or a reader opening it mid-shift never sees half a file)."""

    HEAD, TAIL = "<LogEntries>\r\n", "</LogEntries>"

    def __init__(self, path):
        self.path = path
        self.closed = False

    def close(self):
        self.closed = True

    def append(self, fields):
        body = self.HEAD
        try:
            with open(self.path, encoding="utf-8", newline="") as fh:
                text = fh.read()
            end = text.rfind(self.TAIL)
            if text.startswith("<LogEntries>") and end != -1:
                body = text[:end]
        except FileNotFoundError:
            pass
        text = f"{body}<LogEntry>\r\n{fields}</LogEntry>\r\n{self.TAIL}"
        temp = f"{self.path}.tmp"
        with open(temp, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(temp, self.path)


STATUS_COLUMN = 8


def is_ng(status):
    """NG exactly like the counters: not OK / OKALL, and an N in the status."""
    up = str(status).rstrip("_").upper()
    return "OKALL" not in up and up != "OK" and "N" in up


class RecordingMixin:
    """Saving results: CSV auto-save, XML per barcode, exports."""

    def _hide_ng(self):
        """Settings > XML > Hide NG: NG results stay on screen but never reach a saved
        file (part XML, CSV auto-save, CSV/XML export)."""
        return bool(self.cfg.get("xml_hide_ng", True))

    def _saved_rows(self):
        """The rows that go into a saved file. With NG hidden the No. column is
        renumbered, so the file shows no gaps where NG results were."""
        if not self._hide_ng():
            return list(self.records)
        kept = [row for row in self.records if not is_ng(row[STATUS_COLUMN])]
        return [[i, *row[1:]] for i, row in enumerate(kept, 1)]

    def _browse_xml(self):
        from tkinter import filedialog

        d = filedialog.askdirectory(title="Select XML folder",
                                     initialdir=self.cfg.get("xml_dir") or ".")
        if d:
            self.xml_dir_var.set(d)

    def _open_xml(self, barcode):
        """Make this barcode the active part. Its file is <barcode>.xml, written in the
        vendor app's layout when the first result arrives; scanning the same part again
        later appends to the same file."""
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
        self.xml_file_path = os.path.join(folder, f"{safe}.xml")
        self.xml_fh = PartXml(self.xml_file_path)

    def _scan_error(self, msg):
        if hasattr(self, "scan_state"):
            self.scan_state.configure(text=msg, text_color=BAD)

    def _close_xml(self):
        fh = getattr(self, "xml_fh", None)
        if fh:
            fh.close()
        self.xml_fh = None

    @staticmethod
    def _xesc(v):
        return (str(v).replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace('"', "&quot;"))

    def _part_complete(self):
        """The controller's screw count finished (OKALL): this part's file is complete.
        Like the vendor app, results after that belong to the next part, so they are
        not added to this serial's file until it (or another part) is scanned."""
        done = self.barcode
        self._close_xml()
        self.xml_file_path = ""
        self.barcode = ""
        self._show_part_done(done)

    def _vendor_entry(self, p):
        """One <LogEntry> in the vendor app's field order. Every value comes from the
        DATA100 frame itself (raw, as the controller sent it), so nothing depends on
        an earlier device read: a freshly plugged-in station writes complete files."""
        from ..protocol.constants import D100
        from ..protocol.frames import g

        return [
            ("User", self.cfg.get("xml_user") or "Administrator"),
            ("Date_Time", f"{g(p, D100['Y'])}-{g(p, D100['M'])}-{g(p, D100['D'])} "
                          f"{g(p, D100['h'])}:{g(p, D100['m'])}:{g(p, D100['s'])}"),
            ("Barcode", self.barcode),
            ("Status", g(p, D100["status"])),           # raw: "OK___", "1NG-F", "OKALL"
            ("Tool_SN", g(p, D100["toolsn"])),
            ("Device_SN", g(p, D100["devsn"])),
            ("Device_Count", g(p, D100["count"])),
            ("Job", g(p, D100["job"])),
            ("Sequence", g(p, D100["seq"])),
            ("Program_unit", g(p, D100["progunit"])),
            ("Torque", g(p, D100["torque"])),
            ("Torque_unit", g(p, D100["tqunit"])),
            ("Fastening_time", g(p, D100["ftime"])),
            ("Fastening_thread", g(p, D100["fthread"])),
            ("Screw_count", g(p, D100["screw"])),
            ("Tool_Stop_Status", g(p, D100["toolstop"])),
        ]

    def _append_xml(self, entry):
        """entry is the list of (tag, value) pairs from _vendor_entry."""
        if not self.cfg.get("xml_enabled", True):
            return
        fh = getattr(self, "xml_fh", None)
        if not fh or fh.closed:
            # No session open. The original app dropped these on the floor;
            # optionally capture them into a catch-all file instead.
            # Settings > Barcodes > Barcode on: no scan, no XML.
            if self.cfg.get("barcode_required", True):
                if hasattr(self, "scan_state"):
                    self.scan_state.configure(text="Not saved to XML · scan the part barcode first",
                                              text_color=BAD)
                return
            if not self.cfg.get("xml_unassigned", True):
                return
            self._open_xml("NO-BARCODE")
            fh = getattr(self, "xml_fh", None)
            if not fh:
                return
        fh.append("".join(f"<{k}>{self._xesc(v)}</{k}>\r\n" for k, v in entry))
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
        self._csv_rows = 0

    def _write_csv_row(self, row):
        """Auto-save one result. Hidden NG results are skipped; the No. column then
        counts the rows of this file."""
        if self._hide_ng():
            if is_ng(row[STATUS_COLUMN]):
                return
        if not getattr(self, "_csv_fh", None):
            self._open_csv()
        self._csv_rows = getattr(self, "_csv_rows", 0) + 1
        if self._hide_ng():
            row = [self._csv_rows, *row[1:]]
        self._csv_w.writerow(row)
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
            w.writerows(self._saved_rows())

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
            for row in self._saved_rows():
                f.write("  <LogEntry>\n")
                for k, val in zip(keys, row):
                    f.write(f"    <{k}>{self._xesc(val)}</{k}>\n")
                f.write("  </LogEntry>\n")
            f.write("</LogEntries>\n")
