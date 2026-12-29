# Herkunft: homebase homebase/speicher.py @ 7183be85ea73ad5f394b61692d779ea577dc9793 (Methoden _verbindung, eine_transaktion, protokollieren,
# protokoll, sim_*, bestellanfrage*, anfrage_*, buchung_*, buchungen, einstellungen_*, automatik_*, bestellanfragen, essen_speichern, aufraeumen ohne Kalendertabelle, Klasse _Transaktion)
# Angepasst für LunchLoop: eigenes, kleineres Schema (Kinder mit MensaMax-Konto statt Familiendatei, kein Wochenrhythmus, keine Kalender
# und Ausnahmen); Zuordnung der Konten und gelesener Stand (daten) neu geschrieben, einschließlich Rücklesen der Simulationsbuchungen und Entwerten eines Abrufs von vor einem offenen Senden; Adresse und Menü gehören zum Kennzeichen der Quelle; daten() liest in einer Transaktion. buchung_senden speichert im Durchgang mit ungelesenen Tagen den Preis vor dem Klick und den Preishinweis (Spalte preis_hinweis, Kern 1.1.0).
"""Dauerhafte Ablage von LunchLoop (SQLite im Datenordner, später %LOCALAPPDATA%\\LunchLoop).

Kinder mit MensaMax-Konto, gelesener Bestellstand, Aktionsprotokoll der Buchungen, Einstellungen und der Zustand der Automatik.
Kennwörter liegen nie hier, sondern nur im Windows-Anmeldespeicher (geheim.py).
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from contextlib import closing, contextmanager, nullcontext
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import threading

from . import einstellungen
from .bestellkern import bestandsvergleich, kinderzeichen, regeln
from .bestellkern.konto import MensaMaxKonto

# Hinweis, den der Lesedienst (mensamax.py, MensaMaxFehler in zeigen) für eine Woche speichert, die das Portal nicht anbietet.
PORTAL_WOCHE_FEHLT = "Diese Woche ist im Portal nicht verfügbar."

DATEI = "lunchloop.sqlite3"
SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (schluessel TEXT PRIMARY KEY, wert TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS kinder (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    projekt TEXT NOT NULL,
    einrichtung TEXT NOT NULL,
    benutzer TEXT NOT NULL,
    wochentage TEXT NOT NULL,
    zuordnung TEXT NOT NULL,
    position INTEGER NOT NULL,
    menue TEXT,
    farbe TEXT,
    foto TEXT
);
CREATE TABLE IF NOT EXISTS sim_bestellungen (
    kind TEXT NOT NULL,
    datum TEXT NOT NULL,
    bestellt TEXT NOT NULL,
    anfrage_id TEXT NOT NULL,
    PRIMARY KEY (kind, datum)
);
CREATE TABLE IF NOT EXISTS sim_abbestellt (
    kind TEXT NOT NULL,
    datum TEXT NOT NULL,
    zeit TEXT NOT NULL,
    PRIMARY KEY (kind, datum)
);
CREATE TABLE IF NOT EXISTS sim_unklar (
    kind TEXT NOT NULL,
    datum TEXT NOT NULL,
    gesendet TEXT NOT NULL,
    PRIMARY KEY (kind, datum)
);
CREATE TABLE IF NOT EXISTS bestellanfragen (
    anfrage_id TEXT PRIMARY KEY,
    ergebnis TEXT NOT NULL,
    erstellt TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS buchungen (
    anfrage_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    datum TEXT NOT NULL,
    aktion TEXT NOT NULL,
    preis_cent INTEGER,
    zustand TEXT NOT NULL,
    grund TEXT,
    konto TEXT,
    manuell INTEGER NOT NULL DEFAULT 0,
    menue TEXT,
    preis_hinweis TEXT,
    geplant TEXT NOT NULL,
    gesendet TEXT,
    beendet TEXT,
    PRIMARY KEY (anfrage_id, kind, datum)
);
CREATE TABLE IF NOT EXISTS abruf_essen (
    kind TEXT NOT NULL,
    datum TEXT NOT NULL,
    abgerufen TEXT NOT NULL,
    status TEXT,
    gericht TEXT,
    preis_cent INTEGER,
    hinweis TEXT,
    konto TEXT,
    menues TEXT,
    PRIMARY KEY (kind, datum, abgerufen)
);
CREATE TABLE IF NOT EXISTS hinweise (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    zeit TEXT NOT NULL,
    kind TEXT NOT NULL,
    datum TEXT NOT NULL,
    art TEXT NOT NULL,
    text TEXT NOT NULL,
    quittiert INTEGER NOT NULL DEFAULT 0,
    UNIQUE (kind, datum, art, text)
);
CREATE TABLE IF NOT EXISTS abruf_guthaben (
    kind TEXT NOT NULL,
    abgerufen TEXT NOT NULL,
    betrag_cent INTEGER NOT NULL,
    konto TEXT,
    PRIMARY KEY (kind, abgerufen)
);
CREATE TABLE IF NOT EXISTS abruf_protokoll (
    zeit TEXT NOT NULL,
    quelle TEXT NOT NULL,
    ziel TEXT NOT NULL,
    ok INTEGER NOT NULL,
    meldung TEXT
);
CREATE TABLE IF NOT EXISTS verworfene_anfragen (
    anfrage_id TEXT PRIMARY KEY,
    verworfen TEXT NOT NULL
);
"""

# Zustände einer Buchung bei MensaMax (Aktionsprotokoll). "geplant", "gesendet" und "unklar" sind offen.
BUCHUNG_OFFEN = ("geplant", "gesendet", "unklar")
AUFBEWAHRUNG_TAGE = 365  # Löschfrist für gelesene Stände, Protokolle und abgeschlossene Aufträge (wie homebase, E7)
BUCHUNG_ZUSTAENDE = BUCHUNG_OFFEN + ("bestaetigt", "nicht_gebucht")


_BLEIBT = object()  # kind_speichern: Standardmenü, Farbe oder Foto nicht angegeben, bisherigen Wert behalten


class DatenFehler(RuntimeError):
    """Gespeicherte Daten sind unlesbar oder stammen von einer unbekannten Version."""


class Speicher:
    def __init__(self, ordner: Path | str):
        self.pfad = Path(ordner) / DATEI
        self.sperre = threading.RLock()  # Reihenfolge überall: erst diese Sperre, dann die Datenbank (BEGIN IMMEDIATE)
        self._offen = threading.local()  # gemeinsame Transaktion (eine_transaktion)
        with self._verbindung() as db:
            for befehl in filter(str.strip, SCHEMA.split(";")):
                db.execute(befehl)
            if "menue" not in [z[1] for z in db.execute("PRAGMA table_info(buchungen)")]:  # Datenbank aus einer früheren Version: gesendetes Menü nachrüsten
                db.execute("ALTER TABLE buchungen ADD COLUMN menue TEXT")
            if "preis_hinweis" not in [z[1] for z in db.execute("PRAGMA table_info(buchungen)")]:  # Datenbank aus einer früheren Version: Preishinweis des Durchgangs nachrüsten
                db.execute("ALTER TABLE buchungen ADD COLUMN preis_hinweis TEXT")
            if "menues" not in [z[1] for z in db.execute("PRAGMA table_info(abruf_essen)")]:  # Datenbank aus einer früheren Version: Menüs je Tag nachrüsten
                db.execute("ALTER TABLE abruf_essen ADD COLUMN menues TEXT")
            if "menue" not in [z[1] for z in db.execute("PRAGMA table_info(kinder)")]:  # Datenbank aus einer früheren Version: Standardmenü je Kind nachrüsten
                db.execute("ALTER TABLE kinder ADD COLUMN menue TEXT")
            for spalte in ("farbe", "foto"):  # Datenbank aus einer früheren Version: Farbe und Foto je Kind nachrüsten
                if spalte not in [z[1] for z in db.execute("PRAGMA table_info(kinder)")]:
                    db.execute(f"ALTER TABLE kinder ADD COLUMN {spalte} TEXT")
            stand = db.execute("SELECT wert FROM meta WHERE schluessel = 'schema'").fetchone()
            if stand is None:
                db.execute("INSERT INTO meta VALUES ('schema', ?)", (str(SCHEMA_VERSION),))
            elif stand[0] != str(SCHEMA_VERSION):
                raise DatenFehler(f"{self.pfad}: unbekannte Version {stand[0]}")

    # --- Kinder und MensaMax-Konten ---------------------------------------------
    def kind_speichern(self, kind: str, name: str, konto: MensaMaxKonto, wochentage: tuple[str, ...] = ("mo", "di", "mi", "do", "fr"),
                       menue=_BLEIBT, farbe=_BLEIBT, foto=_BLEIBT) -> None:
        """Legt ein Kind an oder ändert es. menue: Standardmenü des Kindes (None = das Menü aus den Einstellungen); nicht angegeben bleibt es, ebenso Farbe und Foto. Ändert sich das MensaMax-Konto, bekommt die Zuordnung eine neue Kennung: Verspätete
        Ergebnisse des alten Kontos werden dann nie gespeichert und zählen nie."""
        if konto.kind != kind:
            raise ValueError("Konto gehört zu einem anderen Kind.")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40:
            raise ValueError("Name: 1 bis 40 Zeichen.")
        if not wochentage or any(t not in regeln.WOCHENTAGE for t in wochentage) or len(set(wochentage)) != len(wochentage):
            raise ValueError("Wochentage: nur mo bis so, je einmal.")
        with self.sperre, self._verbindung() as db:
            alt = db.execute("SELECT projekt, einrichtung, benutzer, zuordnung, position, menue, farbe, foto FROM kinder WHERE id = ?", (kind,)).fetchone()
            if menue is _BLEIBT:
                menue = alt[5] if alt else None
            elif menue is not None:
                menue = einstellungen.menue_pruefen(menue)
            farbe = (alt[6] if alt else None) if farbe is _BLEIBT else kinderzeichen.farbe_pruefen(farbe)
            foto = (alt[7] if alt else None) if foto is _BLEIBT else kinderzeichen.foto_pruefen(foto)
            zuordnung = alt[3] if alt and tuple(alt[:3]) == (konto.projekt, konto.einrichtung, konto.benutzer) else secrets.token_hex(6)
            position = alt[4] if alt else db.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM kinder").fetchone()[0]
            db.execute("INSERT OR REPLACE INTO kinder (id, name, projekt, einrichtung, benutzer, wochentage, zuordnung, position, menue, farbe, foto) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (kind, name.strip(), konto.projekt, konto.einrichtung, konto.benutzer, json.dumps(list(wochentage)), zuordnung, position, menue, farbe, foto))

    def kind_entfernen(self, kind: str) -> bool:
        with self.sperre, self._verbindung() as db:
            return db.execute("DELETE FROM kinder WHERE id = ?", (kind,)).rowcount == 1

    def kinder(self) -> list[dict]:
        with self._verbindung() as db:
            zeilen = db.execute("SELECT id, name, wochentage, menue, farbe, foto FROM kinder ORDER BY position").fetchall()
        return [{"id": i, "name": n, "wochentage": json.loads(w), "menue": m, "farbe": f, "foto": b} for i, n, w, m, f, b in zeilen]

    def anbieter_parameter(self) -> dict:
        """Adresse und Menü je Kind (Standardmenü des Kindes, sonst das Menü aus den Einstellungen) aus demselben Datenbankstand,
        für mensamax.lesen und mensamax.buchen. Jede Änderung von Adresse oder Kinder-Menü macht den Vergleich mit einem früheren Stand ungleich."""
        with self.eine_transaktion():
            anbieter = self._anbieter()
            return {"start_url": anbieter.start_url, "menue": {k["id"]: k["menue"] or anbieter.menue for k in self.kinder()}}

    def _anbieter(self) -> einstellungen.Anbieter:
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'einstellungen'").fetchone()
        try:
            return einstellungen.laden(json.loads(zeile[0]) if zeile else None)
        except ValueError:
            return einstellungen.Anbieter()

    def mensamax_zuordnungen(self) -> dict[str, str]:
        """Kennung der aktuellen Zuordnung je Kind; jede neue Zuordnung eines Kontos bekommt eine neue."""
        with self._verbindung() as db:
            return {k: z for k, z in db.execute("SELECT id, zuordnung FROM kinder")}

    def _konten(self) -> tuple[MensaMaxKonto, ...]:
        with self._verbindung() as db:
            zeilen = db.execute("SELECT id, projekt, einrichtung, benutzer FROM kinder ORDER BY position").fetchall()
        return tuple(MensaMaxKonto(*z) for z in zeilen)

    def mensamax_stand(self) -> tuple[tuple, dict[str, str]]:
        """(Konten, Kennzeichen je Kind) aus demselben Datenbankstand. Der Abruf liest genau diese Konten und speichert
        mit diesem Kennzeichen; ändert sich die Zuordnung inzwischen, passt es nicht mehr und nichts wird gespeichert."""
        with self.eine_transaktion():
            konten = self._konten()
            zuordnungen = self.mensamax_zuordnungen()
            anbieter = self._anbieter()
            menues = {k["id"]: k["menue"] or anbieter.menue for k in self.kinder()}
            # Auch Adresse und Menü (je Kind) gehören zur Quelle: Nach einem Wechsel passt kein alter Abruf und keine alte Vorschau mehr.
            def quelle(kind: str) -> str:
                return hashlib.sha256(f"{anbieter.start_url}\n{menues.get(kind, anbieter.menue)}".encode()).hexdigest()[:8]
            return konten, {k.kind: k.geheimnis + f"#{zuordnungen[k.kind]}#{quelle(k.kind)}" for k in konten}

    def mensamax_kennzeichen(self) -> dict[str, str]:
        """Kennzeichen der gelesenen Quelle je Kind (Konto und Zuordnung)."""
        return self.mensamax_stand()[1]

    # --- Gelesener Stand ----------------------------------------------------------
    def daten(self) -> dict:
        """Kinder und der zuletzt gelesene Bestellstand in der Form, die buchen.py und ansicht.py erwarten. Es zählen nur Abrufe
        der aktuell zugeordneten Quelle; nach einem Wechsel des Kontos ist der Stand sofort "unbekannt"."""
        with self.eine_transaktion():  # Kinder, Zuordnungen und Abrufe aus demselben Datenbankstand
            return self._daten_lesen()

    def _daten_lesen(self) -> dict:
        kinder = self.kinder()
        kennzeichen = self.mensamax_kennzeichen()
        eintraege, guthaben = [], []
        with self._verbindung() as db:
            for kind in kinder:
                konto = kennzeichen[kind["id"]]
                zeilen = db.execute("""
                    SELECT e.datum, e.abgerufen, e.status, e.gericht, e.preis_cent, e.hinweis, e.menues FROM abruf_essen e
                    WHERE e.kind = ? AND e.konto = ? AND e.abgerufen = (SELECT abgerufen FROM abruf_essen
                          WHERE kind = e.kind AND datum = e.datum AND konto = e.konto
                          ORDER BY julianday(abgerufen) DESC LIMIT 1)
                    ORDER BY e.datum""", (kind["id"], konto)).fetchall()
                for datum, abgerufen, status, gericht, preis, hinweis, menues in zeilen:
                    eintrag = {"kind": kind["id"], "datum": date.fromisoformat(datum), "abgerufen": regeln.lokal(datetime.fromisoformat(abgerufen))}
                    eintrag["abruf_fehler"] = status is None
                    if status is None and hinweis == PORTAL_WOCHE_FEHLT:
                        eintrag["portal_fehlt"] = True  # das Portal selbst bietet diese Woche (noch) nicht an: kein Abruffehler
                    if status is not None:
                        # Ohne Angebot nennt MensaMax manchmal den Grund ("Keine Ausgabe (Betriebsferien)").
                        if status == regeln.KEIN_ANGEBOT and isinstance(hinweis, str) and hinweis.startswith("Keine Ausgabe"):
                            eintrag["keine_ausgabe"] = hinweis[:200]
                        eintrag.update(status=status, gericht=gericht)
                        if preis is not None:
                            eintrag["preis_cent"] = preis
                        eintrag.update(self._menues_lesen(menues))
                    eintraege.append(eintrag)
                # julianday rechnet den gespeicherten Offset (+01:00/+02:00) in UTC um (Zeitumstellung).
                zeile = db.execute("SELECT betrag_cent, abgerufen FROM abruf_guthaben WHERE kind = ? AND konto = ? "
                                   "ORDER BY julianday(abgerufen) DESC LIMIT 1", (kind["id"], konto)).fetchone()
                if zeile:
                    guthaben.append({"kind": kind["id"], "betrag_cent": zeile[0], "abgerufen": regeln.lokal(datetime.fromisoformat(zeile[1]))})
            self._offene_sendungen_beruecksichtigen(db, eintraege)
            self._simulation_einlesen(db, eintraege)
        return {"kinder": kinder, "essen": {"quelle": "MensaMax", "eintraege": eintraege, "guthaben": guthaben}}


    @staticmethod
    def _menues_lesen(roh) -> dict:
        """Menüs eines Tages aus der Datenbank: angebote ([{menue, gericht, preis_cent, stand}]) und bestellt_menue; unlesbar heißt keine Angabe."""
        try:
            wert = json.loads(roh) if roh else {}
            angebote = [{"menue": str(a["menue"])[:60], "gericht": a.get("gericht"), "preis_cent": a.get("preis_cent"),
                         "stand": a.get("stand") if a.get("stand") in ("bestellt", "nicht_bestellt") else None}
                        for a in wert.get("angebote", []) if isinstance(a, dict) and isinstance(a.get("menue"), str)]
            bestellt = wert.get("bestellt")
        except (ValueError, TypeError, AttributeError, KeyError):
            return {}
        return {"angebote": angebote, "bestellt_menue": bestellt if isinstance(bestellt, str) else None} if angebote else {}

    @staticmethod
    def _offene_sendungen_beruecksichtigen(db, eintraege: list[dict]) -> None:
        """Wurde für ein Kind und einen Tag gesendet und der Ausgang ist noch offen (gesendet oder unklar), ist ein Abruf von vor dem
        Senden überholt: Der Stand gilt als unbekannt, bis ein späterer Abruf gelingt oder der Eintrag geklärt ist (auch nach Neustart)."""
        gesendet = {}
        for kind, datum, zeit in db.execute("SELECT kind, datum, gesendet FROM buchungen WHERE zustand IN ('gesendet', 'unklar') "
                                            "AND gesendet IS NOT NULL").fetchall():
            neu = datetime.fromisoformat(zeit).astimezone(timezone.utc)  # Zeitachse UTC: Wanduhr ist in der Herbststunde doppelt
            gesendet[(kind, datum)] = max(neu, gesendet.get((kind, datum), neu))
        for e in eintraege:
            zeit = gesendet.get((e["kind"], e["datum"].isoformat()))
            if zeit is not None and not e["abruf_fehler"] and e["abgerufen"].astimezone(timezone.utc) <= zeit:
                e["abruf_fehler"] = True
                for feld in ("status", "gericht", "preis_cent", "keine_ausgabe", "angebote", "bestellt_menue"):
                    e.pop(feld, None)

    @staticmethod
    def _simulation_einlesen(db, eintraege: list[dict]) -> None:
        """Simulationsbuchungen (nur der Simulator schreibt sie) erscheinen beim erneuten Lesen wie ein Abruf bei MensaMax:
        bestellt, abbestellt oder ohne Antwort. Nur für Tage mit gelesenem Stand; ein Abruffehler bleibt „unbekannt“."""
        index = {(e["kind"], e["datum"].isoformat()): e for e in eintraege if not e["abruf_fehler"]}
        for tabelle, status in (("sim_bestellungen", regeln.BESTELLT), ("sim_abbestellt", regeln.ABBESTELLT)):
            for kind, datum in db.execute(f"SELECT kind, datum FROM {tabelle}").fetchall():
                if (kind, datum) in index:
                    index[(kind, datum)]["status"] = status
        for kind, datum, zeit in db.execute("SELECT kind, datum, gesendet FROM sim_unklar").fetchall():
            e = index.get((kind, datum))
            # Eine Sendung ohne Antwort macht den Stand von vor dem Senden unbekannt, bis ein späterer Abruf gelingt.
            if e is not None and e["abgerufen"].astimezone(timezone.utc) <= datetime.fromisoformat(zeit).astimezone(timezone.utc):
                e["sim"] = "keine_antwort"
                e["abruf_fehler"] = True
                for feld in ("status", "gericht", "preis_cent", "keine_ausgabe", "angebote", "bestellt_menue"):
                    e.pop(feld, None)

    def _verbindung(self):
        offen = getattr(self._offen, "db", None)
        if offen is not None:
            return nullcontext(offen)
        db = sqlite3.connect(self.pfad, timeout=10, isolation_level=None)
        db.execute("PRAGMA foreign_keys = ON")
        return _Transaktion(db)

    @contextmanager
    def eine_transaktion(self):
        """Alle Lese- und Schreibvorgänge darin laufen über eine Verbindung und werden gemeinsam
        gespeichert oder bei einem Fehler gemeinsam verworfen."""
        if getattr(self._offen, "db", None) is not None:
            yield
            return
        with self.sperre, self._verbindung() as db:  # gleiche Reihenfolge wie alle Schreibvorgänge: erst die Sperre, dann die Datenbank
            self._offen.db = db
            try:
                yield
            finally:
                self._offen.db = None

    def protokollieren(self, quelle: str, ziel: str, ok: bool, meldung: str | None, jetzt: datetime) -> None:
        with self._verbindung() as db:
            db.execute("INSERT INTO abruf_protokoll VALUES (?, ?, ?, ?, ?)",
                       (jetzt.isoformat(timespec="seconds"), quelle, ziel, int(ok), meldung))

    def protokoll(self, anzahl: int = 50) -> list[dict]:
        with self._verbindung() as db:
            zeilen = db.execute("SELECT zeit, quelle, ziel, ok, meldung FROM abruf_protokoll ORDER BY zeit DESC, rowid DESC LIMIT ?",
                                (anzahl,)).fetchall()
        return [{"zeit": z[0], "quelle": z[1], "ziel": z[2], "ok": bool(z[3]), "meldung": z[4]} for z in zeilen]

    def aufraeumen(self, jetzt: datetime) -> int:
        """Löscht gelesene Stände, Protokoll und Hinweise, die älter als ein Jahr sind, sowie abgeschlossene Aufträge desselben
        Alters (ab ihrer letzten Änderung, Zeilen und Ergebnis gemeinsam). Offene Einträge des Aktionsprotokolls (geplant, gesendet,
        unklar) bleiben immer, mit allen Zeilen ihres Auftrags (aus homebase speicher.aufraeumen, E7)."""
        grenze = (jetzt - timedelta(days=AUFBEWAHRUNG_TAGE)).isoformat(timespec="seconds")
        with self._verbindung() as db:
            geloescht = sum(db.execute(f"DELETE FROM {tabelle} WHERE julianday({feld}) < julianday(?)", (grenze,)).rowcount
                            for tabelle, feld in (("abruf_essen", "abgerufen"), ("abruf_guthaben", "abgerufen"),
                                                  ("abruf_protokoll", "zeit"), ("hinweise", "zeit")))
            # Ein Auftrag (Buchungszeilen und gespeichertes Ergebnis) wird nur als Ganzes gelöscht: erst wenn keine seiner Zeilen mehr
            # offen ist (sonst baut klaeren sein Ergebnis aus den übrigen Zeilen neu auf und verlöre die bestätigten Tage) und seine
            # letzte Änderung (geplant, gesendet oder beendet, die späteste Zeile) älter als ein Jahr ist. So zählt ein spät geklärter
            # Auftrag ab seiner Klärung, und Meldungen und Ergebnis verschwinden gemeinsam (Review PR #37).
            fertig = ("SELECT anfrage_id FROM buchungen GROUP BY anfrage_id HAVING SUM(zustand IN ('geplant', 'gesendet', 'unklar')) = 0 "
                      "AND MAX(julianday(COALESCE(beendet, gesendet, geplant))) < julianday(?)")
            db.execute(f"DELETE FROM bestellanfragen WHERE anfrage_id IN ({fertig})", (grenze,))
            geloescht += db.execute(f"DELETE FROM buchungen WHERE anfrage_id IN ({fertig})", (grenze,)).rowcount
            # Ergebnisse ohne Buchungszeilen (z. B. ein Automatik-Lauf ohne Klick) nach ihrem eigenen Alter.
            db.execute("DELETE FROM bestellanfragen WHERE julianday(erstellt) < julianday(?) AND anfrage_id NOT IN "
                       "(SELECT anfrage_id FROM buchungen)", (grenze,))
        return geloescht

    def sim_buchen(self, kind: str, datum: str, anfrage_id: str, jetzt: datetime) -> None:
        """Simulationsbuchung; eine zweite Buchung desselben Tages ändert nichts."""
        with self._verbindung() as db:
            db.execute("DELETE FROM sim_unklar WHERE kind = ? AND datum = ?", (kind, datum))
            db.execute("DELETE FROM sim_abbestellt WHERE kind = ? AND datum = ?", (kind, datum))
            db.execute("INSERT OR IGNORE INTO sim_bestellungen VALUES (?, ?, ?, ?)",
                       (kind, datum, jetzt.isoformat(timespec="seconds"), anfrage_id))

    def sim_abbestellen(self, kind: str, datum: str, jetzt: datetime) -> None:
        """Simulations-Abbestellung; eine zweite Abbestellung desselben Tages ändert nichts."""
        with self._verbindung() as db:
            db.execute("DELETE FROM sim_unklar WHERE kind = ? AND datum = ?", (kind, datum))
            db.execute("DELETE FROM sim_bestellungen WHERE kind = ? AND datum = ?", (kind, datum))
            db.execute("INSERT OR IGNORE INTO sim_abbestellt VALUES (?, ?, ?)", (kind, datum, jetzt.isoformat(timespec="seconds")))

    def sim_unklar(self, kind: str, datum: str, jetzt: datetime) -> None:
        with self._verbindung() as db:
            db.execute("INSERT OR IGNORE INTO sim_unklar VALUES (?, ?, ?)", (kind, datum, jetzt.isoformat(timespec="seconds")))

    def bestellanfrage_laden(self, anfrage_id: str) -> dict | None:
        with self._verbindung() as db:
            zeile = db.execute("SELECT ergebnis FROM bestellanfragen WHERE anfrage_id = ?", (anfrage_id,)).fetchone()
        return json.loads(zeile[0]) if zeile else None

    def buchung_planen(self, anfrage_id: str, aktion: str, zeilen: list[tuple], jetzt: datetime,
                       konten: dict[str, str] | None = None) -> str | None:
        """Legt je Kind und Tag einen Eintrag "geplant" an (alles oder nichts). Gibt einen Grund zurück, wenn nichts geplant wurde:
        Für ein Kind und einen Tag ist noch eine andere Aktion offen. Dieselbe Kennung legt nie zweimal an (sie führt nie ein
        zweites Mal aus). zeilen: (Kind, Datum, Preis) oder (Kind, Datum, Preis, Menü); das Menü bleibt gespeichert, damit das
        spätere Nachlesen nur genau dieses Menü als Erfolg bestätigt."""
        zeit = jetzt.isoformat(timespec="seconds")
        with self.sperre, self._verbindung() as db:
            if db.execute("SELECT 1 FROM buchungen WHERE anfrage_id = ?", (anfrage_id,)).fetchone():
                return "Diese Kennung wurde schon verwendet."
            for kind, datum, *_ in zeilen:
                offen = db.execute("SELECT 1 FROM buchungen WHERE kind = ? AND datum = ? AND zustand IN ('geplant', 'gesendet', 'unklar')",
                                   (kind, datum)).fetchone()
                if offen:
                    return (f"Für {datum} ist noch eine Bestellung oder Abbestellung offen. Bitte zuerst warten, bis LunchLoop sie "
                            "bei MensaMax geklärt hat (Abruf), oder in MensaMax prüfen.")
            for kind, datum, preis, *menue in zeilen:
                db.execute("INSERT INTO buchungen (anfrage_id, kind, datum, aktion, preis_cent, zustand, konto, menue, geplant) "
                           "VALUES (?, ?, ?, ?, ?, 'geplant', ?, ?, ?)",
                           (anfrage_id, kind, datum, aktion, preis, (konten or {}).get(kind), menue[0] if menue else None, zeit))
        return None

    def buchung_senden(self, anfrage_id: str, kind: str, datum: str, jetzt: datetime, preis_cent: int | None | object = ...,
                       preis_hinweis: str | None = None) -> None:
        """"geplant" -> "gesendet", unmittelbar bevor der Klick ausgelöst wird. Ohne diesen Zustand wird nie gesendet.
        preis_cent (nur angegeben im Durchgang mit ungelesenen Tagen, Kern 1.1.0): der Preis, den MensaMax vor dem Klick zeigte; er
        ersetzt den Preis der Vorschau im selben Schritt, zusammen mit dem Hinweis auf eine Abweichung (preis_hinweis). So bleibt der
        angenommene Preis auch erhalten, wenn danach der Browser ausfällt oder die App beendet wird."""
        preis = () if preis_cent is ... else (preis_cent, preis_hinweis)
        setzen = ", preis_cent = ?, preis_hinweis = ?" if preis else ""
        with self.sperre, self._verbindung() as db:
            geaendert = db.execute(f"UPDATE buchungen SET zustand = 'gesendet', gesendet = ?{setzen} WHERE anfrage_id = ? AND kind = ? AND datum = ? "
                                   "AND zustand = 'geplant'", (jetzt.isoformat(timespec="seconds"), *preis, anfrage_id, kind, datum)).rowcount
        if geaendert != 1:
            raise RuntimeError("Buchung nicht im Zustand 'geplant'.")

    def buchung_setzen(self, anfrage_id: str, kind: str, datum: str, zustand: str, grund: str | None, jetzt: datetime,
                       nur_aus: tuple[str, ...] = BUCHUNG_OFFEN, manuell: bool = False) -> bool:
        """Setzt den Zustand eines offenen Eintrags (nur aus den angegebenen Zuständen). manuell: Der Ausgang ist nur in MensaMax
        selbst zu klären (z. B. weitere Tage geändert); das Nachlesen bestätigt ihn nie als Erfolg."""
        if zustand not in BUCHUNG_ZUSTAENDE:
            raise ValueError(zustand)
        platz = ", ".join("?" * len(nur_aus))
        beendet = jetzt.isoformat(timespec="seconds") if zustand not in BUCHUNG_OFFEN else None
        with self.sperre, self._verbindung() as db:
            return db.execute(f"UPDATE buchungen SET zustand = ?, grund = ?, beendet = ?, manuell = ? WHERE anfrage_id = ? AND kind = ? "
                              f"AND datum = ? AND zustand IN ({platz})",
                              (zustand, grund, beendet, int(manuell), anfrage_id, kind, datum, *nur_aus)).rowcount == 1

    def buchungen(self, anfrage_id: str | None = None, nur_offen: bool = False) -> list[dict]:
        bedingung, werte = [], []
        if anfrage_id is not None:
            bedingung.append("anfrage_id = ?")
            werte.append(anfrage_id)
        if nur_offen:
            bedingung.append("zustand IN ('geplant', 'gesendet', 'unklar')")
        with self._verbindung() as db:
            zeilen = db.execute("SELECT anfrage_id, kind, datum, aktion, preis_cent, zustand, grund, konto, manuell, geplant, gesendet, beendet, menue, preis_hinweis FROM buchungen"
                                + (" WHERE " + " AND ".join(bedingung) if bedingung else "") + " ORDER BY geplant, kind, datum", werte).fetchall()
        felder = ("anfrage_id", "kind", "datum", "aktion", "preis_cent", "zustand", "grund", "konto", "manuell", "geplant", "gesendet", "beendet", "menue", "preis_hinweis")
        return [dict(zip(felder, z)) for z in zeilen]

    def letzte_auftraege(self, anzahl: int) -> list[tuple[str, str]]:
        """Kennungen der zuletzt geplanten Aufträge (neueste zuerst) mit dem Zeitpunkt der Planung (auch Automatik-Kennungen)."""
        with self._verbindung() as db:
            zeilen = db.execute("SELECT anfrage_id, MAX(geplant) AS zeit FROM buchungen GROUP BY anfrage_id "
                                "ORDER BY zeit DESC, anfrage_id DESC LIMIT ?", (anzahl,)).fetchall()
        return [(a, z) for a, z in zeilen]

    def frist_gemeldet(self, grund_anfang: str) -> frozenset[tuple[str, str]]:
        """(Kind, ISO-Datum) aller Abbestellungen, die MensaMax mit der Rückfrage zur abgelaufenen Bestellfrist beantwortet hat
        (LunchLoop wählte „Nein“, Grund beginnt mit grund_anfang). Maßgeblich ist nur der letzte Abbestellversuch je Kind und Tag:
        Blieb danach ein „Ja“ ohne Wirkung, empfiehlt LunchLoop kein weiteres „Trotzdem abbestellen“, sondern einen Blick in MensaMax."""
        with self._verbindung() as db:
            zeilen = db.execute("SELECT kind, datum, zustand, grund FROM buchungen WHERE aktion = 'abbestellen' "
                                "ORDER BY geplant, rowid").fetchall()
        letzter = {(k, d): (z, g or "") for k, d, z, g in zeilen}
        return frozenset(schluessel for schluessel, (z, g) in letzter.items()
                         if z == "nicht_gebucht" and g.startswith(grund_anfang))

    def bestellanfrage_ersetzen(self, anfrage_id: str, ergebnis: dict, jetzt: datetime) -> None:
        with self._verbindung() as db:
            db.execute("INSERT OR REPLACE INTO bestellanfragen VALUES (?, ?, ?)",
                       (anfrage_id, json.dumps(ergebnis), jetzt.isoformat(timespec="seconds")))

    def bestellanfrage_speichern(self, anfrage_id: str, ergebnis: dict, jetzt: datetime) -> None:
        with self._verbindung() as db:
            db.execute("INSERT OR IGNORE INTO bestellanfragen VALUES (?, ?, ?)",
                       (anfrage_id, json.dumps(ergebnis), jetzt.isoformat(timespec="seconds")))

    def anfrage_klaeren(self, anfrage_id: str, jetzt: datetime) -> dict | None:
        """Gespeichertes Ergebnis eines Auftrags oder, falls es keines gibt, die Kennung dauerhaft verwerfen
        (Rückgabe None). Beides in einer Schreibtransaktion, damit keine Buchung dazwischen speichert."""
        with self._verbindung() as db:
            zeile = db.execute("SELECT ergebnis FROM bestellanfragen WHERE anfrage_id = ?", (anfrage_id,)).fetchone()
            if zeile:
                return json.loads(zeile[0])
            db.execute("INSERT OR IGNORE INTO verworfene_anfragen VALUES (?, ?)", (anfrage_id, jetzt.isoformat(timespec="seconds")))
        return None

    def anfrage_verworfen(self, anfrage_id: str) -> bool:
        with self._verbindung() as db:
            return db.execute("SELECT 1 FROM verworfene_anfragen WHERE anfrage_id = ?", (anfrage_id,)).fetchone() is not None

    def einstellungen_laden(self) -> dict | None:
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'einstellungen'").fetchone()
        return json.loads(zeile[0]) if zeile else None

    def einstellungen_speichern(self, werte: dict) -> None:
        with self.sperre, self._verbindung() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES ('einstellungen', ?)", (json.dumps(werte),))

    def darstellung_laden(self) -> str:
        """Gewählte Darstellung: "system", "hell" oder "dunkel" (Standard "system")."""
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'darstellung'").fetchone()
        return zeile[0] if zeile and zeile[0] in ("system", "hell", "dunkel") else "system"

    def darstellung_speichern(self, wert: str) -> None:
        if wert not in ("system", "hell", "dunkel"):
            raise ValueError("Darstellung: system, hell oder dunkel.")
        with self.sperre, self._verbindung() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES ('darstellung', ?)", (wert,))

    def meta_json(self, schluessel: str) -> dict | None:
        """Kleiner JSON-Wert aus der Tabelle meta (z. B. Erststart, Update-Stand). Beschädigt = nicht vorhanden."""
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = ?", (schluessel,)).fetchone()
        try:
            wert = json.loads(zeile[0]) if zeile else None
        except (TypeError, ValueError):
            return None
        return wert if isinstance(wert, dict) else None

    def meta_json_speichern(self, schluessel: str, wert: dict) -> None:
        with self.sperre, self._verbindung() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (schluessel, json.dumps(wert)))

    def automatik_laden(self) -> dict | None:
        """Einstellung „Automatisch bestellen“ (eigener Eintrag, damit ältere Versionen die übrigen Einstellungen weiter lesen)."""
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'automatik'").fetchone()
        try:
            return json.loads(zeile[0]) if zeile else None
        except (TypeError, ValueError):  # beschädigt: die Automatik startet ausgeschaltet, die App startet trotzdem
            return None

    def automatik_speichern(self, werte: dict) -> None:
        with self.sperre, self._verbindung() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES ('automatik', ?)", (json.dumps(werte),))
            db.execute("INSERT OR REPLACE INTO meta VALUES ('automatik_rev', ?)", (str(self._revision(db) + 1),))

    def automatik_revision(self) -> int:
        """Zähler, der bei jedem Speichern der Automatik steigt (erkennt Änderungen aus einem anderen Fenster, auch Ein→Aus→Ein)."""
        with self._verbindung() as db:
            return self._revision(db)

    @staticmethod
    def _revision(db) -> int:
        zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'automatik_rev'").fetchone()
        try:
            return int(zeile[0]) if zeile else 0
        except (TypeError, ValueError):
            return 0

    def automatik_woche(self) -> dict | None:
        """Lauf der Automatik in der zuletzt bearbeiteten Kalenderwoche: {"woche": Montag, "kennung", "abgeschlossen"}. Wird vor dem
        ersten möglichen Senden gespeichert, damit ein Neustart den Lauf wiedererkennt."""
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'automatik_woche'").fetchone()
        try:
            wert = json.loads(zeile[0]) if zeile else None
        except (TypeError, ValueError):
            return None
        return wert if isinstance(wert, dict) and isinstance(wert.get("woche"), str) else None

    def automatik_woche_setzen(self, wert: dict) -> None:
        with self.sperre, self._verbindung() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES ('automatik_woche', ?)", (json.dumps(wert),))

    def automatik_wartet(self) -> dict | None:
        """Fehlversuche der Automatik je noch offener Zielwoche, Wartefrist und Meldung (überdauert einen Neustart):
        {"versuche": {Zielwoche: Anzahl}, "naechster", "meldung"} oder None."""
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'automatik_wartet'").fetchone()
        try:
            wert = json.loads(zeile[0]) if zeile else None
        except (TypeError, ValueError):
            return None
        return wert if isinstance(wert, dict) else None

    def automatik_wartet_setzen(self, wert: dict | None) -> None:
        with self.sperre, self._verbindung() as db:
            if wert is None:
                db.execute("DELETE FROM meta WHERE schluessel = 'automatik_wartet'")
            else:
                db.execute("INSERT OR REPLACE INTO meta VALUES ('automatik_wartet', ?)", (json.dumps(wert),))

    def warteschlange_laden(self) -> list[list[str]]:
        """Bestellungen, die beim Ende der App noch in der Warteschlange standen (Bestellkern)."""
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'warteschlange'").fetchone()
        try:
            wert = json.loads(zeile[0]) if zeile else []
        except (TypeError, ValueError):
            return []
        return [e for e in wert if isinstance(e, list) and all(isinstance(k, str) for k in e)] if isinstance(wert, list) else []

    def warteschlange_setzen(self, kennungen: list[list[str]]) -> None:
        with self.sperre, self._verbindung() as db:
            if kennungen:
                db.execute("INSERT OR REPLACE INTO meta VALUES ('warteschlange', ?)", (json.dumps(kennungen),))
            else:
                db.execute("DELETE FROM meta WHERE schluessel = 'warteschlange'")

    def bestellanfragen(self, praefix: str, anzahl: int) -> list[tuple[str, dict, str]]:
        """Die neuesten gespeicherten Ergebnisse, deren Kennung mit `praefix` beginnt: (Kennung, Ergebnis, erstellt)."""
        muster = "".join(f"[{z}]" if z in "*?[" else z for z in praefix) + "*"  # GLOB unterscheidet Groß- und Kleinschreibung
        with self._verbindung() as db:
            zeilen = db.execute("SELECT anfrage_id, ergebnis, erstellt FROM bestellanfragen WHERE anfrage_id GLOB ? "
                                "ORDER BY erstellt DESC, anfrage_id DESC LIMIT ?", (muster, anzahl)).fetchall()
        return [(a, json.loads(e), z) for a, e, z in zeilen]

    def essen_speichern(self, kind: str, tage: list[dict], guthaben_cent: int | None, jetzt: datetime, konto: str) -> bool:
        """tage: [{"datum": date, "status": str | None (unbekannt), "gericht", "preis_cent", "hinweis"}].
        konto: gelesenes MensaMax-Konto (MensaMaxKonto.geheimnis). Gehört es inzwischen nicht mehr zu diesem Kind
        (Einstellungen während des Abrufs geändert), wird nichts gespeichert (False)."""
        zeit = jetzt.isoformat(timespec="seconds")
        with self.eine_transaktion(), self._verbindung() as db:
            if self.mensamax_kennzeichen().get(kind) != konto:
                return False
            self._bestand_vergleichen(db, kind, tage, konto, zeit)
            for t in tage:
                menues = json.dumps({"angebote": t["angebote"], "bestellt": t.get("bestellt_menue")}) if t.get("angebote") else None
                db.execute("INSERT OR REPLACE INTO abruf_essen (kind, datum, abgerufen, status, gericht, preis_cent, hinweis, konto, menues) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           (kind, t["datum"].isoformat(), zeit, t.get("status"), t.get("gericht"), t.get("preis_cent"),
                            t.get("hinweis"), konto, menues))
            if guthaben_cent is not None:
                db.execute("INSERT OR REPLACE INTO abruf_guthaben VALUES (?, ?, ?, ?)", (kind, zeit, guthaben_cent, konto))
        return True


    def _bestand_vergleichen(self, db, kind: str, tage: list[dict], konto: str, zeit: str) -> None:
        """Vergleicht die neu gelesenen Tage mit dem letzten Stand dieses Kontos und merkt sich Hinweise (bestandsvergleich.py)."""
        alt = {}
        for datum, abgerufen, status, preis, hinweis in db.execute("""
                SELECT e.datum, e.abgerufen, e.status, e.preis_cent, e.hinweis FROM abruf_essen e
                WHERE e.kind = ? AND e.konto = ? AND e.datum BETWEEN ? AND ?
                  AND e.abgerufen = (SELECT abgerufen FROM abruf_essen WHERE kind = e.kind AND datum = e.datum AND konto = e.konto
                                     ORDER BY julianday(abgerufen) DESC LIMIT 1)""",
                (kind, konto, min(t["datum"] for t in tage).isoformat(), max(t["datum"] for t in tage).isoformat())):
            alt[datum] = {"abgerufen": abgerufen, "status": status, "preis_cent": preis, "hinweis": hinweis}
        if not alt:
            return
        # Nur eigene Abbestellungen seit dem letzten Abruf des Tages erklären verschwundenes Essen (kein Alarm); eine eigene Bestellung nie.
        eigene = set()
        for datum, gesendet in db.execute(
                "SELECT datum, gesendet FROM buchungen WHERE kind = ? AND gesendet IS NOT NULL AND aktion = 'abbestellen'", (kind,)):
            a = alt.get(datum)
            if a is not None and datetime.fromisoformat(gesendet).astimezone(timezone.utc) >= \
                    datetime.fromisoformat(a["abgerufen"]).astimezone(timezone.utc):
                eigene.add(datum)
        for h in bestandsvergleich.vergleichen(alt, tage, eigene):
            # Dasselbe Ereignis nur einmal; tritt es nach der Quittierung erneut auf, wird der Hinweis wieder geöffnet.
            db.execute("INSERT INTO hinweise (zeit, kind, datum, art, text) VALUES (?, ?, ?, ?, ?) "
                       "ON CONFLICT (kind, datum, art, text) DO UPDATE SET quittiert = 0, zeit = excluded.zeit WHERE quittiert = 1",
                       (zeit, kind, h["datum"], h["art"], h["text"]))

    def hinweise(self, offen: bool = True) -> list[dict]:
        """Hinweise des Bestandsvergleichs, neueste zuerst; offen: nur nicht quittierte."""
        with self._verbindung() as db:
            zeilen = db.execute("SELECT id, zeit, kind, datum, art, text, quittiert FROM hinweise"
                                + (" WHERE quittiert = 0" if offen else "") + " ORDER BY id DESC").fetchall()
        return [dict(zip(("id", "zeit", "kind", "datum", "art", "text", "quittiert"), z)) for z in zeilen]

    def hinweis_speichern(self, art: str, tag: date, text: str, jetzt: datetime) -> None:
        """Hinweis der App ohne Bezug zu einem Kind (z. B. nachgeholte Wochen der Automatik); derselbe Hinweis steht nur einmal da."""
        with self.sperre, self._verbindung() as db:
            db.execute("INSERT INTO hinweise (zeit, kind, datum, art, text) VALUES (?, '', ?, ?, ?) "
                       "ON CONFLICT (kind, datum, art, text) DO UPDATE SET quittiert = 0, zeit = excluded.zeit",
                       (jetzt.isoformat(timespec="seconds"), tag.isoformat(), art, text))

    def hinweis_quittieren(self, hinweis_id: int) -> bool:
        with self.sperre, self._verbindung() as db:
            return db.execute("UPDATE hinweise SET quittiert = 1 WHERE id = ?", (hinweis_id,)).rowcount == 1

    def seitencheck_laden(self) -> dict | None:
        """Pause nach geänderter Mensahaus-Seite: {"seit", "text"} oder None (Seite in Ordnung)."""
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'seitencheck'").fetchone()
        try:
            wert = json.loads(zeile[0]) if zeile else None
        except ValueError:
            return {"seit": None, "text": "Der Zustand des Seitenchecks ist unlesbar."}  # im Zweifel pausiert
        return wert if isinstance(wert, dict) and wert.get("text") else None

    def seitencheck_setzen(self, text: str | None, jetzt: datetime) -> None:
        """Merkt sich die Pause (text) oder hebt sie auf (None). Eine bestehende Pause behält ihren Beginn."""
        with self.sperre, self._verbindung() as db:
            if text is None:
                db.execute("DELETE FROM meta WHERE schluessel = 'seitencheck'")
                return
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'seitencheck'").fetchone()
            try:
                alt = json.loads(zeile[0]) if zeile else None
            except ValueError:
                alt = None
            seit = alt["seit"] if isinstance(alt, dict) and alt.get("seit") else jetzt.isoformat(timespec="seconds")
            db.execute("INSERT OR REPLACE INTO meta VALUES ('seitencheck', ?)", (json.dumps({"seit": seit, "text": text[:400]}),))


class _Transaktion:
    """Eine Verbindung je Vorgang; alles darin wird gemeinsam gespeichert oder verworfen."""

    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def __enter__(self) -> sqlite3.Connection:
        self.db.execute("BEGIN IMMEDIATE")
        return self.db

    def __exit__(self, typ, wert, spur):
        with closing(self.db):
            if typ is None:
                self.db.execute("COMMIT")
            else:
                self.db.execute("ROLLBACK")
        return False
