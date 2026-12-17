"""Einstellungen des Anbieters: Adresse der MensaMax-Anmeldeseite und Name der Menüzeile des Kita-Essens.

Standard sind Mensahaus (https://mensahaus.de/Login.aspx) und „Tagesessen Kita“. Andere Anbieter oder MensaMax-Instanzen
sind nur nach Absprache mit dem Betreuer erlaubt (AGENTS.md, harte Grenzen): Die Prüfung lässt deshalb nur Adressen unter
ERLAUBTE_HOSTS zu. Ein anderes Menü derselben Instanz (z. B. nach einer Umbenennung durch Mensahaus) ist einstellbar.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from urllib.parse import urlsplit

START_URL = "https://mensahaus.de/Login.aspx"
MENUE = "Tagesessen Kita"
# Menüzeilen, aus denen ein Kind sein Standardmenü wählen kann (Bezeichnungen wie bei Mensahaus; ein anderer Name lässt sich als
# Einstellung eintragen). Passt eine Zeile nicht zur Speiseplanseite, bleibt der Stand „unbekannt“ und es wird nichts gesendet.
MENUE_AUSWAHL = ("Tagesessen Kita", "Tagesessen Krippe", "Allergikeressen", "Vegetarische Alternative", "Glutenfreies Menü")
ERLAUBTE_HOSTS = frozenset({"mensahaus.de"})
_MENUE = re.compile(r"^[\w ().,+/&-]{1,60}$")


class EinstellungFehler(ValueError):
    """Ungültige Einstellung; die Meldung ist für die Oberfläche bestimmt."""


def menue_pruefen(wert) -> str:
    """Name einer Menüzeile: Typ, Länge und erlaubte Zeichen; Leerzeichen werden vereinheitlicht."""
    if not isinstance(wert, str) or not _MENUE.match(wert.strip()):
        raise EinstellungFehler("Menü: 1 bis 60 Zeichen aus Buchstaben, Ziffern, Leerzeichen und ().,+/&-.")
    return " ".join(wert.split())


@dataclass(frozen=True)
class Anbieter:
    start_url: str = START_URL
    menue: str = MENUE

    def als_parameter(self) -> dict:
        """Für mensamax.lesen und mensamax.buchen (start_url=…, menue=…)."""
        return asdict(self)


def pruefen(alt: Anbieter, eingabe) -> Anbieter:
    """Prüft eine Änderung nach Typ, Länge und erlaubten Werten."""
    if not isinstance(eingabe, dict) or not eingabe:
        raise EinstellungFehler("Bitte mindestens eine Einstellung angeben.")
    neu = asdict(alt)
    for feld, wert in eingabe.items():
        if feld == "start_url":
            if not isinstance(wert, str) or len(wert) > 200:
                raise EinstellungFehler("Adresse der Anmeldeseite: bitte eine Adresse mit höchstens 200 Zeichen.")
            try:
                teile = urlsplit(wert.strip())
                hat_port = teile.port is not None
            except ValueError:  # z. B. nicht numerischer Port oder fehlerhafte Klammern um den Host
                raise EinstellungFehler("Adresse der Anmeldeseite: keine gültige Adresse.") from None
            if teile.scheme != "https" or teile.username or teile.password or hat_port or teile.query or teile.fragment:
                raise EinstellungFehler("Adresse der Anmeldeseite: nur https ohne Zugangsdaten, Port oder Zusätze.")
            if (teile.hostname or "") not in ERLAUBTE_HOSTS:
                raise EinstellungFehler("Adresse der Anmeldeseite: LunchLoop unterstützt nur Mensahaus (mensahaus.de).")
            wert = wert.strip()
        elif feld == "menue":
            wert = menue_pruefen(wert)
        else:
            raise EinstellungFehler(f"Unbekannte Einstellung '{feld}'.")
        neu[feld] = wert
    return Anbieter(**neu)


def laden(gespeichert) -> Anbieter:
    """Gespeicherte Einstellung; Unlesbares fällt auf den Standard zurück, statt den Start zu verhindern."""
    if not isinstance(gespeichert, dict) or not gespeichert:
        return Anbieter()
    try:
        return pruefen(Anbieter(), {k: v for k, v in gespeichert.items() if k in Anbieter.__dataclass_fields__})
    except EinstellungFehler:
        return Anbieter()
