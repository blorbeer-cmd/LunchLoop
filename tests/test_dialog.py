# Neu für LunchLoop: Prüfung der Bestätigungsfrage im Portal (Mengenangaben).
"""Eine Bestätigungsfrage mit Zahl (außer Datum) ist nie die bekannte Einzelaktion."""

import unittest

from lunchloop.mensamax import dialog_passt


class DialogTests(unittest.TestCase):
    def test_mengenangaben_werden_abgelehnt(self):
        self.assertFalse(dialog_passt("Möchten Sie 10 Essen bestellen?", True))
        self.assertFalse(dialog_passt("Wollen Sie 2 Essen stornieren?", False))
        self.assertFalse(dialog_passt("Wollen Sie wirklich 3 Tage bestellen?", True))

    def test_bekannte_einzelfrage_mit_datum_bleibt_gueltig(self):
        self.assertTrue(dialog_passt("Möchten Sie die Bestellung für Montag, 07.12.2026 wirklich stornieren?", False))
        self.assertTrue(dialog_passt("Wollen Sie wirklich bestellen?", True))


if __name__ == "__main__":
    unittest.main()
