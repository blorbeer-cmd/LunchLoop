# Neu für LunchLoop (Paket 2): Bestellablauf im Dienst statt in der Oberfläche (lunchloop/bestellkern/ablauf.py).
"""Ungelesene Tage erst lesen, dann bestellen, und die kombinierte Aktion (erst abbestellen, dann bestellen) laufen im Dienst.
Mensahaus wird simuliert, nie angesprochen. Erfundene Daten für zwei Kinder."""

import threading
import unittest
from datetime import date
from http import HTTPStatus
from unittest.mock import patch

from lunchloop import abruf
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
            self.assertEqual(self.dienst.lesen_abbrechen("auftrag-lesen-1")[1], {"abgebrochen": True})
            self.assertIn("lesen", self.dienst.fortschritt("auftrag-lesen-1"))
            return echt(*args, **kwargs)

        with patch.object(abruf, "mensamax_abrufen", abbrechen_dann_lesen):
            status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(antwort["fehler"], ablauf.LESEN_ABGEBROCHEN)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.dienst.lesen_abbrechen("auftrag-lesen-1")[1], {"abgebrochen": False})  # danach nichts mehr abzubrechen
        self.assertNotIn("lesen", self.dienst.fortschritt("auftrag-lesen-1"))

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
        status, antwort = self.beides()
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.dienst.auftrag_status("auftrag-beides-1" + ablauf.BEIDES_ENDUNG_BE)[1]["status"], "unbekannt")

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


if __name__ == "__main__":
    unittest.main()
