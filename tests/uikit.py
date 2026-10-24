"""Small toolkit for driving CustomTkinter apps from tests, like a tester:
find every button, click them A→Z and Z→A, answer dialogs automatically and
record any exception raised inside a Tk callback."""

from __future__ import annotations

import os
import re
import socket
import sys
import threading
import time
from tkinter import filedialog, messagebox

import customtkinter as ctk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import simulator as S  # noqa: E402

# a PC->controller frame: {CMDnnn,YYYY,MM,DD,hh,mm,ss,CHK,KEY,...}
FRAME_RE = re.compile(r"^\{CMD\d{3},\d{4},\d{2},\d{2},\d{2},\d{2},\d{2},\d+,\d+,.*\}$")


def valid_frame(line: str) -> bool:
    """Shape + checksum: CHK = Y+M+D+h+m+s and KEY = CHK + 5438."""
    if not FRAME_RE.match(line):
        return False
    f = line[1:-1].split(",")
    chk = sum(int(x) for x in f[1:7])
    return int(f[7]) == chk and int(f[8]) == chk + 5438


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def start_sim(interval=1.0, error="") -> tuple[S.Controller, int]:
    port = free_port()
    sim = S.Controller(interval, error, quiet=True)
    threading.Thread(target=sim.serve, args=(port,), daemon=True).start()
    time.sleep(0.3)
    return sim, port


class Dialogs:
    """Replaces tkinter dialogs: answers 'yes' and records every call."""

    def __init__(self, tmpdir: str, answer_yes=True):
        self.calls: list[tuple[str, str]] = []
        self.answer_yes = answer_yes
        self.tmp = tmpdir
        self._saved = {}

    def __enter__(self):
        def rec(kind, ret=None):
            def f(*a, **k):
                title = a[0] if a else k.get("title", "")
                self.calls.append((kind, str(title)))
                return ret() if callable(ret) else ret
            return f
        patches = {
            (messagebox, "askyesno"): rec("askyesno", lambda: self.answer_yes),
            (messagebox, "showinfo"): rec("showinfo", "ok"),
            (messagebox, "showwarning"): rec("showwarning", "ok"),
            (messagebox, "showerror"): rec("showerror", "ok"),
            (filedialog, "asksaveasfilename"): rec(
                "save", lambda: os.path.join(self.tmp, f"save_{len(self.calls)}.csv")),
            (filedialog, "askopenfilename"): rec(
                "open", lambda: self._latest_file()),
            (filedialog, "askdirectory"): rec("dir", lambda: self.tmp),
            (os, "startfile"): rec("startfile", None),
        }
        for (mod, name), fn in patches.items():
            self._saved[(mod, name)] = getattr(mod, name, None)
            setattr(mod, name, fn)
        return self

    def _latest_file(self):
        files = [os.path.join(self.tmp, f) for f in os.listdir(self.tmp)
                 if f.endswith(".json") or f.endswith(".csv")]
        return max(files, key=os.path.getmtime) if files else ""

    def __exit__(self, *exc):
        for (mod, name), fn in self._saved.items():
            if fn is None:
                delattr(mod, name)
            else:
                setattr(mod, name, fn)

    def count(self, kind: str) -> int:
        return sum(1 for k, _ in self.calls if k == kind)


class Errors:
    """Collects exceptions raised inside Tk callbacks."""

    def __init__(self, root):
        self.items: list[str] = []
        root.report_callback_exception = self._report

    def _report(self, exc, val, tb):
        import traceback
        self.items.append("".join(traceback.format_exception(exc, val, tb)))


def pump(root, seconds: float):
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        time.sleep(0.01)


def wait_for(root, cond, timeout: float) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        root.update()
        if cond():
            return True
        time.sleep(0.02)
    return False


def all_buttons(widget) -> list:
    out = []
    for child in widget.winfo_children():
        if isinstance(child, ctk.CTkButton):
            out.append(child)
        out.extend(all_buttons(child))
    return out


def label(b) -> str:
    try:
        return str(b.cget("text")).strip()
    except Exception:
        return ""


def click_all(root, buttons, order="az", skip=(), settle=0.05) -> list[str]:
    """Invoke each button in A→Z or Z→A order of its caption; returns the
    captions clicked. Disabled buttons are left alone (like a real user)."""
    items = [(label(b).lower(), i, b) for i, b in enumerate(buttons)
             if label(b) and label(b) not in skip]
    items.sort(reverse=(order == "za"))
    clicked = []
    for _, _, b in items:
        try:
            if not b.winfo_exists():
                continue
            if b.cget("state") == "disabled":
                continue
        except Exception:
            continue
        clicked.append(label(b))
        b.invoke()
        pump(root, settle)
    return clicked


def overflow(root, buttons) -> list[str]:
    """Visible buttons sticking out past the window's right edge."""
    root.update_idletasks()
    right = root.winfo_rootx() + root.winfo_width()
    bad = []
    for b in buttons:
        try:
            if b.winfo_ismapped() and b.winfo_viewable():
                if b.winfo_rootx() + b.winfo_width() > right + 2:
                    bad.append(label(b))
        except Exception:
            pass
    return bad
