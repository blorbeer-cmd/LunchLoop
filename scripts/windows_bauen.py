"""Baut das Windows-Paket: build/paket mit eigenem Python, den festen Abhängigkeiten und dem Programmcode (nur unter Windows).
Danach baut Inno Setup (installer/lunchloop.iss) daraus build/LunchLoop-Setup.exe.
Aufruf: python scripts/windows_bauen.py [--version 1.2.3]; die Version steht dann im Paket (Update-Prüfung) und im Installer."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
PAKET = WURZEL / "build" / "paket"
UEBERSPRINGEN = shutil.ignore_patterns("__pycache__", "*.pyc", "test", "tests", "idlelib", "turtledemo", "site-packages")


def version_setzen(paket: Path, version: str) -> None:
    """Schreibt die Version in das mitgelieferte `lunchloop/__init__.py` (die Quelle im Repo bleibt unverändert)."""
    if not re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", version):
        raise SystemExit(f"Ungültige Version: {version}")
    datei = paket / "app" / "lunchloop" / "__init__.py"
    text = datei.read_text(encoding="utf-8")
    neu = re.sub(r'^__version__ = ".*"$', f'__version__ = "{version}"', text, flags=re.M)
    if neu == text and f'__version__ = "{version}"' not in text:
        raise SystemExit("Die Versionszeile in lunchloop/__init__.py wurde nicht gefunden.")
    datei.write_text(neu, encoding="utf-8")


def main() -> None:
    version = sys.argv[sys.argv.index("--version") + 1] if "--version" in sys.argv else None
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
    shutil.copy2(WURZEL / "CHANGELOG.md", app / "lunchloop" / "CHANGELOG.md")  # für „Changelog“ in der App
    if version:
        version_setzen(PAKET, version)
    for datei in ("LICENSE", "README.md"):
        shutil.copy2(WURZEL / datei, PAKET / datei)
    # Schnelltest: Windows-Anmeldespeicher, Playwright und Programmcode lassen sich aus dem Paket laden, das Changelog liegt bei.
    subprocess.run([str(python / "python.exe"), "-c", "import win32cred, playwright, tzdata, lunchloop; from lunchloop import changelog; "
                    "assert changelog.lesen(changelog.ORTE[:1]); print('Paket ok', lunchloop.__version__)"],
                   check=True, cwd=str(app))


if __name__ == "__main__":
    main()
