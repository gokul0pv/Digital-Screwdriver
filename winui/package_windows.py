"""Build a portable Windows x64 release from the WinUI project."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

PROJECT = Path(__file__).resolve().parent
APP_NAME = "KL-TCG-Studio-Windows-x64"
PYTHON_VERSION = "3.13.17"
PYTHON_ZIP = f"python-{PYTHON_VERSION}-embed-amd64.zip"
SERIAL_WHEEL = "pyserial-3.5-py2.py3-none-any.whl"


def download(cache, url, digest):
    target = cache / url.rsplit("/", 1)[-1]
    if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == digest:
        return target

    with urlopen(url, timeout=60) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Checksum mismatch for {target.name}")
    target.write_bytes(data)
    return target


def bundle_python(app, cache):
    python_zip = download(
        cache, f"https://www.python.org/ftp/python/{PYTHON_VERSION}/{PYTHON_ZIP}",
        "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38",
    )
    serial_wheel = download(
        cache,
        "https://files.pythonhosted.org/packages/07/bc/587a445451b253b285629263eb51c2d8e9bcea4fc97826266d186f96f558/"
        + SERIAL_WHEEL,
        "c4451db6ba391ca6ca299fb3ec7bae67a5c55dde170964c7a14ceefec02f2cf0",
    )
    runtime = app / "backend" / "python"
    with ZipFile(python_zip) as archive:
        archive.extractall(runtime)
    with ZipFile(serial_wheel) as archive:
        archive.extractall(runtime / "packages")
    # Include the portable backend as a Python import location.
    (runtime / "python313._pth").write_text("python313.zip\n.\n..\npackages\n", encoding="ascii")


def bundle_notices(app):
    licenses = app / "Licenses"
    licenses.mkdir()
    shutil.copyfile(PROJECT.parent / "LICENSE", licenses / "KL-TCG-Studio.txt")
    assets = json.loads((PROJECT / "obj" / "project.assets.json").read_text(encoding="utf-8"))
    winappsdk = next(name for name in assets["libraries"] if name.startswith("Microsoft.WindowsAppSDK.Runtime/"))
    config = json.loads((app / "KltcgStudio.runtimeconfig.json").read_text(encoding="utf-8"))
    dotnet_version = next(
        framework["version"] for framework in config["runtimeOptions"]["includedFrameworks"]
        if framework["name"] == "Microsoft.NETCore.App"
    )
    for package, names in (
        (winappsdk, ("license.txt", "NOTICE.txt")),
        (f"microsoft.netcore.app.runtime.win-x64/{dotnet_version}", ("LICENSE.TXT", "THIRD-PARTY-NOTICES.TXT")),
    ):
        relative = Path(package.lower())
        location = next(Path(folder) / relative for folder in assets["packageFolders"]
                        if (Path(folder) / relative).is_dir())
        for name in names:
            shutil.copyfile(location / name, licenses / f"{relative.parent.name}-{name}")


def main():
    local_sdk = Path(os.environ.get("LOCALAPPDATA", "")) / "KltcgDotnet" / "dotnet.exe"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dotnet", default=str(local_sdk) if local_sdk.is_file() else "dotnet")
    parser.add_argument("--source", help="Optional NuGet source for the release build")
    parser.add_argument("--cache", type=Path,
                        default=Path(tempfile.gettempdir()) / "kltcg-portable-downloads")
    args = parser.parse_args()

    args.cache.mkdir(parents=True, exist_ok=True)
    dist = PROJECT.parent / "dist"
    dist.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".kltcg-", dir=dist) as stage:
        app = Path(stage) / APP_NAME
        command = [
            args.dotnet, "build", str(PROJECT / "KltcgStudio.csproj"),
            "-c", "Release", "-r", "win-x64", "--self-contained", "true",
            "-p:DisableTransitiveFrameworkReferenceDownloads=true", "--output", str(app),
        ]
        if args.source:
            command.extend(["--source", args.source])
        subprocess.run(command, check=True)
        for file in ("KltcgStudio.exe", "KltcgStudio.pri", "App.xbf", "MainWindow.xbf",
                     "StudioTheme.xbf", "StudioIcons.xbf", "Assets/StudioIcons.svg",
                     "Assets/StudioLogo.ico", "coreclr.dll", "Microsoft.UI.Xaml.dll"):
            if not (app / file).is_file():
                raise FileNotFoundError(f"Missing release file {file}")

        bundle_python(app, args.cache)
        bundle_notices(app)
        (app / "Start Here.txt").write_text(
            "KL-TCG Studio for Windows x64\n\n"
            "Extract the complete ZIP, then open KltcgStudio.exe in the extracted folder.\n"
            "The .NET, WinUI, and Python runtimes ship inside this folder.\n"
            "If Windows requests the Visual C++ Redistributable, install the x64 version from\n"
            "https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist/\n",
            encoding="utf-8",
        )
        package = Path(stage) / f"{APP_NAME}.zip"
        with ZipFile(package, "w", ZIP_DEFLATED) as archive:
            for file in sorted(app.rglob("*")):
                if file.is_file() and file.suffix.lower() not in {".pdb", ".pyc"}:
                    archive.write(file, file.relative_to(app.parent))
        with ZipFile(package) as archive:
            damaged = archive.testzip()
            if damaged:
                raise OSError(f"Could not verify {damaged}")
        target = dist / package.name
        package.replace(target)
        print(target)


if __name__ == "__main__":
    main()
