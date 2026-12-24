"""Einstellungen des Anbieters: Mensahaus und „Tagesessen Kita“ als Standard, nur erlaubte Adressen."""

import unittest

from lunchloop import einstellungen
from lunchloop.bestellkern import mensamax
from lunchloop.einstellungen import Anbieter, EinstellungFehler


class AnbieterEinstellung(unittest.TestCase):
    def test_standardwerte_sind_mensahaus_und_tagesessen_kita(self):
        a = Anbieter()
        self.assertEqual((a.start_url, a.menue), ("https://mensahaus.de/Login.aspx", "Tagesessen Kita"))
        self.assertEqual((mensamax.START_URL, mensamax.MENUE), (a.start_url, a.menue))
        self.assertEqual(a.als_parameter(), {"start_url": a.start_url, "menue": a.menue})
        self.assertEqual(einstellungen.laden(None), a)

    def test_menue_ist_aenderbar_und_wird_bereinigt(self):
        neu = einstellungen.pruefen(Anbieter(), {"menue": "  Mittag   Kita (neu) "})
        self.assertEqual((neu.menue, neu.start_url), ("Mittag Kita (neu)", Anbieter().start_url))

    def test_andere_adressen_werden_abgelehnt(self):
        for url in ("https://example.org/Login.aspx", "http://mensahaus.de/Login.aspx", "https://mensahaus.de.example.org/Login.aspx",
                    "https://user:pw@mensahaus.de/Login.aspx", "https://mensahaus.de:8443/Login.aspx", "https://mensahaus.de/Login.aspx?x=1",
                    "javascript:alert(1)", "", "mensahaus.de", 5, None):
            with self.subTest(url=url), self.assertRaises(EinstellungFehler):
                einstellungen.pruefen(Anbieter(), {"start_url": url})
        self.assertEqual(einstellungen.pruefen(Anbieter(), {"start_url": "https://mensahaus.de/Login.aspx"}), Anbieter())

    def test_ungueltige_eingaben(self):
        for eingabe in ({}, None, [], {"menue": ""}, {"menue": "a" * 61}, {"menue": "<b>"}, {"menue": 3}, {"unbekannt": 1}):
            with self.subTest(eingabe=eingabe), self.assertRaises(EinstellungFehler):
                einstellungen.pruefen(Anbieter(), eingabe)

    def test_unlesbar_gespeichertes_faellt_auf_den_standard_zurueck(self):
        for kaputt in ("text", 5, {"start_url": "https://example.org/"}, {"menue": ""}, []):
            self.assertEqual(einstellungen.laden(kaputt), Anbieter())
        for adresse in ("https://mensahaus.de:abc/Login.aspx", "https://[mensahaus.de/Login.aspx"):
            with self.subTest(adresse=adresse):
                with self.assertRaises(EinstellungFehler):
                    einstellungen.pruefen(Anbieter(), {"start_url": adresse})
                self.assertEqual(einstellungen.laden({"start_url": adresse}), Anbieter())
        self.assertEqual(einstellungen.laden({"menue": "Mittag", "fremd": 1}).menue, "Mittag")

    def test_menue_gilt_fuer_die_auswertung(self):
        from .kern.hilfen import MO, woche, zelle
        snap = woche(zelle(MO, 1, kategorie="Mittag"), zelle(MO, 2, kategorie="Tagesessen Kita"))
        self.assertEqual(mensamax.woche_auswerten(snap, MO, "Mittag")["tage"][0]["status"], "nicht_bestellt")
        with self.assertRaisesRegex(mensamax.MensaMaxFehler, "Menüzeile"):
            mensamax.woche_auswerten(woche(zelle(MO, 1, kategorie="Mittag")), MO)  # Standardmenü fehlt


if __name__ == "__main__":
    unittest.main()
