# Neu für LunchLoop (Paket 2): Bestellablauf im Dienst statt in der Oberfläche (lunchloop/bestellkern/ablauf.py).
"""Ungelesene Tage erst lesen, dann bestellen, und die kombinierte Aktion (erst abbestellen, dann bestellen) laufen im Dienst.
Mensahaus wird simuliert, nie angesprochen. Erfundene Daten für zwei Kinder."""

import sqlite3
import threading
import unittest
from datetime import date, timedelta
from http import HTTPStatus
from unittest.mock import patch

from lunchloop import abruf
from lunchloop import dienst as dienst_modul
from lunchloop.bestellkern import ablauf

from .test_dienst import DienstBasis
from .kern.test_buchen import MONTAG, DIENSTAG

WOCHE3 = date(2026, 12, 14)  # beim Abruf der Tests nicht gelesen: „Stand unbekannt“
WOCHE3_DI = date(2026, 12, 15)


class LesenDannBestellen(DienstBasis):
    def bestaetigung(self, *paare):
        """Vorschau der sicheren Tage (wie die Oberfläche) und die passende Bestätigung."""
        tage = [{"kind": k, "datum": t.isoformat()} for k, t in paare]
        if not tage:
            return [], None
        status, v = self.vorschau_mit_konten({"aktion": "bestellen", "tage": tage})
        self.assertEqual(status, HTTPStatus.OK, v)
        gewaehlt = [(k["kind"], t) for k in v["kinder"] for t in k["tage"] if t["art"] == "bestellen"]
        return tage, {"aktion": "bestellen", "summe_cent": v["summe_cent"], "konto_stand": v["konto_stand"],
                      "tage": [{"kind": k, "datum": t["datum"], **({"menue": t["menue"]} if t.get("menue") else {})} for k, t in gewaehlt],
                      "preise": [{"kind": k, "datum": t["datum"], "preis_cent": t["preis_cent"]} for k, t in gewaehlt]}

    def lesen_bestellen(self, sicher=(), lesen=(), kennung="auftrag-lesen-1", bestaetigt="auto"):
        tage, b = self.bestaetigung(*sicher) if bestaetigt == "auto" else ([{"kind": k, "datum": t.isoformat()} for k, t in sicher], bestaetigt)
        eingabe = {"anfrage_id": kennung, "aktion": "bestellen", "lesen": [{"kind": k, "datum": t.isoformat()} for k, t in lesen],
                   "konten": self.konten()}
        if tage:
            eingabe.update(tage=tage, bestaetigt=b)
        return self.dienst.bestellen(eingabe)

    def test_ungelesene_tage_werden_gelesen_und_danach_bestellt_zwei_kinder(self):
        self.abrufen()
        vorher = len(self.anbieter.lesen_aufrufe)
        status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("anna", WOCHE3), ("ben", WOCHE3_DI)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(self.anbieter.lesen_aufrufe[vorher], [WOCHE3])  # genau die Woche der ungelesenen Tage
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG), ("anna", WOCHE3), ("ben", WOCHE3_DI)})
        self.assertEqual({(g["kind"], g["datum"]) for g in antwort["gebucht"]},
                         {("anna", "2026-12-07"), ("anna", "2026-12-14"), ("ben", "2026-12-15")})

    def test_nur_ungelesene_tage_ohne_bestaetigung(self):
        status, antwort = self.lesen_bestellen(lesen=[("ben", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(self.anbieter.bestellt, {("ben", WOCHE3)})

    def test_gelesener_tag_der_schon_bestellt_ist_wird_nicht_gesendet(self):
        self.anbieter.bestellt = {("anna", WOCHE3)}
        status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3), ("ben", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual([(k, t) for k, t, _ in self.anbieter.gesendet], [("ben", WOCHE3)])
        self.assertIn(("anna", "2026-12-14"), {(u["kind"], u["datum"]) for u in antwort["uebersprungen"]})

    def test_nach_dem_lesen_nichts_zu_bestellen(self):
        self.anbieter.bestellt = {("anna", WOCHE3)}
        status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(antwort["gebucht"], [])
        self.assertEqual(self.anbieter.gesendet, [])

    def test_scheitert_das_lesen_wird_nichts_gesendet_und_die_kennung_verworfen(self):
        self.abrufen()
        self.anbieter.lesen_fehler = "Seite nicht lesbar"
        status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("anna", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(antwort["fehler"], ablauf.LESEN_GESCHEITERT)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.dienst.auftrag_status("auftrag-lesen-1")[1]["status"], "unbekannt")
        self.anbieter.lesen_fehler = None
        status, _ = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("anna", WOCHE3)])  # dieselbe Kennung sendet nie
        self.assertEqual(status, HTTPStatus.CONFLICT)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_unerwarteter_fehler_beim_lesen_sendet_nichts(self):
        with patch.object(abruf, "mensamax_abrufen", side_effect=RuntimeError("kaputt")):
            status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(antwort["fehler"], ablauf.LESEN_GESCHEITERT)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abbruch_waehrend_des_lesens_sendet_nichts(self):
        echt = abruf.mensamax_abrufen

        def abbrechen_dann_lesen(*args, **kwargs):
            self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-lesen-1")[1], {"abgebrochen": True})
            self.assertIn("lesen", self.dienst.fortschritt("auftrag-lesen-1"))
            return echt(*args, **kwargs)

        with patch.object(abruf, "mensamax_abrufen", abbrechen_dann_lesen):
            status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(antwort["fehler"], ablauf.LESEN_ABGEBROCHEN)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-lesen-1")[1], {"abgebrochen": True})  # bleibt verworfen, sendet nie
        self.assertNotIn("lesen", self.dienst.fortschritt("auftrag-lesen-1"))

    def test_abbruch_vor_beginn_des_lesens_sendet_nichts(self):
        # Review PR #38 (Codex, Runde 1): Das Fenster wird geschlossen, bevor das Lesen beginnt.
        echt = abruf.playwright_pruefen

        def abbrechen_dann_pruefen():
            self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-lesen-1")[1], {"abgebrochen": True})
            return echt()

        with patch.object(abruf, "playwright_pruefen", abbrechen_dann_pruefen):
            status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3), ("ben", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(antwort["fehler"], ablauf.LESEN_ABGEBROCHEN)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.anbieter.lesen_aufrufe, [])

    def test_abbruch_vor_dem_eintreffen_des_auftrags_verwirft_die_kennung(self):
        self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-lesen-1")[1], {"abgebrochen": True})
        status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3)])  # kommt später an
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.dienst.auftrag_status("auftrag-lesen-1")[1]["status"], "unbekannt")

    def test_paralleler_versuch_entfernt_den_abbruch_des_lesenden_nicht(self):
        # Review PR #38 (Codex, Runde 2): Eine gleichzeitige Wiederholung derselben Kennung endet mit 202, während der erste liest.
        echt = abruf.mensamax_abrufen
        antworten = []

        def wiederholung_dann_abbruch(*args, **kwargs):
            antworten.append(self.lesen_bestellen(lesen=[("anna", WOCHE3)]))  # derselbe Auftrag noch einmal (läuft schon)
            antworten.append(self.dienst.bestellung_abbrechen("auftrag-lesen-1")[1])
            return echt(*args, **kwargs)

        with patch.object(abruf, "mensamax_abrufen", wiederholung_dann_abbruch):
            status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3)])
        self.assertEqual(antworten[0][0], HTTPStatus.ACCEPTED)
        self.assertEqual(antworten[1], {"abgebrochen": True})
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])


    def test_abbruch_nach_dem_lesen_stoppt_die_weiteren_klicks(self):
        def abbrechen(kind, tag):
            self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-lesen-1")[1], {"abgebrochen": True})

        self.anbieter.beim_klick = abbrechen
        status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3), ("ben", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(len(self.anbieter.gesendet), 1)
        self.assertTrue(antwort["abgebrochen"])
        self.assertEqual([z["grund"] for z in antwort["nicht_gebucht"]], [ablauf.ABGEBROCHEN_GRUND])
        self.assertEqual(self.dienst._stopp, set())

    def test_falsche_summe_der_bekannten_tage_sendet_nichts(self):
        # Review PR #38: Die bestätigte Summe der bekannten Tage muss zu ihren Einzelpreisen passen.
        self.abrufen()
        tage, b = self.bestaetigung(("anna", MONTAG))
        vorher = len(self.anbieter.lesen_aufrufe)
        status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("ben", WOCHE3)], bestaetigt={**b, "summe_cent": 0})
        self.assertEqual(status, HTTPStatus.BAD_REQUEST, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(len(self.anbieter.lesen_aufrufe), vorher)  # abgelehnt, bevor gelesen wird

    def test_fremde_preise_eines_ungelesenen_tages_zaehlen_nie_zur_summe(self):
        # Review PR #38 (Runde 2): ein zusätzlicher Preis für einen nicht bestätigten Tag gleicht keine falsche Summe aus.
        self.abrufen()
        tage, b = self.bestaetigung(("anna", MONTAG))
        manipuliert = {**b, "summe_cent": 0, "preise": b["preise"] + [{"kind": "ben", "datum": WOCHE3.isoformat(), "preis_cent": -b["summe_cent"]}]}
        status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("ben", WOCHE3)], bestaetigt=manipuliert)
        self.assertEqual(status, HTTPStatus.BAD_REQUEST, antwort)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abbruch_nach_dem_bestellen_aendert_nichts(self):
        status, _ = self.lesen_bestellen(lesen=[("anna", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CREATED)
        self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-lesen-1")[1], {"abgebrochen": False})
        self.assertEqual(self.dienst.auftrag_status("auftrag-lesen-1")[1]["status"], "fertig")
        self.assertEqual(self.dienst.bestellung_abbrechen("x")[0], HTTPStatus.BAD_REQUEST)

    def test_anderer_preis_eines_sicheren_tages_verlangt_neue_bestaetigung(self):
        self.abrufen()
        tage, b = self.bestaetigung(("anna", MONTAG))
        self.anbieter.preise[MONTAG] = 999  # MensaMax zeigt beim Lesen einen anderen Preis

        def lesen_mit_montag(*args, **kwargs):  # die Woche des sicheren Tages wird mitgelesen
            wochen = args[4]
            return echt(*args[:4], sorted({*wochen, MONTAG}), **kwargs)

        echt = abruf.mensamax_abrufen
        with patch.object(abruf, "mensamax_abrufen", lesen_mit_montag):
            status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("ben", WOCHE3)], bestaetigt=b)
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertTrue(antwort["neu_bestaetigen"])
        self.assertEqual(antwort["fehler"], ablauf.LESEN_GEAENDERT)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_geaendertes_konto_sendet_nichts(self):
        self.abrufen()
        konten = self.konten()
        status, antwort = self.dienst.bestellen({"anfrage_id": "auftrag-konto-1", "aktion": "bestellen",
                                                 "lesen": [{"kind": "anna", "datum": WOCHE3.isoformat()}],
                                                 "konten": {**konten, "anna": "anderes-konto"}})
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(antwort["verworfen"], ["anna"])
        self.assertEqual(self.anbieter.gesendet, [])

    def test_alte_kontobestaetigung_der_bekannten_tage_sendet_nichts(self):
        # Review PR #38 (Runde 4): aktuelle Einzelkennzeichen in „konten“ ersetzen nie die Kontozuordnung der bestätigten Vorschau.
        self.abrufen()
        tage, b = self.bestaetigung(("anna", MONTAG))
        status, antwort = self.aendern({"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                        "benutzer": "anna-neu", "kennwort": "neues-kennwort"})
        self.assertEqual(status, HTTPStatus.OK, antwort)
        self.abrufen()
        eingabe = {"anfrage_id": "auftrag-konto-alt", "aktion": "bestellen", "tage": tage, "bestaetigt": b,
                   "lesen": [{"kind": "ben", "datum": WOCHE3_DI.isoformat()}], "konten": self.konten()}
        status, antwort = self.dienst.bestellen(eingabe)
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        status, _ = self.dienst.bestellen(eingabe)  # auch eine Wiederholung sendet nie
        self.assertEqual(status, HTTPStatus.CONFLICT)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abgelehnt_wegen_seitenpause_bleibt_auch_nach_der_freigabe_gesperrt(self):
        # Review PR #38 (Runde 4): Pause, Freigabe, Wiederholung derselben Anfrage ergibt keine Klicks.
        self.abrufen()
        self.dienst.speicher.seitencheck_setzen("Seite geändert: Aktion Bestellen fehlt.", self.dienst.jetzt())
        status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("ben", WOCHE3)], kennung="auftrag-lesen-pause")
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.dienst.speicher.seitencheck_setzen(None, self.dienst.jetzt())
        self.assertIsNone(automatik_pause(self.dienst))
        status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("ben", WOCHE3)], kennung="auftrag-lesen-pause")
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_ablehnung_nach_dem_lesen_bleibt_endgueltig(self):
        # Review PR #38 (Runde 5): Der Anmeldespeicher fällt erst nach dem Lesen aus; die Wiederholung (ohne Statusabfrage) sendet nie.
        self.abrufen()
        echt, aufrufe = self.dienst.geheim, []

        def geheim():
            aufrufe.append(1)
            if len(aufrufe) == 2:
                raise dienst_modul.geheim_modul.GeheimFehler("Anmeldespeicher nicht erreichbar.")
            return echt()

        with patch.object(self.dienst, "geheim", side_effect=geheim):
            status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("ben", WOCHE3)], kennung="auftrag-lesen-spaet")
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(len(aufrufe), 2)
        status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("ben", WOCHE3)], kennung="auftrag-lesen-spaet")
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_wiederholte_kennung_sendet_nie_ein_zweites_mal(self):
        status, _ = self.lesen_bestellen(lesen=[("anna", WOCHE3)], kennung="auftrag-lesen-fest")
        self.assertEqual(status, HTTPStatus.CREATED)
        gesendet = list(self.anbieter.gesendet)
        status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3)], kennung="auftrag-lesen-fest")
        self.assertEqual(status, HTTPStatus.OK, antwort)
        self.assertTrue(antwort["wiederholt"])
        self.assertEqual(self.anbieter.gesendet, gesendet)

    def test_gewaehltes_menue_eines_ungelesenen_tages_wird_gesendet(self):
        self.anbieter.zeilen = {"Vegetarische Alternative": ("Gemüsebratling", 360)}
        status, antwort = self.dienst.bestellen({
            "anfrage_id": "auftrag-menue-lesen", "aktion": "bestellen", "konten": self.konten(),
            "lesen": [{"kind": "anna", "datum": WOCHE3.isoformat(), "menue": "Vegetarische Alternative"},
                      {"kind": "ben", "datum": WOCHE3.isoformat()}]})
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(self.anbieter.menue_gesendet, {("anna", WOCHE3): "Vegetarische Alternative", ("ben", WOCHE3): "Tagesessen Kita"})

    def test_ungueltige_angaben(self):
        konten = self.konten()
        faelle = [
            {"anfrage_id": "auftrag-x-0001", "aktion": "abbestellen", "lesen": [{"kind": "anna", "datum": "2026-12-14"}], "konten": konten},
            {"anfrage_id": "auftrag-x-0002", "aktion": "bestellen", "lesen": [{"kind": "zoe", "datum": "2026-12-14"}], "konten": konten},
            {"anfrage_id": "auftrag-x-0003", "aktion": "bestellen", "lesen": [{"kind": "anna", "datum": "2027-06-14"}], "konten": konten},
            {"anfrage_id": "auftrag-x-0004", "aktion": "bestellen", "lesen": [{"kind": "anna", "datum": "2026-12-14"}]},
            {"anfrage_id": "auftrag-x-0005", "aktion": "bestellen", "lesen": [{"kind": "anna", "datum": "2026-12-14"}], "konten": konten,
             "bestaetigt": {}},
            {"anfrage_id": "auftrag-x-0006", "aktion": "bestellen", "lesen": [{"kind": "anna", "datum": "2026-12-14"}], "konten": konten,
             "trotz_frist": []},
            {"anfrage_id": "auftrag-x-0007", "aktion": "bestellen", "lesen": "2026-12-14", "konten": konten},
        ]
        for eingabe in faelle:
            with self.subTest(eingabe["anfrage_id"]):
                status, _ = self.dienst.bestellen(eingabe)
                self.assertEqual(status, HTTPStatus.BAD_REQUEST)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.anbieter.lesen_aufrufe, [])

    def test_hoechstens_200_tage_zusammen(self):
        with self.assertRaises(ValueError):
            ablauf.lesen_eingabe({"lesen": [{"kind": "anna", "datum": "2026-12-14"}]}, ["anna"], "bestellen",
                                 [(f"k{i}", date(2026, 12, 7)) for i in range(200)])
        self.assertEqual(len(ablauf.lesen_eingabe({"lesen": [{"kind": "anna", "datum": "2026-12-14"}]}, ["anna"], "bestellen",
                                                  [(f"k{i}", date(2026, 12, 7)) for i in range(199)])), 1)


class NachDemLesen(unittest.TestCase):
    """Die reine Regel, ob nach dem Lesen ohne neue Bestätigung gesendet werden darf."""

    def neu(self, *tage, pause=None, ohne_preis=0):
        return {"aktion": "bestellen", "pause": pause, "ohne_preis": ohne_preis,
                "kinder": [{"kind": k, "tage": [{"datum": d, "art": "bestellen", "preis_cent": p, "menue": "Tagesessen Kita"}]}
                           for k, d, p in tage]}

    def test_regeln(self):
        bestaetigt = {("anna", "2026-12-07"): (350, "Tagesessen Kita")}
        lesen = {("ben", "2026-12-14")}
        gleich = self.neu(("anna", "2026-12-07", 350), ("ben", "2026-12-14", 350))
        self.assertEqual(ablauf.nach_dem_lesen(bestaetigt, lesen, gleich), [("anna", "2026-12-07"), ("ben", "2026-12-14")])
        self.assertIsNone(ablauf.nach_dem_lesen(bestaetigt, lesen, self.neu(("anna", "2026-12-07", 360))))  # anderer Preis
        self.assertIsNone(ablauf.nach_dem_lesen(bestaetigt, lesen, self.neu(("ben", "2026-12-14", 350))))  # sicherer Tag fehlt
        self.assertIsNone(ablauf.nach_dem_lesen(bestaetigt, lesen, self.neu(("anna", "2026-12-07", 350), ("ben", "2026-12-15", 350))))
        self.assertIsNone(ablauf.nach_dem_lesen(bestaetigt, lesen, self.neu(("anna", "2026-12-07", 350), ("ben", "2026-12-14", None))))
        self.assertIsNone(ablauf.nach_dem_lesen(bestaetigt, lesen, {**gleich, "pause": "Seite geändert"}))
        self.assertEqual(ablauf.nach_dem_lesen({}, lesen, self.neu()), [])

    def test_lesen_wochen(self):
        heute = date(2026, 12, 3)
        self.assertEqual(ablauf.lesen_wochen([("anna", date(2026, 12, 16)), ("ben", date(2026, 12, 14))], heute, 12), [date(2026, 12, 14)])
        with self.assertRaises(ValueError):
            ablauf.lesen_wochen([("anna", date(2026, 11, 27))], heute, 12)
        with self.assertRaises(ValueError):
            ablauf.lesen_wochen([("anna", date(2027, 3, 1))], heute, 12)

    def test_beides_weiter(self):
        self.assertTrue(ablauf.beides_weiter({"gebucht": [{"kind": "anna"}], "nicht_gebucht": [], "unklar": []}))
        for liste in ("nicht_gebucht", "unklar", "stand_unbekannt", "uebersprungen"):
            self.assertFalse(ablauf.beides_weiter({liste: [{"kind": "anna"}]}))


class Beides(DienstBasis):
    def teil(self, aktion, *paare):
        tage = [{"kind": k, "datum": t.isoformat()} for k, t in paare]
        status, v = self.vorschau_mit_konten({"aktion": aktion, "tage": tage})
        self.assertEqual(status, HTTPStatus.OK, v)
        gewaehlt = [(k["kind"], t) for k in v["kinder"] for t in k["tage"] if t["art"] == aktion]
        return {"tage": tage, "bestaetigt": {
            "aktion": aktion, "summe_cent": v["summe_cent"], "konto_stand": v["konto_stand"],
            "tage": [{"kind": k, "datum": t["datum"], **({"menue": t["menue"]} if t.get("menue") else {})} for k, t in gewaehlt],
            "preise": [{"kind": k, "datum": t["datum"], "preis_cent": t["preis_cent"]} for k, t in gewaehlt]}}

    def beides(self, kennung="auftrag-beides-1"):
        return self.dienst.beides({"anfrage_id": kennung, "abbestellen": self.teil("abbestellen", ("anna", MONTAG)),
                                   "bestellen": self.teil("bestellen", ("ben", DIENSTAG))})

    def test_erst_abbestellen_dann_bestellen_zwei_kinder(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        status, antwort = self.beides()
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual([(k, t, a) for k, t, a in self.anbieter.gesendet], [("anna", MONTAG, "abbestellen"), ("ben", DIENSTAG, "bestellen")])
        self.assertEqual(self.anbieter.bestellt, {("ben", DIENSTAG)})
        self.assertIsNotNone(antwort["bestellen"])
        for endung in (ablauf.BEIDES_ENDUNG_AB, ablauf.BEIDES_ENDUNG_BE):
            self.assertEqual(self.dienst.auftrag_status("auftrag-beides-1" + endung)[1]["status"], "fertig")
        gesendet = list(self.anbieter.gesendet)
        status, antwort = self.beides()  # dieselbe Kennung: gespeicherte Ergebnisse, nie ein zweites Senden
        self.assertEqual(status, HTTPStatus.OK, antwort)
        self.assertTrue(antwort["wiederholt"])
        self.assertEqual(self.anbieter.gesendet, gesendet)

    def test_nicht_bestaetigtes_abbestellen_stoppt_das_bestellen(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        self.anbieter.ablehnen = {("anna", MONTAG)}
        status, antwort = self.beides()
        self.assertEqual(antwort["stopp"], ablauf.BEIDES_GESTOPPT)
        self.assertIsNone(antwort["bestellen"])
        self.assertNotIn(("ben", DIENSTAG, "bestellen"), self.anbieter.gesendet)
        self.assertEqual(self.dienst.auftrag_status("auftrag-beides-1" + ablauf.BEIDES_ENDUNG_BE)[1]["status"], "unbekannt")
        self.assertIn(status, (HTTPStatus.CREATED, HTTPStatus.OK))

    def test_abgelehntes_abbestellen_sendet_gar_nichts(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        self.dienst.speicher.seitencheck_setzen("Seite geändert: Aktion Bestellen fehlt.", self.dienst.jetzt())
        teile = {"abbestellen": self.teil("abbestellen", ("anna", MONTAG)), "bestellen": self.teil("bestellen", ("ben", DIENSTAG))}
        status, antwort = self.dienst.beides({"anfrage_id": "auftrag-beides-1", **teile})
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        # Review PR #38: Nach Freigabe der Seite sendet dieselbe Anfrage nie, auch nicht nur das Abbestellen. (Vor jedem Nachlesen
        # geprüft: Das Nachlesen einer unbekannten Kennung verwirft sie selbst.)
        self.dienst.speicher.seitencheck_setzen(None, self.dienst.jetzt())
        self.assertIsNone(automatik_pause(self.dienst))
        status, antwort = self.dienst.beides({"anfrage_id": "auftrag-beides-1", **teile})
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        for endung in (ablauf.BEIDES_ENDUNG_AB, ablauf.BEIDES_ENDUNG_BE):
            self.assertEqual(self.dienst.auftrag_status("auftrag-beides-1" + endung)[1]["status"], "unbekannt")

    def test_bestellteil_gilt_bis_zum_senden_als_laufend(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        gesehen = []
        echt_beim_klick = None

        def beim_klick(kind, tag):  # während das Abbestellen klickt, fragt die Oberfläche nach dem Bestellteil
            if kind == "anna":
                gesehen.append(self.dienst.auftrag_status("auftrag-beides-1" + ablauf.BEIDES_ENDUNG_BE)[1]["status"])
            if echt_beim_klick:
                echt_beim_klick(kind, tag)

        self.anbieter.beim_klick = beim_klick
        status, antwort = self.beides()
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(gesehen, ["laeuft"])
        self.assertIn(("ben", DIENSTAG), self.anbieter.bestellt)

    def test_endgueltig_ungesendeter_bestellteil_wird_nie_nachgeholt(self):
        # Review PR #38 (Codex, Runde 1): Nach dem Abbestellen belegt ein anderer Abruf den Browser; der Bestellteil bleibt ungesendet.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        teile = {"abbestellen": self.teil("abbestellen", ("anna", MONTAG)), "bestellen": self.teil("bestellen", ("ben", DIENSTAG))}
        echt, aufrufe = self.dienst.browser_belegen, []

        def zweiter_belegt():
            aufrufe.append(1)
            if len(aufrufe) == 2:
                raise dienst_modul.Belegt()
            return echt()

        with patch.object(self.dienst, "browser_belegen", zweiter_belegt):
            status, antwort = self.dienst.beides({"anfrage_id": "auftrag-beides-2", **teile})
        self.assertIsNone(antwort["bestellen"], antwort)
        self.assertIn("nicht gesendet", antwort["stopp"])
        status, antwort = self.dienst.beides({"anfrage_id": "auftrag-beides-2", **teile})  # Wiederholung derselben Anfrage
        self.assertIsNone(antwort["bestellen"], antwort)
        self.assertNotIn(("ben", DIENSTAG), self.anbieter.bestellt)
        self.assertEqual(self.dienst.auftrag_status("auftrag-beides-2" + ablauf.BEIDES_ENDUNG_BE)[1]["status"], "unbekannt")

    def test_laufender_bestellteil_bleibt_laufend(self):
        # Review PR #38 (Codex, Runde 1): Eine Wiederholung, während der Bestellteil noch läuft, ist kein Stopp.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        echt = self.dienst.bestellen

        def bestellteil_laeuft(eingabe):
            if eingabe.get("aktion") == "bestellen":
                return HTTPStatus.ACCEPTED, {"status": "laeuft", "anfrage_id": eingabe["anfrage_id"]}
            return echt(eingabe)

        with patch.object(self.dienst, "bestellen", bestellteil_laeuft):
            status, antwort = self.beides()
        self.assertEqual(status, HTTPStatus.ACCEPTED, antwort)
        self.assertEqual(antwort, {"status": "laeuft", "anfrage_id": "auftrag-beides-1"})


    def test_abbruch_waehrend_des_abbestellens_sendet_das_bestellen_nie(self):
        # Entscheidung des Nutzers vom 20.12.2026: Gesendetes bleibt, danach wird weder bestellt noch abbestellt.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()

        def abbrechen(kind, tag):
            self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-beides-1"), (HTTPStatus.OK, {"abgebrochen": True}))

        self.anbieter.beim_klick = abbrechen
        status, antwort = self.beides()
        self.assertIn(status, (HTTPStatus.CREATED, HTTPStatus.OK), antwort)
        self.assertEqual(self.anbieter.gesendet, [("anna", MONTAG, "abbestellen")])  # der laufende Klick bleibt
        self.assertIsNone(antwort["bestellen"])
        self.assertEqual(antwort["stopp"], ablauf.BEIDES_ABGEBROCHEN)
        self.assertTrue(antwort["abgebrochen"])
        self.assertEqual(self.dienst.auftrag_status("auftrag-beides-1" + ablauf.BEIDES_ENDUNG_BE)[1]["status"], "unbekannt")
        self.anbieter.beim_klick = None
        status, antwort = self.beides()  # eine Wiederholung holt das Bestellen nie nach
        self.assertEqual(self.anbieter.gesendet, [("anna", MONTAG, "abbestellen")])
        self.assertEqual(self.dienst._stopp, set())

    def test_abbruch_waehrend_des_bestellteils_behaelt_das_gesendete(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        klicks = []

        def abbrechen(kind, tag):
            klicks.append((kind, tag))
            if kind == "ben":
                self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-beides-1")[1], {"abgebrochen": True})

        self.anbieter.beim_klick = abbrechen
        status, antwort = self.dienst.beides({"anfrage_id": "auftrag-beides-1", "abbestellen": self.teil("abbestellen", ("anna", MONTAG)),
                                              "bestellen": self.teil("bestellen", ("ben", MONTAG), ("ben", DIENSTAG))})
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual([(k, t) for k, t, _ in self.anbieter.gesendet], [("anna", MONTAG), ("ben", MONTAG)])
        self.assertTrue(antwort["abgebrochen"])
        self.assertEqual([(z["kind"], z["grund"]) for z in antwort["bestellen"]["nicht_gebucht"]], [("ben", ablauf.ABGEBROCHEN_GRUND)])
        self.assertEqual(self.dienst._stopp, set())

    def test_frueher_abbruch_vor_dem_start_des_abbestellteils_sendet_nichts(self):
        # Review PR #38 (Codex, Runde 4): Der Abbruch kommt, nachdem die Teile vorgemerkt sind, aber bevor das Abbestellen als laufend gilt.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        echt = self.dienst.bestellen

        def erst_abbrechen(eingabe):
            if eingabe.get("aktion") == "abbestellen":
                self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-beides-1")[1], {"abgebrochen": True})
            return echt(eingabe)

        with patch.object(self.dienst, "bestellen", erst_abbrechen):
            status, antwort = self.beides()
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertTrue(antwort["abgebrochen"])
        self.assertEqual(self.anbieter.gesendet, [])
        for endung in (ablauf.BEIDES_ENDUNG_AB, ablauf.BEIDES_ENDUNG_BE):
            self.assertEqual(self.dienst.auftrag_status("auftrag-beides-1" + endung)[1]["status"], "unbekannt")
        self.assertEqual(self.dienst._stopp, set())

    def test_abbruch_vor_dem_eintreffen_verwirft_beide_teile(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-beides-1")[1], {"abgebrochen": True})
        status, antwort = self.beides()
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_unvollstaendiger_bestellteil_storniert_nie(self):
        # Review PR #38: Beide Teile werden vor dem ersten Klick geprüft.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        ab = self.teil("abbestellen", ("anna", MONTAG))
        for bestellen in ({}, {"tage": [{"kind": "ben", "datum": DIENSTAG.isoformat()}]}):
            with self.subTest(bestellen=bestellen):
                status, antwort = self.dienst.beides({"anfrage_id": "auftrag-beides-7", "abbestellen": ab, "bestellen": bestellen})
                self.assertEqual(status, HTTPStatus.BAD_REQUEST, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertIn(("anna", MONTAG), self.anbieter.bestellt)

    def test_widerspruechlicher_bestellteil_storniert_nie(self):
        # Review PR #38 (Runde 2): formal gültig, aber nicht mehr die aktuelle Vorschau: vor dem ersten Klick abgelehnt.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        ab = self.teil("abbestellen", ("anna", MONTAG))
        be = self.teil("bestellen", ("ben", DIENSTAG))
        faelle = {"preise": {"preise": []}, "summe": {"summe_cent": 0}, "konto": {"konto_stand": "veraltet"}}
        for name, aenderung in faelle.items():
            with self.subTest(name):
                status, antwort = self.dienst.beides({"anfrage_id": f"auftrag-beides-{name}", "abbestellen": ab,
                                                      "bestellen": {**be, "bestaetigt": {**be["bestaetigt"], **aenderung}}})
                self.assertIn(status, (HTTPStatus.CONFLICT, HTTPStatus.BAD_REQUEST), antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertIn(("anna", MONTAG), self.anbieter.bestellt)

    def test_abgelehnte_vorschau_sperrt_beide_teile_auch_nach_rueckkehr_zum_alten_stand(self):
        # Review PR #38 (Runde 3): eine verspätete Kopie derselben Anfrage sendet nach der Ablehnung nie ohne neue Bestätigung.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-beides-alt", "abbestellen": self.teil("abbestellen", ("anna", MONTAG)),
                   "bestellen": self.teil("bestellen", ("ben", DIENSTAG))}
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", DIENSTAG)}  # inzwischen anderswo bestellt
        self.abrufen()
        status, antwort = self.dienst.beides(anfrage)
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.anbieter.bestellt = {("anna", MONTAG)}  # zurück zum alten Stand
        self.abrufen()
        status, antwort = self.dienst.beides(anfrage)
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG)})

    def test_einzelauftrag_mit_veralteter_vorschau_bleibt_gesperrt(self):
        # Review PR #38 (Runde 3), gleiche Regel ohne Doppelauftrag
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-einzeln-alt", "aktion": "bestellen", **self.teil("bestellen", ("ben", DIENSTAG))}
        self.anbieter.bestellt = {("ben", DIENSTAG)}
        self.abrufen()
        self.assertEqual(self.dienst.bestellen(anfrage)[0], HTTPStatus.CONFLICT)
        self.anbieter.bestellt = set()
        self.abrufen()
        status, antwort = self.dienst.bestellen(anfrage)
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_verworfener_bestellteil_verhindert_das_abbestellen(self):
        # Review PR #38 (Runde 3): beide Teile gemeinsam auswerten, nie nur abbestellen.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        self.assertEqual(self.dienst.auftrag_status("auftrag-beides-1" + ablauf.BEIDES_ENDUNG_BE)[1]["status"], "unbekannt")  # verwirft
        status, antwort = self.beides()
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG)})
        status, _ = self.beides()  # auch eine Wiederholung storniert nicht
        self.assertEqual(status, HTTPStatus.CONFLICT)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abbruch_waehrend_der_vorpruefung_bleibt_wirksam(self):
        # Review PR #38 (Runde 4): ein bestätigter Abbruch während der ersten Prüfung von <id>-ab darf nicht weggeräumt werden.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-beides-1", "abbestellen": self.teil("abbestellen", ("anna", MONTAG)),
                   "bestellen": self.teil("bestellen", ("ben", DIENSTAG))}
        echt, echt_stoppen, ergebnis, faeden = self.dienst._frueherer_auftrag, self.dienst._stoppen, [], []
        vorgemerkt = threading.Event()

        def stoppen(kennungen):
            getroffen = echt_stoppen(kennungen)
            vorgemerkt.set()
            return getroffen

        def frueherer_auftrag(kennung, versuch=None):
            if kennung.endswith(ablauf.BEIDES_ENDUNG_AB) and not faeden:
                # Die Prüfung hält die Schreibsperre: Bestätigt wird erst danach (Review PR #38, Runde 10), vorgemerkt aber sofort
                faeden.append(threading.Thread(target=lambda: ergebnis.append(self.dienst.bestellung_abbrechen("auftrag-beides-1"))))
                faeden[0].start()
                self.assertTrue(vorgemerkt.wait(5))
            return echt(kennung, versuch)

        with patch.object(self.dienst, "_frueherer_auftrag", side_effect=frueherer_auftrag), \
                patch.object(self.dienst, "_stoppen", side_effect=stoppen):
            status, antwort = self.dienst.beides(anfrage)
            faeden[0].join(5)
        self.assertEqual([e[1] for e in ergebnis], [{"abgebrochen": True}])
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG)})

    def test_parallele_kopie_bei_belegtem_browser_bestellt_nie_nur_ab(self):
        # Review PR #38 (Runde 5): Die erste Kopie wird abgelehnt (Browser belegt); während sie aufräumt, startet eine zweite Kopie und
        # beginnt das Abbestellen. Ohne gemeinsame Gesamtkennung bestellte die zweite nur ab. Erwartet: keine Klicks.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-beides-1", "abbestellen": self.teil("abbestellen", ("anna", MONTAG)),
                   "bestellen": self.teil("bestellen", ("ben", DIENSTAG))}
        echt_bestellen, zweite, faeden = self.dienst.bestellen, [], []
        klickt, weiter = threading.Event(), threading.Event()

        def beim_klick(kind, tag):  # die zweite Kopie steht vor ihrem ersten Klick, bis die erste fertig aufgeräumt hat
            klickt.set()
            weiter.wait(5)

        def bestellen(eingabe):  # die erste Kopie hat ihre Ablehnung, räumt aber noch nicht auf
            ergebnis = echt_bestellen(eingabe)
            if not faeden:
                self.dienst.browser_sperre.release()  # der andere Abruf ist vorbei
                def zweite_kopie():
                    zweite.append(self.dienst.beides(anfrage))
                    klickt.set()  # fertig ohne Klick: auch dann geht es weiter

                faeden.append(threading.Thread(target=zweite_kopie))
                faeden[0].start()
                klickt.wait(5)  # bis die zweite Kopie klickt oder fertig ist
            return ergebnis

        self.anbieter.beim_klick = beim_klick
        self.assertTrue(self.dienst.browser_sperre.acquire(blocking=False))  # ein anderer Abruf läuft
        with patch.object(self.dienst, "bestellen", side_effect=bestellen):
            status, antwort = self.dienst.beides(anfrage)
        weiter.set()
        faeden[0].join(5)
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertIn(zweite[0][0], (HTTPStatus.ACCEPTED, HTTPStatus.CONFLICT), zweite)
        status, antwort = self.dienst.beides(anfrage)  # später wiederholt
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG)})

    def test_einzelauftrag_bei_belegtem_browser_bleibt_gesperrt(self):
        # Review PR #38 (Runde 5), gleiche Regel ohne Doppelauftrag
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-einzeln-belegt", "aktion": "bestellen", **self.teil("bestellen", ("ben", DIENSTAG))}
        self.assertTrue(self.dienst.browser_sperre.acquire(blocking=False))
        try:
            self.assertEqual(self.dienst.bestellen(anfrage)[0], HTTPStatus.CONFLICT)
        finally:
            self.dienst.browser_sperre.release()
        status, antwort = self.dienst.bestellen(anfrage)
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_bestaetigter_abbruch_haelt_auch_nach_einem_speicherfehler(self):
        # Review PR #38 (Runde 6): Abbruch während des Abbestellens, danach ein vorübergehender Datenbankfehler beim Verwerfen des
        # Bestellteils. Die Wiederholung derselben Kennung (ohne Statusabfrage) darf den Bestellteil nie nachholen.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-beides-1", "abbestellen": self.teil("abbestellen", ("anna", MONTAG)),
                   "bestellen": self.teil("bestellen", ("ben", DIENSTAG))}

        def abbrechen(kind, tag):
            self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-beides-1")[1], {"abgebrochen": True})

        echt_verwerfen = self.dienst._ungesendet_verwerfen

        def verwerfen(kennung):
            if kennung.endswith(ablauf.BEIDES_ENDUNG_BE):
                raise sqlite3.OperationalError("database is locked")
            return echt_verwerfen(kennung)

        self.anbieter.beim_klick = abbrechen
        with patch.object(self.dienst, "_ungesendet_verwerfen", side_effect=verwerfen), self.assertRaises(sqlite3.OperationalError):
            self.dienst.beides(anfrage)
        self.anbieter.beim_klick = None
        status, antwort = self.dienst.beides(anfrage)
        self.assertIsNone(antwort.get("bestellen"), antwort)
        self.assertEqual(self.anbieter.gesendet, [("anna", MONTAG, "abbestellen")])
        self.assertEqual(self.anbieter.bestellt, set())

    def test_abbruch_ueber_die_zweite_pruefung_sperrt_den_bestellteil_ebenso(self):
        # Review PR #38 (Runde 7): Der Abbruch trifft den Auftrag erst bei der zweiten Prüfung (unter der Schreibsperre); auch dann ist
        # der Bestellteil vor der Bestätigung dauerhaft gesperrt, und eine Wiederholung nach einem Speicherfehler bestellt nie.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-beides-1", "abbestellen": self.teil("abbestellen", ("anna", MONTAG)),
                   "bestellen": self.teil("bestellen", ("ben", DIENSTAG))}
        echt_stoppen, echt_verwerfen, pruefungen = self.dienst._stoppen, self.dienst._ungesendet_verwerfen, []

        def stoppen(kennungen):  # die erste, schnelle Prüfung kommt zu früh
            pruefungen.append(1)
            return False if len(pruefungen) == 1 else echt_stoppen(kennungen)

        def abbrechen(kind, tag):
            with patch.object(self.dienst, "_stoppen", side_effect=stoppen):
                self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-beides-1")[1], {"abgebrochen": True})
            self.assertEqual(len(pruefungen), 2)

        def verwerfen(kennung):
            if kennung.endswith(ablauf.BEIDES_ENDUNG_BE):
                raise sqlite3.OperationalError("database is locked")
            return echt_verwerfen(kennung)

        self.anbieter.beim_klick = abbrechen
        with patch.object(self.dienst, "_ungesendet_verwerfen", side_effect=verwerfen), self.assertRaises(sqlite3.OperationalError):
            self.dienst.beides(anfrage)
        self.anbieter.beim_klick = None
        status, antwort = self.dienst.beides(anfrage)
        self.assertIsNone(antwort.get("bestellen"), antwort)
        self.assertEqual(self.anbieter.gesendet, [("anna", MONTAG, "abbestellen")])

    def test_spaeter_abbruch_bei_wiederholung_liefert_den_gespeicherten_bestellteil(self):
        # Review PR #38 (Runde 8): Beide Teile sind schon bestätigt; ein Abbruch während der Wiederholung darf den Bestellteil nicht als
        # „nicht gesendet“ melden.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-beides-1", "abbestellen": self.teil("abbestellen", ("anna", MONTAG)),
                   "bestellen": self.teil("bestellen", ("ben", DIENSTAG))}
        status, erst = self.dienst.beides(anfrage)
        self.assertEqual(status, HTTPStatus.CREATED, erst)
        gesendet = list(self.anbieter.gesendet)
        echt = self.dienst.bestellen

        def bestellen(eingabe):  # gleich nach dem Lesen des gespeicherten Abbestellteils kommt der Abbruch
            ergebnis = echt(eingabe)
            if eingabe["anfrage_id"].endswith(ablauf.BEIDES_ENDUNG_AB):
                self.dienst.bestellung_abbrechen("auftrag-beides-1")
            return ergebnis

        with patch.object(self.dienst, "bestellen", side_effect=bestellen):
            status, antwort = self.dienst.beides(anfrage)
        self.assertEqual(status, HTTPStatus.OK, antwort)
        self.assertIsNotNone(antwort["bestellen"], antwort)
        self.assertNotIn("stopp", antwort)
        self.assertEqual({(g["kind"], g["datum"]) for g in antwort["bestellen"]["gebucht"]}, {("ben", DIENSTAG.isoformat())})
        self.assertEqual(self.anbieter.gesendet, gesendet)

    def test_abbruch_nach_dem_start_des_bestellteils_haelt_auch_nach_einem_speicherfehler(self):
        # Review PR #38 (Runde 9): Der Bestellteil läuft schon als Versuch, hat aber noch nicht geklickt, als der Abbruch kommt. Ein
        # Datenbankfehler beim späteren Verwerfen darf die bestätigte Sperre nicht aufheben; die Wiederholung ohne Statusabfrage bestellt nie.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-beides-1", "abbestellen": self.teil("abbestellen", ("anna", MONTAG)),
                   "bestellen": self.teil("bestellen", ("ben", DIENSTAG))}
        echt_versuch, echt_verwerfen = self.dienst._bestellen_erster_versuch, self.dienst._verwerfen

        def erster_versuch(anfrage_id, *rest):
            if anfrage_id.endswith(ablauf.BEIDES_ENDUNG_BE):
                self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-beides-1")[1], {"abgebrochen": True})
            return echt_versuch(anfrage_id, *rest)

        def verwerfen(kennung):
            if kennung.endswith(ablauf.BEIDES_ENDUNG_BE):
                raise sqlite3.OperationalError("database is locked")
            return echt_verwerfen(kennung)

        with patch.object(self.dienst, "_bestellen_erster_versuch", side_effect=erster_versuch), \
                patch.object(self.dienst, "_verwerfen", side_effect=verwerfen):
            try:
                self.dienst.beides(anfrage)
            except sqlite3.OperationalError:
                pass
        status, antwort = self.dienst.beides(anfrage)
        self.assertIsNone(antwort.get("bestellen"), antwort)
        self.assertEqual(self.anbieter.gesendet, [("anna", MONTAG, "abbestellen")])
        self.assertEqual(self.anbieter.bestellt, set())

    def test_beenden_wartet_auch_zwischen_den_teilen(self):
        # Review PR #38 (Runde 9): Zwischen Abbestellen und Bestellen läuft kein Teil, die kombinierte Aktion aber schon.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        echt, gruende = self.dienst.bestellen, []

        def bestellen(eingabe):
            ergebnis = echt(eingabe)
            if eingabe["anfrage_id"].endswith(ablauf.BEIDES_ENDUNG_AB):
                gruende.append(self.dienst.beenden_anfordern())
            return ergebnis

        with patch.object(self.dienst, "bestellen", side_effect=bestellen):
            status, antwort = self.beides()
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(len(gruende), 1)
        self.assertIn("Bestellung", gruende[0] or "")
        self.assertIn(("ben", DIENSTAG, "bestellen"), self.anbieter.gesendet)

    def test_abbruch_zwischen_letzter_pruefung_und_klick_wird_erst_nach_dem_klick_bestaetigt(self):
        # Review PR #38 (Runde 10): Der Abbruch kommt, nachdem die Prüfung vor dem ersten Klick gelaufen ist, aber bevor „gesendet“
        # gespeichert ist. Er darf erst nach diesem Klick bestätigt werden, und danach sendet kein weiterer Tag.
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-zwei-kinder", "aktion": "bestellen", **self.teil("bestellen", ("anna", MONTAG), ("ben", DIENSTAG))}
        vorgemerkt, bestaetigt, antworten, beim_klick_bestaetigt = threading.Event(), threading.Event(), [], []
        echt_stoppen, echt_senden = self.dienst._stoppen, self.dienst.speicher.buchung_senden

        def stoppen(kennungen):
            getroffen = echt_stoppen(kennungen)
            vorgemerkt.set()
            return getroffen

        def abbrechen():
            antworten.append(self.dienst.bestellung_abbrechen("auftrag-zwei-kinder"))
            bestaetigt.set()

        def senden(*args):
            if not antworten and not vorgemerkt.is_set():  # nur beim ersten Tag: die Prüfung ist durch, der Abbruch kommt jetzt
                threading.Thread(target=abbrechen, daemon=True).start()
                self.assertTrue(vorgemerkt.wait(5))
            return echt_senden(*args)

        self.anbieter.beim_klick = lambda kind, tag: beim_klick_bestaetigt.append(bestaetigt.is_set())
        with patch.object(self.dienst, "_stoppen", side_effect=stoppen), \
                patch.object(self.dienst.speicher, "buchung_senden", side_effect=senden):
            status, antwort = self.dienst.bestellen(anfrage)
            self.assertTrue(bestaetigt.wait(5))
        self.assertEqual(antworten[0][1], {"abgebrochen": True})
        self.assertEqual(beim_klick_bestaetigt, [False])  # der eine Klick lag vor der Bestätigung
        self.assertEqual(len(self.anbieter.gesendet), 1, self.anbieter.gesendet)
        self.assertEqual(sum(len(antwort.get(f, [])) for f in ("gebucht", "unklar")), 1, antwort)

    def test_zusammen_hoechstens_200_tage(self):
        def teil(aktion, kind, start, anzahl):
            tage = [{"kind": kind, "datum": (start + timedelta(days=i)).isoformat()} for i in range(anzahl)]
            return {"tage": tage, "bestaetigt": {"aktion": aktion, "summe_cent": 0, "konto_stand": "x", "tage": tage,
                                                 "preise": [{**t, "preis_cent": None} for t in tage]}}
        status, antwort = self.dienst.beides({"anfrage_id": "auftrag-beides-8", "abbestellen": teil("abbestellen", "anna", MONTAG, 101),
                                              "bestellen": teil("bestellen", "ben", MONTAG, 100)})
        self.assertEqual(status, HTTPStatus.BAD_REQUEST, antwort)
        self.assertIn("200", antwort["fehler"])
        self.assertEqual(self.anbieter.gesendet, [])

    def test_ungueltige_angaben(self):
        teil = self.teil("bestellen", ("ben", DIENSTAG))
        faelle = [
            {"anfrage_id": "kurz", "abbestellen": teil, "bestellen": teil},
            {"anfrage_id": "x" * 62, "abbestellen": teil, "bestellen": teil},
            {"anfrage_id": "auftrag-beides-9", "bestellen": teil},
            {"anfrage_id": "auftrag-beides-9", "abbestellen": {**teil, "anfrage_id": "fremd-123"}, "bestellen": teil},
            {"anfrage_id": "auftrag-beides-9", "abbestellen": teil, "bestellen": {**teil, "lesen": [{"kind": "ben", "datum": "2026-12-14"}]}},
            {"anfrage_id": "auftrag-beides-9", "abbestellen": teil, "bestellen": teil, "extra": 1},
        ]
        for eingabe in faelle:
            with self.subTest(eingabe):
                status, _ = self.dienst.beides(eingabe)
                self.assertEqual(status, HTTPStatus.BAD_REQUEST)
        self.assertEqual(self.anbieter.gesendet, [])


def automatik_pause(dienst):
    from lunchloop import automatik
    return automatik.pause_grund(dienst.speicher)


class BestellungAbbrechen(DienstBasis):
    """Abbruch eines laufenden Auftrags von Hand (Entscheidung des Nutzers vom 20.12.2026): Schon gesendete Tage bleiben, jeder weitere
    Tag wird nicht gesendet, und das Ergebnis ist der Bericht. Schließen des Fensters bricht nichts ab (dafür gibt es keinen Weg)."""

    def test_gesendetes_bleibt_und_danach_wird_nichts_mehr_gesendet_zwei_kinder(self):
        self.abrufen()
        mittwoch = MONTAG + timedelta(days=2)

        def abbrechen(kind, tag):
            if not self.anbieter.gesendet:
                self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-stopp-1")[1], {"abgebrochen": True})

        self.anbieter.beim_klick = abbrechen
        status, antwort = self.bestellen(("anna", MONTAG), ("anna", mittwoch), ("ben", MONTAG), ("ben", DIENSTAG), kennung="auftrag-stopp-1")
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(len(self.anbieter.gesendet), 1)
        self.assertEqual(len(antwort["gebucht"]), 1)
        self.assertEqual({z["grund"] for z in antwort["nicht_gebucht"]}, {ablauf.ABGEBROCHEN_GRUND})
        self.assertEqual(len(antwort["nicht_gebucht"]), 3)
        self.assertTrue(antwort["abgebrochen"])
        self.assertEqual(self.dienst._stopp, set())
        self.anbieter.beim_klick = None
        status, antwort = self.bestellen(("anna", MONTAG), kennung="auftrag-stopp-1")  # dieselbe Kennung: Bericht, kein zweites Senden
        self.assertEqual(status, HTTPStatus.OK, antwort)
        self.assertTrue(antwort["wiederholt"])
        self.assertEqual(len(self.anbieter.gesendet), 1)
        self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-stopp-1")[1], {"abgebrochen": False})  # fertig: bleibt unberührt

    def test_abbruch_vor_dem_ersten_klick_sendet_nichts_und_verwirft_die_kennung(self):
        self.abrufen()
        echt = abruf.playwright_pruefen

        def abbrechen_dann_pruefen():
            self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-stopp-2")[1], {"abgebrochen": True})
            return echt()

        with patch.object(abruf, "playwright_pruefen", abbrechen_dann_pruefen):
            status, antwort = self.bestellen(("anna", MONTAG), ("ben", MONTAG), aktion="bestellen", kennung="auftrag-stopp-2")
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(antwort, {"fehler": ablauf.ABGEBROCHEN_NICHTS, "abgebrochen": True})
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.dienst.auftrag_status("auftrag-stopp-2")[1]["status"], "unbekannt")
        status, _ = self.bestellen(("anna", MONTAG), kennung="auftrag-stopp-2")  # kommt später noch einmal: sendet nie
        self.assertEqual(status, HTTPStatus.CONFLICT)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abbruch_gilt_nur_fuer_den_eigenen_auftrag(self):
        self.abrufen()

        def fremden_abbrechen(kind, tag):
            self.dienst.bestellung_abbrechen("auftrag-fremd-1")  # ein anderer, nie eingetroffener Auftrag

        self.anbieter.beim_klick = fremden_abbrechen
        status, antwort = self.bestellen(("anna", MONTAG), ("ben", MONTAG), kennung="auftrag-stopp-3")
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(len(self.anbieter.gesendet), 2)
        self.assertNotIn("abgebrochen", antwort)

    def test_abschluss_ohne_eintrag_wird_vorgehalten_bis_er_gezeigt_ist(self):
        # Review PR #38: Ein Ausgang ohne Eintrag unter „Meldungen“ geht nach dem Schließen des App-Fensters nicht verloren.
        self.dienst.abschluss_merken("auftrag-zu-1", HTTPStatus.CONFLICT, {"fehler": ablauf.LESEN_GESCHEITERT, "gelesen": True})
        self.dienst.abschluss_merken("auftrag-zu-2", HTTPStatus.BAD_REQUEST, {"fehler": "Ungültige Auswahl."})  # Eingabefehler: nicht
        self.dienst.abschluss_merken("auftrag-zu-3", HTTPStatus.ACCEPTED, {"status": "laeuft"})  # läuft noch: nicht
        self.assertEqual([(a["id"], a["text"]) for a in self.dienst.status()["abschluesse"]], [("auftrag-zu-1", ablauf.LESEN_GESCHEITERT)])
        self.assertEqual(self.dienst.abschluss_quittieren("auftrag-zu-1")[0], HTTPStatus.OK)
        self.assertEqual(self.dienst.abschluesse(), [])
        self.assertEqual(self.dienst.abschluss_quittieren(None)[0], HTTPStatus.BAD_REQUEST)

    def test_ungueltige_kennung(self):
        for kennung in (None, "kurz", "x" * 65, 12345678):
            with self.subTest(kennung):
                self.assertEqual(self.dienst.bestellung_abbrechen(kennung)[0], HTTPStatus.BAD_REQUEST)


if __name__ == "__main__":
    unittest.main()
