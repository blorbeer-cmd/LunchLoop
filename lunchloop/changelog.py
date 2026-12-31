"""Changelog je Version für die Oberfläche, gelesen aus CHANGELOG.md. Im Windows-Paket liegt die Datei neben diesem Modul
(`scripts/windows_bauen.py`), im Repo im Hauptordner. Unter „### Technisch“ stehen je Version die Änderungen, die man in der App
nicht merkt. Braucht kein Internet; was eine neuere Version bringt, steht auf der Release-Seite."""

import re
from pathlib import Path

from . import __version__

ORTE = (Path(__file__).resolve().parent / "CHANGELOG.md", Path(__file__).resolve().parent.parent / "CHANGELOG.md")
KOPF = re.compile(r"## (\d{1,4}\.\d{1,4}\.\d{1,4})(?: \((\d{2}\.\d{2}\.\d{4})\))?\s*")


def aus_text(text: str) -> list[dict]:
    """Versionen in der Reihenfolge der Datei mit ihren Einträgen. „Nächste Version“ ist noch nicht ausgeliefert und fehlt deshalb."""
    versionen: list[dict] = []
    punkte = None  # Liste, zu der die nächsten Einträge gehören
    for zeile in text.replace("`", "").splitlines():  # die App zeigt reinen Text
        if zeile.startswith("## "):
            kopf = KOPF.fullmatch(zeile)
            punkte = [] if kopf else None
            if kopf:
                versionen.append({"version": kopf[1], "datum": kopf[2], "punkte": punkte, "technisch": []})
        elif zeile.startswith("### "):
            punkte = versionen[-1]["technisch"] if punkte is not None and zeile.strip() == "### Technisch" else None
        elif punkte is not None and zeile.startswith("- "):
            punkte.append(zeile[2:].strip())
        elif punkte and zeile.startswith("  ") and zeile.strip():  # umbrochener Eintrag
            punkte[-1] += " " + zeile.strip()
    return [v for v in versionen if v["punkte"] or v["technisch"]]


def lesen(orte=ORTE) -> dict | None:
    """Installierte Version und Einträge je Version; None, wenn die Datei fehlt oder nicht lesbar ist."""
    for ort in orte:
        try:
            versionen = aus_text(ort.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError):
            continue
        if versionen:
            return {"version": __version__, "versionen": versionen}
    return None
