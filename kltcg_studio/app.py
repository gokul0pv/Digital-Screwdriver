"""Application class (assembled from the page/logic mixins) and the entry point."""

if __name__ == "__main__" and not __package__:
    # started as a plain file (e.g. VS Code "Run Python File"): the relative
    # imports below need the package, so start it through the package instead
    import os
    import runpy
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    runpy.run_module("kltcg_studio", run_name="__main__")
    raise SystemExit

import customtkinter as ctk
import os
from .logic.commands import CommandsMixin
from .logic.connection import ConnectionMixin
from .logic.receiver import ReceiverMixin
from .logic.recording import RecordingMixin
from .logic.session import SessionMixin
from .logic.torque import TorqueMixin
from .ui.advanced import AdvancedMixin
from .ui.connecting import ConnectingMixin
from .ui.connection_tab import ConnectionTabMixin
from .ui.auth import AuthMixin
from .ui.dashboard import DashboardMixin
from .ui.operator import OperatorMixin
from .ui.datalog import DataLogMixin
from .ui.scanning import ScanMixin
from .ui.settings import SettingsMixin
from .ui.shell import ShellMixin
from .ui.topbar import TopbarMixin


class KLTCGStudio(
    ShellMixin, AuthMixin, TopbarMixin, DashboardMixin, DataLogMixin, ScanMixin,
    OperatorMixin, SettingsMixin, ConnectionTabMixin, AdvancedMixin, ConnectingMixin,
    ConnectionMixin, ReceiverMixin, CommandsMixin, TorqueMixin, SessionMixin,
    RecordingMixin,
):
    """The application: state lives here, behaviour lives in the mixins."""

    COLUMNS = ["No", "Recv Time", "Device Count", "Tool ID", "Time", "Torque",
               "Unit", "Thread", "Status", "Screw Count", "Inc/Dec",
               "Barcode", "Job", "Seq", "Program"]


def main():
    import argparse
    ap = argparse.ArgumentParser(description="KL-TCG Studio")
    ap.add_argument("--port", default="", help="Serial port, e.g. COM6")
    ap.add_argument("--baud", default="", help="Baud rate, e.g. 115200")
    ap.add_argument("--tcp", default="", help="Use TCP instead: HOST:PORT")
    ap.add_argument("--connect", action="store_true", help="Connect on startup")
    args = ap.parse_args()

    root = ctk.CTk()
    app = KLTCGStudio(root)
    if os.name == "nt":
        root.after(0, lambda: root.state("zoomed"))   # fill the operator's screen
    if args.port:
        app.port_var.set(args.port)
    if args.baud:
        app.baud_var.set(args.baud)
    if args.tcp:
        host, _, p = args.tcp.partition(":")
        app.mode_var.set("Ethernet (TCP)")
        app.host_var.set(host)
        if p:
            app.tcpport_var.set(p)
        app._sync_mode()
    if args.connect:
        root.after(400, app._connect)
    else:   # find the controller's port and connect, behind the start-up screen
        root.after(300, app.start_auto_connect)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
