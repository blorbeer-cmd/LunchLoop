# Neu für LunchLoop (Etappe 4b/5): Start der lokalen Oberfläche (Edge-App-Fenster), Hintergrundlauf der Automatik, Aufgabenplanung.
"""Startet LunchLoop. `python -m lunchloop`: Dienst auf 127.0.0.1 und Oberfläche im Edge-App-Fenster (sonst Standardbrowser).
`--hintergrund`: ohne Fenster die Automatik abarbeiten und beenden (Aufgabenplanung). `--aufgabe einrichten|entfernen`."""

import os
import sys
import threading
import time
from pathlib import Path

from . import aufgabe, benachrichtigung, fenster, geheim, server
from .bestellkern import automatik as automatik_modul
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


ADRESSDATEI = "lunchloop.adresse"


def adresse_merken(ordner: Path, adresse: str) -> None:
    """Merkt sich die Adresse der laufenden Oberfläche, damit ein zweiter Start (Verknüpfung) das Fenster wieder öffnen kann. Die Datei
    liegt im Datenordner dieses Benutzers; sie wird beim Beenden gelöscht und nur gelesen, solange die Sperre des Ordners belegt ist."""
    (ordner / ADRESSDATEI).write_text(adresse, encoding="utf-8")


def vorhandene_oeffnen(ordner: Path) -> bool:
    """Öffnet die Oberfläche des schon laufenden LunchLoop erneut. False, wenn keine gültige Adresse vorliegt."""
    try:
        adresse = (ordner / ADRESSDATEI).read_text(encoding="utf-8").strip()
    except OSError:
        return False
    if not adresse.startswith("http://127.0.0.1:"):
        return False
    fenster.oeffnen(adresse)
    return True


def startmeldung(port: int) -> str:
    """Text für die Konsole. Enthält nie das Sitzungstoken (Konsolen und Logs werden kopiert)."""
    return f"LunchLoop läuft nur auf diesem PC (Port {port}). Es öffnet sich ein Fenster; Strg+C beendet LunchLoop."


# Sekunden: so lange wartet ein Hintergrundlauf auf die geplanten Wiederholungen (alle Versuche samt Pausen plus Reserve; danach endet er, außer die Oberfläche ist offen)
HINTERGRUND_MAX = int(automatik_modul.PAUSE.total_seconds()) * automatik_modul.VERSUCHE + 15 * 60
HINTERGRUND_TAKT = 30


def hintergrund_lauf(dienst: Dienst, maximal: float = HINTERGRUND_MAX, takt: float = HINTERGRUND_TAKT, warten=None,
                     uhr=time.monotonic, beenden: threading.Event | None = None) -> str | None:
    """Arbeitet offene Buchungen und die fällige Automatik ab und endet, sobald nichts mehr wartet (oder nach `maximal` Sekunden,
    oder sofort nach „LunchLoop beenden“ in der Oberfläche: `beenden`). Gibt den Text für die Benachrichtigung zurück, oder None."""
    if warten is None:
        warten = beenden.wait if beenden is not None else time.sleep
    ende = uhr() + maximal
    ergebnis = None
    while True:
        try:
            dienst.buchungen_klaeren()
        except Exception:  # noqa: BLE001 - der nächste Durchgang versucht es erneut
            pass
        try:
            gelaufen = dienst.automatik_pruefen()
        except Exception:  # noqa: BLE001
            gelaufen = "fehler"
        if not (ergebnis == "aufgegeben" or (ergebnis in ("fertig", "nachgeholt") and gelaufen == "pause")):  # ein Ausgang geht im selben Lauf nie verloren
            ergebnis = gelaufen or ergebnis
        geplant = dienst.automatik_naechster_versuch()  # ein später geplanter Versuch (z. B. nach einem Abruffehler) hält den Lauf offen
        wartet = (gelaufen in ("spaeter", "fehler") or bool(dienst.speicher.buchungen(nur_offen=True))
                  or (geplant is not None and geplant > dienst.jetzt()))
        if not wartet or uhr() >= ende or (beenden is not None and beenden.is_set()):
            break
        warten(takt)
        if beenden is not None and beenden.is_set():
            break
    seite_neu = dienst.seitenfehler_neu()
    if seite_neu and ergebnis not in ("aufgegeben", "fertig", "nachgeholt"):  # nur ein neuer Seitenfehler; ein schon gemeldeter erscheint bei späteren Starts nicht erneut
        return benachrichtigung.TEXTE["pause"]
    if ergebnis == "pause":
        return None
    nachgeholt = dienst.nachgeholt_text()
    if ergebnis in ("aufgegeben", "fertig", "nachgeholt"):
        return benachrichtigung.text(ergebnis, dienst.automatik_offen(), nachgeholt, pause=dienst.speicher.seitencheck_laden() is not None)
    if ergebnis in ("spaeter", "fehler") or dienst.speicher.buchungen(nur_offen=True) or dienst.automatik_naechster_versuch() is not None:
        return benachrichtigung.text("spaeter", nachgeholt=nachgeholt)
    return None


def update_beim_start(dienst, hintergrund: bool) -> None:
    """Fällige Update-Prüfung gleich beim Start (nicht erst nach der ersten Minute der Hintergrundschleife). Höchstens einmal je 24 h, Fehler stören nie.
    Im Hintergrundlauf (kurzlebig) vor dem Lauf, sonst nebenher."""
    def pruefen():
        try:
            dienst.update_pruefen()
        except Exception:  # noqa: BLE001 - eine fehlgeschlagene Prüfung darf den Start nie verhindern
            pass
    if hintergrund:
        pruefen()
    else:
        threading.Thread(target=pruefen, name="update", daemon=True).start()


def _dauerhaft_warten(beenden: threading.Event) -> None:
    """Bis „LunchLoop beenden“ in der Oberfläche, Strg+C oder das Ende des Prozesses. Das Schließen des Fensters beendet LunchLoop
    nicht: Die Verknüpfung öffnet dann dasselbe LunchLoop wieder."""
    while not beenden.wait(1):  # mit Zeitlimit, damit Strg+C auch unter Windows ankommt
        pass


def main(argumente: list[str] | None = None) -> None:
    argumente = sys.argv[1:] if argumente is None else argumente
    if argumente[:1] == ["--aufgabe"] and argumente[1:2] in (["einrichten"], ["entfernen"]):
        ok = aufgabe.einrichten(sys.executable) if argumente[1] == "einrichten" else aufgabe.entfernen()
        raise SystemExit(0 if ok else 1)
    hintergrund = argumente == ["--hintergrund"]
    if argumente and not hintergrund:
        raise SystemExit("Unbekannte Angabe. Erlaubt: --hintergrund oder --aufgabe einrichten|entfernen.")
    ordner = datenordner()
    try:
        sperre = ordner_sperren(ordner)
    except LaeuftBereits:
        if hintergrund:  # die laufende App erledigt die Automatik selbst
            raise SystemExit(0) from None
        if vorhandene_oeffnen(ordner):  # Verknüpfung nach dem Schließen des Fensters: dasselbe LunchLoop wieder zeigen
            raise SystemExit(0) from None
        raise SystemExit("LunchLoop läuft schon auf diesem PC. Bitte das vorhandene Fenster benutzen.") from None
    dienst = Dienst(ordner, geheim=geheim.standard())
    http, app, _ = server.starten(dienst, port=int(os.environ.get("LUNCHLOOP_PORT", "0")))
    adresse_merken(ordner, app.startadresse())  # auch im Hintergrundlauf: ein Klick auf die Verknüpfung öffnet dann dessen Oberfläche
    try:
        update_beim_start(dienst, hintergrund)
        if hintergrund:
            text = hintergrund_lauf(dienst, beenden=app.beenden)
            if text:
                benachrichtigung.zeigen("LunchLoop", text)
            if not app.geoeffnet or app.beenden.is_set():
                return  # niemand hat die Oberfläche geöffnet oder sie hat LunchLoop beendet: fertig
            # Die Familie hat die Oberfläche während des Laufs geöffnet: LunchLoop bleibt wie bei einem normalen Start bestehen.
        else:
            print(startmeldung(app.port))
            fenster.oeffnen(app.startadresse())
        dienst.melden = lambda ergebnis: benachrichtigung.zeigen("LunchLoop", benachrichtigung.text(
            ergebnis, dienst.automatik_offen(), dienst.nachgeholt_text(), pause=dienst.speicher.seitencheck_laden() is not None))
        dienst.hintergrund_starten()
        try:
            _dauerhaft_warten(app.beenden)
        except KeyboardInterrupt:
            pass
    finally:
        try:
            (ordner / ADRESSDATEI).unlink()
        except OSError:
            pass
        dienst.hintergrund_beenden()
        http.shutdown()
        http.server_close()
        sperre.close()


if __name__ == "__main__":
    main()
