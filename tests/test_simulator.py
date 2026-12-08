# Herkunft: homebase tests/test_planen.py @ db3d6a5ace599602f6f680738840e3ea269cd370 (Simulator und ansicht.bestellen), sinngemäß
"""MensaMax-Simulator: Bestätigung nur nach erneutem Lesen, wiederholte Ausführung bucht nie doppelt."""

import unittest
from datetime import date

from lunchloop import ansicht, mensamax_sim, regeln

from .hilfen import JETZT, speicher_mit_zwei_kindern

MONTAG, DIENSTAG = date(2026, 12, 7), date(2026, 12, 8)
EINST = regeln.Einstellungen()


class SimulatorTests(unittest.TestCase):
    def setUp(self):
        self.speicher, _ = speicher_mit_zwei_kindern(self)
        self.sim = mensamax_sim.Simulator(self.speicher)

    def daten(self, sim=None):
        sim = sim or {}
        d = self.speicher.daten()
        d["essen"]["eintraege"] = [{"kind": k, "datum": t, "status": "bestellt" if (k, t) in self.bestellt else "nicht_bestellt",
                                    "abruf_fehler": False, **sim.get((k, t), {})} for k in ("anna", "ben") for t in (MONTAG, DIENSTAG)]
        return d

    bestellt = {("anna", MONTAG), ("ben", MONTAG)}  # nach dem Senden gelesen

    def test_bestaetigung_nur_nach_erneutem_lesen(self):
        ergebnis = ansicht.bestellen(self.speicher, self.sim, self.speicher.daten(), [("anna", MONTAG)], "sim-1", JETZT, EINST,
                                     nur=frozenset({("anna", "2026-12-07")}))
        # Der Simulator speichert nur seine Buchung; ohne gelesenen Stand „bestellt“ gilt nichts als gebucht.
        self.assertEqual(ergebnis["gebucht"], [])

    def test_lesen_zeigt_bestaetigt_abgelehnt_und_unklar(self):
        d = self.daten({("anna", DIENSTAG): {"sim": "abgelehnt"}, ("ben", DIENSTAG): {"sim": "keine_antwort"}})
        self.assertEqual(self.sim.lesen(d, "anna", MONTAG)["bestaetigt"], True)
        abgelehnt = self.sim.lesen(d, "anna", DIENSTAG)
        self.assertEqual((abgelehnt["bestaetigt"], "abgelehnt" in abgelehnt["grund"]), (False, True))
        self.assertIsNone(self.sim.lesen(d, "ben", DIENSTAG)["bestaetigt"])  # keine Antwort heißt unklar, nie gebucht
        self.assertFalse(self.sim.lesen(d, "ben", DIENSTAG, "abbestellen")["bestaetigt"] is True)

    def test_wiederholte_buchung_aendert_nichts(self):
        d = self.speicher.daten()
        for _ in range(2):
            self.sim.bestellen(d, "anna", MONTAG, "sim-1", JETZT)
        with self.speicher._verbindung() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sim_bestellungen").fetchone()[0], 1)
        self.sim.abbestellen(d, "anna", MONTAG, "sim-2", JETZT)
        self.sim.abbestellen(d, "anna", MONTAG, "sim-2", JETZT)
        with self.speicher._verbindung() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sim_bestellungen").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sim_abbestellt").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
