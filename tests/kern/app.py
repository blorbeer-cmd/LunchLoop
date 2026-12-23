"""Verbindung der gemeinsamen Kerntests mit LunchLoop. Einzige app-spezifische Datei in tests/kern/ (homebase hat eine eigene).

Stellt bereit: die Module des Kerns, die Speicherklasse der App, eine Ablage für erfundene Kennwörter, das Zuordnen eines Kontos
(`kind_speichern`) und den Präfix der Umgebungsvariablen für Browsertests.
"""

from lunchloop import bestellkern as kern  # noqa: F401
from lunchloop.bestellkern import (  # noqa: F401
    ablauf, abruf, anbieter, app, automatik, bestandsvergleich, buchungen, kinderzeichen, konto, mensamax, regeln, schnittstellen, seitencheck, sim,
    vorschau)
from lunchloop.geheim import Speicherintern as Ablage  # noqa: F401 - Kennwörter nur im Speicher des Tests
from lunchloop.speicher import Speicher  # noqa: F401

UMGEBUNG = "LUNCHLOOP"  # LUNCHLOOP_UI_PFLICHT, LUNCHLOOP_TEST_BROWSER, LUNCHLOOP_BROWSER_KANAL
KERN_ORDNER = "lunchloop/bestellkern"  # Ort des Kerns im Repo (Grenz- und Gleichheitsprüfungen)
APP_PAKET = "lunchloop"


def kind_speichern(speicher: Speicher, kind: str, name: str, konto, wochentage=None) -> None:
    """Kind mit MensaMax-Konto anlegen oder neu zuordnen (wochentage None: Montag bis Freitag)."""
    if wochentage is None:
        speicher.kind_speichern(kind, name, konto)
    else:
        speicher.kind_speichern(kind, name, konto, tuple(wochentage))
