# Neu für LunchLoop (Etappe 3): reine Prüfungen des Seitenchecks.
"""Seitencheck: Was fehlt auf einer geänderten Wochenseite?"""

import unittest

from lunchloop import seitencheck

M = "Tagesessen Kita"


def zelle(tag="20261207", kategorie=M, aktionen=("Bestellen",), klassen=()):
    return {"id": f"td{tag}_1", "category": kategorie, "classes": list(klassen), "aktionen": list(aktionen)}


class WochenseiteTests(unittest.TestCase):
    def test_intakte_seite_ist_in_ordnung(self):
        self.assertEqual(seitencheck.wochenseite({"marker": "tdselected", "items": [zelle()]}, M), [])

    def test_alles_was_fehlt_wird_auf_einmal_genannt(self):
        fehlt = seitencheck.wochenseite({"marker": None, "items": [zelle(kategorie="Anderes"), {**zelle(kategorie="Anderes"), "id": "x"}]}, M)
        self.assertEqual(len(fehlt), 3)
        self.assertIn(seitencheck.MARKIERUNG, fehlt)
        self.assertIn(f"Menüzeile „{M}“", fehlt)

    def test_woche_ohne_menuezellen_entscheidet_die_auswertung_nicht_der_check(self):
        self.assertEqual(seitencheck.wochenseite({"marker": "tdselected", "items": []}, M), [])

    def test_unlesbarer_speiseplan(self):
        self.assertEqual(seitencheck.wochenseite(None, M), ["Speiseplan"])
        self.assertEqual(seitencheck.wochenseite({"marker": "tdselected", "items": "x"}, M), ["Speiseplan"])

    def test_aktionen_muessen_irgendwo_in_der_woche_angeboten_werden(self):
        self.assertEqual(seitencheck.aktionen({"items": [zelle(aktionen=()), zelle("20261208", aktionen=())]}, M), [seitencheck.AKTIONEN])
        self.assertEqual(seitencheck.aktionen({"items": [zelle(aktionen=()), zelle("20261208")]}, M), [])  # ein einzelner Tag ohne Knopf ist normal
        self.assertEqual(seitencheck.aktionen({"items": [zelle(aktionen=(), klassen=("tddisabled",))]}, M), [])  # ganze Woche gesperrt
        self.assertEqual(seitencheck.aktionen({"items": []}, M), [])

    def test_meldung_beginnt_mit_dem_erkennungswort(self):
        text = seitencheck.meldung(["a", "b"])
        self.assertTrue(seitencheck.ist_seitenfehler(text))
        self.assertIn("a, b", text)
        self.assertFalse(seitencheck.ist_seitenfehler("Anmeldung fehlgeschlagen."))
        self.assertFalse(seitencheck.ist_seitenfehler({"tage": []}))


if __name__ == "__main__":
    unittest.main()
