"""Kennwörter: nur im Windows-Anmeldespeicher, nie als Datei; Namen verraten das Konto nicht."""

import unittest
from unittest.mock import patch

from lunchloop import geheim
from lunchloop.bestellkern.konto import KontoFehler, MensaMaxKonto, pruefen


class Ablage(unittest.TestCase):
    def test_speicherintern_namen_und_widerruf(self):
        s = geheim.Speicherintern()
        s.schreiben("mensamax/abc", "erfunden")
        self.assertEqual(s.lesen("MensaMax/ABC"), "erfunden")
        self.assertEqual(list(s.werte), ["lunchloop/mensamax/abc"])
        s.schreiben("google/x", "b")
        self.assertEqual(s.alle_loeschen("mensamax/"), 1)
        self.assertIsNone(s.lesen("mensamax/abc"))
        self.assertEqual(s.alle_loeschen(), 1)
        self.assertFalse(s.loeschen("nicht-da"))

    def test_ungueltige_namen_werden_abgelehnt(self):
        s = geheim.Speicherintern()
        for name in ("../x", "a b", "", "x" * 201, "ä"):
            with self.subTest(name=name), self.assertRaises(geheim.GeheimFehler):
                s.lesen(name)

    def test_ausserhalb_von_windows_gibt_es_keine_ablage(self):
        with patch.object(geheim.os, "name", "posix"), self.assertRaisesRegex(geheim.GeheimFehler, "Windows-Anmeldespeicher"):
            geheim.standard()

    def test_unter_windows_der_anmeldespeicher(self):
        with patch.object(geheim.os, "name", "nt"), patch.object(geheim, "Windows", return_value="windows-ablage"):
            self.assertEqual(geheim.standard(), "windows-ablage")

    def test_windows_ablage_ohne_pywin32_meldet_verstaendlich(self):
        with patch.dict("sys.modules", {"win32cred": None, "pywintypes": None}), self.assertRaisesRegex(geheim.GeheimFehler, "pywin32"):
            geheim.Windows()

    def test_der_name_im_anmeldespeicher_verraet_das_konto_nicht(self):
        konto = MensaMaxKonto("anna", "Testprojekt", "Kita Sonnenschein", "anna-test")
        self.assertNotIn("anna", konto.geheimnis)
        self.assertNotIn("Testprojekt", konto.geheimnis)
        gleich = MensaMaxKonto("anna", " testprojekt", "KITA sonnenschein ", "Anna-Test")
        self.assertEqual(konto.geheimnis, gleich.geheimnis)  # Groß- und Kleinschreibung zählen nicht


class KontoPruefung(unittest.TestCase):
    def test_gueltiges_konto(self):
        k = pruefen("anna", " Testprojekt ", "Kita Sonnenschein".replace(" ", "-"), "anna-test")
        self.assertEqual((k.projekt, k.einrichtung), ("Testprojekt", "Kita-Sonnenschein"))

    def test_ungueltige_angaben(self):
        for args in (("Anna", "p", "e", "b"), ("", "p", "e", "b"), ("anna", "", "e", "b"), ("anna", "p q", "e", "b"),
                     ("anna", "p", "a/b", "b"), ("anna", "p", "e", "b" * 81), ("anna", "p", "e", 5), ("anna", None, "e", "b")):
            with self.subTest(args=args), self.assertRaises(KontoFehler):
                pruefen(*args)

    def test_ein_konto_gehoert_genau_einem_kind(self):
        anna = pruefen("anna", "p", "e", "anna-test")
        with self.assertRaisesRegex(KontoFehler, "schon einem anderen Kind"):
            pruefen("ben", "p", "e", "anna-test", (anna,))
        self.assertEqual(pruefen("anna", "p", "e", "anna-test", (anna,)).kind, "anna")  # dasselbe Kind darf es behalten


if __name__ == "__main__":
    unittest.main()
