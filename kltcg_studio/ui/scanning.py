"""Barcode scanner capture that works on every page."""

import time
import os
from .theme import ACCENT, BAD, CARD_ALT, GOOD, GOOD_SOFT, NG_FILL, OK_FILL, SCAN_GAP_S, SCAN_HAND_S, SCAN_IDLE_MS, TEXT


class ScanMixin:
    """Barcode scanner capture that works on every page."""

    # ---- automatic scan handling --------------------------------------
    def _focus_scan(self):
        """Keep the scan field armed so a wedge scanner always lands in it."""
        try:
            if getattr(self, "_current_page", "") == "Dashboard":
                self.scan_entry.focus_set()
        except Exception:
            pass

    def _keep_armed(self):
        """Every second, re-arm the scan field while the operator page is up,
        unless someone is typing into another input."""
        try:
            if getattr(self, "_current_page", "") == "Dashboard":
                f = self.root.focus_get()
                if f is None or f.winfo_class() not in ("Entry", "Text", "Spinbox",
                                                         "TCombobox"):
                    self.scan_entry.focus_set()
        except Exception:          # focus_get can fail while a menu is open
            pass
        self._jobs["arm"] = self.root.after(1000, self._keep_armed)

    def _global_key(self, e):
        """A scanner is a keyboard. When no input has focus (any page, any
        click), collect its keystrokes and treat Enter as the end of a scan."""
        try:
            cls = e.widget.winfo_class()
        except Exception:
            return
        if cls in ("Entry", "Text", "Spinbox", "TEntry", "TCombobox"):
            return                 # typing into a field, incl. the scan field
        now = time.monotonic()
        if now - self._last_key > 1.0:
            self.scan_buffer = ""  # a scanner types fast; a pause starts over
        self._last_key = now
        if e.keysym in ("Return", "KP_Enter"):
            self._cancel("gscan")
            code, self.scan_buffer = self.scan_buffer.strip(), ""
            if code:
                self._handle_scan(code)
        elif e.char and len(e.char) == 1 and e.char.isprintable():
            self.scan_buffer += e.char
            # no Enter needed here either: take the code when typing stops
            self._cancel("gscan")
            self._jobs["gscan"] = self.root.after(SCAN_IDLE_MS, self._buffer_idle)

    def _buffer_idle(self):
        self._jobs["gscan"] = None
        code = self.scan_buffer.strip()
        if not code:
            return
        if self._still_typing(code, self._last_key):
            self._jobs["gscan"] = self.root.after(SCAN_IDLE_MS, self._buffer_idle)
            return
        self.scan_buffer = ""
        self._handle_scan(code)

    def _cancel(self, job):
        if self._jobs.get(job):
            try:
                self.root.after_cancel(self._jobs[job])
            except Exception:
                pass
            self._jobs[job] = None

    def _scan_keypress(self, e):
        """A new burst of keystrokes after a pause is a new scan: clear any
        leftover text first, so the new code replaces the old one."""
        if e.keysym in ("Return", "KP_Enter", "Tab"):
            return
        now = time.monotonic()
        if now - self._scan_last > SCAN_GAP_S and self.scan_entry.get():
            self.scan_entry.delete(0, "end")
        self._scan_last = now

    def _scan_keyrelease(self, e):
        if e.keysym in ("Return", "KP_Enter", "Tab"):
            return
        self._cancel("scan")
        self._jobs["scan"] = self.root.after(SCAN_IDLE_MS, self._scan_idle)

    def _still_typing(self, code, last):
        """True while a too-short code may still be completed by hand."""
        try:
            want = int(self.cfg.get("barcode_len") or 0)
        except (TypeError, ValueError):
            want = 0
        short = self.cfg.get("barcode_enforce", True) and want and len(code) < want
        return bool(short) and time.monotonic() - last < SCAN_HAND_S

    def _scan_idle(self):
        """The scanner has stopped typing: take the code without Enter."""
        self._jobs["scan"] = None
        code = self.scan_entry.get().strip()
        if not code:
            return
        if self._still_typing(code, self._scan_last):
            self._jobs["scan"] = self.root.after(SCAN_IDLE_MS, self._scan_idle)
            return
        self._on_scan()

    def _scan_tab(self, _e=None):
        if self.scan_entry.get().strip():
            self._on_scan()
        return "break"

    def _on_scan(self):
        self._cancel("scan")
        raw = self.scan_entry.get()
        self.scan_entry.delete(0, "end")          # clear immediately, always
        self._handle_scan(raw)

    def _handle_scan(self, raw):
        raw = (raw or "").strip()
        if self.cfg.get("barcode_upper", True):
            raw = raw.upper()
        if not raw:
            self._focus_scan()
            return
        ok, msg = self._validate_barcode(raw)
        if not ok:
            self.scan_state.configure(text=f"Rejected {raw}: {msg}", text_color=BAD)
            self._flash_scan(NG_FILL)
            self._focus_scan()
            return
        if raw == self.barcode and self.xml_fh and not self.xml_fh.closed:
            # the same part scanned twice: keep its log file, no empty new one
            self.scan_state.configure(text=f"{raw} is already the active part",
                                      text_color=GOOD)
            self._flash_scan(OK_FILL)
            self._focus_scan()
            return
        # valid scan: close any open file, open a fresh one, keep listening
        self._open_xml(raw)
        self.barcode = raw
        self.scan_state.configure(
            text=f"Logging \u2192 {os.path.basename(self.xml_file_path)}"
            if self.xml_file_path else f"Session {raw} open",
            text_color=GOOD)
        self._show_part(raw, "ACTIVE PART")
        self._flash_scan(OK_FILL)
        self._focus_scan()

    def _show_part(self, code, title):
        """Active-part block on the scan card."""
        self.session_chip.configure(fg_color=GOOD_SOFT)
        self.session_lbl.configure(text=title, text_color=GOOD)
        self.bc_lbl.configure(text=code, text_color=TEXT)
        self.part_file.configure(text=os.path.basename(self.xml_file_path)
                                 if self.xml_file_path else "XML logging is off")

    def _show_part_done(self, code):
        """Count finished: the scan card asks for the next part."""
        self.session_chip.configure(fg_color=CARD_ALT)
        self.session_lbl.configure(text="PART COMPLETE", text_color=GOOD)
        self.bc_lbl.configure(text="Scan next part", text_color=TEXT)
        self.part_file.configure(text=f"{code} done")
        self.scan_state.configure(text=f"{code} complete. Scan the next part.",
                                  text_color=GOOD)

    def _flash_scan(self, colour):
        """Briefly colour the scan field's border: green accepted, red rejected."""
        self._cancel("flash")             # a newer flash wins
        self.scan_entry.configure(border_color=colour)

        def back():
            self._jobs["flash"] = None
            if self.scan_entry.winfo_exists():
                self.scan_entry.configure(border_color=ACCENT)
        self._jobs["flash"] = self.root.after(900, back)

    def _validate_barcode(self, code):
        if not self.cfg.get("barcode_enforce", True):
            return True, ""
        try:
            want = int(self.cfg.get("barcode_len") or 0)
        except (TypeError, ValueError):
            want = 0
        if want and len(code) != want:
            return False, f"needs {want} characters, got {len(code)}"
        pfx = (self.cfg.get("barcode_prefix") or "").strip()
        if pfx and not code.startswith(pfx):
            return False, f"must start with {pfx}"
        return True, ""
