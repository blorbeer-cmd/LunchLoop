# Neu für LunchLoop (Etappe 4). Ablauf und Prüfungen aus homebase homebase/server.py @ db3d6a5ace599602f6f680738840e3ea269cd370
# (Zustand: Abruf im Hintergrund, Vorschau und Bestellen, Klären offener Aufträge, Lauf der Automatik); ohne Rollen, Zugänge,
# Kalender, Simulator-Betrieb und Datei-Sperre (LunchLoop läuft einmal je PC, die Sperre gilt im Prozess).
"""Dienst von LunchLoop: alles, was die Oberfläche auslöst, ohne HTTP (server.py reicht es nur durch).

Ein Browserlauf gleichzeitig (browser_sperre): Abruf, Bestellen und Automatik teilen sich die Sperre. Bestellt wird nur über den
geprüften Weg aus buchen.py (Vorschau, bestätigte Einzelpreise, „gesendet“ vor dem Klick, Nachlesen). Zeit und Browser sind
einsetzbar (jetzt_fn, buchen_fn), damit Tests gegen Simulator und erfundene Seiten laufen.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time as zeit
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from http import HTTPStatus

from . import einstellungen, geheim as geheim_modul
from . import speicher as speicher_modul
from . import update as update_modul
from .bestellkern import abruf as abruf_modul
from .bestellkern import automatik as automatik_modul, buchungen as buchen_modul, mensamax, regeln
from .bestellkern import ablauf, vorschau as ansicht
from .bestellkern.ablauf import (  # noqa: F401 - bisherige Namen des Dienstes
    ANBIETER_GEAENDERT, ERSTES_DATUM, FRIST_NEIN_ANFANG, LETZTES_DATUM, bestaetigte_menues, bestaetigte_preise, bestaetigung_eingabe,
    bestell_aktion, ist_automatik_kennung, menue_name, trotz_frist_eingabe)
from .bestellkern.konto import KontoFehler, pruefen as konto_pruefen
from .bestellkern.regeln import Einstellungen
from .speicher import _BLEIBT, Speicher

ABRUF_PAUSE = 60  # Sekunden zwischen zwei Abrufen per Knopf
AUTO_KENNUNG = "Kennungen, die mit „auto-“ beginnen, sind dem automatischen Bestellen vorbehalten."
FRIST_TAGE = ("bestellen_tage_vorher", "abbestellen_tage_vorher")
FRIST_ZEIT = ("bestellen_bis", "abbestellen_bis")
FRIST_FELDER = ("mensamax_max_alter_stunden", *FRIST_TAGE, *FRIST_ZEIT)


class WirdBeendet(Exception):
    """„LunchLoop beenden“ wurde angenommen: Nichts Neues wird mehr gesendet."""


BEENDET_TEXT = "LunchLoop wird gerade beendet. Es wurde nichts gesendet."


class AuftragVerworfen(Exception):
    """Ein Auftrag kam erst an, nachdem seine Kennung als „nicht angekommen“ verworfen wurde: nichts senden."""


class Belegt(Exception):
    """Ein anderer Browserlauf (Abruf, Bestellung, Automatik) läuft gerade."""


STAND_GEAENDERT = ("Der Stand hat sich seit der Vorschau geändert. Es wurde nichts gesendet. Bitte die Vorschau neu anzeigen und "
                   "erneut bestätigen.")


def antwort(status: HTTPStatus, inhalt: dict) -> tuple[HTTPStatus, dict]:
    return status, inhalt


def fehler(status: HTTPStatus, text: str) -> tuple[HTTPStatus, dict]:
    return status, {"fehler": text}


def einstellungen_als_json(einst: Einstellungen) -> dict:
    return {"mensamax_max_alter_stunden": einst.mensamax_max_alter_stunden,
            **{feld: getattr(einst, feld) for feld in FRIST_TAGE},
            **{feld: getattr(einst, feld).strftime("%H:%M") if getattr(einst, feld) else None for feld in FRIST_ZEIT}}


def einstellungen_laden(gespeichert) -> Einstellungen:
    """Fristen und Alter des Stands aus dem gespeicherten Eintrag; Unlesbares fällt auf den Standard zurück."""
    if not isinstance(gespeichert, dict):
        return Einstellungen()
    try:
        return einstellungen_pruefen(Einstellungen(), {k: v for k, v in gespeichert.items() if k in FRIST_FELDER})
    except ValueError:
        return Einstellungen()


def einstellungen_pruefen(alt: Einstellungen, eingabe) -> Einstellungen:
    """Prüft geänderte Fristen nach Typ und erlaubtem Bereich (aus homebase, ohne Kalender)."""
    neu: dict = {}
    for feld, wert in eingabe.items():
        if feld == "mensamax_max_alter_stunden":
            if not isinstance(wert, int) or isinstance(wert, bool) or not 1 <= wert <= 168:
                raise ValueError("Höchstalter des Stands: bitte eine ganze Zahl von 1 bis 168 Stunden.")
            neu[feld] = wert
        elif feld in FRIST_TAGE:
            if wert is not None and (not isinstance(wert, int) or isinstance(wert, bool) or not 0 <= wert <= 14):
                raise ValueError("Frist: Tage vorher müssen eine ganze Zahl zwischen 0 und 14 sein.")
            neu[feld] = wert
        elif feld in FRIST_ZEIT:
            if wert in (None, ""):
                neu[feld] = None
                continue
            try:
                if not isinstance(wert, str) or len(wert) != 5:
                    raise ValueError
                neu[feld] = time.fromisoformat(wert)
            except ValueError:
                raise ValueError("Frist: Uhrzeit bitte als HH:MM angeben.") from None
        else:
            raise ValueError(f"Unbekannte Einstellung '{feld}'.")
    ergebnis = replace(alt, **neu)
    for tage, uhr in zip(FRIST_TAGE, FRIST_ZEIT):
        if (getattr(ergebnis, tage) is None) != (getattr(ergebnis, uhr) is None):
            raise ValueError("Frist: Tage vorher und Uhrzeit gemeinsam angeben oder beides leer lassen.")
    return ergebnis


def vorhandene_ids(speicher) -> set[str]:
    return {k["id"] for k in speicher.kinder()}


class Dienst:
    def __init__(self, ordner, geheim: geheim_modul.Speicher | None = None, jetzt_fn=None, kanal="msedge", buchen_fn=None, update_fn=None):
        self.ordner = ordner
        self.update_fn = update_fn or update_modul.abrufen
        self.speicher = Speicher(ordner)
        self._geheim = geheim
        self.jetzt_fest = None
        self._jetzt_fn = jetzt_fn
        self.kanal = kanal or None
        self.buchen_fn = buchen_fn
        self.abruf_pause = ABRUF_PAUSE
        self.schreib_sperre = threading.RLock()
        self.browser_sperre = threading.Lock()
        self._laufend_sperre = threading.Lock()
        self._vorgemerkt: dict[str, int] = {}  # Kennung -> Anzahl: zweiter Teil einer kombinierten Aktion, gilt bis zum Senden als laufend
        self._beides: set[str] = set()  # Gesamtkennungen laufender kombinierter Aktionen: eine parallele Kopie hört „läuft“
        self._lesen: dict[str, dict] = {}  # Kennung -> {"abbruch": Event, "fortschritt": …} solange vor dem Bestellen gelesen wird
        self._laufend: dict[str, list[list[tuple[str, str]]]] = {}
        self._abschluesse: dict[str, dict] = {}  # Kennung -> Abschluss ohne Eintrag unter „Meldungen“, bis die Oberfläche ihn gezeigt hat
        self._stopp: set[str] = set()  # Kennungen laufender Aufträge, die auf Wunsch abgebrochen werden: kein weiterer Klick
        self._beenden_angefordert = False  # nach „LunchLoop beenden“: keine neue Bestellung und kein neuer Automatik-Lauf mehr
        self._abruf_sperre = threading.Lock()
        self._abruf: dict = {"zustand": "leer"}
        self._abruf_nr = 0
        self._abruf_abbruch = threading.Event()
        self._letzter_abruf: float | None = None
        self._nachlesen_zeit: float | None = None
        self._aufgeraeumt: datetime | None = None  # Löschfrist (speicher.aufraeumen) höchstens einmal je Stunde
        self._auto_sperre = threading.Lock()
        self._auto: dict = {"laeuft": False, "ziel": None, "versuche": {}, "naechster_versuch": None, "meldung": None}
        self._hintergrund: threading.Thread | None = None
        self.melden = None  # optional: Funktion(text) für Windows-Benachrichtigungen nach Automatik-Läufen der laufenden App
        self._letzte_meldung: str | None = None
        self._beenden = threading.Event()
        self._automatik_wartet_laden()

    # --- Zeit, Einstellungen, Zugangsdaten ------------------------------------------------------------------------
    def jetzt(self) -> datetime:
        if self.jetzt_fest is not None:
            return self.jetzt_fest
        return self._jetzt_fn() if self._jetzt_fn else datetime.now(regeln.ZEITZONE)

    def geheim(self) -> geheim_modul.Speicher:
        if self._geheim is None:
            self._geheim = geheim_modul.standard()
        return self._geheim

    @property
    def einstellungen(self) -> Einstellungen:
        return einstellungen_laden(self.speicher.einstellungen_laden())

    @property
    def anbieter(self) -> einstellungen.Anbieter:
        return einstellungen.laden(self.speicher.einstellungen_laden())

    @property
    def automatik(self) -> automatik_modul.Einstellung:
        return automatik_modul.laden(self.speicher.automatik_laden())

    def einstellungen_speichern(self, eingabe) -> tuple[HTTPStatus, dict]:
        """Fristen, Höchstalter des Stands, Adresse und Menü. Alles wird vor dem Schreiben vollständig geprüft."""
        if not isinstance(eingabe, dict) or not eingabe:
            return fehler(HTTPStatus.BAD_REQUEST, "Bitte mindestens eine Einstellung angeben.")
        try:
            anbieter_felder = {k: v for k, v in eingabe.items() if k in einstellungen.Anbieter.__dataclass_fields__}
            frist_felder = {k: v for k, v in eingabe.items() if k in FRIST_FELDER}
            if set(eingabe) - set(anbieter_felder) - set(frist_felder):
                raise ValueError(f"Unbekannte Einstellung '{sorted(set(eingabe) - set(anbieter_felder) - set(frist_felder))[0]}'.")
            with self.schreib_sperre:
                alt = self.speicher.einstellungen_laden() or {}
                neu_anbieter = einstellungen.pruefen(self.anbieter, anbieter_felder) if anbieter_felder else self.anbieter
                if neu_anbieter.als_parameter() != self.anbieter.als_parameter() and self.bestellung_laeuft():
                    # Adresse und Standardmenü gelten für jeden laufenden Auftrag (Kinder ohne eigenes Menü): erst danach ändern
                    return fehler(HTTPStatus.CONFLICT, "Gerade läuft eine Bestellung bei MensaMax. Adresse und Standardmenü können erst "
                                                       "danach geändert werden. Bitte in einer Minute erneut speichern.")
                neu_fristen = einstellungen_pruefen(self.einstellungen, frist_felder) if frist_felder else self.einstellungen
                self.speicher.einstellungen_speichern({**{k: v for k, v in alt.items() if k not in FRIST_FELDER},
                                                       **neu_anbieter.als_parameter(), **einstellungen_als_json(neu_fristen)})
        except ValueError as problem:
            return fehler(HTTPStatus.BAD_REQUEST, str(problem))
        return antwort(HTTPStatus.OK, self.einstellungen_json())

    def einstellungen_json(self) -> dict:
        return {**einstellungen_als_json(self.einstellungen), **self.anbieter.als_parameter()}

    # --- Kinder und Konten ----------------------------------------------------------------------------------------
    def kinder_json(self) -> list[dict]:
        """Kinder mit Konto und Angabe, ob ein Kennwort gespeichert ist. Das Kennwort selbst verlässt den Speicher nie."""
        with self.speicher.eine_transaktion():  # Kinder und Konten aus demselben Datenbankstand; der Anmeldespeicher erst danach
            konten = {k.kind: k for k in self.speicher.mensamax_stand()[0]}
            kinder = self.speicher.kinder()
            zuordnungen = self.speicher.mensamax_zuordnungen()
        standard_menue = self.anbieter.menue
        ergebnis = []
        for kind in kinder:
            konto = konten.get(kind["id"])
            if konto is None:
                continue
            try:
                vorhanden = bool(self.geheim().lesen(konto.geheimnis))
            except geheim_modul.GeheimFehler:
                vorhanden = False
            ergebnis.append({**kind, "menue_wirksam": kind["menue"] or standard_menue, "projekt": konto.projekt, "einrichtung": konto.einrichtung, "benutzer": konto.benutzer,
                             "kennwort_vorhanden": vorhanden,
                             "zuordnung": zuordnungen.get(kind["id"])})  # undurchsichtige Kennung der konkreten Zuordnung (für Bestätigungen)
        return ergebnis

    def kind_speichern(self, eingabe) -> tuple[HTTPStatus, dict]:
        """Legt ein Kind mit MensaMax-Konto an oder ändert es. Das Kennwort wird nur geschrieben (leer: unverändert)."""
        if not isinstance(eingabe, dict) or not {"kind", "name", "projekt", "einrichtung", "benutzer"} <= set(eingabe) \
                or set(eingabe) - {"kind", "name", "projekt", "einrichtung", "benutzer", "kennwort", "wochentage", "wochentage_an", "wochentage_aus", "neu", "zuordnung", "menue"}:
            return fehler(HTTPStatus.BAD_REQUEST, "Bitte Kürzel, Name, Projekt, Einrichtung und Benutzer angeben.")
        try:
            kind = eingabe["kind"]
            with self.schreib_sperre:
                andere = tuple(k for k in self.speicher.mensamax_stand()[0] if k.kind != kind)
                konto = konto_pruefen(kind, eingabe["projekt"], eingabe["einrichtung"], eingabe["benutzer"], andere)
                vorhanden = {k["id"]: k for k in self.speicher.kinder()}.get(kind)
                if vorhanden is not None and "zuordnung" not in eingabe and eingabe.get("neu") is not True:  # Bearbeiten braucht die Kennung des geöffneten Stands
                    return fehler(HTTPStatus.BAD_REQUEST, "Bitte die Kennung des bearbeiteten Kontos angeben (Kinderliste neu laden).")
                if "zuordnung" in eingabe and (not isinstance(eingabe["zuordnung"], str) or vorhanden is None
                                               or self.speicher.mensamax_zuordnungen().get(kind) != eingabe["zuordnung"]):
                    return fehler(HTTPStatus.CONFLICT, "Das Konto dieses Kindes wurde inzwischen geändert. Bitte die Kinderliste neu laden und erneut bearbeiten.")
                if eingabe.get("neu") is True and kind in vorhandene_ids(self.speicher):
                    return fehler(HTTPStatus.CONFLICT, "Dieses Kürzel ist schon vergeben. Bitte ein anderes wählen oder das Kind ändern.")
                if ("wochentage_an" in eingabe or "wochentage_aus" in eingabe) and "wochentage" not in eingabe:
                    # Änderungen werden auf den aktuellen Stand angewendet: Eine gleichzeitige Änderung in einem anderen Fenster bleibt erhalten.
                    an, aus = eingabe.get("wochentage_an", []), eingabe.get("wochentage_aus", [])
                    if not isinstance(an, list) or not isinstance(aus, list) or vorhanden is None \
                            or not all(isinstance(t, str) and t in regeln.WOCHENTAGE for t in [*an, *aus]):
                        raise ValueError("Wochentage: nur mo bis so.")  # ungültige Kürzel werden nie stillschweigend ignoriert
                    aktuell = list(vorhanden["wochentage"])
                    wochentage = tuple(t for t in regeln.WOCHENTAGE if (t in aktuell or t in an) and t not in aus)
                    if not wochentage:
                        raise ValueError("Bitte mindestens einen Wochentag wählen.")
                elif "wochentage" in eingabe:
                    wochentage = eingabe["wochentage"]
                    if not isinstance(wochentage, list) or not wochentage:
                        raise ValueError("Bitte mindestens einen Wochentag wählen.")
                    wochentage = tuple(wochentage)
                else:  # nicht angegeben: Bestehendes bleibt, nur ein neues Kind bekommt Montag bis Freitag
                    wochentage = tuple(vorhanden["wochentage"]) if vorhanden else ("mo", "di", "mi", "do", "fr")
                name = eingabe["name"]
                if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40:
                    raise ValueError("Name: 1 bis 40 Zeichen.")
                if not all(isinstance(t, str) and t in regeln.WOCHENTAGE for t in wochentage) or len(set(wochentage)) != len(wochentage):
                    raise ValueError("Wochentage: nur mo bis so, je einmal.")
                menue = _BLEIBT
                if "menue" in eingabe:  # None oder leer: das Menü aus den Einstellungen; sonst Name einer Menüzeile
                    menue = None if eingabe["menue"] in (None, "") else einstellungen.menue_pruefen(eingabe["menue"])
                kennwort = eingabe.get("kennwort")
                if kennwort is not None and (not isinstance(kennwort, str) or len(kennwort) > 200):
                    raise ValueError("Kennwort: höchstens 200 Zeichen.")
                alt = {k.kind: k for k in self.speicher.mensamax_stand()[0]}.get(kind)
                menue_neu = menue is not _BLEIBT and vorhanden is not None and (menue or None) != (vorhanden["menue"] or None)
                if (alt is not None and alt.geheimnis != konto.geheimnis or menue_neu) and self.kind_bestellt_gerade(kind):
                    # Aus homebase: Ein laufender Auftrag hält Konto und Menü des Kindes bis zum Klick fest. Ohne diese Sperre würde er
                    # die übrigen Tage mit „Konto geändert – nichts gesendet“ abbrechen.
                    return fehler(HTTPStatus.CONFLICT, "Gerade läuft eine Bestellung bei MensaMax. Konto und Standardmenü dieses Kindes "
                                                       "können erst danach geändert werden. Bitte in einer Minute erneut speichern.")
                if not kennwort and (alt is None or alt.geheimnis != konto.geheimnis) and not self.geheim().lesen(konto.geheimnis):
                    raise ValueError("Bitte das Kennwort des MensaMax-Kontos angeben.")
                neu_geschrieben = False
                vorher_neu = None  # bisheriger Wert des überschriebenen Eintrags (z. B. beim Bearbeiten desselben Kontos)
                if kennwort:
                    vorher_neu = self.geheim().lesen(konto.geheimnis)
                    neu_geschrieben = not vorher_neu
                    self.geheim().schreiben(konto.geheimnis, kennwort)
                alter_wert = None
                alt_entfernt = alt is not None and alt.geheimnis != konto.geheimnis \
                    and not any(k.geheimnis == alt.geheimnis for k in self.speicher.mensamax_stand()[0] if k.kind != kind)

                def zuruecknehmen() -> None:
                    """Macht die Änderungen am Anmeldespeicher rückgängig: das alte Kennwort bleibt nutzbar, kein verwaister neuer Eintrag."""
                    try:
                        if alter_wert:
                            self.geheim().schreiben(alt.geheimnis, alter_wert)
                        if neu_geschrieben:
                            self.geheim().loeschen(konto.geheimnis)
                        elif vorher_neu:  # derselbe Eintrag wurde überschrieben: der bisherige Wert kommt zurück
                            self.geheim().schreiben(konto.geheimnis, vorher_neu)
                    except geheim_modul.GeheimFehler:
                        pass

                if alt_entfernt:  # Kontowechsel: das alte Kennwort wird entfernt
                    try:
                        alter_wert = self.geheim().lesen(alt.geheimnis)
                        self.geheim().loeschen(alt.geheimnis)
                    except geheim_modul.GeheimFehler as problem:
                        alter_wert = None
                        zuruecknehmen()
                        return fehler(HTTPStatus.CONFLICT, f"{problem} Das Konto wurde nicht geändert. Bitte später noch einmal versuchen.")
                try:
                    self.speicher.kind_speichern(kind, eingabe["name"], konto, wochentage, menue)
                except Exception:  # noqa: BLE001 - die Datenbank lehnt ab: die bisherige Zuordnung muss mit ihrem Kennwort bestehen bleiben
                    zuruecknehmen()
                    raise
        except (ValueError, KontoFehler, geheim_modul.GeheimFehler) as problem:  # EinstellungFehler ist ein ValueError
            return fehler(HTTPStatus.BAD_REQUEST, str(problem))
        return antwort(HTTPStatus.OK, {"kinder": self.kinder_json()})

    def kind_entfernen(self, kind: str, zuordnung: str | None = None) -> tuple[HTTPStatus, dict]:
        """Entfernt ein Kind. Mit `zuordnung` (Kennung der bestätigten Zuordnung) nur, wenn es noch genau diese Zuordnung ist."""
        with self.schreib_sperre:
            if zuordnung is not None and self.speicher.mensamax_zuordnungen().get(kind) != zuordnung:
                if kind in self.speicher.mensamax_zuordnungen():
                    return fehler(HTTPStatus.CONFLICT, "Das Konto dieses Kindes wurde inzwischen geändert. Bitte die Kinderliste neu laden und erneut bestätigen.")
            if any(b["kind"] == kind for b in self.speicher.buchungen(nur_offen=True)):
                return fehler(HTTPStatus.CONFLICT, "Für dieses Kind ist noch eine Bestellung offen. Bitte erst klären lassen.")
            alle = self.speicher.mensamax_stand()[0]
            konto = next((k for k in alle if k.kind == kind), None)
            wert = None
            if konto is not None and not any(k.geheimnis == konto.geheimnis for k in alle if k.kind != kind):
                try:  # erst das Kennwort: Scheitert das, bleibt alles unverändert und die Anfrage lässt sich wiederholen
                    wert = self.geheim().lesen(konto.geheimnis)
                    self.geheim().loeschen(konto.geheimnis)
                except geheim_modul.GeheimFehler as problem:
                    return fehler(HTTPStatus.CONFLICT, f"{problem} Das Kind wurde nicht entfernt. Bitte später noch einmal versuchen.")
            try:
                entfernt = self.speicher.kind_entfernen(kind)
            except Exception:  # noqa: BLE001 - die Datenbank lehnt ab: das Kind behält sein Kennwort
                if wert:
                    try:
                        self.geheim().schreiben(konto.geheimnis, wert)
                    except geheim_modul.GeheimFehler:
                        pass
                raise
            if not entfernt:
                return fehler(HTTPStatus.NOT_FOUND, "Dieses Kind gibt es nicht.")
        return antwort(HTTPStatus.OK, {"kinder": self.kinder_json()})

    # --- Übersicht ------------------------------------------------------------------------------------------------
    @staticmethod
    def _frist_vorbei(tag: date, aktion: str, jetzt: datetime, einst) -> bool:
        """Ob die hinterlegte Kita-Frist für den Tag abgelaufen ist. Ohne hinterlegte Frist False: dann prüft MensaMax selbst."""
        grenze = regeln.frist(tag, getattr(einst, f"{aktion}_tage_vorher"), getattr(einst, f"{aktion}_bis"))
        return grenze is not None and regeln.frist_abgelaufen(jetzt, grenze)

    def uebersicht(self, von: date, wochen: int = 1) -> dict:
        """Wochenansicht aller Kinder: je Tag Status (bestellt, nicht bestellt, kein Angebot, Stand unbekannt), Gericht, Preis und
        Abrufzeit. Ein Tag mit offenem Auftrag gilt als „Stand unbekannt“, nie als „nicht bestellt“."""
        with self.speicher.eine_transaktion():  # ein Stand: erst die offenen Aufträge, dann Essensdaten, Einstellungen und Konten
            offen = self.laufende_paare()  # ein Auftrag, der danach endet, hat seine Daten schon gespeichert und wird mitgelesen
            daten = self.speicher.daten()
            jetzt, einst = self.jetzt(), self.einstellungen
            konten = self.speicher.mensamax_kennzeichen()
            menues = self.speicher.anbieter_parameter()["menue"]
            offen |= self._ohne_nachweis(daten)
        erster = mensamax.montag(von)
        tage = [erster + timedelta(days=i) for i in range(7 * wochen)]
        kinder = []
        for kind in daten["kinder"]:
            zeilen = []
            for tag in tage:
                eintrag = regeln.essen_eintrag(daten, kind["id"], tag)
                status = regeln.UNBEKANNT if (kind["id"], tag.isoformat()) in offen else regeln.essensstatus(eintrag, jetzt, einst)
                zeilen.append({"datum": tag.isoformat(), "status": status, "gericht": (eintrag or {}).get("gericht"),
                               "preis_cent": (eintrag or {}).get("preis_cent"), "keine_ausgabe": (eintrag or {}).get("keine_ausgabe"),
                               # Menüs des Tages nur bei belastbarem Stand: angebote (Name, Gericht, Preis) und das bestellte Menü
                               # Auch an einem Tag ohne Standardmenü („kein Angebot“), wenn MensaMax andere Menüs anbietet und der Tag nicht ausfällt.
                               **({"angebote": eintrag.get("angebote", []), "bestellt_menue": eintrag.get("bestellt_menue")}
                                  if eintrag and (status in (regeln.BESTELLT, regeln.NICHT_BESTELLT)
                                                  or (status == regeln.KEIN_ANGEBOT and not eintrag.get("keine_ausgabe"))) else {}),
                               # Das Portal hat diese Woche heute als „nicht verfügbar“ gemeldet: Der Stand bleibt unbekannt, aber ein erneutes Lesen
                               # wäre heute vergeblich (am nächsten Tag taucht die Aufgabe wieder auf).
                               **({"portal_fehlt": True} if eintrag and eintrag.get("portal_fehlt")
                                  and eintrag["abgerufen"].date() == regeln.lokal(jetzt).date() else {}),
                               "gewaehlt": regeln.wochentag_kuerzel(tag) in kind["wochentage"],
                               "frist_bestellen_vorbei": self._frist_vorbei(tag, "bestellen", jetzt, einst),
                               "frist_abbestellen_vorbei": self._frist_vorbei(tag, "abbestellen", jetzt, einst),
                               "abgerufen": (eintrag or {}).get("abgerufen").isoformat(timespec="minutes") if eintrag else None})
            guthaben = next((g for g in daten["essen"]["guthaben"] if g["kind"] == kind["id"]), None)
            kinder.append({"id": kind["id"], "name": kind["name"], "menue": menues.get(kind["id"]), "tage": zeilen,
                           "konto": buchen_modul.konto_stand(konten, [kind["id"]]),  # Kennzeichen der Zuordnung, kein Zugangsdatum
                           "guthaben_cent": guthaben["betrag_cent"] if guthaben else None,
                           "guthaben_abgerufen": guthaben["abgerufen"].isoformat(timespec="minutes") if guthaben else None})
        return {"von": erster.isoformat(), "wochen": wochen, "kinder": kinder}

    def status(self) -> dict:
        """Alles für den Kopf der Oberfläche: Kinder, Pause bei geänderter Seite, offene Hinweise, Abruf, Automatik."""
        pause = self.speicher.seitencheck_laden()
        return {"kinder": self.kinder_json(), "max_essen": 200, "seitencheck": pause, "hinweise": self.speicher.hinweise(),
                "abruf": self.abruf_status()[1], "automatik": self.automatik_als_json(), "einstellungen": self.einstellungen_json(),
                "offene_buchungen": len(self.speicher.buchungen(nur_offen=True)), "jetzt": self.jetzt().isoformat(timespec="seconds"),
                "darstellung": self.speicher.darstellung_laden(), "erststart": not self.erststart_gelesen(), "update": self.update_hinweis(),
                "abschluesse": self.abschluesse(),
                "abrufbar_bis": (mensamax.montag(regeln.lokal(self.jetzt()).date()) + timedelta(weeks=abruf_modul.MENSAMAX_MAX_WOCHEN_VORAUS)).isoformat()}

    # --- Erster Start und Updates ---------------------------------------------------------------------------------
    def erststart_gelesen(self) -> bool:
        return bool((self.speicher.meta_json("erststart") or {}).get("gelesen"))

    def erststart_quittieren(self) -> tuple[HTTPStatus, dict]:
        self.speicher.meta_json_speichern("erststart", {"gelesen": True, "zeit": self.jetzt().isoformat(timespec="seconds")})
        return antwort(HTTPStatus.OK, {"erststart": False})

    def update_hinweis(self) -> dict | None:
        """Neuere Version laut letzter Prüfung ({"version", "adresse"}) oder None."""
        stand = self.speicher.meta_json("update") or {}
        gefunden = stand.get("version")
        if isinstance(gefunden, str) and update_modul.neuer(gefunden) and isinstance(stand.get("adresse"), str) \
                and update_modul.ERLAUBT.match(stand["adresse"]):
            return {"version": gefunden, "adresse": stand["adresse"]}
        return None

    def update_pruefen(self) -> None:
        """Höchstens einmal am Tag nach einer neueren Version fragen (Fehler und Funde werden gemerkt; installiert wird nie von selbst)."""
        stand = self.speicher.meta_json("update") or {}
        jetzt = self.jetzt()
        if not update_modul.faellig(stand.get("geprueft"), jetzt.replace(tzinfo=None)):
            return
        gefunden = self.update_fn() or {}
        self.speicher.meta_json_speichern("update", {"geprueft": jetzt.replace(tzinfo=None).isoformat(timespec="seconds"),
                                                     "version": gefunden.get("version") or stand.get("version"),
                                                     "adresse": gefunden.get("adresse") or stand.get("adresse")})

    def darstellung_speichern(self, eingabe) -> tuple[HTTPStatus, dict]:
        wert = eingabe.get("wert") if isinstance(eingabe, dict) and set(eingabe) == {"wert"} else None
        try:
            self.speicher.darstellung_speichern(wert)
        except ValueError as problem:
            return fehler(HTTPStatus.BAD_REQUEST, str(problem))
        return antwort(HTTPStatus.OK, {"darstellung": wert})

    def protokoll(self) -> list[dict]:
        return self.speicher.protokoll(50)

    def auftraege(self) -> list[dict]:
        """Die letzten von Hand gestarteten Bestellungen und Abbestellungen mit ihrem Stand (für „Meldungen“)."""
        liste = []
        for kennung, zeit in self.speicher.letzte_auftraege(100):
            if ist_automatik_kennung(kennung):
                continue
            if len(liste) >= 15:
                break
            status, ergebnis = self.auftrag_klaeren(kennung)
            liste.append({"id": kennung, "zeit": zeit, "status": status, **({"ergebnis": ergebnis} if status == "fertig" else {})})
        return liste

    # --- Aufträge ---------------------------------------------------------------------------------------------------
    @contextmanager
    def auftrag_laufend(self, anfrage_id: str, paare: list[tuple[str, date]]):
        """Markiert einen Versuch als laufend, bis er beendet ist (auch bei Fehlern)."""
        with self._laufend_sperre:
            if self._beenden_angefordert:
                raise WirdBeendet(anfrage_id)
            versuch = [(kind, tag.isoformat()) for kind, tag in paare]
            self._laufend.setdefault(anfrage_id, []).append(versuch)
        try:
            yield versuch
        finally:
            with self._laufend_sperre:
                versuche = self._laufend[anfrage_id]
                versuche[:] = [v for v in versuche if v is not versuch]  # nach Identität, nie den ersten wertgleichen Eintrag
                if not versuche:
                    del self._laufend[anfrage_id]
                self._stopp_aufraeumen(anfrage_id)

    @contextmanager
    def auftrag_vorgemerkt(self, anfrage_id: str):
        """Der zweite Teil einer kombinierten Aktion gilt schon als laufend, bevor er gesendet wird: Ein Nachlesen in dieser Zeit
        hört „läuft“ und verwirft ihn nicht. Anders als auftrag_laufend zählt das nicht als Versuch (ist_erster_versuch)."""
        with self._laufend_sperre:
            self._vorgemerkt[anfrage_id] = self._vorgemerkt.get(anfrage_id, 0) + 1
        try:
            yield
        finally:
            with self._laufend_sperre:
                self._vorgemerkt[anfrage_id] -= 1
                if not self._vorgemerkt[anfrage_id]:
                    del self._vorgemerkt[anfrage_id]
                self._stopp_aufraeumen(anfrage_id)

    def abschluss_merken(self, anfrage_id, status: HTTPStatus, daten: dict) -> None:
        """Hält den Ausgang eines Auftrags der Oberfläche vor, der nichts gesendet hat und deshalb nicht unter „Meldungen“ steht
        (abgelehnt, neu zu bestätigen, nach dem Lesen nichts zu bestellen). So erscheint er auch nach dem Schließen und erneuten Öffnen
        des App-Fensters als Hinweis, bis die Oberfläche ihn gezeigt hat (abschluss_quittieren; Review PR #38)."""
        if not isinstance(anfrage_id, str) or not isinstance(daten, dict):
            return
        if status == HTTPStatus.CONFLICT and isinstance(daten.get("fehler"), str):
            text = daten["fehler"]
        elif status in (HTTPStatus.OK, HTTPStatus.CREATED) and "abbestellen" not in daten and not self.speicher.buchungen(anfrage_id):
            text = "Es war kein Tag zu bestellen oder abzubestellen. Es wurde nichts gesendet."
        else:
            return
        with self._laufend_sperre:
            self._abschluesse.pop(anfrage_id, None)
            self._abschluesse[anfrage_id] = {"id": anfrage_id, "zeit": self.jetzt().isoformat(timespec="seconds"), "text": text}
            while len(self._abschluesse) > 20:
                del self._abschluesse[next(iter(self._abschluesse))]

    def abschluesse(self) -> list[dict]:
        with self._laufend_sperre:
            return [dict(a) for a in self._abschluesse.values()]

    def abschluss_quittieren(self, anfrage_id) -> tuple[HTTPStatus, dict]:
        if not isinstance(anfrage_id, str) or not 8 <= len(anfrage_id) <= 64:
            return fehler(HTTPStatus.BAD_REQUEST, "Anfrage-Kennung fehlt.")
        with self._laufend_sperre:
            self._abschluesse.pop(anfrage_id, None)
        return antwort(HTTPStatus.OK, {"quittiert": True})

    def _abbruch_sichern(self, kennungen) -> None:
        """In einer Transaktion, vor jeder Bestätigung eines Abbruchs (Review PR #38, Runden 6 bis 9): Jede betroffene Kennung, die noch
        nichts geplant oder gespeichert hat, wird dauerhaft verworfen, ob vorgemerkt oder schon als Versuch eingetragen. Eine Wiederholung
        nach einer Unterbrechung holt sie so nie nach. Die Planung prüft in derselben Speichersperre, ob die Kennung verworfen ist; ein
        Teil mit Buchungszeilen stoppt über _stopp vor dem nächsten Klick."""
        for k in kennungen:
            if not self.speicher.buchungen(k) and self.speicher.bestellanfrage_laden(k) is None:
                self.speicher.anfrage_klaeren(k, self.jetzt())

    def _stopp_aufraeumen(self, anfrage_id: str) -> None:
        """Unter _laufend_sperre: Der Abbruchwunsch gilt, solange die Kennung läuft, vorgemerkt ist oder liest."""
        if anfrage_id not in self._laufend and anfrage_id not in self._vorgemerkt and anfrage_id not in self._lesen:
            self._stopp.discard(anfrage_id)

    def _gestoppt(self, anfrage_id: str) -> bool:
        with self._laufend_sperre:
            return anfrage_id in self._stopp

    def ist_erster_versuch(self, anfrage_id: str, versuch) -> bool:
        """Von mehreren gleichzeitigen Versuchen derselben Kennung führt nur der zuerst eingetragene aus."""
        with self._laufend_sperre:
            versuche = self._laufend.get(anfrage_id, [])
            return bool(versuche) and versuche[0] is versuch

    def _anbieter_geaendert(self, anbieter: dict, kind: str) -> bool:
        """Vor dem Klick: Gilt für dieses Kind noch dieselbe Adresse und dasselbe Menü wie beim Lesen? Das Menü eines anderen Kindes
        betrifft den Klick nicht (Review PR #37)."""
        jetzt = self.speicher.anbieter_parameter()
        return jetzt["start_url"] != anbieter.get("start_url") or jetzt["menue"].get(kind) != (anbieter.get("menue") or {}).get(kind)

    def bestellung_laeuft(self) -> bool:
        """Ob gerade irgendein Auftrag (von Hand oder Automatik) läuft."""
        with self._laufend_sperre:
            return bool(self._laufend)

    def kind_bestellt_gerade(self, kind: str) -> bool:
        """Ob ein laufender Auftrag (von Hand oder Automatik) Tage dieses Kindes enthält."""
        with self._laufend_sperre:
            return any(k == kind for versuche in self._laufend.values() for versuch in versuche for k, _ in versuch)

    def auftrag_laeuft(self, anfrage_id: str) -> bool:
        with self._laufend_sperre:
            return anfrage_id in self._laufend or anfrage_id in self._vorgemerkt

    def laufende_auftraege(self) -> set[str]:
        with self._laufend_sperre:
            return set(self._laufend) | set(self._vorgemerkt)

    def beenden_anfordern(self) -> str | None:
        """Nimmt „LunchLoop beenden“ an und gibt None zurück, oder nennt den Grund, warum gerade nicht (laufende Bestellung oder
        Automatik). Prüfen und Annehmen geschehen unter beiden Sperren in einem Schritt: Danach beginnt keine Bestellung und kein
        Automatik-Lauf mehr, bis der Prozess endet. Ein Abruf liest nur und darf abbrechen."""
        with self._laufend_sperre, self._auto_sperre:  # Reihenfolge laufend → auto; umgekehrt wird nirgends verschachtelt
            if self._laufend or self._vorgemerkt or self._beides:  # auch zwischen den Teilen der kombinierten Aktion (Review PR #38)
                return "Gerade läuft eine Bestellung. Bitte warten, bis das Ergebnis da ist, und dann beenden."
            if self._auto["laeuft"]:
                return "Die Automatik bestellt gerade. Bitte in ein paar Minuten noch einmal beenden."
            self._beenden_angefordert = True
        return None

    def auftrag_versuche(self, anfrage_id: str) -> int:
        with self._laufend_sperre:
            return len(self._laufend.get(anfrage_id, []))

    def laufende_paare(self) -> set[tuple[str, str]]:
        """Tage mit unbekanntem Stand: laufende Aufträge und offene Einträge des Aktionsprotokolls."""
        with self._laufend_sperre:
            paare = {paar for versuche in self._laufend.values() for versuch in versuche for paar in versuch}
        return paare | {(b["kind"], b["datum"]) for b in self.speicher.buchungen(nur_offen=True)}

    def _ohne_nachweis(self, daten: dict) -> set[tuple[str, str]]:
        """Tage, an denen gesendet wurde, der Eintrag aber ohne belastbaren Abruf NACH dem Senden geschlossen wurde (z. B. Woche vorbei):
        Der ältere Abruf zeigt den Stand vor dem Senden und darf nie als „nicht bestellt“ gelten."""
        paare = set()
        for b in self.speicher.buchungen():
            if b["zustand"] != "nicht_gebucht" or not b["gesendet"]:
                continue
            eintrag = regeln.essen_eintrag(daten, b["kind"], date.fromisoformat(b["datum"]))
            if eintrag is None or eintrag.get("abruf_fehler") or "status" not in eintrag or eintrag["abgerufen"] <= datetime.fromisoformat(b["gesendet"]):
                paare.add((b["kind"], b["datum"]))
        return paare

    def _daten_belegt(self) -> dict:
        """Der gelesene Stand für Vorschau und Bestätigung: Ein Tag, dessen gesendete Aktion ohne Nachweis nach dem Senden geschlossen wurde,
        gilt wie in der Wochenübersicht als „Stand unbekannt“, bis ein neuer Abruf ihn belegt."""
        with self.speicher.eine_transaktion():
            daten = self.speicher.daten()
            for kind, datum in self._ohne_nachweis(daten):
                eintrag = regeln.essen_eintrag(daten, kind, date.fromisoformat(datum))
                if eintrag is not None:
                    eintrag["abruf_fehler"] = "Kein Abruf nach dem Senden – der Stand ist nur in MensaMax zu klären."
        return daten

    def buchung_ergebnis(self, anfrage_id: str) -> dict:
        ergebnis = self.speicher.bestellanfrage_laden(anfrage_id)
        if ergebnis is None or any(b["zustand"] in ("geplant", "gesendet") for b in self.speicher.buchungen(anfrage_id)):
            ergebnis = buchen_modul.ergebnis_erneuern(self.speicher, self.speicher.daten(), anfrage_id, ergebnis, self.jetzt())
        return self._einordnen(anfrage_id, ergebnis)

    @staticmethod
    def _eindeutig(ergebnis: dict) -> dict:
        """Ein Kind-Tag steht in genau einer Liste: gebucht vor unklar/Stand unbekannt vor „schon bestellt“ vor „nicht gebucht“."""
        def paare(*namen):
            return {(z["kind"], z["datum"]) for name in namen for z in ergebnis.get(name, [])}
        belegt = paare("gebucht")
        ergebnis = {**ergebnis, "unklar": [z for z in ergebnis.get("unklar", []) if (z["kind"], z["datum"]) not in belegt]}
        if "stand_unbekannt" in ergebnis:
            ergebnis["stand_unbekannt"] = [z for z in ergebnis["stand_unbekannt"] if (z["kind"], z["datum"]) not in belegt]
        belegt |= paare("unklar", "stand_unbekannt", "uebersprungen")
        ergebnis["nicht_gebucht"] = [z for z in ergebnis.get("nicht_gebucht", []) if (z["kind"], z["datum"]) not in belegt]
        return ergebnis

    def _einordnen(self, anfrage_id: str, ergebnis: dict) -> dict:
        """Ein Tag, dessen Stand nur in MensaMax zu klären oder nicht lesbar ist, ist nie „nicht gebucht“, sondern „Stand unbekannt“."""
        zeilen = self.speicher.buchungen(anfrage_id)
        daten = self.speicher.daten()
        # Gesendete Einträge, deren Ausgang nur in MensaMax zu klären ist, sind nie „nicht gebucht“ (auch nicht nach einem Kontowechsel).
        gesendet = {(b["kind"], b["datum"]) for b in zeilen if b["gesendet"] and b["manuell"]}
        ungelesen = set()  # nichts gesendet, aber der Tagesstand ist nicht lesbar (auch schon vor der Vorschau, ohne Buchungseintrag)
        for z in ergebnis.get("nicht_gebucht", []):
            eintrag = regeln.essen_eintrag(daten, z["kind"], date.fromisoformat(z["datum"]))
            if regeln.essensstatus(eintrag, self.jetzt(), self.einstellungen) == regeln.UNBEKANNT:  # dieselbe Prüfung wie die Wochenübersicht
                ungelesen.add((z["kind"], z["datum"]))
        verschoben = [z for z in ergebnis.get("nicht_gebucht", []) if (z["kind"], z["datum"]) in gesendet | ungelesen]
        if verschoben:
            ergebnis = {**ergebnis, "nicht_gebucht": [z for z in ergebnis["nicht_gebucht"] if z not in verschoben],
                        "unklar": list(ergebnis.get("unklar", [])) + [{**z, "grund": f"{automatik_modul.UNLESBAR} – {z['grund']}"} for z in verschoben]}
        return self._eindeutig(ergebnis)

    def auftrag_klaeren(self, anfrage_id: str) -> tuple[str, dict | None]:
        """Stand eines Auftrags: ("laeuft", None), ("fertig", Ergebnis) oder ("unbekannt", None). „unbekannt“ ist endgültig: Die
        Kennung wird verworfen, ein später eintreffender Versuch wird nie ausgeführt (auch nach einem Neustart)."""
        with self._laufend_sperre:
            if anfrage_id in self._laufend or anfrage_id in self._vorgemerkt:
                return "laeuft", None
        with self.speicher.eine_transaktion():
            if self.speicher.buchungen(anfrage_id):
                return "fertig", self.buchung_ergebnis(anfrage_id)
            ergebnis = self.speicher.anfrage_klaeren(anfrage_id, self.jetzt())
        # Auch ein gespeichertes Ergebnis ohne Buchungszeilen läuft durch dieselbe Einordnung wie die Bestellantwort (ungelesener Tag = unklar)
        return ("fertig", self._einordnen(anfrage_id, ergebnis)) if ergebnis is not None else ("unbekannt", None)

    def auftrag_status(self, anfrage_id) -> tuple[HTTPStatus, dict]:
        if not isinstance(anfrage_id, str) or not 8 <= len(anfrage_id) <= 64:
            return fehler(HTTPStatus.BAD_REQUEST, "Anfrage-Kennung fehlt.")
        if ist_automatik_kennung(anfrage_id):
            return fehler(HTTPStatus.BAD_REQUEST, AUTO_KENNUNG)
        status, ergebnis = self.auftrag_klaeren(anfrage_id)
        return antwort(HTTPStatus.OK, {"status": status, **({"ergebnis": ergebnis} if status == "fertig" else {})})

    def bestell_paare(self, eingabe, extra: set[str] = frozenset()) -> list[tuple[str, date]]:
        """Kind-Tag-Paare aus einem Zeitraum (kinder, von, bis, wochentage) oder einer Auswahl (tage); Prüfung im Kern."""
        return ablauf.bestell_paare(eingabe, [k["id"] for k in self.speicher.kinder()], extra)

    bestell_menues = staticmethod(ablauf.bestell_menues)

    def vorschau(self, eingabe) -> tuple[HTTPStatus, dict]:
        """Nur Vorschau: Kinder, Tage, Preise und Summe; sendet nichts. Die bestätigte Vorschau bindet Einzelpreise und Konto."""
        try:
            aktion = bestell_aktion(eingabe)
            paare = self.bestell_paare(eingabe, extra={"aktion", "konten"})
            menues = self.bestell_menues(eingabe) if aktion == "bestellen" else None
            erwartet = eingabe.get("konten")
            if not isinstance(erwartet, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in erwartet.items()):
                raise ValueError("Bitte die Auswahl mit der Kontozuordnung der Kinder senden.")
            if {kind for kind, _ in paare} - set(erwartet):
                raise ValueError("Für jedes gewählte Kind fehlt die Kontozuordnung. Bitte die Ansicht neu laden und die Tage neu ankreuzen.")
        except ValueError as problem:
            return fehler(HTTPStatus.BAD_REQUEST, str(problem))
        with self.speicher.eine_transaktion():  # Essensdaten und Kontokennung aus demselben Datenbankstand
            kennzeichen = self.speicher.mensamax_kennzeichen()
            # Die beim Ankreuzen gemerkte Zuordnung muss noch gelten, sonst gehörte die Auswahl zu einem anderen Konto.
            geaendert = sorted(k for k, erwartet_stand in erwartet.items()
                               if buchen_modul.konto_stand(kennzeichen, [k]) != erwartet_stand)
            if geaendert:
                return antwort(HTTPStatus.CONFLICT, {"fehler": "Das MensaMax-Konto eines gewählten Kindes wurde geändert. Die Auswahl dafür "
                                                     "wurde verworfen. Bitte die Tage neu ankreuzen.", "verworfen": geaendert})
            vorschau = ansicht.bestell_vorschau(self._daten_belegt(), paare, self.jetzt(), self.einstellungen, aktion, echt=True,
                                                frist_gemeldet=self.frist_gemeldet(), menues=menues)
        vorschau["konto_stand"] = buchen_modul.konto_stand(kennzeichen, [k["kind"] for k in vorschau["kinder"]])
        pause = automatik_modul.pause_grund(self.speicher)
        vorschau["pause"] = pause
        return antwort(HTTPStatus.OK, vorschau)

    def bestellen(self, eingabe) -> tuple[HTTPStatus, dict]:
        """Bestellt oder bestellt ab: nur, was die bestätigte Vorschau zeigte, einzeln je Tag geprüft und nachgelesen. Dieselbe
        Kennung liefert das gespeicherte Ergebnis und sendet nie ein zweites Mal."""
        if isinstance(eingabe, dict) and eingabe.get("lesen"):
            return self._lesen_dann_bestellen(eingabe)
        anfrage_id = eingabe.get("anfrage_id") if isinstance(eingabe, dict) else None
        try:
            aktion, bestaetigt, preise, konto, trotz_frist, paare, menues, menues_bestaetigt = self._bestell_eingabe(eingabe)
        except ValueError as problem:
            # Eine schon bekannte Kennung liefert ihr gespeichertes Ergebnis, auch wenn ein Kind inzwischen entfernt wurde.
            if isinstance(anfrage_id, str) and 8 <= len(anfrage_id) <= 64 and not ist_automatik_kennung(anfrage_id):
                try:
                    with self.auftrag_laufend(anfrage_id, []) as versuch, self.schreib_sperre:
                        bekannt = self._frueherer_auftrag(anfrage_id, versuch)
                except AuftragVerworfen:
                    return fehler(HTTPStatus.CONFLICT, "Dieser Auftrag kam zu spät an und wurde bereits als nicht angekommen gemeldet. "
                                  "Es wurde nichts gesendet. Bitte die Vorschau neu anzeigen und erneut bestätigen.")
                except WirdBeendet:
                    return fehler(HTTPStatus.CONFLICT, BEENDET_TEXT)
                if bekannt:
                    return bekannt
            return fehler(HTTPStatus.BAD_REQUEST, str(problem))
        betroffen = [(kind, tag) for kind, tag in paare if (kind, tag.isoformat()) in bestaetigt[0]]
        try:
            with self.auftrag_laufend(anfrage_id, betroffen) as versuch:
                try:
                    return self._bestellen_echt(anfrage_id, aktion, bestaetigt, paare, preise, konto, versuch, trotz_frist,
                                                menues, menues_bestaetigt)
                except AuftragVerworfen:
                    # Noch im Versuch (der Abbruchwunsch gilt nur, solange die Kennung läuft): bestellung_abbrechen hat die Kennung vor dem
                    # ersten Klick dauerhaft verworfen (Review PR #38, Runden 6 bis 9)
                    if self._gestoppt(anfrage_id):
                        return antwort(HTTPStatus.CONFLICT, {"fehler": ablauf.ABGEBROCHEN_NICHTS, "abgebrochen": True})
                    raise
        except AuftragVerworfen:
            if self._gestoppt(anfrage_id):  # vor dem Start abgebrochen (vorgemerkter Teil der kombinierten Aktion)
                return antwort(HTTPStatus.CONFLICT, {"fehler": ablauf.ABGEBROCHEN_NICHTS, "abgebrochen": True})
            return fehler(HTTPStatus.CONFLICT, "Dieser Auftrag kam zu spät an und wurde bereits als nicht angekommen gemeldet. Es wurde "
                          "nichts gesendet. Bitte die Vorschau neu anzeigen und erneut bestätigen.")
        except WirdBeendet:
            return fehler(HTTPStatus.CONFLICT, BEENDET_TEXT)

    def _bestell_eingabe(self, eingabe):
        """Prüft einen Auftrag vollständig, ohne etwas zu senden (auch beide Teile der kombinierten Aktion vor dem ersten Klick)."""
        anfrage_id = eingabe.get("anfrage_id") if isinstance(eingabe, dict) else None
        if not isinstance(anfrage_id, str) or not 8 <= len(anfrage_id) <= 64:
            raise ValueError("Anfrage-Kennung fehlt.")
        if ist_automatik_kennung(anfrage_id):
            raise ValueError(AUTO_KENNUNG)
        aktion = bestell_aktion(eingabe)
        bestaetigt = bestaetigung_eingabe(eingabe)
        preise = bestaetigte_preise(eingabe)
        konto = eingabe["bestaetigt"].get("konto_stand")
        if preise is None or konto is None:
            raise ValueError("Bitte die Vorschau neu anzeigen und bestätigen (Einzelpreise oder Konto fehlen).")
        trotz_frist = trotz_frist_eingabe(eingabe, aktion, bestaetigt[0])
        paare = self.bestell_paare(eingabe, extra={"anfrage_id", "aktion", "bestaetigt", "trotz_frist", "lesen"})
        menues = self.bestell_menues(eingabe) if aktion == "bestellen" else {}
        menues_bestaetigt = bestaetigte_menues(eingabe)
        return aktion, bestaetigt, preise, konto, trotz_frist, paare, menues, menues_bestaetigt

    VERWORFEN_TEXT = ("Dieser Auftrag kam zu spät an und wurde bereits als nicht angekommen gemeldet. Es wurde nichts gesendet. "
                      "Bitte die Vorschau neu anzeigen und erneut bestätigen.")

    def _bekannte_kennung(self, anfrage_id) -> tuple[HTTPStatus, dict] | None:
        """Antwort für eine schon bekannte Kennung bei ungültiger Eingabe (gespeichertes Ergebnis, „läuft“ oder verworfen)."""
        if not (isinstance(anfrage_id, str) and 8 <= len(anfrage_id) <= 64 and not ist_automatik_kennung(anfrage_id)):
            return None
        try:
            with self.auftrag_laufend(anfrage_id, []) as versuch, self.schreib_sperre:
                return self._frueherer_auftrag(anfrage_id, versuch)
        except AuftragVerworfen:
            return fehler(HTTPStatus.CONFLICT, self.VERWORFEN_TEXT)
        except WirdBeendet:
            return fehler(HTTPStatus.CONFLICT, BEENDET_TEXT)

    def _verwerfen(self, anfrage_id: str) -> None:
        """Nichts wurde gesendet: Die Kennung wird endgültig verworfen, eine Wiederholung sendet nie (gespeichertes Ergebnis bleibt)."""
        self.speicher.anfrage_klaeren(anfrage_id, self.jetzt())

    def _lesen_dann_bestellen(self, eingabe: dict) -> tuple[HTTPStatus, dict]:
        """Bestellen mit ungelesenen Tagen (Konzept: „Ungelesene Tage“). Nach der Bestätigung liest der Dienst genau die Wochen dieser
        Tage, berechnet die Vorschau neu und sendet nur, wenn die bestätigten Tage unverändert sind, nur gelesene Tage hinzukommen und
        jeder Preis bekannt ist (ablauf.nach_dem_lesen). Sonst, nach einem Lese- oder Speicherfehler oder einem Abbruch wird nichts
        gesendet und die Kennung verworfen; eine neue Vorschau ist nötig."""
        anfrage_id = eingabe.get("anfrage_id")
        try:
            if not isinstance(anfrage_id, str) or not 8 <= len(anfrage_id) <= 64:
                raise ValueError("Anfrage-Kennung fehlt.")
            if ist_automatik_kennung(anfrage_id):
                raise ValueError(AUTO_KENNUNG)
            aktion = bestell_aktion(eingabe)
            if aktion != "bestellen" or "trotz_frist" in eingabe:
                raise ValueError("Ungelesene Tage gibt es nur beim Bestellen.")
            bekannt = [k["id"] for k in self.speicher.kinder()]
            tage = eingabe.get("tage")
            sicher = ablauf.bestell_paare({"tage": tage}, bekannt) if tage else []
            if tage:
                bestaetigt = bestaetigung_eingabe(eingabe)
                preise = bestaetigte_preise(eingabe)
                if preise is None or not isinstance(eingabe["bestaetigt"].get("konto_stand"), str):
                    raise ValueError("Bitte die Vorschau neu anzeigen und bestätigen (Einzelpreise oder Konto fehlen).")
                menues_bestaetigt = bestaetigte_menues(eingabe)
                # Genau ein Preis je bestätigtem Tag, keine fremden Einträge, und die Summe passt dazu; die erst zu lesenden Tage zählen
                # noch nicht mit (Review PR #38).
                if set(preise) != set(bestaetigt[0]) or sum(p or 0 for p in preise.values()) != bestaetigt[1] \
                        or any(p is not None and p < 0 for p in preise.values()):
                    raise ValueError("Die bestätigten Einzelpreise passen nicht zur Auswahl. Bitte die Vorschau neu anzeigen.")
            elif "bestaetigt" in eingabe or ("tage" in eingabe and tage != []):
                raise ValueError("Ungültige Auswahl.")
            else:
                bestaetigt, preise, menues_bestaetigt = (frozenset(), 0), {}, {}
            konto_bestaetigt = eingabe["bestaetigt"]["konto_stand"] if tage else None
            if set(eingabe) - {"anfrage_id", "aktion", "tage", "bestaetigt", "lesen", "konten"}:
                raise ValueError("Ungültige Angaben.")
            lesen = ablauf.lesen_eingabe(eingabe, bekannt, aktion, sicher)
            menues = ablauf.bestell_menues({"tage": (tage or []) + eingabe["lesen"]})  # gewähltes Menü auch für ungelesene Tage
            wochen = ablauf.lesen_wochen(lesen, regeln.lokal(self.jetzt()).date(), abruf_modul.MENSAMAX_MAX_WOCHEN_VORAUS)
            konten = eingabe.get("konten")
            kinder = {k for k, _ in lesen} | {k for k, _ in sicher}
            if not isinstance(konten, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in konten.items()) \
                    or kinder - set(konten):
                raise ValueError("Bitte die Auswahl mit der Kontozuordnung der Kinder senden.")
        except ValueError as problem:
            return self._bekannte_kennung(anfrage_id) or fehler(HTTPStatus.BAD_REQUEST, str(problem))
        bestaetigte_tage = {(k, d): (preise.get((k, d)), menues_bestaetigt.get((k, d))) for k, d in bestaetigt[0]}
        if set(bestaetigte_tage) != {(k, d.isoformat()) for k, d in sicher}:
            return fehler(HTTPStatus.BAD_REQUEST, "Die Bestätigung passt nicht zur Auswahl. Bitte die Vorschau neu anzeigen.")
        alle = list(dict.fromkeys(sicher + lesen))
        # Ab hier ist ein Abbruch wirksam (bestellung_abbrechen), auch bevor das Lesen beginnt; er gilt bis zur Entscheidung zum Senden.
        # Gleichzeitige Versuche derselben Kennung teilen den Eintrag; erst der letzte räumt ihn weg (Review PR #38, Codex Runde 2).
        with self._laufend_sperre:
            lauf = self._lesen.setdefault(anfrage_id, {"abbruch": threading.Event(), "fortschritt": None, "versuche": 0})
            lauf["versuche"] += 1
        try:
            return self._lesen_lauf(anfrage_id, lauf, alle, sicher, lesen, kinder, konten, wochen, menues, bestaetigt, bestaetigte_tage,
                                    konto_bestaetigt)
        finally:
            with self._laufend_sperre:
                lauf["versuche"] -= 1
                if not lauf["versuche"] and self._lesen.get(anfrage_id) is lauf:
                    del self._lesen[anfrage_id]
                self._stopp_aufraeumen(anfrage_id)

    def _lesen_lauf(self, anfrage_id, lauf, alle, sicher, lesen, kinder, konten, wochen, menues, bestaetigt,
                    bestaetigte_tage, konto_bestaetigt) -> tuple[HTTPStatus, dict]:
        """Teil von _lesen_dann_bestellen ab der geprüften Eingabe; lauf["abbruch"] stoppt alles bis zur Entscheidung zum Senden."""
        try:
            with self.auftrag_laufend(anfrage_id, alle) as versuch:
                try:
                    with self.schreib_sperre:
                        beantwortet = self._frueherer_auftrag(anfrage_id, versuch)
                    if beantwortet:
                        return beantwortet
                    try:
                        abruf_modul.playwright_pruefen()
                        geheim = self.geheim()
                        with self.browser_belegen():
                            with self.schreib_sperre:
                                beantwortet = self._frueherer_auftrag(anfrage_id, versuch)
                                if beantwortet:
                                    return beantwortet
                                if lauf["abbruch"].is_set():  # vor dem Lesen abgebrochen
                                    self._verwerfen(anfrage_id)
                                    return antwort(HTTPStatus.CONFLICT, {"fehler": ablauf.LESEN_ABGEBROCHEN, "abgebrochen": True})
                                # Jede Ablehnung hier ist endgültig: Die Kennung wird verworfen, damit eine verspätete Kopie derselben
                                # Anfrage nach Ende der Pause oder Rückkehr des Kontos nie ohne neue Bestätigung sendet (Review PR #38, Runde 4).
                                pause = automatik_modul.pause_grund(self.speicher)
                                if pause:
                                    self._verwerfen(anfrage_id)
                                    return fehler(HTTPStatus.CONFLICT, f"{pause} Es wurde nichts gesendet.")
                                kennzeichen = self.speicher.mensamax_kennzeichen()
                                # Die bestätigte Vorschau der bekannten Tage gehört zu den Konten von damals (Review PR #38, Runde 4)
                                if sicher and buchen_modul.konto_stand(kennzeichen, [k for k, _ in sicher]) != konto_bestaetigt:
                                    self._verwerfen(anfrage_id)
                                    return fehler(HTTPStatus.CONFLICT, STAND_GEAENDERT)
                                geaendert = sorted(k for k in kinder if buchen_modul.konto_stand(kennzeichen, [k]) != konten[k])
                                if geaendert:
                                    self._verwerfen(anfrage_id)
                                    return antwort(HTTPStatus.CONFLICT, {
                                        "fehler": "Das MensaMax-Konto eines gewählten Kindes wurde geändert. Die Auswahl dafür wurde verworfen. "
                                                  "Es wurde nichts gesendet. Bitte die Tage neu ankreuzen.", "verworfen": geaendert})
                                anbieter = self.speicher.anbieter_parameter()

                            def fortschritt(kind_nr: int, kinder_: int, woche_nr: int, anzahl: int) -> None:
                                lauf["fortschritt"] = {"kind_nr": kind_nr, "kinder": kinder_, "woche_nr": woche_nr, "wochen": anzahl}

                            try:
                                meldungen = abruf_modul.mensamax_abrufen(self.speicher, geheim, self.jetzt(), self.kanal, wochen,
                                                                         fortschritt=fortschritt, abbruch=lauf["abbruch"].is_set,
                                                                         anbieter=anbieter)
                            except Exception as problem:  # noqa: BLE001 - nie bestellen; die Wochen gelten als „Stand unbekannt“
                                self._abruf_fehler_eintragen(wochen, None, self.jetzt(),
                                                             f"Der Abruf ist fehlgeschlagen ({type(problem).__name__}).")
                                meldungen = ["Stand unbekannt"]
                            finally:
                                with self._laufend_sperre:  # ab hier ist kein Abbruch mehr möglich: entweder gesendet oder verworfen
                                    if self._lesen.get(anfrage_id) is lauf:
                                        del self._lesen[anfrage_id]
                                    abgebrochen = lauf["abbruch"].is_set()  # ein späterer Abbruch stoppt die Klicks (_stopp)
                            with self.schreib_sperre:
                                if abgebrochen:
                                    self._verwerfen(anfrage_id)
                                    return antwort(HTTPStatus.CONFLICT, {"fehler": ablauf.LESEN_ABGEBROCHEN, "abgebrochen": True})
                                probleme = [m for m in meldungen if "Stand unbekannt" in m]
                                if probleme:
                                    self._verwerfen(anfrage_id)
                                    return antwort(HTTPStatus.CONFLICT, {"fehler": ablauf.LESEN_GESCHEITERT, "gelesen": True})
                                neu = ansicht.bestell_vorschau(self._daten_belegt(), alle, self.jetzt(), self.einstellungen, "bestellen",
                                                               echt=True, frist_gemeldet=self.frist_gemeldet(), menues=menues or None)
                                neu["pause"] = automatik_modul.pause_grund(self.speicher)
                                senden = ablauf.nach_dem_lesen(bestaetigte_tage, {(k, d.isoformat()) for k, d in lesen}, neu)
                                if senden is None:
                                    self._verwerfen(anfrage_id)
                                    return antwort(HTTPStatus.CONFLICT, {"fehler": ablauf.LESEN_GEAENDERT, "neu_bestaetigen": True,
                                                                         "gelesen": True})
                                auswahl = ansicht.bestell_auswahl(neu)
                                preise_neu = {(k["kind"], t["datum"]): t["preis_cent"] for k in neu["kinder"] for t in k["tage"]
                                              if t["art"] == "bestellen"}
                                menues_neu = {(k["kind"], t["datum"]): t["menue"] for k in neu["kinder"] for t in k["tage"]
                                              if t["art"] == "bestellen" and t.get("menue")}
                                konto_neu = buchen_modul.konto_stand(kennzeichen, [k["kind"] for k in neu["kinder"]])
                            return self._bestellen_echt(anfrage_id, "bestellen", auswahl, alle, preise_neu, konto_neu, versuch,
                                                        frozenset(), menues, menues_neu, belegt=True)
                    except (abruf_modul.AbrufFehler, geheim_modul.GeheimFehler) as problem:
                        self._ungesendet_endgueltig(anfrage_id)
                        return fehler(HTTPStatus.CONFLICT, f"{problem} Es wurde nichts gesendet.")
                    except Belegt:
                        self._ungesendet_endgueltig(anfrage_id)
                        return fehler(HTTPStatus.CONFLICT, "Ein anderer MensaMax-Abruf läuft gerade. Es wurde nichts gesendet. Bitte kurz warten.")
                except AuftragVerworfen:
                    if self._gestoppt(anfrage_id):  # noch im Versuch: bestellung_abbrechen hat die Kennung dauerhaft verworfen (Review PR #38)
                        return antwort(HTTPStatus.CONFLICT, {"fehler": ablauf.LESEN_ABGEBROCHEN, "abgebrochen": True})
                    raise
        except AuftragVerworfen:
            return fehler(HTTPStatus.CONFLICT, self.VERWORFEN_TEXT)
        except WirdBeendet:
            return fehler(HTTPStatus.CONFLICT, BEENDET_TEXT)

    def _ungesendet_endgueltig(self, anfrage_id: str) -> None:
        """Im eigenen (ersten) Versuch: verwirft die Kennung, wenn nichts gesendet oder gespeichert wurde; „nichts gesendet“ ist endgültig."""
        with self.schreib_sperre:
            if not self.speicher.buchungen(anfrage_id) and self.speicher.bestellanfrage_laden(anfrage_id) is None:
                self._verwerfen(anfrage_id)

    def bestellung_abbrechen(self, anfrage_id) -> tuple[HTTPStatus, dict]:
        """Bricht einen laufenden Auftrag von Hand ab (Entscheidung des Nutzers vom 20.12.2026), auch die kombinierte Aktion (Kennung
        ohne Endung): Während des Lesens wird nichts gesendet; beim Senden bleiben schon gesendete Tage, jeder weitere Tag wird vor
        seinem Klick mit ablauf.ABGEBROCHEN_GRUND übersprungen, und das Ergebnis ist der Bericht. Ein noch nicht eingetroffener
        Auftrag wird verworfen und sendet nie. Ein fertiger Auftrag bleibt unberührt ({"abgebrochen": False})."""
        if not isinstance(anfrage_id, str) or not 8 <= len(anfrage_id) <= 64 or ist_automatik_kennung(anfrage_id):
            return fehler(HTTPStatus.BAD_REQUEST, "Anfrage-Kennung fehlt.")
        kennungen = [anfrage_id] + ([anfrage_id + ablauf.BEIDES_ENDUNG_AB, anfrage_id + ablauf.BEIDES_ENDUNG_BE]
                                    if len(anfrage_id) <= 61 else [])
        with self._laufend_sperre:  # sofort vormerken: Jede weitere Prüfung vor einem Klick sieht den Abbruch
            getroffen = self._stoppen(kennungen)
        # Bestätigt wird erst unter der Schreibsperre, die der Browser von der letzten Prüfung vor einem Klick bis nach dem Klick hält
        # (klick_sperre): Ein Klick, dessen Prüfung den Abbruch noch nicht sah, liegt damit ganz vor der Bestätigung und steht im
        # Bericht; nach der Bestätigung sendet kein Klick mehr (Review PR #38, Runde 10).
        with self.schreib_sperre, self.speicher.eine_transaktion():
            with self._laufend_sperre:  # inzwischen eingetroffen? Dann gilt der Abbruch für den laufenden Auftrag
                getroffen = self._stoppen(kennungen) or getroffen
            if getroffen:  # erst dauerhaft sperren, dann bestätigen (Review PR #38, Runden 7 und 9)
                self._abbruch_sichern(kennungen)
                return antwort(HTTPStatus.OK, {"abgebrochen": True})
            if any(self.speicher.buchungen(k) or self.speicher.bestellanfrage_laden(k) is not None for k in kennungen):
                return antwort(HTTPStatus.OK, {"abgebrochen": False})
            for k in kennungen:
                self.speicher.anfrage_klaeren(k, self.jetzt())
        return antwort(HTTPStatus.OK, {"abgebrochen": True})

    def _stoppen(self, kennungen: list[str]) -> bool:
        """Unter _laufend_sperre: merkt den Abbruch für jede laufende, vorgemerkte oder lesende Kennung vor."""
        getroffen = False
        for k in kennungen:
            lauf = self._lesen.get(k)
            if lauf is not None:
                lauf["abbruch"].set()
            if lauf is not None or k in self._laufend or k in self._vorgemerkt:
                self._stopp.add(k)
                getroffen = True
        return getroffen

    def fortschritt(self, anfrage_id: str) -> dict:
        """Nur lesen: Stand des Lesens vor dem Bestellen oder der gesendeten Teile. Verwirft nie eine Kennung."""
        with self._laufend_sperre:
            lauf = self._lesen.get(anfrage_id)
            lesen = dict(lauf["fortschritt"] or {}) if lauf is not None else None
        return {**buchen_modul.fortschritt(self.speicher, anfrage_id), **({"lesen": lesen} if lauf is not None else {})}

    def beides(self, eingabe) -> tuple[HTTPStatus, dict]:
        """Bestellen und abbestellen in einem Zug (Konzept: „Kombinierte Aktion“): erst der Auftrag <Kennung>-ab, und nur wenn MensaMax
        jede Abbestellung bestätigt hat, der Auftrag <Kennung>-be. Ungelesene Tage sind ausgeschlossen. Beide Kennungen gelten von
        Anfang an als laufend; bleibt der Bestellteil ungesendet, wird seine Kennung verworfen. Eine Wiederholung derselben Kennung
        liefert die gespeicherten Ergebnisse und sendet nie ein zweites Mal."""
        anfrage_id = eingabe.get("anfrage_id") if isinstance(eingabe, dict) else None
        if not isinstance(anfrage_id, str) or not 8 <= len(anfrage_id) <= 61 or ist_automatik_kennung(anfrage_id):
            return fehler(HTTPStatus.BAD_REQUEST, "Anfrage-Kennung fehlt.")
        teile = {}
        for aktion, endung in (("abbestellen", ablauf.BEIDES_ENDUNG_AB), ("bestellen", ablauf.BEIDES_ENDUNG_BE)):
            teil = eingabe.get(aktion)
            if not isinstance(teil, dict) or "anfrage_id" in teil or teil.get("lesen") or ("aktion" in teil and teil["aktion"] != aktion):
                return fehler(HTTPStatus.BAD_REQUEST, "Bitte beide Teile der bestätigten Vorschau senden.")
            teile[aktion] = {**teil, "anfrage_id": anfrage_id + endung, "aktion": aktion}
        if set(eingabe) != {"anfrage_id", "abbestellen", "bestellen"}:
            return fehler(HTTPStatus.BAD_REQUEST, "Ungültige Angaben.")
        id_ab, id_be = teile["abbestellen"]["anfrage_id"], teile["bestellen"]["anfrage_id"]
        with self._laufend_sperre:  # parallele Kopien derselben Gesamtkennung: nur eine führt aus, die anderen lesen nach (Review PR #38, Runde 5)
            if anfrage_id in self._beides:
                return antwort(HTTPStatus.ACCEPTED, {"status": "laeuft", "anfrage_id": anfrage_id})
            self._beides.add(anfrage_id)
        try:
            # Beide Teile sind schon vor der ersten Prüfung vorgemerkt und bleiben es bis zum Ende: Ein Abbruch in dieser Zeit gilt und wird
            # nicht weggeräumt (Review PR #38, Runde 4); wer einen Teil nachfragt, hört „läuft“, bis er gesendet oder verworfen ist.
            with self.auftrag_vorgemerkt(id_ab), self.auftrag_vorgemerkt(id_be):
                return self._beides_lauf(anfrage_id, teile, id_ab, id_be)
        except WirdBeendet:
            return fehler(HTTPStatus.CONFLICT, BEENDET_TEXT)
        finally:
            with self._laufend_sperre:
                self._beides.discard(anfrage_id)

    def _beides_lauf(self, anfrage_id, teile, id_ab, id_be) -> tuple[HTTPStatus, dict]:
        """Teil von beides ab der geprüften Form der Eingabe, mit beiden Teilen vorgemerkt."""
        try:  # beide Teile vollständig vor dem ersten Klick (Review PR #38): eine unvollständige Anfrage storniert nie
            gepruefte = [self._bestell_eingabe(teil) for teil in teile.values()]
            if sum(len(set(g[1][0])) for g in gepruefte) > ablauf.MAX_KIND_TAGE:
                raise ValueError(f"Bitte die Auswahl auf höchstens {ablauf.MAX_KIND_TAGE} Tage über alle Kinder verkleinern.")
        except ValueError as problem:
            # Eine schon bekannte Kennung (gespeichertes Ergebnis, läuft, verworfen) beantwortet der Ablauf unten; er sendet nie ein zweites Mal.
            if self._bekannte_kennung(teile["abbestellen"]["anfrage_id"]) is None:
                return fehler(HTTPStatus.BAD_REQUEST, str(problem))
        else:
            # Beide bestätigten Vorschauen müssen jetzt noch gelten, bevor abbestellt wird (Review PR #38); jeder Teil prüft vor seinem
            # Senden erneut. Eine schon bekannte Kennung beantwortet der Ablauf unten.
            with self.schreib_sperre:
                if (self._bekannte_kennung(teile["abbestellen"]["anfrage_id"]) is None
                        and self._bekannte_kennung(teile["bestellen"]["anfrage_id"]) is None
                        and any(self._vorschau_passt(a, b, pa, pr, ko, me, mb)[0] is None for a, b, pr, ko, _, pa, me, mb in gepruefte)):
                    # Abgelehnt heißt endgültig (Review PR #38, Runde 3): Beide ungesendeten Teile werden verworfen, damit eine verspätete
                    # Kopie derselben Anfrage auch nach Rückkehr zum alten Stand nie ohne neue Bestätigung sendet.
                    for teil in teile.values():
                        self._ungesendet_verwerfen(teil["anfrage_id"])
                    return fehler(HTTPStatus.CONFLICT, STAND_GEAENDERT)
        with self.schreib_sperre:
            # Beide Teile gemeinsam auswerten (Review PR #38, Runde 3): Ist der Bestellteil schon bekannt (verworfen, gespeichert oder
            # laufend), der Abbestellteil aber nie begonnen, wird nicht mehr abbestellt; der Abbestellteil wird ebenfalls verworfen.
            if self._bekannte_kennung(id_ab) is None and self._bekannte_kennung(id_be) is not None:
                self._ungesendet_verwerfen(id_ab)
                return fehler(HTTPStatus.CONFLICT, self.VERWORFEN_TEXT)
        status_ab, ab = self.bestellen(teile["abbestellen"])
        if status_ab not in (HTTPStatus.OK, HTTPStatus.CREATED, HTTPStatus.ACCEPTED):
            # Endgültig abgelehnt (etwa Seitenpause): Beide Teile sind ungesendet und werden gesperrt, damit eine Wiederholung derselben
            # Kennung nie nur abbestellt (Review PR #38). Ein gleichzeitig laufender Versuch bleibt unberührt.
            with self.schreib_sperre:
                for kennung in (id_ab, id_be):
                    self._ungesendet_verwerfen(kennung)
            return status_ab, ab
        if status_ab == HTTPStatus.ACCEPTED:  # derselbe Auftrag läuft schon in einer anderen Anfrage
            return antwort(HTTPStatus.ACCEPTED, {"status": "laeuft", "anfrage_id": anfrage_id})
        # Ein schon gespeicherter Bestellteil wird immer zurückgegeben, auch nach einem späten Abbruch: Er ist bestätigt, und eine Meldung
        # „nicht gesendet“ wäre falsch (Review PR #38, Runde 8). bestellen sendet für ihn nie ein zweites Mal.
        be_gespeichert = bool(self.speicher.buchungen(id_be)) or self.speicher.bestellanfrage_laden(id_be) is not None
        if not ablauf.beides_weiter(ab) or (self._gestoppt(id_be) and not be_gespeichert):
            with self.schreib_sperre:
                self._ungesendet_verwerfen(id_be)
            abgebrochen = self._gestoppt(id_be)
            return antwort(status_ab, {"abbestellen": ab, "bestellen": None, "wiederholt": ab.get("wiederholt", False),
                                       "stopp": ablauf.BEIDES_ABGEBROCHEN if abgebrochen else ablauf.BEIDES_GESTOPPT,
                                       **({"abgebrochen": True} if abgebrochen else {})})
        status_be, be = self.bestellen(teile["bestellen"])
        if status_be == HTTPStatus.ACCEPTED:  # der Bestellteil läuft in einer anderen Anfrage: die Oberfläche liest beide nach
            return antwort(HTTPStatus.ACCEPTED, {"status": "laeuft", "anfrage_id": anfrage_id})
        if status_be not in (HTTPStatus.OK, HTTPStatus.CREATED):
            with self.schreib_sperre:  # endgültig ungesendet: eine Wiederholung darf ihn nie nachholen
                self._ungesendet_verwerfen(id_be)
        abgebrochen = (self._gestoppt(id_be) and not be_gespeichert) or bool(ab.get("abgebrochen") or be.get("abgebrochen"))
        zusatz = {"abgebrochen": True} if abgebrochen else {}
        if status_be not in (HTTPStatus.OK, HTTPStatus.CREATED):
            stopp = ablauf.BEIDES_ABGEBROCHEN if be.get("abgebrochen") else \
                f"Das Bestellen wurde nicht gesendet: {be.get('fehler') or 'Der Auftrag läuft noch.'}"
            return antwort(status_ab, {"abbestellen": ab, "bestellen": None, "wiederholt": ab.get("wiederholt", False), "stopp": stopp,
                                       **zusatz})
        return antwort(max(status_ab, status_be), {"abbestellen": ab, "bestellen": be, **zusatz,
                                                   "wiederholt": ab.get("wiederholt", False) and be.get("wiederholt", False)})

    def _vorschau_passt(self, aktion, bestaetigt, paare, preise, konto, menues, menues_bestaetigt):
        """Unter der Schreibsperre: die aktuelle Vorschau und die Kontokennzeichen, wenn sie genau der bestätigten Vorschau entsprechen
        (Tage, Summe, Einzelpreise, Menüs, Konten), sonst (None, None)."""
        vorschau = ansicht.bestell_vorschau(self._daten_belegt(), paare, self.jetzt(), self.einstellungen, aktion, echt=True,
                                            frist_gemeldet=self.frist_gemeldet(), menues=menues or None)
        aktuelle_preise = {(k["kind"], t["datum"]): t["preis_cent"] for k in vorschau["kinder"] for t in k["tage"] if t["art"] == aktion}
        konten = self.speicher.mensamax_kennzeichen()
        # Das Menü je Tag gehört zur bestätigten Vorschau: gewähltes (beim Bestellen) bzw. gelesenes bestelltes Menü (beim Abbestellen).
        aktuelle_menues = {(k["kind"], t["datum"]): t["menue"] for k in vorschau["kinder"] for t in k["tage"]
                           if t["art"] == aktion and t.get("menue")}
        if (ansicht.bestell_auswahl(vorschau) != bestaetigt or aktuelle_preise != preise or aktuelle_menues != (menues_bestaetigt or {})
                or buchen_modul.konto_stand(konten, [k["kind"] for k in vorschau["kinder"]]) != konto):
            return None, None
        return vorschau, konten

    def _ungesendet_verwerfen(self, kennung: str) -> None:
        """Unter der Schreibsperre: verwirft eine Kennung, die nie gesendet hat und gerade in keinem Versuch läuft."""
        with self._laufend_sperre:
            if kennung in self._laufend:
                return
        if not self.speicher.buchungen(kennung) and self.speicher.bestellanfrage_laden(kennung) is None:
            self._verwerfen(kennung)

    def frist_gemeldet(self) -> frozenset[tuple[str, str]]:
        """(Kind, ISO-Datum), für die MensaMax beim Abbestellen nach der abgelaufenen Bestellfrist gefragt hat: Die Vorschau warnt
        dann auch ohne hinterlegte Bestellfrist und bietet „Trotzdem abbestellen“ an."""
        try:
            return self.speicher.frist_gemeldet(FRIST_NEIN_ANFANG)
        except sqlite3.Error:  # ohne lesbares Protokoll nur keine zusätzliche Warnung; die Prüfung beim Senden bleibt
            return frozenset()

    def _frueherer_auftrag(self, anfrage_id, versuch=None) -> tuple[HTTPStatus, dict] | None:
        """Antwort auf eine schon bekannte Kennung (sendet nie ein zweites Mal), sonst None."""
        if self.speicher.anfrage_verworfen(anfrage_id):
            raise AuftragVerworfen(anfrage_id)
        if (not self.ist_erster_versuch(anfrage_id, versuch)) if versuch is not None else self.auftrag_versuche(anfrage_id) > 1:
            return antwort(HTTPStatus.ACCEPTED, {"status": "laeuft", "anfrage_id": anfrage_id})
        if self.speicher.buchungen(anfrage_id) or self.speicher.bestellanfrage_laden(anfrage_id) is not None:
            return antwort(HTTPStatus.OK, {**self.buchung_ergebnis(anfrage_id), "wiederholt": True})
        return None

    def _bestellen_echt(self, anfrage_id, aktion, bestaetigt, paare, preise, konto, versuch,
                        trotz_frist: frozenset = frozenset(), menues: dict | None = None,
                        menues_bestaetigt: dict | None = None, belegt: bool = False) -> tuple[HTTPStatus, dict]:
        """belegt: Der Aufrufer hält den Browser schon (Lesen vor dem Bestellen); dann ohne zweites Belegen."""
        with self.schreib_sperre:
            beantwortet = self._frueherer_auftrag(anfrage_id, versuch)
        if beantwortet:
            return beantwortet
        # Ab hier führt nur dieser (erste) Versuch aus. Jede Ablehnung ohne Versand ist endgültig: Die Kennung wird noch während dieses
        # Versuchs verworfen, damit eine verspätete oder parallele Kopie nie ohne neue Bestätigung sendet (Review PR #38, Runde 5).
        status, daten = self._bestellen_erster_versuch(anfrage_id, aktion, bestaetigt, paare, preise, konto, versuch, trotz_frist,
                                                       menues, menues_bestaetigt, belegt)
        if 400 <= status < 500:
            self._ungesendet_endgueltig(anfrage_id)
        return status, daten

    def _bestellen_erster_versuch(self, anfrage_id, aktion, bestaetigt, paare, preise, konto, versuch, trotz_frist, menues,
                                  menues_bestaetigt, belegt) -> tuple[HTTPStatus, dict]:
        try:
            abruf_modul.playwright_pruefen()
            geheim = self.geheim()
            with nullcontext() if belegt else self.browser_belegen():
                with self.schreib_sperre:
                    beantwortet = self._frueherer_auftrag(anfrage_id, versuch)
                    if beantwortet:
                        return beantwortet
                    if self._gestoppt(anfrage_id):  # vor dem ersten Klick abgebrochen: nichts senden, nie nachholen
                        self._verwerfen(anfrage_id)
                        return antwort(HTTPStatus.CONFLICT, {"fehler": ablauf.ABGEBROCHEN_NICHTS, "abgebrochen": True})
                    pause = automatik_modul.pause_grund(self.speicher)
                    if pause:
                        return fehler(HTTPStatus.CONFLICT, f"{pause} Es wurde nichts gesendet.")
                    anbieter = self.speicher.anbieter_parameter()  # dieselbe Konfiguration für Planung, Kennzeichen und Browser
                    vorschau, konten = self._vorschau_passt(aktion, bestaetigt, paare, preise, konto, menues, menues_bestaetigt)
                    if vorschau is None:  # endgültig: eine verspätete Kopie derselben Kennung sendet nie (Review PR #38, Runde 3)
                        self._verwerfen(anfrage_id)
                        return fehler(HTTPStatus.CONFLICT, STAND_GEAENDERT)
                    with self.speicher.eine_transaktion():
                        if self.speicher.anfrage_verworfen(anfrage_id):
                            raise AuftragVerworfen(anfrage_id)
                        ergebnis, senden = buchen_modul.planen(self.speicher, anfrage_id, aktion, vorschau, bestaetigt[0], self.jetzt(), konten)
                        # Tage, die die Vorschau kannte, aber nicht sendete (schon bestellt, bereits unbestellt, kein Essen), stehen mit Grund im Ergebnis
                        ergebnis["uebersprungen"] = automatik_modul.ergebnis_zusatz(vorschau, ergebnis)["uebersprungen"]
                        if not senden:
                            self.speicher.bestellanfrage_ersetzen(anfrage_id, ergebnis, self.jetzt())
                if senden:  # ohne Schreibsperre: der Browserlauf dauert
                    ergebnis = buchen_modul.ausfuehren(
                        self.speicher, geheim, anfrage_id, aktion, ergebnis, senden, self.jetzt, self.kanal,
                        self.buchen_fn or mensamax.buchen,
                        lambda kind, tag: self._vor_klick_manuell(aktion, kind, tag, anbieter, anfrage_id), sperre=self.schreib_sperre,
                        anbieter=anbieter, trotz_frist=trotz_frist)
        except buchen_modul.BuchungAbgelehnt as problem:
            return fehler(HTTPStatus.CONFLICT, f"{problem} Es wurde nichts gesendet.")
        except (abruf_modul.AbrufFehler, geheim_modul.GeheimFehler) as problem:
            return fehler(HTTPStatus.CONFLICT, f"{problem} Es wurde nichts gesendet.")
        except Belegt:
            return fehler(HTTPStatus.CONFLICT, "Ein anderer MensaMax-Abruf läuft gerade. Es wurde nichts gesendet. Bitte kurz warten.")
        return antwort(HTTPStatus.CREATED, {**self._einordnen(anfrage_id, ergebnis), "wiederholt": False,
                                            **({"abgebrochen": True} if self._gestoppt(anfrage_id) else {})})

    def _vor_klick_manuell(self, aktion: str, kind: str, tag: date, anbieter: dict | None = None,
                           anfrage_id: str | None = None) -> str | None:
        """Unmittelbar vor jedem Klick: Abbruch auf Wunsch, Frist, Pause und (nur beim Bestellen) der aktuelle Wochentag des Kindes.
        Läuft unter der Schreibsperre: Eine gleichzeitig gespeicherte Änderung der Wochentage wirkt entweder vor dem Klick oder danach."""
        if anfrage_id is not None and self._gestoppt(anfrage_id):
            return ablauf.ABGEBROCHEN_GRUND
        if anbieter is not None and self._anbieter_geaendert(anbieter, kind):
            return ANBIETER_GEAENDERT
        grund = buchen_modul.frist_grund(self.einstellungen, aktion, tag, self.jetzt())
        if grund:
            return grund
        if automatik_modul.pause_grund(self.speicher):  # der Seitencheck stoppt alle Klicks, auch Abbestellungen
            return "Die Mensahaus-Seite hat sich geändert – nichts gesendet."
        if aktion != "bestellen":
            return None
        wochentage = next((k["wochentage"] for k in self.speicher.kinder() if k["id"] == kind), [])
        if regeln.wochentag_kuerzel(tag) not in wochentage:
            return "Die Wochentage des Kindes wurden inzwischen geändert – nichts gesendet."
        return None

    @contextmanager
    def browser_belegen(self):
        """Ein Browserlauf gleichzeitig: Läuft schon einer, gibt es sofort eine Meldung statt einer Wartezeit."""
        if not self.browser_sperre.acquire(blocking=False):
            raise Belegt()
        try:
            yield
        finally:
            self.browser_sperre.release()

    # --- Abruf im Hintergrund -------------------------------------------------------------------------------------
    def abruf_starten(self, datum, anzahl=1, kind=None) -> tuple[HTTPStatus, dict]:
        """Liest `anzahl` Wochen ab der Woche von `datum` im Hintergrund (alle Kinder oder nur `kind`) und antwortet sofort."""
        try:
            wochen = abruf_modul.mensamax_wochen(datum, regeln.lokal(self.jetzt()).date(), anzahl)
        except ValueError as problem:
            return fehler(HTTPStatus.BAD_REQUEST, str(problem))
        if kind is not None and (not isinstance(kind, str) or not kind):
            return fehler(HTTPStatus.BAD_REQUEST, "Bitte ein Kind angeben.")
        with self._abruf_sperre:
            if self._abruf.get("zustand") == "laeuft":
                return antwort(HTTPStatus.CONFLICT, {"fehler": "Ein MensaMax-Abruf läuft gerade. Bitte kurz warten.", "abruf": dict(self._abruf)})
            jetzt_zeit = zeit.monotonic()
            if self._letzter_abruf is not None and jetzt_zeit - self._letzter_abruf < self.abruf_pause:
                rest = int(self.abruf_pause - (jetzt_zeit - self._letzter_abruf)) + 1
                return fehler(HTTPStatus.TOO_MANY_REQUESTS, f"MensaMax wurde gerade erst abgerufen. Bitte in {rest} Sekunden erneut versuchen.")
            konten = self.speicher.mensamax_stand()[0]
            if not konten:
                return fehler(HTTPStatus.CONFLICT, "Es ist noch kein Kind mit MensaMax-Konto angelegt.")
            if kind is not None and kind not in {k.kind for k in konten}:
                return fehler(HTTPStatus.BAD_REQUEST, "Für dieses Kind ist kein MensaMax-Konto zugeordnet.")
            try:
                abruf_modul.playwright_pruefen()
            except abruf_modul.AbrufFehler as problem:
                self._abruf_fehler_eintragen(wochen, kind, self.jetzt(), str(problem))  # ohne Lesen ist der alte Stand nicht mehr belastbar
                return fehler(HTTPStatus.CONFLICT, str(problem))
            if not self.browser_sperre.acquire(blocking=False):
                return fehler(HTTPStatus.CONFLICT, "Gerade läuft eine Bestellung oder ein anderer Abruf. Bitte kurz warten.")
            jetzt = self.jetzt()
            self._letzter_abruf = jetzt_zeit
            self._abruf_nr += 1
            status = {"nr": self._abruf_nr, "zustand": "laeuft", "woche": wochen[0].isoformat(), "wochen": [w.isoformat() for w in wochen],
                      "kind": kind, "fortschritt": None, "abbruch": False, "gestartet": jetzt.isoformat(timespec="seconds"),
                      "beendet": None, "ok": None, "text": None, "meldungen": []}
            self._abruf = status
            self._abruf_abbruch = threading.Event()
            try:
                threading.Thread(target=self._abruf_lauf, args=(status, jetzt, wochen, kind, self._abruf_abbruch, len(konten)), daemon=True).start()
            except BaseException:
                self.browser_sperre.release()
                self._abruf = {"zustand": "leer"}
                raise
            return antwort(HTTPStatus.ACCEPTED, dict(status))

    def _abruf_lauf(self, status: dict, jetzt: datetime, wochen: list, kind: str | None, abbruch: threading.Event, kinder_gesamt: int) -> None:
        meldungen: list[str] = []

        def fortschritt(kind_nr: int, kinder: int, woche_nr: int, anzahl: int) -> None:
            with self._abruf_sperre:
                status["fortschritt"] = {"kind_nr": kind_nr, "kinder": kinder, "woche_nr": woche_nr, "wochen": anzahl}

        try:
            try:
                meldungen = abruf_modul.mensamax_abrufen(self.speicher, self.geheim(), jetzt, self.kanal, wochen, kind=kind,
                                                         fortschritt=fortschritt, abbruch=abbruch.is_set,
                                                         anbieter=self.speicher.anbieter_parameter())
            finally:
                self.browser_sperre.release()
            probleme = [m for m in meldungen if "Stand unbekannt" in m]
            kinder = 1 if kind else kinder_gesamt
            wann = f"{regeln.lokal(self.jetzt()):%H:%M}"
            raum = f"die Woche ab {wochen[0]:%d.%m.%Y}" if len(wochen) == 1 else f"{len(wochen)} Wochen ab {wochen[0]:%d.%m.%Y}"
            gesamt = kinder * len(wochen)
            if abbruch.is_set():
                ergebnis = ("abgebrochen", False, f"Abruf um {wann} Uhr abgebrochen: {len(meldungen)} von {gesamt} Kind-Wochen gelesen"
                            f"{f', davon {len(probleme)} mit Stand unbekannt' if probleme else ''}. Nicht gelesene Wochen bleiben auf ihrem bisherigen Stand.")
            elif probleme:
                ergebnis = ("fehler", False, f"Abruf um {wann} Uhr für {raum} mit Problemen: {len(probleme)} von {gesamt} Kind-Wochen unvollständig (Stand unbekannt).")
            else:
                ergebnis = ("fertig", True, f"MensaMax um {wann} Uhr abgerufen für {raum} (Kinder: {kinder}).")
        except Exception as problem:  # noqa: BLE001 - nie als Erfolg melden; Details nur als Art des Fehlers
            ergebnis = ("fehler", False, f"Der Abruf ist unerwartet fehlgeschlagen ({type(problem).__name__}). Stand unbekannt.")
            self._abruf_fehler_eintragen(wochen, kind, jetzt, f"Der Abruf ist fehlgeschlagen ({type(problem).__name__}).")
        with self._abruf_sperre:
            status.update(zustand=ergebnis[0], ok=ergebnis[1], text=ergebnis[2], meldungen=meldungen,
                          beendet=self.jetzt().isoformat(timespec="seconds"))

    def _abruf_fehler_eintragen(self, wochen: list, kind: str | None, jetzt: datetime, text: str) -> None:
        """Ein Abruf, der gar nicht zum Lesen kam (z. B. Anmeldespeicher nicht lesbar): Die betroffenen Kind-Wochen gelten ab jetzt als
        „Stand unbekannt“ und nie mehr als der alte, scheinbar frische Stand."""
        try:
            konten, kennzeichen = self.speicher.mensamax_stand()
            if kind is not None:
                konten = [k for k in konten if k.kind == kind]
            if konten:
                abruf_modul.mensamax_speichern(self.speicher, konten, {k.kind: {"wochen": {w: text for w in wochen}} for k in konten},
                                               wochen, jetzt, kennzeichen)
        except Exception:  # noqa: BLE001 - die Meldung „Abruf fehlgeschlagen“ steht ohnehin im Status
            pass

    def abruf_abbrechen(self, nr) -> tuple[HTTPStatus, dict]:
        """Bittet den laufenden Abruf mit der Nummer `nr`, nach dem aktuellen Schritt zu enden (nie einen neueren Lauf)."""
        if isinstance(nr, bool) or not isinstance(nr, int) or nr < 1:
            return fehler(HTTPStatus.BAD_REQUEST, "Bitte die Nummer des angezeigten Abrufs angeben.")
        with self._abruf_sperre:
            if self._abruf.get("zustand") != "laeuft":
                return fehler(HTTPStatus.CONFLICT, "Es läuft gerade kein MensaMax-Abruf.")
            if self._abruf.get("nr") != nr:
                return antwort(HTTPStatus.CONFLICT, {"fehler": "Dieser Abruf ist schon beendet; es läuft ein anderer. Bitte aktualisieren.",
                                                     "abruf": dict(self._abruf)})
            self._abruf_abbruch.set()
            self._abruf["abbruch"] = True
            return antwort(HTTPStatus.OK, dict(self._abruf))

    def abruf_status(self) -> tuple[HTTPStatus, dict]:
        with self._abruf_sperre:
            return antwort(HTTPStatus.OK, dict(self._abruf))

    # --- Offene Aufträge klären -------------------------------------------------------------------------------------
    def buchungen_klaeren(self) -> None:
        """Klärt offene Buchungen aus den neuesten Abrufen und lässt sie, solange welche offen sind, alle fünf Minuten nachlesen.
        Eine Buchung wird dabei nie erneut gesendet. Wendet höchstens einmal je Stunde die Löschfrist von einem Jahr an."""
        jetzt = self.jetzt()
        if self._aufgeraeumt is None or not timedelta(0) <= jetzt - self._aufgeraeumt < timedelta(hours=1):
            self.speicher.aufraeumen(jetzt)
            self._aufgeraeumt = jetzt
        if self.speicher.buchungen(nur_offen=True):
            buchen_modul.klaeren(self.speicher, None, self.laufende_auftraege, self.jetzt())  # Tagesstand, Quelle und Buchungen aus einer Transaktion
        laufend = self.laufende_auftraege()
        offen = [b for b in self.speicher.buchungen(nur_offen=True) if b["anfrage_id"] not in laufend]
        if offen and (self._nachlesen_zeit is None or zeit.monotonic() - self._nachlesen_zeit > 300):
            self.buchungen_nachlesen()

    def buchungen_nachlesen(self) -> tuple[HTTPStatus, dict]:
        wochen = buchen_modul.offene_wochen(self.speicher, regeln.lokal(self.jetzt()).date())
        if not wochen:
            return antwort(HTTPStatus.OK, {"offen": False, "text": "Es gibt nichts nachzulesen."})
        self._nachlesen_zeit = zeit.monotonic()
        return self.abruf_starten(wochen[0].isoformat(), (wochen[-1] - wochen[0]).days // 7 + 1)

    # --- Automatisch bestellen (automatik.py) ---------------------------------------------------------------------
    def automatik_speichern(self, eingabe) -> tuple[HTTPStatus, dict]:
        with self.schreib_sperre:  # Lesen, Prüfen und Schreiben gehören zusammen (kein gleichzeitiges Ein/Aus überschreibt das andere)
            if isinstance(eingabe, dict) and "revision" in eingabe:
                eingabe = dict(eingabe)
                if eingabe.pop("revision") != self.speicher.automatik_revision():
                    return fehler(HTTPStatus.CONFLICT, "Die Einstellung wurde inzwischen in einem anderen Fenster geändert. Bitte die Seite neu laden.")
            try:
                neu = automatik_modul.pruefen(self.automatik, eingabe)
            except ValueError as problem:
                return fehler(HTTPStatus.BAD_REQUEST, str(problem))
            self.speicher.automatik_speichern(automatik_modul.als_json(neu))
        return antwort(HTTPStatus.OK, self.automatik_als_json())

    def automatik_ziel(self, ziel: date) -> str | None:
        """Kennung für den nächsten Versuch der Zielwoche, oder None, wenn sie erledigt ist (siehe homebase server.py)."""
        for versuch in range(1, automatik_modul.KENNUNGEN + 1):
            kennung = automatik_modul.anfrage_id(ziel, versuch)
            ergebnis = self.speicher.bestellanfrage_laden(kennung)
            zeilen = self.speicher.buchungen(kennung)
            if ergebnis is None and not zeilen:
                return kennung
            if ergebnis is not None and ergebnis.get("wiederholen"):
                continue
            if (zeilen and not any(b["gesendet"] for b in zeilen) and not any(b["zustand"] in speicher_modul.BUCHUNG_OFFEN for b in zeilen)
                    and not (ergebnis or {}).get("lauf_fertig")):
                continue
            return None
        return None

    def _automatik_wartet_laden(self) -> None:
        wert = self.speicher.automatik_wartet()
        if not wert:
            return
        versuche = {}
        for ziel, anzahl in (wert.get("versuche") or {}).items() if isinstance(wert.get("versuche"), dict) else ():
            try:
                versuche[date.fromisoformat(ziel)] = max(0, int(anzahl))
            except (TypeError, ValueError):
                continue
        try:
            naechster = datetime.fromisoformat(wert["naechster"]) if wert.get("naechster") else None
            if naechster is not None and naechster.tzinfo is None:
                naechster = None
        except (TypeError, ValueError):
            naechster = None
        meldung = wert.get("meldung")
        self._auto.update(versuche=versuche, naechster_versuch=naechster, meldung=meldung if isinstance(meldung, str) else None)

    def _automatik_wartet_speichern(self) -> None:
        naechster = self._auto["naechster_versuch"]
        stand = {"versuche": {z.isoformat(): n for z, n in self._auto["versuche"].items()},
                 "naechster": naechster.isoformat() if naechster else None, "meldung": self._auto["meldung"]}
        self.speicher.automatik_wartet_setzen(stand if stand["versuche"] or naechster else None)

    def automatik_woche_gelaufen(self, jetzt: datetime) -> bool:
        marke = self.speicher.automatik_woche()
        if marke is None or marke["woche"] != mensamax.montag(regeln.lokal(jetzt).date()).isoformat():
            return False
        return bool(marke.get("abgeschlossen")) or any(b["gesendet"] for b in self.speicher.buchungen(marke.get("kennung")))

    def automatik_pruefen(self) -> str | None:
        """Bestellt die Zielwoche, wenn die Automatik eingeschaltet und fällig ist. Gibt zurück, was geschah ("fertig", "aufgegeben" =
        nach dem letzten Versuch nichts bestellt, "spaeter", "aus", "pause") oder None, wenn nichts zu tun war."""
        self.automatik_nachholen()
        einst = self.automatik
        jetzt = self.jetzt()
        if not einst.ein or einst.preis_max_cent is None or not automatik_modul.faellig(jetzt) or self.automatik_woche_gelaufen(jetzt):
            return None
        if automatik_modul.pause_grund(self.speicher):
            return "pause"
        ziel = automatik_modul.zielwoche(jetzt, einst.wochen_voraus)
        kennung = self.automatik_ziel(ziel)
        if kennung is None:
            return None
        with self._auto_sperre:
            naechster = self._auto["naechster_versuch"]
            if self._beenden_angefordert or self._auto["laeuft"] or (naechster is not None and jetzt < naechster):
                return None
            self._auto.update(laeuft=True, ziel=ziel)
        try:
            ergebnis = self._automatik_lauf(ziel, kennung, jetzt)
        finally:
            with self._auto_sperre:
                self._auto.update(laeuft=False, ziel=None)
        with self._auto_sperre:
            aufgegeben = self._auto.pop("aufgegeben", False)
        ergebnis = "aufgegeben" if aufgegeben and ergebnis == "fertig" else ergebnis
        if ergebnis == "fertig":  # abgelehnte oder nicht bestätigte Bestellungen nennt die Benachrichtigung (automatik_offen)
            offen = sum(1 for b in self.speicher.buchungen(kennung) if b["zustand"] != "bestaetigt")
            with self._auto_sperre:
                self._auto["offen"] = offen
        return ergebnis

    def automatik_offen(self) -> int:
        """Zahl der Bestellungen des letzten abgeschlossenen Automatik-Laufs, die MensaMax abgelehnt oder nicht bestätigt hat."""
        with self._auto_sperre:
            return self._auto.get("offen", 0)

    def seitenfehler_neu(self) -> bool:
        """True genau einmal je gespeichertem Seitenfehler (über Neustarts hinweg): Ein unveränderter Fehler wird bei späteren Starts,
        etwa der stündlichen Aufgabe, nicht erneut gemeldet. Ist die Seite wieder in Ordnung, wird die Marke gelöscht."""
        fehler_ = self.speicher.seitencheck_laden()
        marke = [fehler_.get("seit"), fehler_.get("text")] if fehler_ else None
        gemeldet = (self.speicher.meta_json("seitenfehler_gemeldet") or {}).get("marke")
        if marke == gemeldet:
            return False
        self.speicher.meta_json_speichern("seitenfehler_gemeldet", {"marke": marke})
        return marke is not None

    def automatik_naechster_versuch(self) -> datetime | None:
        """Zeitpunkt des geplanten späteren Versuchs der Automatik (nach einem vorübergehenden Fehler) oder None."""
        with self._auto_sperre:
            return self._auto["naechster_versuch"]

    def automatik_nachholen(self) -> None:
        """Holt die Nachbereitung eines Laufs nach, der nach dem Senden abbrach (z. B. Neustart). Nichts wird erneut gesendet."""
        with self._auto_sperre:
            if self._auto["laeuft"] or self._beenden_angefordert:
                return
            self._auto["laeuft"] = True
        try:
            for kennung, ergebnis, _erstellt in self.speicher.bestellanfragen(automatik_modul.PRAEFIX, 4 * automatik_modul.KENNUNGEN):
                if ergebnis.get("lauf_fertig"):
                    continue
                zeilen = self.speicher.buchungen(kennung)
                if (not any(b["gesendet"] for b in zeilen) or any(b["zustand"] == "geplant" for b in zeilen)
                        or self.auftrag_laeuft(kennung)):
                    continue
                self._automatik_nachbereiten(kennung, letzter=True)
        finally:
            with self._auto_sperre:
                self._auto["laeuft"] = False

    def _automatik_lauf(self, ziel: date, kennung: str, jetzt: datetime) -> str:
        versuch = self._auto["versuche"].get(ziel, 0) + 1
        letzter = versuch >= automatik_modul.VERSUCHE or kennung == automatik_modul.anfrage_id(ziel, automatik_modul.KENNUNGEN)

        def spaeter(text: str, pause: timedelta = automatik_modul.PAUSE, zaehlt: bool = True) -> str:
            with self._auto_sperre:
                if zaehlt:
                    self._auto["versuche"][ziel] = versuch
                self._auto["naechster_versuch"] = self.jetzt() + pause
                self._auto["meldung"] = text
                self._automatik_wartet_speichern()
            return "spaeter"

        woche = mensamax.montag(regeln.lokal(jetzt).date()).isoformat()

        def abschliessen(abgeschlossen: bool = True) -> str:
            if abgeschlossen:
                self.speicher.automatik_woche_setzen({"woche": woche, "kennung": kennung, "abgeschlossen": True})
            with self._auto_sperre:
                self._auto["meldung"] = None
                self._auto["naechster_versuch"] = None
                self._auto["versuche"].pop(ziel, None)
                self._automatik_wartet_speichern()
            return "fertig"

        def aufgeben(text: str) -> str:
            leer = {"simulation": False, "aktion": "bestellen", "gebucht": [], "nicht_gebucht": [], "unklar": [], "summe_cent": 0,
                    "schon_bestellt": 0, "ohne_essen": 0, "ohne_preis": 0, "fehler": f"{text} Es wurde nichts bestellt."}
            self.speicher.bestellanfrage_speichern(kennung, leer, self.jetzt())
            self.speicher.protokollieren("automatik", kennung, False, text, self.jetzt())
            with self._auto_sperre:
                self._auto["aufgegeben"] = True  # automatik_pruefen meldet das als „aufgegeben“ (die Benachrichtigung darf es nicht als Erfolg zeigen)
            return abschliessen()

        try:
            abruf_modul.playwright_pruefen()
            geheim = self.geheim()
            konten_liste = self.speicher.mensamax_stand()[0]
            if not konten_liste:
                raise abruf_modul.AbrufFehler("Es ist kein Kind mit MensaMax-Konto angelegt.")
        except (abruf_modul.AbrufFehler, geheim_modul.GeheimFehler) as problem:
            self._abruf_fehler_eintragen([ziel], None, self.jetzt(), str(problem))  # der alte Stand der Zielwoche gilt nicht mehr
            return aufgeben(str(problem)) if letzter else spaeter(str(problem))
        anbieter = self.speicher.anbieter_parameter()
        try:
            with self.browser_belegen():
                konten_vorher = self.speicher.mensamax_stand()[0]  # die Zuordnungen, die der Abruf liest
                meldungen = abruf_modul.mensamax_abrufen(self.speicher, geheim, self.jetzt(), self.kanal, [ziel], anbieter=anbieter)
                unbekannt = any("Stand unbekannt" in m for m in meldungen)
                if unbekannt and not letzter:
                    return spaeter("MensaMax war beim Lesen der Zielwoche nicht vollständig lesbar.")
                pause = automatik_modul.pause_grund(self.speicher)
                if pause:  # die Seite hat sich geändert: nichts senden, ohne den Versuch zu verbrauchen
                    return spaeter(pause, automatik_modul.PAUSE, zaehlt=False)
                with self.schreib_sperre:
                    if self.automatik_ziel(ziel) != kennung or self.automatik_woche_gelaufen(self.jetzt()):
                        return "fertig"
                    einst = self.automatik
                    if not einst.ein or einst.preis_max_cent is None:
                        with self._auto_sperre:
                            self._auto["meldung"] = None
                        return "aus"
                    if automatik_modul.zielwoche(self.jetzt(), einst.wochen_voraus) != ziel:
                        return "spaeter"
                    if self.speicher.anbieter_parameter() != anbieter:  # Adresse oder Menü wurden nach dem Abruf geändert: neu lesen
                        return spaeter(ANBIETER_GEAENDERT, automatik_modul.PAUSE, zaehlt=False)
                    konten_liste = self.speicher.mensamax_stand()[0]
                    if konten_liste != konten_vorher:  # Kinder oder Konten änderten sich um den Abruf: erst mit denselben Zuordnungen neu lesen
                        return spaeter("Kinder oder MensaMax-Konten wurden geändert – es wird neu gelesen, nichts gesendet.",
                                       automatik_modul.PAUSE, zaehlt=False)
                    jetzt = self.jetzt()
                    konten = self.speicher.mensamax_kennzeichen()
                    daten = self._daten_belegt()
                    plan_kinder = [(k["id"], tuple(k["wochentage"])) for k in daten["kinder"]]  # Stand der Planung: Kinder und ihre Wochentage
                    kinder = [k.kind for k in konten_liste]
                    vorschau = ansicht.bestell_vorschau(daten, automatik_modul.paare(daten, kinder, ziel), jetzt, self.einstellungen,
                                                        "bestellen", echt=True)
                    # Nur gespeicherte offene Buchungen: eine manuelle Bestellung, die noch auf die Browsersperre wartet, verdrängt keinen Tag
                    offen = {(b["kind"], b["datum"]) for b in self.speicher.buchungen(nur_offen=True)}
                    automatik_modul.vorschau_begrenzen(vorschau, einst.preis_max_cent, offen, daten, pause=pause)
                    auswahl = ansicht.bestell_auswahl(vorschau)[0]
                betroffen = sorted((kind, date.fromisoformat(tag)) for kind, tag in auswahl)
                preise = {(z["kind"], z["datum"]): z["preis_cent"] for z in ansicht.bestell_ergebnis_start(vorschau, "bestellen", auswahl)[1]}

                def vor_klick(kind: str, tag: date) -> str | None:
                    """Unmittelbar vor jedem Klick: Frist, Einstellung, Pause und Wochentag gelten im Augenblick des Sendens."""
                    if self._anbieter_geaendert(anbieter, kind):
                        return ANBIETER_GEAENDERT
                    grund = buchen_modul.frist_grund(self.einstellungen, "bestellen", tag, self.jetzt())
                    if grund:
                        return grund
                    jetzt_einst = self.automatik
                    if not jetzt_einst.ein:
                        return "Automatisch bestellen wurde inzwischen ausgeschaltet – nichts gesendet."
                    if automatik_modul.zielwoche(self.jetzt(), jetzt_einst.wochen_voraus) != ziel:
                        return automatik_modul.VORLAUF_GEAENDERT
                    preis = preise.get((kind, tag.isoformat()))
                    if preis is None or jetzt_einst.preis_max_cent is None or preis > jetzt_einst.preis_max_cent:
                        return "Die Preisgrenze wurde inzwischen gesenkt – nichts gesendet."
                    if automatik_modul.pause_grund(self.speicher):
                        return "Die Mensahaus-Seite hat sich geändert – nichts gesendet."
                    wochentage = next((k["wochentage"] for k in self.speicher.kinder() if k["id"] == kind), [])
                    if regeln.wochentag_kuerzel(tag) not in wochentage:
                        return "Die Wochentage des Kindes wurden inzwischen geändert – nichts gesendet."
                    return None

                with self.auftrag_laufend(kennung, betroffen):
                    with self.schreib_sperre, self.speicher.eine_transaktion():
                        ergebnis, senden = buchen_modul.planen(self.speicher, kennung, "bestellen", vorschau, auswahl, jetzt, konten)
                        ergebnis.update(automatik_modul.ergebnis_zusatz(vorschau, ergebnis))
                        if senden:
                            self.speicher.automatik_woche_setzen({"woche": woche, "kennung": kennung, "abgeschlossen": False})
                        self.speicher.bestellanfrage_ersetzen(kennung, ergebnis, jetzt)
                    if senden:
                        buchen_modul.ausfuehren(self.speicher, geheim, kennung, "bestellen", ergebnis, senden, self.jetzt, self.kanal,
                                                self.buchen_fn or mensamax.buchen, vor_klick, sperre=self.schreib_sperre, anbieter=anbieter)
                    konfig_geaendert = self.speicher.anbieter_parameter() != anbieter
                    folge = self._automatik_nachbereiten(kennung, letzter, konfig_geaendert)
        except Belegt:
            return spaeter("Ein anderer MensaMax-Abruf lief gerade.", automatik_modul.PAUSE_BELEGT, zaehlt=False)
        except buchen_modul.BuchungAbgelehnt as problem:
            return aufgeben(str(problem)) if letzter else spaeter(str(problem))
        if folge == "vorlauf":
            return abschliessen(abgeschlossen=False)
        if folge == "wiederholen" and konfig_geaendert:  # Adresse oder Menü wurden geändert: nichts gesendet, neu lesen
            return spaeter(ANBIETER_GEAENDERT, automatik_modul.PAUSE, zaehlt=False)
        if folge == "wiederholen":
            return spaeter("MensaMax hat die Bestellung nicht angenommen (Seite nicht erreichbar oder nicht lesbar), es wurde nichts gesendet.")
        if not senden:
            with self.schreib_sperre:  # Vorlaufprüfung und Abschluss unteilbar: ein geänderter Vorlauf kann nicht dazwischenkommen
                aktuell = self.automatik
                if (automatik_modul.zielwoche(self.jetzt(), aktuell.wochen_voraus) != ziel or aktuell.preis_max_cent != einst.preis_max_cent
                        or self.speicher.anbieter_parameter() != anbieter or self.speicher.mensamax_stand()[0] != konten_liste
                        or [(k["id"], tuple(k["wochentage"])) for k in self.speicher.daten()["kinder"]] != plan_kinder):
                    # Vorlauf, Preisgrenze, Quelle (Adresse, Menü), Konten oder Wochentage der Kinder änderten sich nach der Auswahl: der leere Lauf
                    # gilt nicht, die Woche wird neu geplant
                    leer = self.speicher.bestellanfrage_laden(kennung) or {}
                    self.speicher.bestellanfrage_ersetzen(kennung, {**leer, "wiederholen": True}, self.jetzt())  # diese Zielwoche bleibt später wiederholbar
                    return abschliessen(abgeschlossen=False)
                if unbekannt:  # letzter Versuch, der Stand blieb unlesbar und nichts wurde gesendet: das ist kein „abgearbeitet“
                    with self._auto_sperre:
                        self._auto["aufgegeben"] = True
                return abschliessen()
        return abschliessen()

    def _automatik_nachbereiten(self, kennung: str, letzter: bool, konfig_geaendert: bool = False) -> str:
        """Trennt im Ergebnis, was MensaMax zuletzt belastbar zeigte, davon, ob die Automatik gesendet hat. Rückgabe: "wiederholen",
        "vorlauf" (Vorlauf geändert, nichts gesendet) oder "fertig"."""
        with self.speicher.eine_transaktion():
            zeilen = self.speicher.buchungen(kennung)
            daten = self.speicher.daten()
            ergebnis = self.speicher.bestellanfrage_laden(kennung) or {}
            unbekannt, ueber = list(ergebnis.get("stand_unbekannt", [])), list(ergebnis.get("uebersprungen", []))
            neu_unbekannt = False
            for b in zeilen:
                if b["zustand"] != "nicht_gebucht" or b["gesendet"]:
                    continue
                eintrag = regeln.essen_eintrag(daten, b["kind"], date.fromisoformat(b["datum"]))
                zeile = buchen_modul._zeile(daten, b)
                if eintrag is None or eintrag.get("abruf_fehler") or "status" not in eintrag:
                    unbekannt.append({**zeile, "grund": f"{automatik_modul.UNLESBAR} – {b['grund'] or 'nicht gesendet'}"})
                    neu_unbekannt = True
                elif eintrag["status"] == regeln.BESTELLT:
                    ueber.append({**zeile, "grund": "schon bestellt"})
            if neu_unbekannt:  # ein Tag steht nie zugleich unter „Stand unbekannt“ und „nicht gebucht“
                paare = {(z["kind"], z["datum"]) for z in unbekannt}
                ergebnis["nicht_gebucht"] = [z for z in ergebnis.get("nicht_gebucht", []) if (z["kind"], z["datum"]) not in paare]
            gesendet = sum(1 for b in zeilen if b["gesendet"])
            bestaetigt = sum(1 for b in zeilen if b["zustand"] == "bestaetigt")
            wiederholen = bool(zeilen) and gesendet == 0 and (neu_unbekannt or konfig_geaendert) and not letzter
            vorlauf = bool(zeilen) and gesendet == 0 and any(b["grund"] == automatik_modul.VORLAUF_GEAENDERT for b in zeilen)
            ergebnis.update(stand_unbekannt=unbekannt, uebersprungen=ueber, wiederholen=wiederholen or vorlauf, lauf_fertig=True)
            self.speicher.bestellanfrage_ersetzen(kennung, ergebnis, self.jetzt())
            self.speicher.protokollieren("automatik", kennung, bool(zeilen) and bestaetigt == len(zeilen),
                                         f"{len(zeilen)} geplant, {gesendet} gesendet, {bestaetigt} bestätigt"
                                         + (" – neuer Versuch folgt" if wiederholen else ""), self.jetzt())
        if wiederholen:
            return "wiederholen"
        return "vorlauf" if vorlauf else "fertig"

    def automatik_termin(self, jetzt: datetime, einst) -> tuple[datetime, date] | None:
        """Nächster Lauf: Montag 6:30 der ersten Woche, die noch nicht gelaufen ist und deren Zielwoche offen ist."""
        montag = mensamax.montag(regeln.lokal(jetzt).date())
        for woche in range(0, automatik_modul.WOCHEN_MAX + 2):
            start = automatik_modul.startzeit(jetzt) + timedelta(weeks=woche)
            if woche == 0 and self.automatik_woche_gelaufen(jetzt):
                continue
            ziel = montag + timedelta(weeks=woche + einst.wochen_voraus)
            if self.automatik_ziel(ziel) is not None:
                return start, ziel
        return None

    def automatik_als_json(self) -> dict:
        """Einstellung, Pause, nächster Lauf und die letzten Ergebnisse der Automatik."""
        einst = self.automatik
        jetzt = self.jetzt()
        with self._auto_sperre:
            laufend = self._auto.get("ziel") if self._auto["laeuft"] else None
            meldung, naechster = self._auto["meldung"], self._auto["naechster_versuch"]
        ergebnis = {**automatik_modul.als_json(einst), "revision": self.speicher.automatik_revision(), "laeuft": laufend is not None, "laufende_zielwoche": laufend.isoformat() if laufend else None,
                    "meldung": meldung, "naechster_lauf": None, "zielwoche": None, "pause": automatik_modul.pause_grund(self.speicher),
                    "ergebnisse": []}
        termin = self.automatik_termin(jetzt, einst) if einst.ein else None
        if termin is not None:
            lauf, ziel = termin
            if lauf <= jetzt:
                lauf = max(jetzt, naechster) if naechster is not None else jetzt
            ergebnis.update(naechster_lauf=lauf.isoformat(timespec="minutes"), zielwoche=ziel.isoformat())
        gesehen = set()
        for kennung, erg, erstellt in self.speicher.bestellanfragen(automatik_modul.PRAEFIX, 4 * automatik_modul.KENNUNGEN):
            woche = automatik_modul.woche_aus(kennung)
            if erg.get("wiederholen") or woche in gesehen or len(gesehen) == 4:
                continue
            gesehen.add(woche)
            zeilen = self.speicher.buchungen(kennung)
            daten = self.speicher.daten()
            unbekannt = erg.get("unklar", []) + erg.get("stand_unbekannt", [])
            genannt = {(z["kind"], z["datum"]) for liste in ("gebucht", "nicht_gebucht", "unklar", "stand_unbekannt", "uebersprungen")
                       for z in erg.get(liste, [])}
            unbekannt = unbekannt + [{**buchen_modul._zeile(daten, b), "grund": "Bestellung läuft oder ist noch nicht von MensaMax "
                                      "bestätigt – LunchLoop liest nach."}
                                     for b in zeilen if b["zustand"] in speicher_modul.BUCHUNG_OFFEN and (b["kind"], b["datum"]) not in genannt]
            gesendet = {(b["kind"], b["datum"]): b for b in zeilen if b["gesendet"]}
            nicht_gebucht = []
            for z in erg.get("nicht_gebucht", []):
                zeile = gesendet.get((z["kind"], z["datum"]))
                if zeile is not None and zeile["manuell"]:  # Ausgang nur in MensaMax zu klären: nie „nicht bestellt“
                    unbekannt = unbekannt + [{**z, "grund": f"{automatik_modul.UNLESBAR} – {z['grund']}"}]
                else:
                    nicht_gebucht.append(z)
            ueber = erg.get("uebersprungen", [])
            eindeutig = self._eindeutig({"gebucht": erg.get("gebucht", []), "unklar": unbekannt, "nicht_gebucht": nicht_gebucht, "uebersprungen": ueber})
            unbekannt, nicht_gebucht = eindeutig["unklar"], eindeutig["nicht_gebucht"]  # jeder Kind-Tag steht nur in einer Liste
            ergebnis["ergebnisse"].append({"woche": woche, "stand": erstellt, "fehler": erg.get("fehler"), "gebucht": erg.get("gebucht", []),
                                           "nicht_gebucht": nicht_gebucht, "unklar": unbekannt, "summe_cent": erg.get("summe_cent", 0),
                                           "uebersprungen": ueber})
        return ergebnis

    # --- Hintergrund ----------------------------------------------------------------------------------------------
    def hintergrund_starten(self, intervall: float = 60.0) -> None:
        """Alle `intervall` Sekunden: offene Buchungen klären und die Automatik prüfen. Fehler beenden die Schleife nie."""
        if self._hintergrund is not None:
            return
        self._beenden.clear()

        def lauf() -> None:
            while not self._beenden.wait(intervall):
                for schritt in (self.buchungen_klaeren, self.automatik_pruefen, self.update_pruefen):
                    try:
                        ergebnis = schritt()
                    except Exception:  # noqa: BLE001 - der nächste Durchgang versucht es erneut
                        continue
                    if schritt == self.automatik_pruefen:
                        self._automatik_gemeldet(ergebnis)

        self._hintergrund = threading.Thread(target=lauf, daemon=True, name="lunchloop-hintergrund")
        self._hintergrund.start()

    def _automatik_gemeldet(self, ergebnis: str | None) -> None:
        """Meldet das Ergebnis eines Automatik-Laufs der laufenden App (einmal je Änderung: „pausiert“ oder „später“ wiederholen sich jede Minute)."""
        if ergebnis in ("fertig", "aufgegeben", "pause", "spaeter"):
            if ergebnis == self._letzte_meldung or self.melden is None:
                return
            if ergebnis == "pause" and not self.seitenfehler_neu():  # derselbe Seitenfehler wurde schon gemeldet (auch vor einem Neustart)
                self._letzte_meldung = ergebnis
                return
            self._letzte_meldung = None if ergebnis in ("fertig", "aufgegeben") else ergebnis
            try:
                self.melden(ergebnis)
            except Exception:  # noqa: BLE001 - eine fehlgeschlagene Benachrichtigung stört die Automatik nie
                pass
        elif ergebnis is None and not automatik_modul.pause_grund(self.speicher):
            self._letzte_meldung = None

    def hintergrund_beenden(self) -> None:
        self._beenden.set()
        if self._hintergrund is not None:
            self._hintergrund.join(timeout=5)
            self._hintergrund = None
