"""Screenshot driver for kltcg_studio.py: runs the app in-process at a given window
size, connects it to the simulator, shows each page and saves a PNG of the
window (captured with PrintWindow, so it works behind other windows and
never takes the keyboard or mouse).

    python tests/shoot_test4.py OUT_DIR [WIDTHxHEIGHT ...]
"""

import ctypes
import os
import sys
import tempfile
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
import customtkinter as ctk  # noqa: E402
from PIL import Image  # noqa: E402

import uikit as K  # noqa: E402

user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32


def capture(root, path):
    root.update()
    hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    w, h = rect.right - rect.left, rect.bottom - rect.top
    hdc = user32.GetWindowDC(hwnd)
    mdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mdc, bmp)
    user32.PrintWindow(hwnd, mdc, 2)            # PW_RENDERFULLCONTENT

    class BMI(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long),
                    ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
                    ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("x", ctypes.c_long),
                    ("y", ctypes.c_long), ("c1", wintypes.DWORD), ("c2", wintypes.DWORD)]
    bmi = BMI(ctypes.sizeof(BMI), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bmi), 0)
    Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB").save(path)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mdc)
    user32.ReleaseDC(hwnd, hdc)


def main():
    out = os.path.abspath(sys.argv[1])
    sizes = [tuple(int(v) for v in s.split("x")) for s in sys.argv[2:]] or [(1366, 768)]
    os.makedirs(out, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="t4shot_")
    os.chdir(tmp)                       # logs/ and XMLFiles/ go here
    from kltcg_studio import config
    from kltcg_studio.app import KLTCGStudio
    config.CONFIG_PATH = os.path.join(tmp, "cfg.json")
    config.DATA_DIR = tmp
    sim, port = K.start_sim(interval=1.5)
    root = ctk.CTk()
    app = KLTCGStudio(root)
    app.unlocked = True
    app.mode_var.set("Ethernet (TCP)")
    app._sync_mode()
    app.host_var.set("127.0.0.1")
    app.tcpport_var.set(str(port))
    # the start-up screen, as it looks while the port search runs
    root.geometry(f"{sizes[0][0]}x{sizes[0][1]}+0+0")
    app._show_connecting()
    app._link_busy("Looking on COM10…")
    K.pump(root, 1.5)
    capture(root, os.path.join(out, "connecting.png"))
    print("saved connecting.png")
    app._connect()
    K.pump(root, 8)
    for w, h in sizes:
        root.geometry(f"{w}x{h}+0+0")
        K.pump(root, 0.5)
        app.autoscale.apply()
        K.pump(root, 1.5)
        pages = [
            ("Dashboard", None), ("Data Log", None), ("Torque Setup", None),
            ("Settings", "Connection"), ("Settings", "Device"),
            ("Settings", "Job Sequence"), ("Advanced", None)]
        for theme in ("light", "dark"):
            app._set_theme(theme)
            K.pump(root, 0.6)
            for page, tab in pages:
                app.show_page(page)
                if tab:
                    app.set_tabs.set(tab)
                if page == "Torque Setup":          # show it filled in
                    app._op_load()
                    K.pump(root, 1.5)
                K.pump(root, 0.8)
                name = (f"{w}x{h}_{theme}_{page.replace(' ', '')}"
                        f"{('_' + tab.replace(' ', '')) if tab else ''}.png")
                capture(root, os.path.join(out, name))
                print("saved", name)
            # the dashboard again with the sidebar flipped (open <-> closed)
            if hasattr(app, "_toggle_sidebar"):
                app.show_page("Dashboard")
                app._toggle_sidebar()
                K.pump(root, 0.8)
                state = "open" if app.sidebar_open else "closed"
                name = f"{w}x{h}_{theme}_Dashboard_sidebar_{state}.png"
                capture(root, os.path.join(out, name))
                print("saved", name)
                app._toggle_sidebar()
                K.pump(root, 0.5)
    app.on_close()
    sim.stop()


if __name__ == "__main__":
    main()
