"""Baut das Windows-Paket: build/paket mit eigenem Python, den festen Abhängigkeiten und dem Programmcode (nur unter Windows).
Danach baut Inno Setup (installer/lunchloop.iss) daraus build/LunchLoop-Setup.exe. Aufruf: python scripts/windows_bauen.py"""

import shutil
import subprocess
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
PAKET = WURZEL / "build" / "paket"
UEBERSPRINGEN = shutil.ignore_patterns("__pycache__", "*.pyc", "test", "tests", "idlelib", "turtledemo", "site-packages", "ensurepip")


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("Das Windows-Paket wird nur unter Windows gebaut.")
    if PAKET.exists():
        shutil.rmtree(PAKET)
    python = PAKET / "python"
    # Eine Kopie des Python, mit dem hier gebaut wird (in der CI die feste Version aus setup-python): gleiche Version, nichts nachzuladen.
    shutil.copytree(sys.base_prefix, python, ignore=UEBERSPRINGEN, ignore_dangling_symlinks=True)
    subprocess.run([str(python / "python.exe"), "-m", "ensurepip", "--default-pip"], check=True)
    subprocess.run([str(python / "python.exe"), "-m", "pip", "install", "--no-warn-script-location", "-r", str(WURZEL / "requirements.txt")], check=True)
    app = PAKET / "app"
    shutil.copytree(WURZEL / "lunchloop", app / "lunchloop", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for datei in ("LICENSE", "README.md"):
        shutil.copy2(WURZEL / datei, PAKET / datei)
    # Schnelltest: Windows-Anmeldespeicher, Playwright und Programmcode lassen sich aus dem Paket laden.
    subprocess.run([str(python / "python.exe"), "-c", "import win32cred, playwright, tzdata, lunchloop; print('Paket ok', lunchloop.__version__)"],
                   check=True, cwd=str(app))


if __name__ == "__main__":
    main()
