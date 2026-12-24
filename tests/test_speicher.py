"""Speicher: Kinder und Konten, Zuordnung, gelesener Stand und Aktionsprotokoll (erfundene Daten für zwei Kinder)."""

import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta

from lunchloop.bestellkern import abruf, mensamax, regeln
from lunchloop.bestellkern.konto import MensaMaxKonto
from lunchloop.speicher import DatenFehler, Speicher

from .kern.hilfen import ANNA, BEN, JETZT, speicher_mit_zwei_kindern

MONTAG = date(2026, 12, 7)


def tage(status="nicht_bestellt"):
    return [{"datum": MONTAG + timedelta(days=i), "status": status, "gericht": "Nudeln", "preis_cent": 380, "hinweis": None} for i in range(5)]


class Kinder(unittest.TestCase):
    def test_kinder_in_reihenfolge_mit_wochentagen(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        self.assertEqual([k["id"] for k in speicher.kinder()], ["anna", "ben"])
        self.assertEqual(speicher.kinder()[0]["wochentage"], ["mo", "di", "mi", "do", "fr"])
        speicher.kind_speichern("anna", "Anna", ANNA, ("mo", "mi"))
        self.assertEqual(speicher.kinder()[0]["wochentage"], ["mo", "mi"])
        self.assertEqual([k["id"] for k in speicher.kinder()], ["anna", "ben"])  # Reihenfolge bleibt

    def test_standardmenue_je_kind_bleibt_bei_aenderungen_und_wirkt_nur_auf_dieses_kind(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        self.assertEqual([k["menue"] for k in speicher.kinder()], [None, None])
        self.assertEqual(speicher.anbieter_parameter()["menue"], {"anna": "Tagesessen Kita", "ben": "Tagesessen Kita"})
        vorher = speicher.mensamax_kennzeichen()
        speicher.kind_speichern("ben", "Ben", BEN, menue="Vegetarische Alternative")
        self.assertEqual(speicher.anbieter_parameter()["menue"], {"anna": "Tagesessen Kita", "ben": "Vegetarische Alternative"})
        nachher = speicher.mensamax_kennzeichen()
        self.assertEqual(nachher["anna"], vorher["anna"])  # Annas Stand bleibt gültig
        self.assertNotEqual(nachher["ben"], vorher["ben"])  # Bens alter Abruf und alte Vorschau zählen nicht mehr
        speicher.kind_speichern("ben", "Ben B.", BEN, ("mo", "di"))  # ohne Angabe bleibt das Menü
        self.assertEqual(speicher.kinder()[1]["menue"], "Vegetarische Alternative")
        speicher.einstellungen_speichern({"menue": "Mittag Kita"})  # das Menü aus den Einstellungen gilt nur, wo das Kind keines hat
        self.assertEqual(speicher.anbieter_parameter()["menue"], {"anna": "Mittag Kita", "ben": "Vegetarische Alternative"})
        speicher.kind_speichern("ben", "Ben B.", BEN, menue=None)
        self.assertEqual(speicher.anbieter_parameter()["menue"]["ben"], "Mittag Kita")
        with self.assertRaises(ValueError):
            speicher.kind_speichern("ben", "Ben B.", BEN, menue="<b>")

    def test_datenbank_ohne_menue_farbe_und_foto_wird_beim_start_ergaenzt(self):
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        speicher = Speicher(ordner.name)
        speicher.kind_speichern("anna", "Anna", ANNA)
        import sqlite3
        with closing(sqlite3.connect(speicher.pfad)) as db, db:  # Stand einer früheren Version: Tabelle ohne Spalte menue
            for spalte in ("menue", "farbe", "foto"):
                db.execute(f"ALTER TABLE kinder DROP COLUMN {spalte}")
        neu = Speicher(ordner.name)
        self.assertEqual(neu.kinder(), [{"id": "anna", "name": "Anna", "wochentage": ["mo", "di", "mi", "do", "fr"], "menue": None, "farbe": None, "foto": None}])

    def test_ungueltige_eingaben_werden_nicht_gespeichert(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        for name, wochentage in (("", ("mo",)), ("x" * 41, ("mo",)), ("Anna", ()), ("Anna", ("montag",)), ("Anna", ("mo", "mo"))):
            with self.subTest(name=name, wochentage=wochentage), self.assertRaises(ValueError):
                speicher.kind_speichern("anna", name, ANNA, wochentage)
        with self.assertRaises(ValueError):
            speicher.kind_speichern("ben", "Ben", ANNA)  # Konto eines anderen Kindes
        self.assertEqual(speicher.kinder()[0]["name"], "Anna")

    def test_neue_zuordnung_nur_bei_geaendertem_konto(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        alt = speicher.mensamax_kennzeichen()
        speicher.kind_speichern("anna", "Anna S.", ANNA, ("mo",))  # nur Name und Wochentage
        self.assertEqual(speicher.mensamax_kennzeichen(), alt)
        speicher.kind_speichern("anna", "Anna", MensaMaxKonto("anna", "Testprojekt", "Kita Sonnenschein", "anna-neu"))
        neu = speicher.mensamax_kennzeichen()
        self.assertNotEqual(neu["anna"], alt["anna"])
        self.assertEqual(neu["ben"], alt["ben"])
        speicher.kind_speichern("anna", "Anna", ANNA)  # zurück zum alten Konto: trotzdem eine neue Zuordnung
        self.assertNotIn(speicher.mensamax_kennzeichen()["anna"], (alt["anna"], neu["anna"]))

    def test_unbekannte_version_wird_nicht_ueberschrieben(self):
        with tempfile.TemporaryDirectory() as ordner:
            speicher = Speicher(ordner)
            with speicher._verbindung() as db:
                db.execute("UPDATE meta SET wert = '99' WHERE schluessel = 'schema'")
            with self.assertRaisesRegex(DatenFehler, "unbekannte Version"):
                Speicher(ordner)


class Stand(unittest.TestCase):
    def test_stand_gehoert_zum_aktuellen_konto(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        kennzeichen = speicher.mensamax_kennzeichen()
        self.assertTrue(speicher.essen_speichern("anna", tage(), 2350, JETZT, kennzeichen["anna"]))
        daten = speicher.daten()
        self.assertEqual(regeln.essen_eintrag(daten, "anna", MONTAG)["status"], regeln.NICHT_BESTELLT)
        self.assertIsNone(regeln.essen_eintrag(daten, "ben", MONTAG))  # nie der Stand des anderen Kindes
        self.assertEqual(daten["essen"]["guthaben"][0]["betrag_cent"], 2350)
        # Kontowechsel: der Stand des alten Kontos ist sofort weg, ein verspätetes Ergebnis wird nicht gespeichert.
        speicher.kind_speichern("anna", "Anna", MensaMaxKonto("anna", "Testprojekt", "Kita Sonnenschein", "anna-neu"))
        self.assertIsNone(regeln.essen_eintrag(speicher.daten(), "anna", MONTAG))
        self.assertFalse(speicher.essen_speichern("anna", tage(), None, JETZT, kennzeichen["anna"]))
        self.assertIsNone(regeln.essen_eintrag(speicher.daten(), "anna", MONTAG))

    def test_angebote_und_bestelltes_menue_werden_gespeichert_und_gelesen(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        kennzeichen = speicher.mensamax_kennzeichen()
        angebote = [{"menue": "Tagesessen Kita", "gericht": "Nudeln", "preis_cent": 380, "stand": "nicht_bestellt"},
                    {"menue": "Allergikeressen", "gericht": "Seelachs", "preis_cent": 420, "stand": "bestellt"}]
        mit = {**tage("bestellt")[0], "angebote": angebote, "bestellt_menue": "Allergikeressen"}
        speicher.essen_speichern("anna", [mit] + tage()[1:], None, JETZT, kennzeichen["anna"])
        daten = speicher.daten()
        eintrag = regeln.essen_eintrag(daten, "anna", MONTAG)
        self.assertEqual((eintrag["angebote"], eintrag["bestellt_menue"]), (angebote, "Allergikeressen"))
        ohne = regeln.essen_eintrag(daten, "anna", MONTAG + timedelta(days=1))  # Tag ohne gelesene Angebote
        self.assertEqual((ohne.get("angebote", []), ohne.get("bestellt_menue")), ([], None))

    def test_datenbank_ohne_spalte_menues_wird_beim_start_ergaenzt(self):
        import sqlite3
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        speicher = Speicher(ordner.name)
        with closing(sqlite3.connect(speicher.pfad)) as db, db:  # Stand einer früheren Version
            db.execute("ALTER TABLE abruf_essen DROP COLUMN menues")
        neu = Speicher(ordner.name)
        with closing(sqlite3.connect(neu.pfad)) as db, db:
            self.assertIn("menues", [z[1] for z in db.execute("PRAGMA table_info(abruf_essen)")])

    def test_datenbank_ohne_spalte_menue_bei_buchungen_wird_beim_start_ergaenzt(self):
        import sqlite3
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        speicher = Speicher(ordner.name)
        with closing(sqlite3.connect(speicher.pfad)) as db, db:
            db.execute("ALTER TABLE buchungen DROP COLUMN menue")
        neu = Speicher(ordner.name)
        speicher_mit = neu.buchung_planen("m-9", "bestellen", [("anna", "2026-12-07", 380, "Allergikeressen"), ("ben", "2026-12-07", 380)], JETZT, {})
        self.assertIsNone(speicher_mit)
        self.assertEqual({(b["kind"], b["menue"]) for b in neu.buchungen("m-9")}, {("anna", "Allergikeressen"), ("ben", None)})

    def test_datenbank_ohne_spalte_preis_hinweis_wird_beim_start_ergaenzt(self):
        import sqlite3
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        speicher = Speicher(ordner.name)
        with closing(sqlite3.connect(speicher.pfad)) as db, db:  # Stand vor Kern 1.1.0
            db.execute("ALTER TABLE buchungen DROP COLUMN preis_hinweis")
        neu = Speicher(ordner.name)
        self.assertIsNone(neu.buchung_planen("p-9", "bestellen", [("anna", "2026-12-07", 380), ("ben", "2026-12-07", 380)], JETZT, {}))
        neu.buchung_senden("p-9", "anna", "2026-12-07", JETZT, preis_cent=410, preis_hinweis="Bestellt zu 4,10 € statt 3,80 € laut Vorschau.")
        neu.buchung_senden("p-9", "ben", "2026-12-07", JETZT)  # ohne Durchgang: Preis der Vorschau bleibt
        self.assertEqual({(b["kind"], b["zustand"], b["preis_cent"], b["preis_hinweis"]) for b in neu.buchungen("p-9")},
                         {("anna", "gesendet", 410, "Bestellt zu 4,10 € statt 3,80 € laut Vorschau."), ("ben", "gesendet", 380, None)})

    def test_menuewechsel_entwertet_stand_und_geplante_auftraege(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        alt = speicher.mensamax_kennzeichen()
        speicher.essen_speichern("anna", tage(), None, JETZT, alt["anna"])
        self.assertIsNone(speicher.buchung_planen("m-1", "bestellen", [("anna", "2026-12-07", 380)], JETZT, alt))
        speicher.einstellungen_speichern({"menue": "Anderes Menü"})  # gleicher Preis, anderes Menü
        neu = speicher.mensamax_kennzeichen()
        self.assertNotEqual(neu["anna"], alt["anna"])
        self.assertIsNone(regeln.essen_eintrag(speicher.daten(), "anna", MONTAG))  # alter Abruf zählt nicht mehr
        self.assertFalse(speicher.essen_speichern("anna", tage(), None, JETZT, alt["anna"]))  # verspätetes Ergebnis wird verworfen
        geplant = {(b["kind"], b["datum"]): b["konto"] for b in speicher.buchungen("m-1")}
        self.assertNotEqual(geplant[("anna", "2026-12-07")], neu["anna"])  # vor_senden lehnt den Klick ab (buchen.py)

    def test_abruffehler_ist_im_stand_kein_nicht_bestellt(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        speicher.essen_speichern("anna", [{"datum": MONTAG, "status": None, "hinweis": "Anmeldung fehlgeschlagen"}], None, JETZT,
                                 speicher.mensamax_kennzeichen()["anna"])
        eintrag = regeln.essen_eintrag(speicher.daten(), "anna", MONTAG)
        self.assertTrue(eintrag["abruf_fehler"])
        self.assertEqual(regeln.essensstatus(eintrag, JETZT, regeln.Einstellungen()), regeln.UNBEKANNT)

    def test_neuester_abruf_zaehlt_auch_ueber_die_zeitumstellung(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        konto = speicher.mensamax_kennzeichen()["anna"]
        from datetime import datetime, timezone
        frueh = datetime(2026, 10, 25, 2, 5, tzinfo=timezone(timedelta(hours=1)))  # 01:05 UTC
        spaet = datetime(2026, 10, 25, 2, 55, tzinfo=timezone(timedelta(hours=2)))  # 00:55 UTC, also älter
        speicher.essen_speichern("anna", [{"datum": date(2026, 10, 26), "status": "bestellt"}], None, frueh, konto)
        speicher.essen_speichern("anna", [{"datum": date(2026, 10, 26), "status": "nicht_bestellt"}], None, spaet, konto)
        self.assertEqual(regeln.essen_eintrag(speicher.daten(), "anna", date(2026, 10, 26))["status"], "bestellt")

    def test_kein_angebot_mit_grund(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        speicher.essen_speichern("anna", [{"datum": MONTAG, "status": "kein_angebot", "hinweis": "Keine Ausgabe (Betriebsferien)"}], None, JETZT,
                                 speicher.mensamax_kennzeichen()["anna"])
        self.assertEqual(regeln.essen_eintrag(speicher.daten(), "anna", MONTAG)["keine_ausgabe"], "Keine Ausgabe (Betriebsferien)")

    def test_gespeichertes_ergebnis_eines_abrufs_mit_fehler_wird_unbekannt_gespeichert(self):
        speicher, geheim = speicher_mit_zwei_kindern(self)
        konten, kennzeichen = speicher.mensamax_stand()
        meldungen = abruf.mensamax_speichern(speicher, konten, {"anna": {"wochen": {MONTAG: "Anmeldung fehlgeschlagen"}}}, [MONTAG], JETZT,
                                             kennzeichen)
        self.assertTrue(any("Stand unbekannt" in m for m in meldungen))
        self.assertTrue(regeln.essen_eintrag(speicher.daten(), "anna", MONTAG)["abruf_fehler"])
        self.assertIn("Anmeldung", speicher.protokoll()[0]["meldung"] + speicher.protokoll()[1]["meldung"])


class Loeschfrist(unittest.TestCase):
    """Aus homebase (speicher.aufraeumen, E7): Gelesene Stände, Protokoll, Hinweise und abgeschlossene Aufträge werden nach einem Jahr
    gelöscht; offene Einträge des Aktionsprotokolls nie."""

    def zaehlen(self, speicher):
        with speicher._verbindung() as db:
            return {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                    for t in ("abruf_essen", "abruf_guthaben", "abruf_protokoll", "hinweise", "buchungen", "bestellanfragen")}

    def test_nach_einem_jahr_geloescht_offene_auftraege_bleiben(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        konten = speicher.mensamax_kennzeichen()
        alt = JETZT - timedelta(days=366)
        for zeit in (alt, JETZT):
            self.assertTrue(speicher.essen_speichern("anna", tage(), 4000, zeit, konten["anna"]))
            speicher.protokollieren("mensamax", "anna", True, None, zeit)
        with speicher._verbindung() as db:
            db.execute("INSERT INTO hinweise (zeit, kind, datum, art, text) VALUES (?, 'anna', '2025-12-01', 'preis', 'alt')",
                       (alt.isoformat(timespec="seconds"),))
        kennzeichen = konten
        speicher.buchung_planen("alt-fertig", "bestellen", [("anna", "2025-12-01", 380)], alt, kennzeichen)
        speicher.buchung_setzen("alt-fertig", "anna", "2025-12-01", "nicht_gebucht", "x", alt)
        speicher.bestellanfrage_speichern("alt-fertig", {"gebucht": []}, alt)
        speicher.buchung_planen("alt-offen", "bestellen", [("ben", "2025-12-01", 380)], alt, kennzeichen)
        speicher.buchung_senden("alt-offen", "ben", "2025-12-01", alt)
        vorher = self.zaehlen(speicher)
        self.assertGreater(speicher.aufraeumen(JETZT), 0)
        nachher = self.zaehlen(speicher)
        self.assertEqual(nachher["abruf_essen"], vorher["abruf_essen"] - 5)
        self.assertEqual((nachher["abruf_guthaben"], nachher["abruf_protokoll"], nachher["hinweise"]), (1, 1, 0))
        self.assertEqual([b["anfrage_id"] for b in speicher.buchungen()], ["alt-offen"])  # offen: bleibt bis zur Klärung
        self.assertEqual(nachher["bestellanfragen"], vorher["bestellanfragen"] - 1)
        self.assertEqual(regeln.essen_eintrag(speicher.daten(), "anna", MONTAG)["status"], regeln.NICHT_BESTELLT)  # neuer Stand bleibt
        self.assertEqual(speicher.aufraeumen(JETZT), 0)  # wiederholt: nichts mehr zu löschen

    def test_teilweise_offener_alter_auftrag_bleibt_ganz(self):
        # Review PR #37 (P2): Ein Jahr alter Auftrag mit einer bestätigten und einer offenen Zeile. Die bestätigte Zeile darf nicht
        # verschwinden, sonst verlöre klaeren beim Neuaufbau des Ergebnisses die bestätigten Tage.
        speicher, _ = speicher_mit_zwei_kindern(self)
        alt = JETZT - timedelta(days=366)
        speicher.buchung_planen("alt-gemischt", "bestellen", [("anna", "2025-12-01", 380), ("ben", "2025-12-01", 380)], alt,
                                speicher.mensamax_kennzeichen())
        speicher.buchung_setzen("alt-gemischt", "anna", "2025-12-01", "bestaetigt", None, alt)
        speicher.buchung_senden("alt-gemischt", "ben", "2025-12-01", alt)
        self.assertEqual(speicher.aufraeumen(JETZT), 0)
        self.assertEqual(sorted((b["kind"], b["zustand"]) for b in speicher.buchungen()), [("anna", "bestaetigt"), ("ben", "gesendet")])
        speicher.bestellanfrage_speichern("alt-gemischt", {"gebucht": []}, alt)
        speicher.buchung_setzen("alt-gemischt", "ben", "2025-12-01", "nicht_gebucht", "x", JETZT)
        speicher.bestellanfrage_ersetzen("alt-gemischt", {"gebucht": ["anna"]}, JETZT)  # wie ergebnis_erneuern beim Klären
        # Review PR #37 (P2): Ein spät geklärter Auftrag zählt ab seiner Klärung; Zeilen und Ergebnis bleiben gemeinsam ...
        self.assertEqual(speicher.aufraeumen(JETZT + timedelta(days=1)), 0)
        self.assertEqual(len(speicher.buchungen()), 2)
        self.assertIsNotNone(speicher.bestellanfrage_laden("alt-gemischt"))
        # ... und verschwinden gemeinsam ein Jahr nach der Klärung.
        self.assertEqual(speicher.aufraeumen(JETZT + timedelta(days=366)), 2)
        self.assertEqual(speicher.buchungen(), [])
        self.assertIsNone(speicher.bestellanfrage_laden("alt-gemischt"))


class Aktionsprotokoll(unittest.TestCase):
    def test_zustaende_geplant_gesendet_beendet(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        konto = speicher.mensamax_kennzeichen()
        self.assertIsNone(speicher.buchung_planen("a-1", "bestellen", [("anna", "2026-12-07", 380)], JETZT, konto))
        self.assertIn("schon verwendet", speicher.buchung_planen("a-1", "bestellen", [("ben", "2026-12-07", 380)], JETZT, konto))
        self.assertIn("offen", speicher.buchung_planen("a-2", "bestellen", [("anna", "2026-12-07", 380)], JETZT, konto))
        self.assertIsNone(speicher.buchung_planen("a-3", "bestellen", [("ben", "2026-12-07", 380)], JETZT, konto))  # anderes Kind
        with self.assertRaises(RuntimeError):  # „gesendet“ nur aus „geplant“, nie zweimal
            speicher.buchung_senden("a-1", "ben", "2026-12-07", JETZT)
        speicher.buchung_senden("a-1", "anna", "2026-12-07", JETZT)
        with self.assertRaises(RuntimeError):
            speicher.buchung_senden("a-1", "anna", "2026-12-07", JETZT)
        self.assertTrue(speicher.buchung_setzen("a-1", "anna", "2026-12-07", "bestaetigt", None, JETZT))
        self.assertFalse(speicher.buchung_setzen("a-1", "anna", "2026-12-07", "nicht_gebucht", "x", JETZT))  # erledigt bleibt erledigt
        self.assertEqual([b["zustand"] for b in speicher.buchungen("a-1")], ["bestaetigt"])
        with self.assertRaises(ValueError):
            speicher.buchung_setzen("a-3", "ben", "2026-12-07", "erfunden", None, JETZT)

    def test_automatik_zustand_ueberdauert_den_neustart(self):
        with tempfile.TemporaryDirectory() as ordner:
            speicher = Speicher(ordner)
            speicher.automatik_speichern({"ein": True, "preis_max_cent": 450})
            speicher.automatik_woche_setzen({"woche": "2026-12-07", "kennung": "auto-2027-01-04", "abgeschlossen": False})
            speicher.automatik_wartet_setzen({"versuche": {"2027-01-04": 2}, "naechster": None, "meldung": "später"})
            neu = Speicher(ordner)
            self.assertEqual(neu.automatik_laden(), {"ein": True, "preis_max_cent": 450})
            self.assertEqual(neu.automatik_woche()["kennung"], "auto-2027-01-04")
            self.assertEqual(neu.automatik_wartet()["versuche"], {"2027-01-04": 2})
            neu.automatik_wartet_setzen(None)
            self.assertIsNone(neu.automatik_wartet())

    def test_beschaedigte_automatik_einstellung_verhindert_den_start_nicht(self):
        with tempfile.TemporaryDirectory() as ordner:
            speicher = Speicher(ordner)
            with speicher._verbindung() as db:
                db.execute("INSERT INTO meta VALUES ('automatik', 'kein json')")
            self.assertIsNone(speicher.automatik_laden())


if __name__ == "__main__":
    unittest.main()
