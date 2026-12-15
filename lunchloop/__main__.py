# Neu für LunchLoop (Etappe 4b): Start der lokalen Oberfläche. Installer, Aufgabenplanung und Edge-App-Fenster folgen in Etappe 5.
"""Startet LunchLoop: lokaler Dienst auf 127.0.0.1 und Oberfläche im Standardbrowser. Beenden mit Strg+C."""

import os
import threading
import webbrowser
from pathlib import Path

from . import geheim, server
from .dienst import Dienst


def datenordner() -> Path:
    basis = os.environ.get("LUNCHLOOP_DATEN") or os.path.join(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share", "LunchLoop")
    ordner = Path(basis)
    ordner.mkdir(parents=True, exist_ok=True)
    return ordner


class LaeuftBereits(Exception):
    """Für diesen Datenordner läuft schon ein LunchLoop."""


def ordner_sperren(ordner: Path):
    """Sperrt den Datenordner für diesen Prozess (Rückgabe: offene Sperrdatei, bis zum Ende offen halten). Ein zweiter Start mit
    demselben Ordner würde sonst eine laufende Bestellung des ersten als „zwischendurch beendet“ abschließen."""
    datei = open(ordner / "lunchloop.sperre", "a+")
    try:
        if os.name == "nt":
            import msvcrt
            datei.seek(0)
            msvcrt.locking(datei.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(datei, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        datei.close()
        raise LaeuftBereits(str(ordner)) from None
    return datei


def startmeldung(port: int) -> str:
    """Text für die Konsole. Enthält nie das Sitzungstoken (Konsolen und Logs werden kopiert)."""
    return f"LunchLoop läuft nur auf diesem PC (Port {port}). Es öffnet sich ein Browserfenster; Strg+C beendet LunchLoop."


def main() -> None:
    ordner = datenordner()
    try:
        sperre = ordner_sperren(ordner)
    except LaeuftBereits:
        raise SystemExit("LunchLoop läuft schon auf diesem PC. Bitte das vorhandene Fenster benutzen.") from None
    dienst = Dienst(ordner, geheim=geheim.standard())
    dienst.hintergrund_starten()
    http, app, _ = server.starten(dienst, port=int(os.environ.get("LUNCHLOOP_PORT", "0")))
    print(startmeldung(app.port))
    webbrowser.open(app.startadresse())
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        dienst.hintergrund_beenden()
        http.shutdown()


if __name__ == "__main__":
    main()
