# Neu für LunchLoop (Etappe 4b): Start der lokalen Oberfläche. Nur erfundene Daten.
"""Pro Datenordner läuft nur ein LunchLoop."""

import tempfile
import unittest
from pathlib import Path

from lunchloop import __main__ as start


class Einzelstart(unittest.TestCase):
    def test_zweiter_start_mit_demselben_datenordner_wird_abgefangen(self):
        with tempfile.TemporaryDirectory() as ordner:
            erste = start.ordner_sperren(Path(ordner))
            try:
                with self.assertRaises(start.LaeuftBereits):
                    start.ordner_sperren(Path(ordner))
            finally:
                erste.close()  # unter Windows lässt sich der Ordner erst löschen, wenn die Sperrdatei zu ist

    def test_nach_dem_beenden_ist_der_ordner_wieder_frei(self):
        with tempfile.TemporaryDirectory() as ordner:
            start.ordner_sperren(Path(ordner)).close()
            zweite = start.ordner_sperren(Path(ordner))
            zweite.close()

    def test_anderer_datenordner_ist_unabhaengig(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            erste, zweite = start.ordner_sperren(Path(a)), start.ordner_sperren(Path(b))
            erste.close()
            zweite.close()


if __name__ == "__main__":
    unittest.main()
