# Neu für LunchLoop (Etappe 3, kein homebase-Gegenstück).
"""Seitencheck: Was fehlt, wenn Mensahaus seine Seiten geändert hat? Reine Prüfungen ohne Klicks.

Die Prüfungen liefern nur Listen fehlender Teile; mensamax.py macht daraus einen SeitenFehler, der Klicks stoppt, und abruf.py
merkt sich die Pause der Automatik (Speicher.seitencheck_*)."""

from __future__ import annotations

import re

SEITE_GEAENDERT = "Seite geändert"  # Anfang jeder Meldung, die eine geänderte Mensahaus-Seite meldet
ANMELDEFELDER = {"tbxProjekt": "Anmeldefeld Projekt", "tbxEinrichtung": "Anmeldefeld Einrichtung",
                 "tbxBenutzername": "Anmeldefeld Benutzername", "tbxKennwort": "Anmeldefeld Kennwort", "btnLogin": "Anmeldeknopf"}
MENUEPUNKT = "Menüpunkt „Essen bestellen / stornieren“"
WOCHENANZEIGE = "Wochenanzeige"
MARKIERUNG = "Markierung „= bereits bestellt“"
AKTIONEN = "Aktionen „Bestellen“ und „Stornieren“"


def meldung(fehlt: list[str]) -> str:
    return f"{SEITE_GEAENDERT}: Bei Mensahaus fehlt {', '.join(fehlt)}. Es wird nichts gesendet, die Automatik pausiert."


def ist_seitenfehler(text) -> bool:
    return isinstance(text, str) and text.startswith(SEITE_GEAENDERT)


def anmeldefelder(page) -> list[str]:
    """Fehlende Teile der Anmeldeseite (jedes Feld muss genau einmal vorkommen)."""
    return [name for kennung, name in ANMELDEFELDER.items() if page.locator("#" + kennung).count() != 1]


def wochenseite(snapshot: dict, menue: str) -> list[str]:
    """Fehlende Teile einer gelesenen Wochenseite. Eine Woche ganz ohne Menüzellen ist kein Fehler dieser Prüfung (sie kann
    „Keine Ausgabe“ heißen; das entscheidet woche_auswerten)."""
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("items"), list):
        return ["Speiseplan"]
    fehlt = []
    if snapshot.get("marker") != "tdselected":
        fehlt.append(MARKIERUNG)
    items = snapshot["items"]
    if items:
        if not any(i.get("category") == menue for i in items):
            fehlt.append(f"Menüzeile „{menue}“")
        if any(not re.fullmatch(r"td\d{8}_\w+", str(i.get("id", ""))) for i in items):
            fehlt.append("Kennungen der Menüzellen")
    return fehlt


def aktionen(snapshot: dict, menue: str) -> list[str]:
    """Vor dem Bestellen: Mindestens eine nicht gesperrte Menüzelle der Woche muss „Bestellen“ oder „Stornieren“ anbieten.
    Fehlt das überall, ist der Aufbau der Aktionen unbekannt. (Einzelne Tage ohne Knopf, z. B. nach Fristende, prüft
    buchen_woche je Tag und nennt dort die gefundene Aufschrift.)"""
    zellen = [i for i in snapshot.get("items", []) if i.get("category") == menue and "tddisabled" not in i.get("classes", [])]
    if zellen and not any(i.get("aktionen") for i in zellen):
        return [AKTIONEN]
    return []
