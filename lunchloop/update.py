# Neu für LunchLoop (Etappe 5): Update-Prüfung gegen die GitHub-Releases dieses Repos. Sendet nichts außer der Anfrage selbst.
"""Fragt höchstens einmal am Tag nach der neuesten Version. Installiert nie von selbst: Die App zeigt nur einen Hinweis mit Link."""

import json
import re
import urllib.request
from datetime import datetime, timedelta

from . import __version__

ADRESSE = "https://api.github.com/repos/blorbeer-cmd/LunchLoop/releases/latest"
ERLAUBT = re.compile(r"^https://github\.com/blorbeer-cmd/LunchLoop/")
ABSTAND = timedelta(hours=24)


def version_tupel(text: str) -> tuple[int, ...] | None:
    treffer = re.fullmatch(r"v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})", (text or "").strip())
    return tuple(int(t) for t in treffer.groups()) if treffer else None


def neuer(gefunden: str, aktuell: str = __version__) -> bool:
    a, b = version_tupel(gefunden), version_tupel(aktuell)
    return a is not None and b is not None and a > b


def abrufen(oeffnen=urllib.request.urlopen) -> dict | None:
    """{"version", "adresse"} der neuesten Version oder None bei Fehler/unbekanntem Format. Keine Kennung, kein Konto in der Anfrage."""
    try:
        anfrage = urllib.request.Request(ADRESSE, headers={"Accept": "application/vnd.github+json", "User-Agent": "LunchLoop-Update-Pruefung"})
        with oeffnen(anfrage, timeout=10) as antwort:
            daten = json.loads(antwort.read(200_000).decode("utf-8"))
        version, adresse = daten.get("tag_name"), daten.get("html_url")
        if version_tupel(version) is None or not isinstance(adresse, str) or not ERLAUBT.match(adresse):
            return None
        return {"version": version.lstrip("v"), "adresse": adresse}
    except (OSError, ValueError, AttributeError):
        return None


def faellig(letzte: str | None, jetzt: datetime) -> bool:
    try:
        return letzte is None or jetzt - datetime.fromisoformat(letzte) >= ABSTAND
    except ValueError:
        return True
