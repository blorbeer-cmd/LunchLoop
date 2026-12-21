# Neu für LunchLoop (Etappe 4): API und Schutz der lokalen Weboberfläche. Nur erfundene Daten, kein Zugriff auf Mensahaus.
"""Lokaler Server: Token, Host- und Herkunftsprüfung, Kinder und Kennwörter, Übersicht, Einstellungen."""

import http.client
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from lunchloop import geheim, server
from lunchloop.dienst import Dienst

JETZT = datetime(2026, 12, 3, 9, 0, tzinfo=ZoneInfo("Europe/Berlin"))
KIND = {"kind": "anna", "name": "Anna", "projekt": "KITA1", "einrichtung": "HausA", "benutzer": "eltern.anna"}


class Server(unittest.TestCase):
    def setUp(self):
        self.ordner = tempfile.TemporaryDirectory()
        self.addCleanup(self.ordner.cleanup)
        self.geheim = geheim.Speicherintern()
        self.dienst = Dienst(self.ordner.name, geheim=self.geheim, jetzt_fn=lambda: JETZT)
        self.http, self.app, _ = server.starten(self.dienst)
        self.addCleanup(self.http.server_close)  # läuft zuletzt: erst shutdown, dann den Socket schließen
        self.addCleanup(self.http.shutdown)

    def anfrage(self, methode, pfad, inhalt=None, token=True, host=None, herkunft=None):
        verbindung = http.client.HTTPConnection("127.0.0.1", self.app.port, timeout=5)
        kopf = {"Host": host or f"127.0.0.1:{self.app.port}"}
        if token:
            kopf["Cookie"] = f"{server.COOKIE}={self.app.token}"
        if herkunft:
            kopf["Origin"] = herkunft
        koerper = json.dumps(inhalt) if inhalt is not None else None
        verbindung.request(methode, pfad, body=koerper, headers=kopf)
        antwort = verbindung.getresponse()
        daten = antwort.read()
        verbindung.close()
        try:
            return antwort.status, json.loads(daten)
        except ValueError:
            return antwort.status, daten

    def test_beenden_nur_mit_token_und_nicht_waehrend_einer_bestellung_oder_automatik(self):
        status, _ = self.anfrage("POST", "/api/beenden", {}, token=False)
        self.assertEqual(status, 401)
        self.assertFalse(self.app.beenden.is_set())
        with self.dienst.auftrag_laufend("auftrag-1", []):
            status, daten = self.anfrage("POST", "/api/beenden", {})
        self.assertEqual(status, 409)
        self.assertIn("Bestellung", daten["fehler"])
        self.dienst._auto["laeuft"] = True
        status, daten = self.anfrage("POST", "/api/beenden", {})
        self.assertEqual(status, 409)
        self.assertIn("Automatik", daten["fehler"])
        self.assertFalse(self.app.beenden.is_set())
        self.dienst._auto["laeuft"] = False
        self.assertEqual(self.anfrage("POST", "/api/beenden", {}), (200, {"beendet": True}))
        self.assertTrue(self.app.beenden.wait(5))  # gesetzt erst nach der Antwort

    def test_ohne_token_nichts(self):
        for pfad in ("/api/status", "/api/uebersicht", "/"):
            self.assertEqual(self.anfrage("GET", pfad, token=False)[0], 401, pfad)
        self.assertEqual(self.anfrage("PUT", "/api/kinder", KIND, token=False)[0], 401)

    def test_logo_fuer_seitenleiste_und_taskleiste_wird_ausgeliefert(self):
        status, seite = self.anfrage("GET", "/")
        self.assertEqual(status, 200)
        for datei, typ in (("logo.svg", "image/svg+xml"), ("logo-32.png", "image/png"), ("logo-192.png", "image/png")):
            self.assertIn(f'href="{datei}"'.encode(), seite, datei)  # Symbol des App-Fensters (Taskleiste)
            verbindung = http.client.HTTPConnection("127.0.0.1", self.app.port, timeout=5)
            verbindung.request("GET", "/" + datei, headers={"Host": f"127.0.0.1:{self.app.port}", "Cookie": f"{server.COOKIE}={self.app.token}"})
            antwort = verbindung.getresponse()
            inhalt = antwort.read()
            verbindung.close()
            self.assertEqual((antwort.status, antwort.getheader("Content-Type")), (200, typ), datei)
            self.assertTrue(inhalt, datei)
        self.assertIn(b'src="logo.svg"', seite)  # Seitenleiste zeigt das Logo statt des Buchstabens

    def test_startadresse_setzt_cookie_und_falsches_token_nicht(self):
        verbindung = http.client.HTTPConnection("127.0.0.1", self.app.port, timeout=5)
        verbindung.request("GET", "/?token=falsch", headers={"Host": f"127.0.0.1:{self.app.port}"})
        self.assertEqual(verbindung.getresponse().status, 403)
        verbindung.close()
        verbindung = http.client.HTTPConnection("127.0.0.1", self.app.port, timeout=5)
        verbindung.request("GET", f"/?token={self.app.token}", headers={"Host": f"127.0.0.1:{self.app.port}"})
        antwort = verbindung.getresponse()
        self.assertEqual(antwort.status, 303)
        cookie = antwort.getheader("Set-Cookie")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        verbindung.close()

    def test_fremder_host_und_fremde_herkunft_werden_abgelehnt(self):
        self.assertEqual(self.anfrage("GET", "/api/status", host="boese.example:80")[0], 403)
        self.assertEqual(self.anfrage("PUT", "/api/kinder", KIND, herkunft="http://boese.example")[0], 403)
        self.assertEqual(self.anfrage("GET", "/api/kinder")[1]["kinder"], [])

    def test_kind_anlegen_kennwort_wird_nie_zurueckgegeben(self):
        status, antwort = self.anfrage("PUT", "/api/kinder", {**KIND, "kennwort": "geheim-123"})
        self.assertEqual(status, 200, antwort)
        self.assertTrue(antwort["kinder"][0]["kennwort_vorhanden"])
        for pfad in ("/api/kinder", "/api/status", "/api/uebersicht"):
            self.assertNotIn("geheim-123", json.dumps(self.anfrage("GET", pfad)[1]))
        # ohne Kennwort ändern: bleibt erhalten
        status, antwort = self.aendern({**KIND, "name": "Anna B."})
        self.assertEqual(status, 200, antwort)
        self.assertTrue(antwort["kinder"][0]["kennwort_vorhanden"])

    def test_neues_kind_ohne_kennwort_wird_abgelehnt(self):
        status, antwort = self.anfrage("PUT", "/api/kinder", KIND)
        self.assertEqual(status, 400)
        self.assertIn("Kennwort", antwort["fehler"])

    def test_zwei_kinder_uebersicht_ohne_daten_ist_stand_unbekannt(self):
        self.anfrage("PUT", "/api/kinder", {**KIND, "kennwort": "a"})
        self.anfrage("PUT", "/api/kinder", {**KIND, "kind": "ben", "name": "Ben", "benutzer": "eltern.ben", "kennwort": "b"})
        status, antwort = self.anfrage("GET", "/api/uebersicht?von=2026-12-03&wochen=2")
        self.assertEqual(status, 200)
        self.assertEqual([k["name"] for k in antwort["kinder"]], ["Anna", "Ben"])
        self.assertEqual(len(antwort["kinder"][0]["tage"]), 14)
        self.assertNotIn("nicht bestellt", {t["status"] for k in antwort["kinder"] for t in k["tage"]})
        self.assertEqual(self.anfrage("GET", "/api/uebersicht?wochen=99")[0], 400)
        self.assertEqual(self.anfrage("GET", "/api/uebersicht?von=2026-12-03&wochen=12")[0], 200)  # bis zu 12 Wochen
        self.assertEqual(self.anfrage("GET", "/api/uebersicht?von=2026-12-03&wochen=13")[0], 400)

    def test_uebersicht_weist_ungueltige_datumsangaben_zurueck(self):
        for von in ("2026-02-30", "abc", "9999-12-31", "2019-12-31"):
            self.assertEqual(self.anfrage("GET", f"/api/uebersicht?von={von}&wochen=12")[0], 400, von)
        self.assertEqual(self.anfrage("GET", "/api/uebersicht?wochen=2")[0], 200)  # ohne von: die aktuelle Woche
        for von in ("", "20261203", "2026-1-3"):  # leer oder nicht im Format JJJJ-MM-TT
            self.assertEqual(self.anfrage("GET", f"/api/uebersicht?von={von}")[0], 400, von)
        self.assertEqual(self.anfrage("GET", "/api/uebersicht?von=2100-12-20&wochen=1")[0], 200)  # letzte Woche des Zeitraums
        self.assertEqual(self.anfrage("GET", "/api/uebersicht?von=2100-12-20&wochen=2")[0], 400)  # reicht über den Zeitraum hinaus

    def zuordnung(self):
        return self.anfrage("GET", "/api/kinder")[1]["kinder"][0]["zuordnung"]

    def test_kind_entfernen_loescht_kennwort(self):
        self.anfrage("PUT", "/api/kinder", {**KIND, "kennwort": "a"})
        self.assertEqual(self.anfrage("DELETE", "/api/kinder/anna")[0], 400)  # ohne die bestätigte Zuordnung wird nichts gelöscht
        zuordnung = self.zuordnung()
        self.assertEqual(self.anfrage("DELETE", f"/api/kinder/anna?zuordnung={zuordnung}")[0], 200)
        self.assertEqual(self.geheim.alle_loeschen(), 0)
        self.assertEqual(self.anfrage("DELETE", f"/api/kinder/anna?zuordnung={zuordnung}")[0], 404)

    def aendern(self, eingabe):
        return self.anfrage("PUT", "/api/kinder", {**eingabe, "zuordnung": self.zuordnung()})

    def test_kind_entfernen_loescht_kein_inzwischen_geaendertes_oder_neu_angelegtes_konto(self):
        self.anfrage("PUT", "/api/kinder", {**KIND, "kennwort": "a"})
        alt = self.zuordnung()
        self.aendern({**KIND, "benutzer": "anna-ersatz", "kennwort": "b"})  # in einem anderen Fenster gewechselt
        self.assertEqual(self.anfrage("DELETE", f"/api/kinder/anna?zuordnung={alt}")[0], 409)
        self.assertEqual([k["benutzer"] for k in self.anfrage("GET", "/api/kinder")[1]["kinder"]], ["anna-ersatz"])
        # gelöscht und mit denselben Kontodaten neu angelegt: die alte Bestätigung trifft den neuen Eintrag nicht
        neu = self.zuordnung()
        self.anfrage("DELETE", f"/api/kinder/anna?zuordnung={neu}")
        self.anfrage("PUT", "/api/kinder", {**KIND, "benutzer": "anna-ersatz", "kennwort": "c"})
        self.assertEqual(self.anfrage("DELETE", f"/api/kinder/anna?zuordnung={neu}")[0], 409)
        self.assertEqual(len(self.anfrage("GET", "/api/kinder")[1]["kinder"]), 1)
        self.assertEqual(self.geheim.alle_loeschen(), 1)

    def test_automatik_ist_standardmaessig_aus_und_braucht_preisgrenze(self):
        self.assertFalse(self.anfrage("GET", "/api/automatik")[1]["ein"])
        self.assertEqual(self.anfrage("PUT", "/api/automatik", {"ein": True})[0], 400)
        self.assertEqual(self.anfrage("PUT", "/api/automatik", {"ein": True, "preis_max_cent": 450, "wochen_voraus": 3})[0], 200)

    def test_grosse_menueauswahl_kommt_vollstaendig_an(self):
        tage = [{"kind": k * 30, "datum": (JETZT.date() + timedelta(days=i)).isoformat(), "menue": "Ä" * 60}
                for k in "abcd" for i in range(50)]
        preise = [{"kind": t["kind"], "datum": t["datum"], "preis_cent": 380} for t in tage]
        for pfad, methode, inhalt in [("vorschau", "vorschau", {"tage": tage}),
                                      ("bestellen", "bestellen", {"tage": tage, "anfrage_id": "test-200",
                                       "bestaetigt": {"tage": tage, "preise": preise, "summe_cent": 76000,
                                                      "aktion": "bestellen", "konto_stand": "test"}}),
                                      # Review PR #38 (Runde 9): die kombinierte Aktion mit ebenso langen Menünamen
                                      ("bestellen/beides", "beides", {"anfrage_id": "test-beides-200", "abbestellen": {
                                          "tage": tage[:1], "bestaetigt": {"tage": tage[:1], "preise": preise[:1], "summe_cent": 380,
                                                                           "aktion": "abbestellen", "konto_stand": "test"}},
                                       "bestellen": {"tage": tage[1:], "bestaetigt": {
                                           "tage": tage[1:], "preise": preise[1:], "summe_cent": 75620, "aktion": "bestellen",
                                           "konto_stand": "test"}}})]:
            with patch.object(self.dienst, methode, return_value=(200, {})) as ziel:
                self.assertEqual(self.anfrage("POST", "/api/" + pfad, inhalt)[0], 200)
                ziel.assert_called_once_with(inhalt)

    def test_unbekannter_pfad_und_zu_grosse_eingabe(self):
        self.assertEqual(self.anfrage("GET", "/api/gibtsnicht")[0], 404)
        self.assertEqual(self.anfrage("GET", "/../server.py")[0], 404)
        self.assertEqual(self.anfrage("PUT", "/api/kinder", {"x": "a" * 70000})[0], 413)

    def test_darstellung_wird_im_dienst_gespeichert_und_geprueft(self):
        self.assertEqual(self.anfrage("GET", "/api/status")[1]["darstellung"], "system")
        self.assertEqual(self.anfrage("PUT", "/api/darstellung", {"wert": "dunkel"})[0], 200)
        self.assertEqual(self.anfrage("GET", "/api/status")[1]["darstellung"], "dunkel")
        self.assertEqual(self.anfrage("PUT", "/api/darstellung", {"wert": "bunt"})[0], 400)
        self.assertEqual(self.anfrage("PUT", "/api/darstellung", {})[0], 400)

    def test_startmeldung_enthaelt_kein_token(self):
        from lunchloop.__main__ import startmeldung
        self.assertNotIn(self.app.token, startmeldung(self.app.port))

    def test_nur_loopback(self):
        self.assertEqual(self.http.server_address[0], "127.0.0.1")

    def test_kennung_mit_schraegstrich_ist_per_statusroute_wiederzufinden(self):
        kennung = "woche/2026-12-07"
        self.dienst.speicher.bestellanfrage_speichern(kennung, {"simulation": False, "aktion": "bestellen", "gebucht": [], "nicht_gebucht": [],
                                                                "unklar": [], "summe_cent": 0, "lauf_fertig": True}, JETZT)
        for pfad in ("/api/auftrag/woche/2026-12-07", "/api/auftrag/woche%2F2026-12-07"):
            with self.subTest(pfad=pfad):
                status, inhalt = self.anfrage("GET", pfad)
                self.assertEqual((status, inhalt.get("status")), (200, "fertig"), inhalt)

    def test_auftraege_route_liefert_die_letzten_bestellungen(self):
        status, inhalt = self.anfrage("GET", "/api/auftraege")
        self.assertEqual((status, inhalt), (200, {"auftraege": []}))


    def test_bestellung_abbrechen_nur_mit_token_und_nur_fuer_die_genannte_kennung(self):
        self.assertEqual(self.anfrage("POST", "/api/bestellen/abbrechen", {"anfrage_id": "auftrag-1"}, token=False)[0], 401)
        self.assertEqual(self.anfrage("POST", "/api/bestellen/abbrechen", {})[0], 400)
        with self.dienst.auftrag_laufend("auftrag-1", []):
            self.assertEqual(self.anfrage("POST", "/api/bestellen/abbrechen", {"anfrage_id": "auftrag-1"}), (200, {"abgebrochen": True}))
            self.assertEqual(self.dienst._stopp, {"auftrag-1"})
        self.assertEqual(self.dienst._stopp, set())  # der Wunsch endet mit dem Auftrag
        self.assertEqual(self.anfrage("POST", "/api/bestellen/lesen-abbrechen", {"anfrage_id": "auftrag-1"})[0], 404)

if __name__ == "__main__":
    unittest.main()
