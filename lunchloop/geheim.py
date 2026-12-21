# Herkunft: homebase homebase/geheim.py @ db3d6a5ace599602f6f680738840e3ea269cd370: _NAME, GeheimFehler, _pruefen, Speicher, Windows, Speicherintern
# Angepasst für LunchLoop: nur der Windows-Anmeldespeicher (und die Ablage für Tests); Namen beginnen mit "lunchloop/".
# Ordnerablage, Bereiche je Datenordner und Server-Betrieb von homebase entfallen.
"""Ablage für die MensaMax-Kennwörter: ausschließlich der Windows-Anmeldespeicher (Anmeldeinformationsverwaltung).

Werte werden nie ausgegeben, protokolliert oder an die Oberfläche gegeben. Auf anderen Systemen gibt es keine Ablage:
Eine Dateiablage hätte keine Rechteprüfung, die Kennwörter lägen im Klartext.
"""

from __future__ import annotations

import os
import re

from .bestellkern.schnittstellen import GeheimFehler  # noqa: F401 - dieselbe Klasse wie im Kern (mensamax.lesen fängt sie)

PRAEFIX = "lunchloop/"
_NAME = re.compile(r"^[a-z0-9._@/-]{1,200}$")




def _pruefen(name: str) -> str:
    name = name.strip().casefold()
    if not _NAME.match(name) or ".." in name:
        raise GeheimFehler("Ungültiger Name für einen Zugang.")
    return PRAEFIX + name


class Speicher:
    """Schnittstelle: lesen (None, wenn nicht vorhanden), schreiben, loeschen."""

    def lesen(self, name: str) -> str | None:  # pragma: no cover - Schnittstelle
        raise NotImplementedError

    def schreiben(self, name: str, wert: str) -> None:  # pragma: no cover - Schnittstelle
        raise NotImplementedError

    def loeschen(self, name: str) -> bool:  # pragma: no cover - Schnittstelle
        raise NotImplementedError

    def alle_loeschen(self, praefix: str = "") -> int:  # pragma: no cover - Schnittstelle
        """Löscht alle Zugänge von LunchLoop, deren Name mit praefix beginnt ("" = alle), auch nicht mehr zugeordnete."""
        raise NotImplementedError


class Windows(Speicher):
    """Windows-Anmeldespeicher über pywin32 (wie der Prototyp)."""

    NICHT_GEFUNDEN = 1168

    def __init__(self):
        try:
            import pywintypes  # noqa: F401
            import win32cred
        except ImportError as fehler:
            raise GeheimFehler("pywin32 fehlt. Bitte LunchLoop neu installieren.") from fehler
        self._cred = win32cred

    def lesen(self, name: str) -> str | None:
        import pywintypes
        try:
            eintrag = self._cred.CredRead(_pruefen(name), self._cred.CRED_TYPE_GENERIC)
        except pywintypes.error as fehler:
            if fehler.winerror == self.NICHT_GEFUNDEN:
                return None
            raise GeheimFehler("Windows-Anmeldespeicher nicht lesbar.") from None
        return eintrag["CredentialBlob"].decode("utf-16-le")

    def schreiben(self, name: str, wert: str) -> None:
        import pywintypes
        try:
            self._cred.CredWrite({"Type": self._cred.CRED_TYPE_GENERIC, "TargetName": _pruefen(name),
                                  "UserName": "lunchloop", "CredentialBlob": wert,
                                  "Persist": self._cred.CRED_PERSIST_LOCAL_MACHINE})
        except pywintypes.error:
            raise GeheimFehler("Windows-Anmeldespeicher nicht änderbar; Zugang nicht gespeichert.") from None

    def loeschen(self, name: str) -> bool:
        import pywintypes
        try:
            self._cred.CredDelete(_pruefen(name), self._cred.CRED_TYPE_GENERIC)
        except pywintypes.error as fehler:
            if fehler.winerror == self.NICHT_GEFUNDEN:
                return False
            raise GeheimFehler("Windows-Anmeldespeicher nicht änderbar.") from None
        return True

    def alle_loeschen(self, praefix: str = "") -> int:
        import pywintypes
        anfang = _pruefen(praefix) if praefix else PRAEFIX
        try:
            eintraege = self._cred.CredEnumerate(anfang + "*", 0) or []
        except pywintypes.error as fehler:
            if fehler.winerror == self.NICHT_GEFUNDEN:
                return 0
            raise GeheimFehler("Windows-Anmeldespeicher nicht lesbar.") from None
        anzahl = 0
        for eintrag in eintraege:
            name = eintrag["TargetName"]
            if name.startswith(anfang) and eintrag["Type"] == self._cred.CRED_TYPE_GENERIC:
                try:
                    self._cred.CredDelete(name, self._cred.CRED_TYPE_GENERIC)
                except pywintypes.error:
                    raise GeheimFehler("Windows-Anmeldespeicher nicht änderbar; nicht alle Zugänge gelöscht.") from None
                anzahl += 1
        return anzahl


class Speicherintern(Speicher):
    """Nur für Tests: hält Werte im Arbeitsspeicher."""

    def __init__(self, werte: dict[str, str] | None = None):
        self.werte = {_pruefen(k): v for k, v in (werte or {}).items()}

    def lesen(self, name: str) -> str | None:
        return self.werte.get(_pruefen(name))

    def schreiben(self, name: str, wert: str) -> None:
        self.werte[_pruefen(name)] = wert

    def loeschen(self, name: str) -> bool:
        return self.werte.pop(_pruefen(name), None) is not None

    def alle_loeschen(self, praefix: str = "") -> int:
        anfang = _pruefen(praefix) if praefix else PRAEFIX
        namen = [n for n in self.werte if n.startswith(anfang)]
        for n in namen:
            del self.werte[n]
        return len(namen)


def standard() -> Speicher:
    """Windows-Anmeldespeicher; auf anderen Systemen ein verständlicher Fehler statt einer Klartext-Ablage."""
    if os.name != "nt":
        raise GeheimFehler("Kennwörter speichert LunchLoop nur im Windows-Anmeldespeicher. Bitte unter Windows starten.")
    return Windows()
