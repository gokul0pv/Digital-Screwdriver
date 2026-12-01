"""Launch KL-TCG Studio on Windows. Pass --classic for the original interface."""

import os
from pathlib import Path
import subprocess
import sys


def main():
    if os.name != "nt" or "--classic" in sys.argv:
        if "--classic" in sys.argv:
            sys.argv.remove("--classic")
        from .app import main as classic_main
        classic_main()
        return

    if "--help" in sys.argv or "-h" in sys.argv:
        from .desktop import main as desktop_main
        desktop_main()
        return

    repository = Path(__file__).resolve().parents[1]
    project = repository / "winui" / "KltcgStudio.csproj"
    portable = repository / "dist/KL-TCG-Studio-Windows-x64/KltcgStudio.exe"
    development = project.parent / "bin/Release/net8.0-windows10.0.19041.0/win-x64/KltcgStudio.exe"
    app = portable if portable.is_file() else development
    if not app.is_file():
        local_sdk = Path(os.environ.get("LOCALAPPDATA", repository)) / "KltcgDotnet" / "dotnet.exe"
        sdk = str(local_sdk) if local_sdk.is_file() else "dotnet"
        try:
            subprocess.run([sdk, "build", str(project), "-c", "Release"], check=True)
        except (OSError, subprocess.CalledProcessError):
            raise SystemExit("Install the .NET 8 x64 SDK to build and launch KL-TCG Studio.")
    environment = os.environ.copy()
    environment.setdefault("KLTCG_DATA_DIR", str(repository))
    if app == development:
        environment.setdefault("KLTCG_PYTHON", sys.executable)
    subprocess.Popen([str(app), *sys.argv[1:]], cwd=repository, env=environment)
