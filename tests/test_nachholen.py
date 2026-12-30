# Neu für LunchLoop: verpasste Wochen der Automatik nachholen (lunchloop/nachholen.py, Auftrag vom 30.12.2026).
"""Verpasste Automatik-Wochen: eigener Schalter, Zählung der Kalenderwochen, Bestellen für zwei Kinder, Meldung und Wiederholung.
Mensahaus wird simuliert, nie angesprochen. Erfundene Daten."""

import unittest
from datetime import date, timedelta
from http import HTTPStatus
from unittest.mock import patch

from lunchloop import nachholen
from lunchloop.bestellkern import abruf as abruf_modul, automatik as automatik_modul, buchungen as buchen_modul
from lunchloop.dienst import Dienst

from .kern.hilfen import JETZT
from .test_dienst import DienstBasis

W0 = date(2026, 12, 7)  # Kalenderwoche des Einschaltens
WOCHE = timedelta(weeks=1)


def nie(_):
    return False


class Rechnung(unittest.TestCase):
    def test_ohne_schalter_und_bei_beschaedigtem_stand_wird_nichts_nachgeholt(self):
        for wert in (None, {}, [], {"ein": "ja"}, {"ein": True, "offen": ["kaputt"]}, {"ein": True, "offen": 5}, {"ein": True, "bis": "2026-12-08"}, {"ein": False, "melden": 5}):
            with self.subTest(wert=wert):
                self.assertEqual(nachholen.laden(wert), nachholen.Stand())
        stand = nachholen.Stand(True, W0, (W0 + WOCHE,), (W0,), (W0 + 2 * WOCHE,), (W0 + 3 * WOCHE,))
        self.assertEqual(nachholen.laden(nachholen.als_json(stand)), stand)

    def test_nur_ganze_wochen_ohne_lauf_zaehlen_die_laufende_gehoert_der_automatik(self):
        stand = nachholen.Stand(True, W0 - WOCHE)
        neu = nachholen.fortschreiben(stand, W0 + 3 * WOCHE, 4, lambda w: w == W0, nie)
        self.assertEqual(neu.offen, (W0 + 5 * WOCHE, W0 + 6 * WOCHE))
        self.assertEqual(neu.bis, W0 + 2 * WOCHE)
        self.assertEqual(nachholen.fortschreiben(neu, W0 + 3 * WOCHE, 6, nie, nie), neu)  # erneut geprüft, anderer Vorlauf: nichts Neues

    def test_vergangene_zielwochen_werden_nur_gemeldet_und_erledigte_nicht_wiederholt(self):
        neu = nachholen.fortschreiben(nachholen.Stand(True, W0 - WOCHE), W0 + 4 * WOCHE, 2, nie, lambda z: z == W0 + 4 * WOCHE)
        self.assertEqual((neu.vorbei, neu.offen), ((W0 + 2 * WOCHE, W0 + 3 * WOCHE), (W0 + 5 * WOCHE,)))

    def test_verstellte_uhr_fuehrt_nicht_zu_fernen_oder_erfundenen_wochen(self):
        zukunft = nachholen.fortschreiben(nachholen.Stand(True, W0), W0 + 500 * WOCHE, 4, nie, nie)
        self.assertLessEqual(len(zukunft.offen) + len(zukunft.vorbei), nachholen.RUECKBLICK + automatik_modul.WOCHEN_MAX)
        zurueck = nachholen.fortschreiben(zukunft, W0 + WOCHE, 4, nie, nie)
        self.assertEqual((zurueck.offen, zurueck.bis), ((), zukunft.bis))  # geprüfte Wochen bleiben geprüft

    def test_lauf_der_doch_wiederholt_wird_ist_wieder_offen(self):
        ziel = W0 + WOCHE
        geplant = nachholen.fortschreiben(nachholen.Stand(True, W0 - WOCHE, (ziel,)), W0, 1, nie, lambda z: z == ziel)
        self.assertEqual((geplant.offen, geplant.erledigt), ((), (ziel,)))
        wieder = nachholen.fortschreiben(geplant, W0, 1, nie, nie)
        self.assertEqual((wieder.offen, wieder.erledigt), ((ziel,), ()))


class Lauf(DienstBasis):
    def setUp(self):
        super().setUp()
        self.zeit(W0)

    def neuer_dienst(self):
        """Derselbe Datenordner nach einem Neustart von LunchLoop."""
        neu = Dienst(self.dienst.ordner, geheim=self.dienst._geheim, jetzt_fn=lambda: JETZT, buchen_fn=self.anbieter)
        neu.jetzt_fest = self.dienst.jetzt_fest
        return neu

    def zeit(self, tag, stunde=7):
        self.dienst.jetzt_fest = JETZT.replace(year=tag.year, month=tag.month, day=tag.day, hour=stunde, minute=0)

    def ein(self, **felder):
        status, antwort = self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 4, "nachholen": True, **felder})
        self.assertEqual(status, HTTPStatus.OK, antwort)

    def tage(self):
        return {(k, t) for k, t, _ in self.anbieter.gesendet}

    def woche(self, montag, ab=0):
        return {(k, montag + timedelta(days=i)) for k in ("anna", "ben") for i in range(ab, 5)}

    def test_standard_ist_aus_und_ohne_schalter_bleibt_die_woche_aus(self):
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 4})
        self.assertFalse(self.dienst.automatik_als_json()["nachholen"])
        self.assertEqual(self.dienst.automatik_pruefen(), "fertig")
        self.zeit(W0 + 2 * WOCHE)
        self.assertEqual(self.dienst.automatik_pruefen(), "fertig")
        self.assertEqual(self.tage(), self.woche(W0 + 4 * WOCHE) | self.woche(W0 + 6 * WOCHE))
        self.assertEqual(self.dienst.speicher.hinweise(), [])

    def test_verpasste_wochen_werden_fuer_beide_kinder_einmal_bestellt_und_einmal_gemeldet(self):
        self.ein()
        self.assertEqual(self.dienst.automatik_pruefen(), "fertig")
        self.anbieter.preise[W0 + 5 * WOCHE] = 520  # Montag der ersten verpassten Woche: über der Preisgrenze
        self.zeit(W0 + 3 * WOCHE)
        self.assertEqual(self.dienst.automatik_pruefen(), "fertig")
        teuer = {(k, W0 + 5 * WOCHE) for k in ("anna", "ben")}
        self.assertEqual(self.tage(), set().union(*(self.woche(W0 + n * WOCHE) for n in (4, 5, 6, 7))) - teuer)
        self.assertTrue(all(aktion == "bestellen" for _, _, aktion in self.anbieter.gesendet))
        self.assertEqual(self.dienst.nachgeholt_text(), "Verpasste Wochen nachgeholt: 18 Essen bestellt, 2 nicht bestellt.")
        self.assertIsNone(self.dienst.nachgeholt_text())
        hinweise = [h["text"] for h in self.dienst.speicher.hinweise()]
        self.assertEqual(len(hinweise), 1)
        self.assertIn("Woche ab 11.1.: 8 Essen bestellt, 2 nicht bestellt.", hinweise[0])
        self.assertIn("Woche ab 18.1.: 10 Essen bestellt.", hinweise[0])
        self.assertNotIn("Anna", hinweise[0])
        zahl = len(self.anbieter.gesendet)
        self.assertIsNone(self.dienst.automatik_pruefen())
        self.assertEqual((len(self.anbieter.gesendet), len(self.dienst.speicher.hinweise())), (zahl, 1))
        nachgeholt = {e["woche"]: e["nachgeholt"] for e in self.dienst.automatik_als_json()["ergebnisse"]}
        self.assertEqual(nachgeholt, {"2027-01-04": False, "2027-01-11": True, "2027-01-18": True, "2027-01-25": False})

    def test_von_hand_abbestelltes_aus_einer_bearbeiteten_woche_wird_nicht_erneut_bestellt(self):
        self.ein()
        self.dienst.automatik_pruefen()
        abbestellt = ("anna", W0 + 4 * WOCHE)
        self.anbieter.bestellt.discard(abbestellt)
        self.zeit(W0 + 2 * WOCHE)
        self.dienst.automatik_pruefen()
        self.assertEqual(sum((k, t) == abbestellt for k, t, _ in self.anbieter.gesendet), 1)
        self.assertNotIn(abbestellt, self.anbieter.bestellt)

    def test_zeiten_mit_ausgeschalteter_automatik_oder_nachholen_zaehlen_nicht(self):
        for aus in ({"ein": False}, {"nachholen": False}):
            with self.subTest(aus=aus):
                self.zeit(W0)
                self.ein()
                self.dienst.automatik_pruefen()
                self.dienst.automatik_speichern(aus)
                self.zeit(W0 + 3 * WOCHE)
                self.ein()
                self.assertEqual(self.dienst.automatik_als_json()["nachzuholen"], [])
        self.dienst.automatik_pruefen()
        self.assertEqual(self.tage(), self.woche(W0 + 4 * WOCHE) | self.woche(W0 + 7 * WOCHE))

    def test_angebrochene_woche_des_einschaltens_wird_nie_nachgeholt(self):
        for nr, vorher in enumerate(({}, {"nachholen": False}, {"ein": False})):  # neu, nur Nachholen neu, nur Automatik neu
            with self.subTest(vorher=vorher):
                start = W0 + 20 * nr * WOCHE
                self.zeit(start + timedelta(days=6), stunde=21)
                if vorher:
                    self.ein(**vorher)
                self.zeit(start + timedelta(days=6), stunde=22)
                self.ein()
                zahl = len(self.anbieter.gesendet)
                self.zeit(start + WOCHE, stunde=5)
                self.assertIsNone(self.dienst.automatik_pruefen())
                self.assertEqual(len(self.anbieter.gesendet), zahl)
                self.zeit(start + 2 * WOCHE, stunde=5)  # die erste volle Woche zählt
                self.assertEqual(self.dienst.automatik_pruefen(), "nachgeholt")
                self.assertEqual({(k, t) for k, t, _ in self.anbieter.gesendet[zahl:]}, self.woche(start + 5 * WOCHE))

    def test_zurueckgestellte_uhr_oeffnet_keine_fruehere_woche(self):
        self.zeit(W0 + timedelta(days=6), stunde=22)
        self.ein(wochen_voraus=3)
        self.dienst.automatik_pruefen()  # Einschaltwoche regulär erledigt: Zielwoche W0 + 3
        self.ein(wochen_voraus=5)  # anderer Vorlauf: Erneut geprüft ergäbe dieselbe Woche ein neues Ziel
        zahl = len(self.anbieter.gesendet)
        for zurueck in (1, 60):
            with self.subTest(zurueck=zurueck):
                self.zeit(W0 - zurueck * WOCHE + timedelta(days=6), stunde=22)
                with patch.object(self.dienst, "_automatik_einmal", return_value=None):  # nur die Zählung, kein regulärer Lauf mit falscher Uhr
                    self.dienst.automatik_pruefen()
                self.zeit(W0 + WOCHE, stunde=5)
                self.assertIsNone(self.dienst.automatik_pruefen())
                self.assertEqual(len(self.anbieter.gesendet), zahl)
        self.zeit(W0 + 2 * WOCHE, stunde=5)  # danach zählt die erste volle Woche wie sonst
        self.assertEqual(self.dienst.automatik_pruefen(), "nachgeholt")
        self.assertEqual({(k, t) for k, t, _ in self.anbieter.gesendet[zahl:]}, self.woche(W0 + 6 * WOCHE))

    def test_geaenderter_vorlauf_vor_dem_ersten_lauf_behaelt_die_verpassten_wochen(self):
        self.ein(wochen_voraus=1)
        self.dienst.automatik_pruefen()
        self.zeit(W0 + 2 * WOCHE)
        self.ein(wochen_voraus=6)  # vor dem ersten Durchgang nach der Pause geändert: verpasst wurde noch mit einer Woche Vorlauf
        self.assertEqual(self.dienst.automatik_als_json()["nachzuholen"], [(W0 + 2 * WOCHE).isoformat()])
        self.dienst.automatik_pruefen()
        self.assertEqual(self.tage(), self.woche(W0 + WOCHE) | self.woche(W0 + 2 * WOCHE) | self.woche(W0 + 8 * WOCHE))

    def test_laufende_woche_ohne_vergangene_tage_und_vergangene_wochen_nur_als_meldung(self):
        self.ein(wochen_voraus=1)
        self.dienst.automatik_pruefen()
        self.zeit(W0 + 3 * WOCHE + timedelta(days=2))  # Mittwoch
        self.assertEqual(self.dienst.automatik_pruefen(), "fertig")
        laufend = W0 + 3 * WOCHE
        self.assertEqual(self.tage(), self.woche(W0 + WOCHE) | self.woche(laufend, ab=2) | self.woche(W0 + 4 * WOCHE))
        ergebnis = next(e for e in self.dienst.automatik_als_json()["ergebnisse"] if e["woche"] == laufend.isoformat())
        self.assertEqual((ergebnis["vorbei_vor"], ergebnis["nicht_gebucht"]), ("2026-12-30", []))  # Vergangenes heißt nie „nicht bestellt“
        text = self.dienst.speicher.hinweise()[0]["text"]
        self.assertIn("Tage vor dem 30.12. waren schon vorbei", text)
        self.assertIn("Schon vorbei war die Woche ab 21.12. – nicht mehr bestellbar.", text)

    def test_abgelaufene_bestellfrist_steht_mit_grund_im_ergebnis(self):
        self.ein(wochen_voraus=1)
        self.dienst.einstellungen_speichern({"bestellen_tage_vorher": 1, "bestellen_bis": "08:00"})
        self.dienst.automatik_pruefen()
        self.zeit(W0 + 2 * WOCHE, stunde=9)
        self.dienst.automatik_pruefen()
        ziel = W0 + 2 * WOCHE
        self.assertTrue(self.woche(ziel, ab=2) <= self.tage())
        ergebnis = next(e for e in self.dienst.automatik_als_json()["ergebnisse"] if e["woche"] == ziel.isoformat())
        self.assertEqual({(z["kind"], z["datum"], z["grund"]) for z in ergebnis["nicht_gebucht"]},
                         {(k, (ziel + timedelta(days=i)).isoformat(), "Bestellfrist abgelaufen") for k in ("anna", "ben") for i in (0, 1)})

    def test_nur_verpasstes_vor_der_faelligkeit_am_montag(self):
        self.ein()
        self.dienst.automatik_pruefen()
        self.zeit(W0 + 2 * WOCHE, stunde=5)
        self.assertEqual(self.dienst.automatik_pruefen(), "nachgeholt")
        self.assertEqual(self.tage(), self.woche(W0 + 4 * WOCHE) | self.woche(W0 + 5 * WOCHE))
        self.zeit(W0 + 2 * WOCHE)
        self.assertEqual(self.dienst.automatik_pruefen(), "fertig")  # das Nachholen belegt die laufende Woche nicht
        self.assertIn(("ben", W0 + 6 * WOCHE), self.tage())

    def test_lesefehler_haelt_den_rest_an_und_der_naechste_versuch_holt_alles_nach(self):
        self.ein()
        self.dienst.automatik_pruefen()
        self.zeit(W0 + 2 * WOCHE)
        self.anbieter.lesen_fehler = "nicht erreichbar"
        self.assertEqual(self.dienst.automatik_pruefen(), "spaeter")
        self.assertEqual(self.tage(), self.woche(W0 + 4 * WOCHE))
        self.assertEqual(self.dienst.automatik_als_json()["nachzuholen"], [(W0 + 5 * WOCHE).isoformat()])
        self.assertIsNone(self.dienst.automatik_pruefen())  # Wartefrist
        self.anbieter.lesen_fehler = None
        self.zeit(W0 + 2 * WOCHE, stunde=8)
        self.assertEqual(self.dienst.automatik_pruefen(), "fertig")
        self.assertEqual(self.tage(), set().union(*(self.woche(W0 + n * WOCHE) for n in (4, 5, 6))))

    def test_aufgegebene_woche_steht_im_bericht_und_in_der_benachrichtigung(self):
        self.ein()
        self.dienst.automatik_pruefen()
        self.zeit(W0 + 2 * WOCHE, stunde=3)  # vor der Fälligkeit: nur die verpasste Woche
        with patch.object(abruf_modul, "playwright_pruefen", side_effect=abruf_modul.AbrufFehler("Kein Browser.")):
            for _ in range(automatik_modul.VERSUCHE - 1):
                self.assertEqual(self.dienst.automatik_pruefen(), "spaeter")
                self.dienst.jetzt_fest += timedelta(minutes=31)
            self.assertEqual(self.dienst.automatik_pruefen(), "nachgeholt")
        self.assertEqual(self.dienst.nachgeholt_text(), "Verpasste Wochen nicht nachgeholt. Bei 1 Woche ist der Stand unbekannt, bitte bei MensaMax prüfen.")
        text = self.dienst.speicher.hinweise()[0]["text"]
        self.assertTrue(text.startswith("Verpasste Wochen nicht nachgeholt. Woche ab 11.1.: Stand unbekannt"), text)
        self.assertNotIn("nicht bestellt", text)  # der Stand wurde nie gelesen: Die Essen können schon bestellt sein

    def test_fehler_der_regulaeren_woche_wird_nach_gestoertem_nachholen_noch_gemeldet(self):
        for nr, neustart in enumerate((False, True)):
            with self.subTest(neustart=neustart):
                start = W0 + 20 * nr * WOCHE
                self.zeit(start)
                self.ein(wochen_voraus=4)
                self.dienst.automatik_pruefen()
                self.zeit(start + 2 * WOCHE)
                self.ein(wochen_voraus=1)  # die reguläre Zielwoche liegt jetzt vor der nachzuholenden
                verpasst, zahl = start + 5 * WOCHE, len(self.anbieter.gesendet)
                with patch.object(abruf_modul, "playwright_pruefen", side_effect=abruf_modul.AbrufFehler("Kein Browser.")):
                    for _ in range(automatik_modul.VERSUCHE):  # beim letzten gibt die reguläre Woche auf, die verpasste scheitert zum ersten Mal
                        self.assertEqual(self.dienst.automatik_pruefen(), "spaeter")
                        self.dienst.jetzt_fest += timedelta(minutes=31)
                if neustart:
                    self.dienst = self.neuer_dienst()
                self.assertEqual(self.dienst.automatik_pruefen(), "aufgegeben")
                self.assertEqual({(k, t) for k, t, _ in self.anbieter.gesendet[zahl:]}, self.woche(verpasst))
                self.assertIn("10 Essen bestellt", self.dienst.nachgeholt_text())
                self.assertIsNone(self.dienst.automatik_pruefen())  # genau einmal

    def test_fehler_der_regulaeren_woche_wird_auch_bei_geaenderter_seite_einmal_gemeldet(self):
        self.ein(wochen_voraus=4)
        self.dienst.automatik_pruefen()
        self.zeit(W0 + 2 * WOCHE)
        self.ein(wochen_voraus=1)
        zahl, texte = len(self.anbieter.gesendet), []
        with patch.object(abruf_modul, "playwright_pruefen", side_effect=abruf_modul.AbrufFehler("Kein Browser.")):
            for _ in range(automatik_modul.VERSUCHE):
                self.assertEqual(self.dienst.automatik_pruefen(), "spaeter")
                self.dienst.jetzt_fest += timedelta(minutes=31)
        self.dienst.speicher.seitencheck_setzen("Seite geändert: Aktion Bestellen fehlt.", self.dienst.jetzt())
        self.dienst = self.neuer_dienst()
        self.dienst.melden = texte.append
        for _ in range(3):  # die laufende App prüft jede Minute
            self.dienst._automatik_gemeldet(self.dienst.automatik_pruefen())
        self.assertEqual(texte, ["aufgegeben"])  # eine Meldung, sie nennt auch die geänderte Seite
        self.assertEqual(len(self.anbieter.gesendet), zahl)  # die Seitensperre bleibt
        self.assertEqual(self.dienst.automatik_als_json()["nachzuholen"], [(W0 + 5 * WOCHE).isoformat()])

    def test_feststehendes_wird_bei_geaenderter_seite_einmal_gemeldet_der_rest_bleibt_offen(self):
        self.ein(wochen_voraus=1)
        self.dienst.automatik_pruefen()
        self.zeit(W0 + 3 * WOCHE)  # Zielwochen ab 21.12. (vorbei) und ab 28.12. (noch offen)
        self.dienst.speicher.seitencheck_setzen("Seite geändert: Aktion Bestellen fehlt.", self.dienst.jetzt())
        zahl, texte = len(self.anbieter.gesendet), []
        for _ in range(2):  # auch nach einem Neustart nicht noch einmal
            self.dienst = self.neuer_dienst()
            self.dienst.melden = texte.append
            for _ in range(2):
                self.dienst._automatik_gemeldet(self.dienst.automatik_pruefen())
        self.assertEqual(texte, ["nachgeholt"])
        hinweise = [h["text"] for h in self.dienst.speicher.hinweise()]
        self.assertEqual(hinweise, ["Verpasste Wochen der Automatik: Schon vorbei war die Woche ab 21.12. – nicht mehr bestellbar."])
        self.assertEqual(len(self.anbieter.gesendet), zahl)
        self.assertEqual(self.dienst.automatik_als_json()["nachzuholen"], [(W0 + 3 * WOCHE).isoformat()])
        self.dienst.speicher.seitencheck_setzen(None, self.dienst.jetzt())
        self.assertEqual(self.dienst.automatik_pruefen(), "fertig")  # Seite wieder in Ordnung: der Rest folgt und steht in einem zweiten Bericht
        self.assertTrue(self.woche(W0 + 3 * WOCHE) <= self.tage())
        neu = [h["text"] for h in self.dienst.speicher.hinweise() if h["text"] not in hinweise]
        self.assertEqual(len(neu), 1)
        self.assertNotIn("21.12.", neu[0])

    def test_bericht_trennt_gelungene_und_aufgegebene_wochen(self):
        text, kurz = nachholen.bericht(nachholen.Stand(True, W0, erledigt=(W0, W0 + WOCHE)), {W0: {"gebucht": [1, 2]}, W0 + WOCHE: {"fehler": "x"}})
        self.assertEqual(kurz, "Verpasste Wochen nachgeholt: 2 Essen bestellt. Bei 1 Woche ist der Stand unbekannt, bitte bei MensaMax prüfen.")
        self.assertIn("Woche ab 14.12.: Stand unbekannt", text)

    def test_geaenderte_seite_pausiert_auch_das_nachholen(self):
        self.ein()
        self.dienst.automatik_pruefen()
        self.zeit(W0 + 2 * WOCHE, stunde=5)
        self.dienst.speicher.seitencheck_setzen("Seite geändert: Aktion Bestellen fehlt.", self.dienst.jetzt())
        zahl = len(self.anbieter.gesendet)
        self.assertEqual(self.dienst.automatik_pruefen(), "pause")
        self.assertEqual(len(self.anbieter.gesendet), zahl)
        self.assertEqual(self.dienst.automatik_als_json()["nachzuholen"], [(W0 + 5 * WOCHE).isoformat()])

    def test_ausschalten_waehrend_des_nachholens_stoppt_vor_dem_naechsten_klick(self):
        self.ein()
        self.dienst.automatik_pruefen()
        self.zeit(W0 + 2 * WOCHE, stunde=5)
        vorher = len(self.anbieter.gesendet)
        self.anbieter.beim_klick = lambda kind, tag: self.dienst.automatik_speichern({"nachholen": False})
        self.dienst.automatik_pruefen()
        self.assertEqual(len(self.anbieter.gesendet), vorher + 1)
        self.anbieter.beim_klick = None
        self.dienst.automatik_pruefen()
        self.assertEqual(len(self.anbieter.gesendet), vorher + 1)

    def test_ausgefuehrte_buchung_wird_auch_nach_dem_ausschalten_einmal_gemeldet(self):
        for nr, (aus, neustart) in enumerate((({"nachholen": False}, False), ({"ein": False}, False), ({"ein": False}, True))):
            with self.subTest(aus=aus, neustart=neustart):
                start = W0 + 10 * nr * WOCHE
                self.zeit(start)
                self.ein()
                self.dienst.automatik_pruefen()
                self.zeit(start + 3 * WOCHE, stunde=5)  # zwei verpasste Wochen, die zweite bleibt nach dem Ausschalten liegen
                vorher, meldungen = len(self.anbieter.gesendet), len(self.dienst.speicher.hinweise())
                self.anbieter.beim_klick = lambda kind, tag: self.dienst.automatik_speichern(aus)
                if neustart:
                    with patch.object(self.dienst, "_automatik_nachbereiten", side_effect=RuntimeError("Prozessende")), self.assertRaises(RuntimeError):
                        self.dienst.automatik_pruefen()
                self.assertEqual(self.dienst.automatik_pruefen(), "nachgeholt")
                self.anbieter.beim_klick = None
                self.assertEqual(len(self.anbieter.gesendet), vorher + 1)
                self.assertEqual(self.dienst.nachgeholt_text(), "Verpasste Wochen nachgeholt: 1 Essen bestellt, 9 nicht bestellt.")
                self.assertIsNone(self.dienst.automatik_pruefen())
                self.assertEqual(len(self.dienst.speicher.hinweise()), meldungen + 1)
                self.ein()  # wieder eingeschaltet: Verworfenes kommt nicht zurück, Gemeldetes nicht noch einmal
                self.assertIsNone(self.dienst.automatik_pruefen())
                self.assertEqual((len(self.anbieter.gesendet), len(self.dienst.speicher.hinweise())), (vorher + 1, meldungen + 1))

    def test_ausschalten_vor_dem_ersten_klick_laesst_die_woche_fuer_die_regulaere_automatik_offen(self):
        echt = buchen_modul.planen
        for nr, aus in enumerate(({"nachholen": False}, {"ein": False})):
            with self.subTest(aus=aus):
                start = W0 + 10 * nr * WOCHE
                self.zeit(start)
                self.ein(wochen_voraus=4)
                self.dienst.automatik_pruefen()
                self.zeit(start + 2 * WOCHE, stunde=5)
                vorher = len(self.anbieter.gesendet)

                def ausschalten(*args):
                    geplant = echt(*args)
                    self.dienst.automatik_speichern(aus)
                    return geplant

                with patch.object(buchen_modul, "planen", ausschalten):
                    self.dienst.automatik_pruefen()
                self.assertEqual(len(self.anbieter.gesendet), vorher)
                self.assertIsNone(self.dienst.nachgeholt_text())  # nichts gesendet: nichts zu melden
                self.ein(wochen_voraus=3, nachholen=False)  # jetzt ist dieselbe Zielwoche regulär an der Reihe
                self.zeit(start + 2 * WOCHE)
                self.assertEqual(self.dienst.automatik_pruefen(), "fertig")
                self.assertEqual({(k, t) for k, t, _ in self.anbieter.gesendet[vorher:]}, self.woche(start + 5 * WOCHE))

    def test_unlesbare_woche_heisst_stand_unbekannt_nie_nicht_bestellt(self):
        self.ein()
        self.dienst.automatik_pruefen()
        self.zeit(W0 + 2 * WOCHE, stunde=3)
        self.anbieter.lesen_fehler = "nicht erreichbar"
        for _ in range(automatik_modul.VERSUCHE):
            ergebnis = self.dienst.automatik_pruefen()
            self.dienst.jetzt_fest += timedelta(minutes=31)
        self.assertEqual(ergebnis, "nachgeholt")
        self.assertEqual(self.dienst.nachgeholt_text(), "Verpasste Wochen bearbeitet: 0 Essen bestellt, 10 Stand unbekannt, bitte prüfen.")
        text = self.dienst.speicher.hinweise()[0]["text"]
        self.assertIn("Woche ab 11.1.: 0 Essen bestellt, 10 Stand unbekannt.", text)
        self.assertNotIn("nicht bestellt", text)

    def test_andere_einstellung_waehrend_des_nachholens_stoppt_es_nicht(self):
        self.ein()
        self.dienst.automatik_pruefen()
        self.zeit(W0 + 2 * WOCHE, stunde=5)
        self.anbieter.beim_klick = lambda kind, tag: self.dienst.automatik_speichern({"preis_max_cent": 460})
        self.assertEqual(self.dienst.automatik_pruefen(), "nachgeholt")
        self.assertTrue(self.woche(W0 + 5 * WOCHE) <= self.tage())

    def test_abbruch_nach_dem_senden_wird_nach_dem_neustart_gemeldet_nicht_wiederholt(self):
        self.ein()
        self.dienst.automatik_pruefen()
        self.zeit(W0 + 2 * WOCHE, stunde=5)
        with patch.object(self.dienst, "_automatik_nachbereiten", side_effect=RuntimeError("Prozessende")):
            with self.assertRaises(RuntimeError):
                self.dienst.automatik_pruefen()
        zahl = len(self.anbieter.gesendet)
        self.dienst.automatik_pruefen()
        self.assertEqual(len(self.anbieter.gesendet), zahl)
        self.assertIn("Woche ab 11.1.: 10 Essen bestellt.", self.dienst.speicher.hinweise()[0]["text"])

    def test_neue_preisgrenze_nach_leerer_planung_laesst_die_verpasste_woche_offen(self):
        self.ein()
        self.dienst.automatik_pruefen()
        self.zeit(W0 + 2 * WOCHE, stunde=5)
        self.anbieter.preise = {W0 + 5 * WOCHE + timedelta(days=i): 520 for i in range(5)}
        echt = buchen_modul.planen

        def grenze_aendern(*args):
            geplant = echt(*args)
            self.dienst.automatik_speichern({"preis_max_cent": 600})
            return geplant

        with patch.object(buchen_modul, "planen", grenze_aendern):
            self.assertEqual(self.dienst.automatik_pruefen(), "spaeter")
        self.assertEqual(self.dienst.automatik_pruefen(), "nachgeholt")
        self.assertTrue(self.woche(W0 + 5 * WOCHE) <= self.tage())

    def test_ungueltiger_wert_aendert_nichts(self):
        self.ein()
        for wert in ("ja", 1, None):
            status, _ = self.dienst.automatik_speichern({"nachholen": wert, "ein": False})
            self.assertEqual(status, HTTPStatus.BAD_REQUEST)
        self.assertTrue(self.dienst.automatik.ein and self.dienst.nachholen().ein)


if __name__ == "__main__":
    unittest.main()
