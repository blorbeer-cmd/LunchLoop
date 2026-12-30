# Neu für LunchLoop (Etappe 4). Ablauf und Prüfungen aus homebase homebase/server.py @ db3d6a5ace599602f6f680738840e3ea269cd370
# (Zustand: Abruf im Hintergrund, Vorschau und Bestellen, Klären offener Aufträge, Lauf der Automatik); ohne Rollen, Zugänge,
# Kalender, Simulator-Betrieb und Datei-Sperre (LunchLoop läuft einmal je PC, die Sperre gilt im Prozess).
"""Dienst von LunchLoop: alles, was die Oberfläche auslöst, ohne HTTP (server.py reicht es nur durch).

Ein Browserlauf gleichzeitig (browser_sperre): Abruf, Bestellen und Automatik teilen sich die Sperre. Bestellt wird nur über den
geprüften Weg aus buchen.py (Vorschau, bestätigte Einzelpreise, „gesendet“ vor dem Klick, Nachlesen). Zeit und Browser sind
einsetzbar (jetzt_fn, buchen_fn), damit Tests gegen Simulator und erfundene Seiten laufen.
"""

from __future__ import annotations

import threading
import time as zeit
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from http import HTTPStatus

from . import einstellungen, geheim as geheim_modul, nachholen as nachholen_modul
from . import speicher as speicher_modul
from . import update as update_modul
from .bestellkern import abruf as abruf_modul
from .bestellkern import automatik as automatik_modul, buchungen as buchen_modul, kinderzeichen, mensamax, regeln
from .bestellkern import steuerung, vorschau as ansicht
from .bestellkern.ablauf import (  # noqa: F401 - bisherige Namen des Dienstes
    ANBIETER_GEAENDERT, ERSTES_DATUM, FRIST_NEIN_ANFANG, LETZTES_DATUM, bestaetigte_menues, bestaetigte_preise, bestaetigung_eingabe,
    bestell_aktion, ist_automatik_kennung, menue_name, trotz_frist_eingabe)
from .bestellkern.konto import KontoFehler, pruefen as konto_pruefen
from .bestellkern.regeln import Einstellungen
from .speicher import _BLEIBT, Speicher

ABRUF_PAUSE = 60  # Sekunden zwischen zwei Abrufen per Knopf
FRIST_TAGE = ("bestellen_tage_vorher", "abbestellen_tage_vorher")
FRIST_ZEIT = ("bestellen_bis", "abbestellen_bis")
FRIST_FELDER = ("mensamax_max_alter_stunden", *FRIST_TAGE, *FRIST_ZEIT)


# Steuerung des Bestellens im Kern (Paket 3); bisherige Namen des Dienstes bleiben für Server und Tests.
WirdBeendet, AuftragVerworfen, Belegt = steuerung.WirdBeendet, steuerung.AuftragVerworfen, steuerung.Belegt
STAND_GEAENDERT, AUTO_KENNUNG = steuerung.STAND_GEAENDERT, steuerung.AUTO_KENNUNG
antwort, fehler = steuerung.antwort, steuerung.fehler
BEENDET_TEXT = "LunchLoop wird gerade beendet. Es wurde nichts gesendet."  # = steuerung.beendet_text() mit den Angaben von LunchLoop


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


class Dienst(steuerung.Bestellsteuerung):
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
        self._steuerung_starten()  # Sperren und laufende Aufträge (bestellkern/steuerung.py)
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
        self.wartende_abschliessen()  # nie nachholen, was beim Ende noch wartete; ein zweiter Prozess im selben Ordner startet nicht (__main__)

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
                    return fehler(HTTPStatus.CONFLICT, "Gerade läuft oder wartet eine Bestellung bei MensaMax. Adresse und Standardmenü können erst "
                                                       f"danach geändert werden. {self._erneut_speichern()}")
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
                or set(eingabe) - {"kind", "name", "projekt", "einrichtung", "benutzer", "kennwort", "wochentage", "wochentage_an", "wochentage_aus", "neu", "zuordnung", "menue", "farbe", "foto"}:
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
                farbe = kinderzeichen.farbe_pruefen(eingabe["farbe"]) if "farbe" in eingabe else _BLEIBT
                foto = kinderzeichen.foto_pruefen(eingabe["foto"]) if "foto" in eingabe else _BLEIBT
                kennwort = eingabe.get("kennwort")
                if kennwort is not None and (not isinstance(kennwort, str) or len(kennwort) > 200):
                    raise ValueError("Kennwort: höchstens 200 Zeichen.")
                alt = {k.kind: k for k in self.speicher.mensamax_stand()[0]}.get(kind)
                menue_neu = menue is not _BLEIBT and vorhanden is not None and (menue or None) != (vorhanden["menue"] or None)
                if (alt is not None and alt.geheimnis != konto.geheimnis or menue_neu) and self.kind_bestellt_gerade(kind):
                    # Aus homebase: Ein laufender Auftrag hält Konto und Menü des Kindes bis zum Klick fest. Ohne diese Sperre würde er
                    # die übrigen Tage mit „Konto geändert – nichts gesendet“ abbrechen.
                    return fehler(HTTPStatus.CONFLICT, "Gerade läuft oder wartet eine Bestellung bei MensaMax. Konto und Standardmenü dieses Kindes "
                                                       f"können erst danach geändert werden. {self._erneut_speichern()}")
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
                    self.speicher.kind_speichern(kind, eingabe["name"], konto, wochentage, menue, farbe, foto)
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
            if self.kind_bestellt_gerade(kind):  # auch wartend: Ohne das Kind verfiele die ganze Bestellung, auch für die anderen Kinder
                return fehler(HTTPStatus.CONFLICT, "Gerade läuft oder wartet eine Bestellung für dieses Kind. Bitte unter „Essen“ abbrechen oder das Ergebnis "
                                                   "abwarten und das Kind danach entfernen.")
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
        eingereiht = self.eingereihte()
        with self.speicher.eine_transaktion():  # ein Stand: erst die offenen Aufträge, dann Essensdaten, Einstellungen und Konten
            vorgemerkt = self.vorgemerkte_kosten(eingereiht)
            in_arbeit = self.laufende_tage()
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
                auftrag = in_arbeit.get((kind["id"], tag.isoformat())) if (kind["id"], tag.isoformat()) in offen else None
                zeilen.append({"datum": tag.isoformat(), "status": status, **({"auftrag": auftrag} if auftrag else {}), "gericht": (eintrag or {}).get("gericht"),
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
            kinder.append({"id": kind["id"], "name": kind["name"], "farbe": kind["farbe"], "foto": kind["foto"], "menue": menues.get(kind["id"]), "tage": zeilen,
                           "konto": buchen_modul.konto_stand(konten, [kind["id"]]),  # Kennzeichen der Zuordnung, kein Zugangsdatum
                           "guthaben_cent": guthaben["betrag_cent"] if guthaben else None,
                           "vorgemerkt_cent": vorgemerkt.get(kind["id"], 0),  # verbrauchen laufende und wartende Bestellungen davon noch
                           "guthaben_abgerufen": guthaben["abgerufen"].isoformat(timespec="minutes") if guthaben else None})
        return {"von": erster.isoformat(), "wochen": wochen, "kinder": kinder}

    def status(self) -> dict:
        """Alles für den Kopf der Oberfläche: Kinder, Pause bei geänderter Seite, offene Hinweise, Abruf, Automatik."""
        pause = self.speicher.seitencheck_laden()
        laufend = self.laufende_auftraege()  # deren Buchungen zeigt schon der Fortschritt, der Hinweis nennt nur die ungeklärten
        return {"kinder": self.kinder_json(), "max_essen": 200, "seitencheck": pause, "hinweise": self.speicher.hinweise(),
                "abruf": self.abruf_status()[1], "automatik": self.automatik_als_json(), "einstellungen": self.einstellungen_json(),
                "offene_buchungen": sum(b["anfrage_id"] not in laufend for b in self.speicher.buchungen(nur_offen=True)),
                "jetzt": self.jetzt().isoformat(timespec="seconds"),
                "darstellung": self.speicher.darstellung_laden(), "erststart": not self.erststart_gelesen(), "update": self.update_hinweis(),
                "abschluesse": self.abschluesse(), "bestellungen": self.bestellungen(),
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

    # --- Aufträge: Steuerung im Kern (bestellkern/steuerung.py, Paket 3); hier nur die Angaben von LunchLoop -----------
    def bestell_kinder(self) -> list[str]:
        return [k["id"] for k in self.speicher.kinder()]

    def vor_klick_plan(self, kind: str, tag: date) -> str | None:
        """Beim Bestellen muss der Tag noch ein gewählter Wochentag des Kindes sein (Wochentage gelten sofort)."""
        wochentage = next((k["wochentage"] for k in self.speicher.kinder() if k["id"] == kind), [])
        if regeln.wochentag_kuerzel(tag) not in wochentage:
            return "Die Wochentage des Kindes wurden inzwischen geändert – nichts gesendet."
        return None

    def _erneut_speichern(self) -> str:
        return ("Die Reihe ist angehalten. Bitte unter „Essen“ fortsetzen oder abbrechen und danach erneut speichern." if self.reihe_steht()
                else "Bitte in einer Minute erneut speichern.")

    def beenden_anfordern(self) -> str | None:
        """Nimmt „LunchLoop beenden“ an und gibt None zurück, oder nennt den Grund, warum gerade nicht (laufende Bestellung oder
        Automatik). Prüfen und Annehmen geschehen unter beiden Sperren in einem Schritt: Danach beginnt keine Bestellung und kein
        Automatik-Lauf mehr, bis der Prozess endet. Ein Abruf liest nur und darf abbrechen."""
        angehalten = self.reihe_steht()
        with self._laufend_sperre, self._auto_sperre:  # Reihenfolge laufend → auto; umgekehrt wird nirgends verschachtelt
            if angehalten and (self._laufend or self._vorgemerkt or self._beides):
                return "Eine Bestellung wartet noch, die Reihe ist angehalten. Bitte unter „Essen“ fortsetzen oder abbrechen und dann beenden."
            if self._laufend or self._vorgemerkt or self._beides:  # auch zwischen den Teilen der kombinierten Aktion (Review PR #38)
                return "Gerade läuft eine Bestellung. Bitte warten, bis das Ergebnis da ist, und dann beenden."
            if self._auto["laeuft"]:
                return "Die Automatik bestellt gerade. Bitte in ein paar Minuten noch einmal beenden."
            self._beenden_angefordert = True
        return None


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
            alt, nachholen = self.automatik, None  # „nachholen“ gehört zur App, der Bestellkern kennt es nicht (nachholen.py)
            try:
                if isinstance(eingabe, dict) and "nachholen" in eingabe:
                    eingabe = dict(eingabe)
                    nachholen = eingabe.pop("nachholen")
                    if not isinstance(nachholen, bool):
                        raise ValueError("'nachholen' muss wahr oder falsch sein.")
                neu = automatik_modul.pruefen(alt, eingabe) if eingabe or nachholen is None else alt
            except ValueError as problem:
                return fehler(HTTPStatus.BAD_REQUEST, str(problem))
            with self.speicher.eine_transaktion():
                stand = self._verpasste_merken()  # noch mit den bisherigen Einstellungen: Sie galten, während LunchLoop aus war
                self.speicher.automatik_speichern(automatik_modul.als_json(neu))
                self._nachholen_speichern(nachholen_modul.umstellen(stand, stand.ein if nachholen is None else nachholen, alt.ein, neu.ein,
                                                                    mensamax.montag(regeln.lokal(self.jetzt()).date())))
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

    # Verpasste Wochen (nachholen.py)
    def nachholen(self) -> nachholen_modul.Stand:
        return nachholen_modul.laden(self.speicher.meta_json("automatik_nachholen"))

    def _nachholen_speichern(self, stand: nachholen_modul.Stand) -> None:
        self.speicher.meta_json_speichern("automatik_nachholen", nachholen_modul.als_json(stand))

    def _verpasste_merken(self) -> nachholen_modul.Stand:
        """Prüft die Kalenderwochen seit dem letzten Mal und merkt sich verpasste Zielwochen. Läuft vor jedem Automatik-Lauf und vor jeder
        Änderung der Einstellung, damit der Vorlauf gilt, der in den verpassten Wochen eingestellt war."""
        with self.schreib_sperre, self.speicher.eine_transaktion():
            stand, einst = self.nachholen(), self.automatik
            if not stand.ein or not einst.ein:
                return stand
            neu = nachholen_modul.fortschreiben(stand, mensamax.montag(regeln.lokal(self.jetzt()).date()), einst.wochen_voraus,
                                                self._kalenderwoche_gelaufen, lambda ziel: self.automatik_ziel(ziel) is None)
            if neu != stand:
                self._nachholen_speichern(neu)
            return neu

    def _nachholen_melden(self, trotz_offener: bool = False) -> bool:
        """Ist alles Verpasste abgearbeitet, steht der Bericht einmal unter „Meldungen“ und in der Windows-Benachrichtigung. Auch nach dem
        Ausschalten, wenn ein Lauf schon begonnen hatte; hat er nichts gesendet und ist wiederholbar, gibt es nichts zu melden.
        trotz_offener: Weitere Wochen sind auf unbestimmte Zeit angehalten; gemeldet wird, was schon feststeht, der Rest bleibt offen."""
        with self._auto_sperre:
            if self._auto["laeuft"]:
                return False
        with self.schreib_sperre, self.speicher.eine_transaktion():
            stand = self._verpasste_merken()
            if stand.offen and not trotz_offener:
                return False
            fertig = tuple(sorted({*stand.erledigt, *(z for z in stand.melden if self.automatik_ziel(z) is None)}))
            if not (fertig or stand.vorbei):
                if stand.melden:
                    self._nachholen_speichern(replace(stand, melden=()))
                return False
            ergebnisse = {date.fromisoformat(e["woche"]): e for e in self.automatik_ergebnisse({z.isoformat() for z in fertig})}
            text, kurz = nachholen_modul.bericht(replace(stand, erledigt=fertig), ergebnisse)
            self.speicher.hinweis_speichern("automatik_nachgeholt", regeln.lokal(self.jetzt()).date(), text, self.jetzt())
            self._nachholen_speichern(replace(stand, erledigt=(), vorbei=(), melden=()))
        with self._auto_sperre:
            self._auto["nachgeholt"] = kurz
        return True

    def nachgeholt_text(self) -> str | None:
        """Kurzer Satz zum letzten Nachholen für die Windows-Benachrichtigung, genau einmal."""
        with self._auto_sperre:
            return self._auto.pop("nachgeholt", None)

    def _ziel_gilt(self, ziel: date, einst, nachgeholt: bool) -> bool:
        """Ob die Zielwoche nach den Einstellungen von jetzt noch zu bestellen ist."""
        if nachgeholt:
            stand = self.nachholen()
            return stand.ein and ziel in (*stand.offen, *stand.erledigt)  # „erledigt“ heißt auch: Der Lauf ist schon geplant
        return automatik_modul.zielwoche(self.jetzt(), einst.wochen_voraus) == ziel

    def automatik_woche_gelaufen(self, jetzt: datetime) -> bool:
        return self._kalenderwoche_gelaufen(mensamax.montag(regeln.lokal(jetzt).date()))

    def _kalenderwoche_gelaufen(self, montag: date) -> bool:
        marke = self.speicher.automatik_woche()
        if marke is None or marke["woche"] != montag.isoformat():
            return False
        return bool(marke.get("abgeschlossen")) or any(b["gesendet"] for b in self.speicher.buchungen(marke.get("kennung")))

    def automatik_pruefen(self) -> str | None:
        """Bestellt die Zielwoche, wenn die Automatik eingeschaltet und fällig ist, und davor oder danach verpasste Zielwochen, wenn das
        Nachholen eingeschaltet ist (die früheste zuerst, ihre Frist endet am ehesten). Gibt zurück, was geschah ("fertig", "aufgegeben" =
        nach dem letzten Versuch nichts bestellt, "nachgeholt" = nur Verpasstes bearbeitet, "spaeter", "aus", "pause") oder None, wenn nichts
        zu tun war."""
        self.automatik_nachholen()
        einst = self.automatik
        jetzt = self.jetzt()
        if not einst.ein or einst.preis_max_cent is None:
            nachgeholt = self._nachholen_melden()
            return self._wochenergebnis_abholen() or ("nachgeholt" if nachgeholt else None)
        verpasst = self._verpasste_merken().offen
        faellig = automatik_modul.faellig(jetzt) and not self.automatik_woche_gelaufen(jetzt)
        if (faellig or verpasst) and automatik_modul.pause_grund(self.speicher):
            nachgeholt = self._nachholen_melden(trotz_offener=True)  # was schon feststeht, wartet nicht auf die Seite
            return self._wochenergebnis_abholen() or ("nachgeholt" if nachgeholt else "pause")
        normal = automatik_modul.zielwoche(jetzt, einst.wochen_voraus) if faellig else None
        for ziel in sorted({*verpasst, *([normal] if normal else [])}):
            kennung = self.automatik_ziel(ziel)
            if kennung is None or (ziel != normal and not (self.automatik.ein and self._ziel_gilt(ziel, None, nachgeholt=True))):
                continue  # erledigt oder inzwischen ausgeschaltet
            lauf = self._automatik_einmal(ziel, kennung, self.jetzt(), nachgeholt=ziel != normal)
            if lauf not in ("fertig", "aufgegeben"):  # später, aus oder gerade nicht möglich: Der Rest wartet mit
                return "nachgeholt" if lauf == "aus" and self._nachholen_melden() else lauf
            if ziel == normal:
                self._wochenergebnis_merken(lauf)
        nachgeholt = self._nachholen_melden()
        ergebnis = self._wochenergebnis_abholen()
        if ergebnis is None and verpasst and not nachgeholt:
            return "spaeter"  # eine Einstellung änderte sich während des Laufs: Die Woche wird neu geplant
        return ergebnis or ("nachgeholt" if nachgeholt else None)

    def _wochenergebnis_merken(self, ergebnis: str) -> None:
        """Das Ergebnis der regulären Woche gilt als gemeldet, sobald automatik_pruefen es zurückgibt. Halten nachzuholende Wochen den Durchgang
        vorher an, wartet es hier, auch über einen Neustart. Ein noch nicht gemeldeter endgültiger Fehler bleibt vor einem späteren Erfolg."""
        alt = self.speicher.meta_json("automatik_wochenergebnis") or {}
        self.speicher.meta_json_speichern("automatik_wochenergebnis", {
            "ergebnis": "aufgegeben" if alt.get("ergebnis") == "aufgegeben" else ergebnis, "offen": self.automatik_offen() if ergebnis == "fertig" else 0})

    def _wochenergebnis_abholen(self) -> str | None:
        wert = self.speicher.meta_json("automatik_wochenergebnis") or {}
        if wert.get("ergebnis") not in ("fertig", "aufgegeben"):
            return None
        self.speicher.meta_json_speichern("automatik_wochenergebnis", {})
        with self._auto_sperre:
            self._auto["offen"] = wert["offen"] if isinstance(wert.get("offen"), int) else 0
        return wert["ergebnis"]

    def _automatik_einmal(self, ziel: date, kennung: str, jetzt: datetime, nachgeholt: bool) -> str | None:
        """Ein Lauf für eine Zielwoche. None, wenn gerade keiner beginnen darf (läuft schon, Wartefrist, LunchLoop wird beendet)."""
        with self._auto_sperre:
            naechster = self._auto["naechster_versuch"]
            if self._beenden_angefordert or self._auto["laeuft"] or (naechster is not None and jetzt < naechster):
                return None
            self._auto.update(laeuft=True, ziel=ziel)
        try:
            ergebnis = self._automatik_lauf(ziel, kennung, jetzt, nachgeholt)
        finally:
            with self._auto_sperre:
                self._auto.update(laeuft=False, ziel=None)
        with self._auto_sperre:
            aufgegeben = self._auto.pop("aufgegeben", False)
        ergebnis = "aufgegeben" if aufgegeben and ergebnis == "fertig" else ergebnis
        if ergebnis == "fertig" and not nachgeholt:  # abgelehnte oder nicht bestätigte Bestellungen nennt die Benachrichtigung (automatik_offen)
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

    def _automatik_lauf(self, ziel: date, kennung: str, jetzt: datetime, nachgeholt: bool = False) -> str:
        """nachgeholt: eine verpasste Zielwoche. Sie belegt die laufende Kalenderwoche nicht, sonst gelten alle Prüfungen gleich."""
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
            if abgeschlossen and not nachgeholt:
                self.speicher.automatik_woche_setzen({"woche": woche, "kennung": kennung, "abgeschlossen": True})
            with self._auto_sperre:
                self._auto["meldung"] = None
                self._auto["naechster_versuch"] = None
                self._auto["versuche"].pop(ziel, None)
                self._automatik_wartet_speichern()
            return "fertig"

        def aufgeben(text: str) -> str:
            leer = {"simulation": False, "aktion": "bestellen", "gebucht": [], "nicht_gebucht": [], "unklar": [], "summe_cent": 0,
                    "schon_bestellt": 0, "ohne_essen": 0, "ohne_preis": 0, "fehler": f"{text} Es wurde nichts bestellt.",
                    **({"nachgeholt": True} if nachgeholt else {})}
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
                    if self.automatik_ziel(ziel) != kennung or (not nachgeholt and self.automatik_woche_gelaufen(self.jetzt())):
                        return "fertig"
                    einst = self.automatik
                    if not einst.ein or einst.preis_max_cent is None:
                        with self._auto_sperre:
                            self._auto["meldung"] = None
                        return "aus"
                    if not self._ziel_gilt(ziel, einst, nachgeholt):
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
                    paare = automatik_modul.paare(daten, kinder, ziel)
                    if nachgeholt:  # vergangene Tage der laufenden Woche können von Hand bestellt gewesen sein: nie „nicht bestellt“ nennen
                        paare = [(k, t) for k, t in paare if not regeln.tag_vergangen(t, jetzt)]
                    vorschau = ansicht.bestell_vorschau(daten, paare, jetzt, self.einstellungen, "bestellen", echt=True)
                    # Nur gespeicherte offene Buchungen: eine manuelle Bestellung, die noch auf die Browsersperre wartet, verdrängt keinen Tag
                    offen = {(b["kind"], b["datum"]) for b in self.speicher.buchungen(nur_offen=True)}
                    automatik_modul.vorschau_begrenzen(vorschau, einst.preis_max_cent, offen, daten, pause=pause,
                                                       abbestellt=automatik_modul.abbestellte(self.speicher.buchungen()))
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
                        return nachholen_modul.AUTOMATIK_AUS
                    if not self._ziel_gilt(ziel, jetzt_einst, nachgeholt):
                        return nachholen_modul.AUSGESCHALTET if nachgeholt else automatik_modul.VORLAUF_GEAENDERT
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
                        if nachgeholt:
                            heute = regeln.lokal(jetzt).date()
                            ergebnis.update(nachgeholt=True, vorbei_vor=heute.isoformat() if ziel < heute else None)
                        elif senden:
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
                if (not self._ziel_gilt(ziel, aktuell, nachgeholt) or aktuell.preis_max_cent != einst.preis_max_cent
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
        "vorlauf" (Vorlauf geändert oder Nachholen ausgeschaltet, nichts gesendet) oder "fertig"."""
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
            # Vor dem ersten Klick umgestellt: Die Zielwoche bleibt offen. Wurde beim Nachholen ausgeschaltet, kann sie später regulär fällig werden.
            umgestellt = {automatik_modul.VORLAUF_GEAENDERT, *((nachholen_modul.AUSGESCHALTET, nachholen_modul.AUTOMATIK_AUS) if ergebnis.get("nachgeholt") else ())}
            vorlauf = bool(zeilen) and gesendet == 0 and any(b["grund"] in umgestellt for b in zeilen)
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
                    "nachholen": self.nachholen().ein, "nachzuholen": [z.isoformat() for z in self.nachholen().offen],
                    "ergebnisse": self.automatik_ergebnisse()}
        termin = self.automatik_termin(jetzt, einst) if einst.ein else None
        if termin is not None:
            lauf, ziel = termin
            if lauf <= jetzt:
                lauf = max(jetzt, naechster) if naechster is not None else jetzt
            ergebnis.update(naechster_lauf=lauf.isoformat(timespec="minutes"), zielwoche=ziel.isoformat())
        return ergebnis

    def automatik_ergebnisse(self, wochen: set[str] | None = None) -> list[dict]:
        """Ergebnisse je Zielwoche, neueste zuerst: die letzten vier und dazu alle in den letzten zwei Wochen nachgeholten, oder genau `wochen`."""
        ergebnisse, gesehen = [], set()
        frisch = self.jetzt() - timedelta(weeks=2)
        for kennung, erg, erstellt in self.speicher.bestellanfragen(automatik_modul.PRAEFIX, 4 * automatik_modul.KENNUNGEN):
            woche = automatik_modul.woche_aus(kennung)
            if erg.get("wiederholen") or woche in gesehen or (wochen is not None and woche not in wochen):
                continue
            if wochen is None and len(gesehen) >= 4 and not (erg.get("nachgeholt") and datetime.fromisoformat(erstellt) >= frisch):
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
            ergebnisse.append({"woche": woche, "stand": erstellt, "fehler": erg.get("fehler"), "gebucht": erg.get("gebucht", []),
                               "nicht_gebucht": nicht_gebucht, "unklar": unbekannt, "summe_cent": erg.get("summe_cent", 0),
                               "uebersprungen": ueber, "nachgeholt": bool(erg.get("nachgeholt")), "vorbei_vor": erg.get("vorbei_vor")})
        return ergebnisse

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
        if ergebnis in ("fertig", "aufgegeben", "nachgeholt", "pause", "spaeter"):
            if ergebnis == self._letzte_meldung or self.melden is None:
                return
            if ergebnis == "pause" and not self.seitenfehler_neu():  # derselbe Seitenfehler wurde schon gemeldet (auch vor einem Neustart)
                self._letzte_meldung = ergebnis
                return
            self._letzte_meldung = None if ergebnis in ("fertig", "aufgegeben", "nachgeholt") else ergebnis
            if ergebnis in ("fertig", "aufgegeben", "nachgeholt"):
                self.seitenfehler_neu()  # eine geänderte Seite nennt schon diese Meldung (benachrichtigung.text, pause)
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
