# Neu für LunchLoop (Etappe 4). Ablauf und Prüfungen aus homebase homebase/server.py @ db3d6a5ace599602f6f680738840e3ea269cd370.
# Unterschiede zu homebase: nur eine Familie und nur dieser PC (kein Zugangscode, keine Rollen); gebunden an 127.0.0.1;
# Schutz gegen fremde Webseiten durch zufälliges Token im Cookie und Prüfung von Host- und Origin-Kopf.
"""Lokale Weboberfläche und JSON-Schnittstelle von LunchLoop. Hört nur auf 127.0.0.1 (nie im WLAN, Handy-Kopplung ist Etappe 7)."""

from __future__ import annotations

import json
import mimetypes
import secrets
import threading
from datetime import date, timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import changelog, einstellungen
from .bestellkern import mensamax, regeln
from .dienst import ERSTES_DATUM, LETZTES_DATUM, Dienst, antwort, fehler

STATISCH = Path(__file__).parent / "static"
MAX_KOERPER = 64 * 1024
COOKIE = "lunchloop_token"


def erlaubte_hosts(port: int) -> frozenset[str]:
    return frozenset({f"127.0.0.1:{port}", f"localhost:{port}"})


class Anwendung:
    """Verbindet Dienst, Token und Port. Das Token entsteht bei jedem Start neu und wird nur über die Startadresse ausgegeben."""

    def __init__(self, dienst: Dienst, token: str | None = None):
        self.dienst = dienst
        self.token = token or secrets.token_urlsafe(24)
        self.port = 0
        self.beenden = threading.Event()  # gesetzt nach „LunchLoop beenden“ in der Oberfläche; der Start (`__main__`) endet dann
        self.geoeffnet = False  # Wurde die Oberfläche mit gültigem Token geöffnet? (Ein Hintergrundlauf bleibt dann als normales LunchLoop bestehen.)

    def startadresse(self) -> str:
        return f"http://127.0.0.1:{self.port}/?token={self.token}"


def handler_bauen(app: Anwendung):
    class Handler(BaseHTTPRequestHandler):
        server_version = "LunchLoop"
        protocol_version = "HTTP/1.1"

        def handle(self):
            try:
                super().handle()
            except (BrokenPipeError, ConnectionResetError):  # Gegenstelle hat die Verbindung beendet: kein Fehler
                pass

        def log_message(self, *_):  # keine Zugriffsprotokolle (enthalten Adressen mit Token)
            pass

        # --- Hilfen -----------------------------------------------------------------------------------------------
        def _senden(self, status: HTTPStatus, koerper: bytes, typ: str, extra: dict | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", typ)
            self.send_header("Content-Length", str(len(koerper)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'")
            for name, wert in (extra or {}).items():
                self.send_header(name, wert)
            self.end_headers()
            self.wfile.write(koerper)

        def _json(self, status: HTTPStatus, inhalt: dict) -> None:
            self._senden(status, json.dumps(inhalt, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _host_ok(self) -> bool:
            return self.headers.get("Host", "") in erlaubte_hosts(app.port)

        def _token_ok(self) -> bool:
            for teil in self.headers.get("Cookie", "").split(";"):
                name, _, wert = teil.strip().partition("=")
                if name == COOKIE and secrets.compare_digest(wert, app.token):
                    return True
            return False

        def _herkunft_ok(self) -> bool:
            herkunft = self.headers.get("Origin")
            return herkunft is None or herkunft in {f"http://{h}" for h in erlaubte_hosts(app.port)}

        def _eingabe(self, grenze=MAX_KOERPER):
            try:
                laenge = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                laenge = -1
            if laenge < 0 or laenge > grenze:
                self.close_connection = True  # Körper wird nicht gelesen
                return None, fehler(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Die Eingabe ist zu groß.")
            if laenge == 0:
                return {}, None
            try:
                return json.loads(self.rfile.read(laenge).decode("utf-8")), None
            except (ValueError, UnicodeDecodeError):
                return None, fehler(HTTPStatus.BAD_REQUEST, "Die Eingabe ist kein gültiges JSON.")

        def _pruefen(self, schreibend: bool) -> bool:
            if not self._host_ok():
                self._json(HTTPStatus.FORBIDDEN, {"fehler": "Falsche Adresse."})
                return False
            if schreibend and not self._herkunft_ok():
                self._json(HTTPStatus.FORBIDDEN, {"fehler": "Anfrage von einer fremden Seite abgelehnt."})
                return False
            return True

        # --- Anfragen ---------------------------------------------------------------------------------------------
        def do_GET(self):
            if not self._pruefen(False):
                return
            teile = urlsplit(self.path)
            abfrage = parse_qs(teile.query, keep_blank_values=True)
            if teile.path == "/" and "token" in abfrage:
                if not secrets.compare_digest(abfrage["token"][0], app.token):
                    self._json(HTTPStatus.FORBIDDEN, {"fehler": "Dieser Link ist abgelaufen. Bitte LunchLoop neu öffnen."})
                    return
                app.geoeffnet = True
                self._senden(HTTPStatus.SEE_OTHER, b"", "text/plain",
                             {"Location": "/", "Set-Cookie": f"{COOKIE}={app.token}; HttpOnly; SameSite=Strict; Path=/"})
                return
            if teile.path.startswith("/api/"):
                if not self._token_ok():
                    self._json(HTTPStatus.UNAUTHORIZED, {"fehler": "Bitte LunchLoop über das Symbol neu öffnen."})
                    return
                status, inhalt = self._api("GET", teile.path, abfrage, None)
                self._json(status, inhalt)
                return
            if not self._token_ok():
                self._json(HTTPStatus.UNAUTHORIZED, {"fehler": "Bitte LunchLoop über das Symbol neu öffnen."})
                return
            self._datei(teile.path)

        def _schreibend(self, methode: str):
            if not self._pruefen(True):
                return
            teile = urlsplit(self.path)
            if not teile.path.startswith("/api/") or not self._token_ok():
                self._json(HTTPStatus.UNAUTHORIZED, {"fehler": "Bitte LunchLoop über das Symbol neu öffnen."})
                return
            # 200 Tage mit bis zu 60 Menüzeichen, auch als JSON-Escapes und nochmals in der Bestätigung.
            grenze = MAX_KOERPER
            if methode == "POST" and teile.path in ("/api/vorschau", "/api/bestellen", "/api/bestellen/beides"):
                grenze = 384 * 1024
            eingabe, problem = self._eingabe(grenze)
            if problem:
                self._json(*problem)
                return
            status, inhalt = self._api(methode, teile.path, parse_qs(teile.query, keep_blank_values=True), eingabe)
            self._json(status, inhalt)
            if getattr(self, "_beenden", False):  # erst nach der Antwort: die Oberfläche soll „beendet“ noch erhalten
                app.beenden.set()

        def do_POST(self):
            self._schreibend("POST")

        def do_PUT(self):
            self._schreibend("PUT")

        def do_DELETE(self):
            self._schreibend("DELETE")

        def _datei(self, pfad: str) -> None:
            name = "index.html" if pfad in ("", "/") else pfad.lstrip("/")
            ziel = (STATISCH / name).resolve()
            if STATISCH.resolve() not in ziel.parents or not ziel.is_file():
                self._json(HTTPStatus.NOT_FOUND, {"fehler": "Nicht gefunden."})
                return
            typ = mimetypes.guess_type(ziel.name)[0] or "application/octet-stream"
            if typ.startswith("text/") or typ in ("application/javascript", "application/json"):
                typ += "; charset=utf-8"
            self._senden(HTTPStatus.OK, ziel.read_bytes(), typ)

        # --- API ----------------------------------------------------------------------------------------------------
        def _api(self, methode: str, pfad: str, abfrage: dict, eingabe):
            dienst = app.dienst
            try:
                teile = [unquote(t) for t in pfad.removeprefix("/api/").strip("/").split("/")]  # ein Segment wie „woche%2F2026-12-07“ ist ein Wert
                muster = (methode, *teile)
                if muster == ("GET", "status"):
                    return antwort(HTTPStatus.OK, dienst.status())
                if muster == ("GET", "uebersicht"):
                    wochen = _ganzzahl(abfrage.get("wochen", ["1"])[0], 1, 12)
                    if wochen is None:
                        return fehler(HTTPStatus.BAD_REQUEST, "Bitte 1 bis 12 Wochen angeben.")
                    angegeben = abfrage.get("von", [None])[0]
                    if angegeben is None:
                        von = regeln.lokal(dienst.jetzt()).date()
                    else:  # ein angegebenes Datum wird geprüft, nie stillschweigend durch heute ersetzt
                        von = _datum(angegeben)
                        if von is None or not ERSTES_DATUM <= von <= LETZTES_DATUM \
                                or mensamax.montag(von) + timedelta(days=7 * wochen - 1) > LETZTES_DATUM:  # letzter angezeigter Tag
                            return fehler(HTTPStatus.BAD_REQUEST, "Bitte ein gültiges Datum im Format JJJJ-MM-TT angeben.")
                    return antwort(HTTPStatus.OK, dienst.uebersicht(von, wochen))
                if muster == ("POST", "erststart"):
                    return dienst.erststart_quittieren()
                if muster == ("PUT", "darstellung"):
                    return dienst.darstellung_speichern(eingabe)
                if muster == ("POST", "beenden"):
                    grund = dienst.beenden_anfordern()
                    if grund:
                        return fehler(HTTPStatus.CONFLICT, grund)
                    self._beenden = True
                    return antwort(HTTPStatus.OK, {"beendet": True})
                if muster == ("GET", "protokoll"):
                    return antwort(HTTPStatus.OK, {"protokoll": dienst.protokoll()})
                if muster == ("GET", "auftraege"):
                    return antwort(HTTPStatus.OK, {"auftraege": dienst.auftraege()})
                if muster == ("GET", "kinder"):
                    return antwort(HTTPStatus.OK, {"kinder": dienst.kinder_json(), "menue_auswahl": list(einstellungen.MENUE_AUSWAHL), "menue_standard": dienst.anbieter.menue})
                if muster == ("PUT", "kinder"):
                    return dienst.kind_speichern(eingabe)
                if methode == "DELETE" and teile[0] == "kinder" and len(teile) == 2:
                    zuordnung = abfrage.get("zuordnung", [None])[0]
                    if not zuordnung:  # die bestätigte Zuordnung gehört zur Anfrage: nie ein anderes Konto löschen
                        return fehler(HTTPStatus.BAD_REQUEST, "Bitte die Kennung des bestätigten Kontos angeben.")
                    return dienst.kind_entfernen(teile[1], zuordnung)
                if muster == ("GET", "einstellungen"):
                    return antwort(HTTPStatus.OK, dienst.einstellungen_json())
                if muster == ("PUT", "einstellungen"):
                    return dienst.einstellungen_speichern(eingabe)
                if muster == ("GET", "changelog"):
                    stand = changelog.lesen()
                    return antwort(HTTPStatus.OK, stand) if stand else fehler(HTTPStatus.INTERNAL_SERVER_ERROR, "Das Changelog konnte nicht gelesen werden.")
                if muster == ("GET", "abruf"):
                    return dienst.abruf_status()
                if muster == ("POST", "abruf"):
                    if not isinstance(eingabe, dict):
                        return fehler(HTTPStatus.BAD_REQUEST, "Bitte Datum und Anzahl der Wochen angeben.")
                    anzahl = eingabe.get("wochen", 1)
                    if isinstance(anzahl, bool) or not isinstance(anzahl, int):
                        return fehler(HTTPStatus.BAD_REQUEST, "Bitte die Anzahl der Wochen als Zahl angeben.")
                    return dienst.abruf_starten(eingabe.get("datum"), anzahl, eingabe.get("kind"))
                if muster == ("POST", "abruf", "abbrechen"):
                    return dienst.abruf_abbrechen((eingabe or {}).get("nr") if isinstance(eingabe, dict) else None)
                if muster == ("POST", "vorschau"):
                    return dienst.vorschau(eingabe)
                if muster in (("POST", "bestellen"), ("POST", "bestellen", "beides")):  # beides: erst abbestellen, dann bestellen
                    status, daten = (dienst.bestellen if len(teile) == 1 else dienst.beides)(eingabe)
                    dienst.abschluss_merken((eingabe or {}).get("anfrage_id") if isinstance(eingabe, dict) else None, status, daten)
                    return status, daten
                if muster == ("GET", "bestellungen"):  # laufende Aufträge mit Fortschritt, fertige ohne gezeigtes Ergebnis
                    return antwort(HTTPStatus.OK, dienst.bestellungen())
                if muster == ("POST", "abschluesse", "quittieren"):  # die Oberfläche hat den Ausgang gezeigt
                    return dienst.abschluss_quittieren((eingabe or {}).get("anfrage_id") if isinstance(eingabe, dict) else None)
                if muster == ("POST", "bestellen", "abbrechen"):  # bricht einen laufenden Auftrag ab; Gesendetes bleibt
                    return dienst.bestellung_abbrechen((eingabe or {}).get("anfrage_id") if isinstance(eingabe, dict) else None)
                if muster == ("POST", "bestellen", "fortsetzen"):  # die Reihe hält nach einer fehlenden Bestätigung an, bis jemand sie fortsetzt
                    return dienst.bestellung_fortsetzen((eingabe or {}).get("anfrage_id") if isinstance(eingabe, dict) else None)
                if methode == "GET" and teile[0] == "fortschritt" and len(teile) == 2 and 8 <= len(teile[1]) <= 64:
                    return antwort(HTTPStatus.OK, dienst.fortschritt(teile[1]))
                if methode == "GET" and teile[0] == "auftrag" and len(teile) >= 2:  # die Kennung darf einen Schrägstrich enthalten (wie beim Bestellen)
                    return dienst.auftrag_status("/".join(teile[1:]))
                if muster == ("GET", "automatik"):
                    return antwort(HTTPStatus.OK, dienst.automatik_als_json())
                if muster == ("PUT", "automatik"):
                    return dienst.automatik_speichern(eingabe)
                if methode == "POST" and teile[0] == "hinweise" and len(teile) == 3 and teile[2] == "quittieren":
                    nummer = _ganzzahl(teile[1], 1, 2 ** 31)
                    if nummer is None or not dienst.speicher.hinweis_quittieren(nummer):
                        return fehler(HTTPStatus.NOT_FOUND, "Diesen Hinweis gibt es nicht.")
                    return antwort(HTTPStatus.OK, {"hinweise": dienst.speicher.hinweise()})
                return fehler(HTTPStatus.NOT_FOUND, "Nicht gefunden.")
            except Exception:  # pragma: no cover - letzte Sicherung: nie Einzelheiten (Kennwörter) in die Antwort
                return fehler(HTTPStatus.INTERNAL_SERVER_ERROR, "Das hat nicht geklappt. Bitte erneut versuchen.")

    return Handler


def _datum(text) -> date | None:
    """Nur JJJJ-MM-TT (kein kompaktes Format, kein leerer Wert)."""
    if not isinstance(text, str) or len(text) != 10 or text[4] != "-" or text[7] != "-":
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _ganzzahl(text, von: int, bis: int) -> int | None:
    try:
        zahl = int(text)
    except (TypeError, ValueError):
        return None
    return zahl if von <= zahl <= bis else None


def starten(dienst: Dienst, port: int = 0, token: str | None = None) -> tuple[ThreadingHTTPServer, Anwendung, threading.Thread]:
    """Startet den Server auf 127.0.0.1 (Port 0: freier Port) in einem eigenen Thread."""
    app = Anwendung(dienst, token)
    server = ThreadingHTTPServer(("127.0.0.1", port), handler_bauen(app))
    server.daemon_threads = True
    app.port = server.server_address[1]
    faden = threading.Thread(target=server.serve_forever, daemon=True)
    faden.start()
    return server, app, faden
