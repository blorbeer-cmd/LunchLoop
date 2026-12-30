# Neu für LunchLoop (Etappe 4a): Bestellen und Abbestellen über den Dienst gegen den simulierten Anbieter (tests/kern/test_buchen.py).
"""Dienst: Vorschau, bestätigtes Bestellen für zwei Kinder, Wiederholung, Änderung seit der Vorschau, Pause bei geänderter Seite.
Mensahaus wird simuliert, nie angesprochen. Erfundene Daten."""

import sqlite3
import tempfile
import threading
import unittest
from datetime import date, timedelta
from http import HTTPStatus
from unittest.mock import patch

from lunchloop import einstellungen, geheim
from lunchloop.bestellkern import abruf, automatik as automatik_modul, buchungen as buchen_modul, mensamax
from lunchloop.bestellkern import steuerung
from lunchloop.dienst import Dienst
from lunchloop.bestellkern.konto import MensaMaxKonto

from .kern.hilfen import JETZT
from .kern.test_buchen import Anbieter, MONTAG, DIENSTAG


def menue_direkt(dienst, menue):
    """Schreibt das Standardmenü der Einstellungen direkt in den Speicher, am Dienst vorbei (der es während einer Bestellung sperrt)."""
    dienst.speicher.einstellungen_speichern({**(dienst.speicher.einstellungen_laden() or {}), "menue": menue})


class DienstBasis(unittest.TestCase):
    def setUp(self):
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        self.anbieter = Anbieter()
        self.dienst = Dienst(ordner.name, geheim=geheim.Speicherintern(), jetzt_fn=lambda: JETZT, buchen_fn=self.anbieter)
        for kind, name in (("anna", "Anna"), ("ben", "Ben")):
            status, _ = self.dienst.kind_speichern({"kind": kind, "name": name, "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                                    "benutzer": f"{kind}-test", "kennwort": f"kennwort-{kind}"})
            self.assertEqual(status, HTTPStatus.OK)
        patcher = patch.object(mensamax, "lesen", self.anbieter.lesen)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.nummer = 0

    def konten(self):
        """Die Kontokennzeichen so, wie die Oberfläche sie aus der öffentlichen Übersicht bezieht."""
        return {k["id"]: k["konto"] for k in self.dienst.uebersicht(MONTAG)["kinder"]}

    def aendern(self, eingabe):
        """Bearbeitet ein vorhandenes Kind wie die Oberfläche: mit der Kennung des gerade geöffneten Stands."""
        zuordnung = {k["id"]: k["zuordnung"] for k in self.dienst.kinder_json()}.get(eingabe["kind"])
        return self.dienst.kind_speichern({**eingabe, **({"zuordnung": zuordnung} if zuordnung else {})})

    def vorschau_mit_konten(self, eingabe):
        return self.dienst.vorschau({**eingabe, "konten": self.konten()})

    def abrufen(self):
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [mensamax.montag(date(2026, 12, 4)), MONTAG])

    def bestellen(self, *paare, aktion="bestellen", kennung=None, zusatz=None):
        """Der Weg der Oberfläche: Vorschau anzeigen, bestätigen, senden. Zurück: (Status, Antwort)."""
        self.nummer += 1
        # Ein Paar kann als drittes Element das Menü dieses Tages tragen: (Kind, Tag, Menü).
        tage = [{"kind": p[0], "datum": p[1].isoformat(), **({"menue": p[2]} if len(p) > 2 else {})} for p in paare]
        status, vorschau = self.vorschau_mit_konten({"aktion": aktion, "tage": tage})
        self.assertEqual(status, HTTPStatus.OK, vorschau)
        gewaehlt = [(k["kind"], t) for k in vorschau["kinder"] for t in k["tage"] if t["art"] == aktion]
        bestaetigt = {"aktion": vorschau["aktion"], "tage": [{"kind": k, "datum": t["datum"], **({"menue": t["menue"]} if t.get("menue") else {})} for k, t in gewaehlt],
                      "summe_cent": vorschau["summe_cent"], "preise": [{"kind": k, "datum": t["datum"], "preis_cent": t["preis_cent"]} for k, t in gewaehlt],
                      "konto_stand": vorschau["konto_stand"]}
        return self.dienst.bestellen({"anfrage_id": kennung or f"auftrag-{self.nummer:04d}", "aktion": aktion, "tage": tage,
                                      "bestaetigt": bestaetigt, **(zusatz or {})})

    def vorschau_tage(self, *paare, aktion="abbestellen"):
        status, v = self.vorschau_mit_konten({"aktion": aktion, "tage": [{"kind": k, "datum": t.isoformat()} for k, t in paare]})
        self.assertEqual(status, HTTPStatus.OK, v)
        return {(k["kind"], t["datum"]): t for k in v["kinder"] for t in k["tage"]}


class OhneMenuewahl(DienstBasis):
    """Kern 1.2.0, Schalter MENUEWAHL = False (homebase, Entscheidung des Nutzers vom 20.12.2026): Ein Menü je Tag wird in Vorschau,
    bestätigter Bestellung und im Durchgang mit ungelesenen Tagen abgelehnt, ohne zu senden; ohne Menüangabe gilt das Standardmenü."""

    def setUp(self):
        super().setUp()
        self.dienst.MENUEWAHL = False
        self.abrufen()

    def test_menue_je_tag_wird_ohne_versand_abgelehnt(self):
        tage = [{"kind": "anna", "datum": MONTAG.isoformat(), "menue": "Allergikeressen"}]
        status, antwort = self.vorschau_mit_konten({"aktion": "bestellen", "tage": tage})
        self.assertEqual((status, antwort["fehler"]), (HTTPStatus.BAD_REQUEST, steuerung.OHNE_MENUEWAHL))
        bestaetigt = {"aktion": "bestellen", "tage": tage, "summe_cent": 420, "preise": [{"kind": "anna", "datum": MONTAG.isoformat(),
                      "preis_cent": 420}], "konto_stand": self.konten()}
        status, antwort = self.dienst.bestellen({"anfrage_id": "auftrag-menue-x1", "aktion": "bestellen", "tage": tage, "bestaetigt": bestaetigt})
        self.assertEqual((status, antwort["fehler"]), (HTTPStatus.BAD_REQUEST, steuerung.OHNE_MENUEWAHL))
        ungelesen = MONTAG + timedelta(weeks=3)
        status, antwort = self.dienst.bestellen({"anfrage_id": "auftrag-menue-x2", "aktion": "bestellen", "tage": [], "konten": self.konten(),
                                                 "lesen": [{"kind": "ben", "datum": ungelesen.isoformat(), "menue": "Allergikeressen"}]})
        self.assertEqual((status, antwort["fehler"]), (HTTPStatus.BAD_REQUEST, steuerung.OHNE_MENUEWAHL))
        self.assertEqual((self.anbieter.gesendet, self.anbieter.aufrufe), ([], []))

    def test_ohne_menuangabe_wird_das_standardmenue_bestellt(self):
        status, antwort = self.bestellen(("anna", MONTAG), ("ben", MONTAG))
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual({(g["kind"], g["datum"]) for g in antwort["gebucht"]}, {("anna", "2026-12-07"), ("ben", "2026-12-07")})
        self.assertEqual(self.anbieter.aufrufe[0]["menue"], {"anna": "Tagesessen Kita", "ben": "Tagesessen Kita"})
        self.assertIsNone(self.anbieter.aufrufe[0]["menue_je_tag"])


class Bestellen(DienstBasis):
    def test_auswahlgrenze_fuer_tage_und_zeitraum(self):
        kinder = ["anna", "ben", "caro", "dani"]
        with patch.object(self.dienst.speicher, "kinder", return_value=[{"id": k} for k in kinder]):
            for anzahl, n in [(200, 4), (201, 3)]:
                tage = anzahl // n
                zeitraum = {"kinder": kinder[:n], "wochentage": ["mo", "di", "mi", "do", "fr", "sa", "so"],
                            "von": MONTAG.isoformat(), "bis": (MONTAG + timedelta(days=tage - 1)).isoformat()}
                liste = {"tage": [{"kind": k, "datum": (MONTAG + timedelta(days=i)).isoformat()}
                                   for k in kinder[:n] for i in range(tage)]}
                for eingabe in (liste, zeitraum):
                    if anzahl == 200:
                        self.assertEqual(len(self.dienst.bestell_paare(eingabe)), 200)
                    else:
                        with self.assertRaises(ValueError):
                            self.dienst.bestell_paare(eingabe)

    def test_zwei_kinder_je_ein_tag_nur_diese_werden_bestellt(self):
        self.abrufen()
        status, antwort = self.bestellen(("anna", MONTAG), ("ben", DIENSTAG))
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual({(g["kind"], g["datum"]) for g in antwort["gebucht"]}, {("anna", "2026-12-07"), ("ben", "2026-12-08")})
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG), ("ben", DIENSTAG)})
        self.assertEqual(antwort["unklar"], [])

    def test_wiederholte_kennung_sendet_nie_ein_zweites_mal(self):
        self.abrufen()
        self.bestellen(("anna", MONTAG), kennung="auftrag-fest-1")
        gesendet = list(self.anbieter.gesendet)
        status, antwort = self.bestellen(("anna", MONTAG), kennung="auftrag-fest-1")
        self.assertEqual(status, HTTPStatus.OK)
        self.assertTrue(antwort["wiederholt"])
        self.assertEqual(self.anbieter.gesendet, gesendet)

    def test_abbestellen_nur_das_gewaehlte_kind(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", MONTAG)}
        self.abrufen()
        status, _ = self.bestellen(("anna", MONTAG), aktion="abbestellen")
        self.assertEqual(status, HTTPStatus.CREATED)
        self.assertEqual(self.anbieter.bestellt, {("ben", MONTAG)})

    def test_aenderung_seit_der_vorschau_sendet_nichts(self):
        self.abrufen()
        status, vorschau = self.vorschau_mit_konten({"aktion": "bestellen", "tage": [{"kind": "anna", "datum": "2026-12-07"}]})
        bestaetigt = {"aktion": "bestellen", "tage": [{"kind": "anna", "datum": "2026-12-07"}], "summe_cent": vorschau["summe_cent"],
                      "preise": [{"kind": "anna", "datum": "2026-12-07", "preis_cent": 999}], "konto_stand": vorschau["konto_stand"]}
        status, antwort = self.dienst.bestellen({"anfrage_id": "auftrag-preis-1", "aktion": "bestellen",
                                                 "tage": [{"kind": "anna", "datum": "2026-12-07"}], "bestaetigt": bestaetigt})
        self.assertEqual(status, HTTPStatus.CONFLICT)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_ohne_bestaetigte_vorschau_wird_nichts_gesendet(self):
        self.abrufen()
        status, _ = self.dienst.bestellen({"anfrage_id": "auftrag-ohne-1", "aktion": "bestellen",
                                           "tage": [{"kind": "anna", "datum": "2026-12-07"}]})
        self.assertEqual(status, HTTPStatus.BAD_REQUEST)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_geaenderte_seite_pausiert_bestellen_ohne_klick(self):
        self.abrufen()
        self.dienst.speicher.seitencheck_setzen("Seite geändert: Aktion Bestellen fehlt.", JETZT)
        status, antwort = self.bestellen(("anna", MONTAG))
        self.assertEqual(status, HTTPStatus.CONFLICT)
        self.assertIn("Seite geändert", antwort["fehler"])
        self.assertEqual(self.anbieter.gesendet, [])

    def test_automatik_ist_standardmaessig_aus_und_bestellt_nichts(self):
        self.abrufen()
        self.assertIsNone(self.dienst.automatik_pruefen())
        self.assertEqual(self.anbieter.gesendet, [])


class Zweite(DienstBasis):
    def test_bestellvorschau_bestaetigt_nie_ein_abbestellen(self):
        self.abrufen()
        tage = [{"kind": "anna", "datum": "2026-12-07"}]
        _, vorschau = self.vorschau_mit_konten({"aktion": "bestellen", "tage": tage})
        self.anbieter.bestellt = {("anna", MONTAG)}  # inzwischen bestellt, gleicher Preis
        self.abrufen()
        bestaetigt = {"aktion": "bestellen", "tage": tage, "summe_cent": vorschau["summe_cent"],
                      "preise": [{**t, "preis_cent": 380} for t in tage], "konto_stand": vorschau["konto_stand"]}
        status, _ = self.dienst.bestellen({"anfrage_id": "auftrag-alt-001", "aktion": "abbestellen", "tage": tage, "bestaetigt": bestaetigt})
        self.assertEqual(status, HTTPStatus.BAD_REQUEST)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG)})
        status, _ = self.dienst.bestellen({"anfrage_id": "auftrag-alt-002", "aktion": "bestellen", "tage": tage, "bestaetigt": bestaetigt})
        self.assertEqual(status, HTTPStatus.CONFLICT)  # Stand hat sich geändert: schon bestellt
        self.assertEqual(self.anbieter.gesendet, [])

    def test_fehlendes_playwright_macht_den_stand_unbekannt(self):
        self.abrufen()
        with patch.object(abruf, "playwright_pruefen", side_effect=abruf.AbrufFehler("Playwright fehlt.")):
            status, _ = self.dienst.abruf_starten(MONTAG.isoformat(), 1)
        self.assertEqual(status, HTTPStatus.CONFLICT)
        tage = self.dienst.uebersicht(MONTAG)["kinder"][0]["tage"]
        self.assertEqual(next(t["status"] for t in tage if t["datum"] == "2026-12-07"), "unbekannt")

    def test_wochentag_wird_unmittelbar_vor_dem_klick_erneut_geprueft(self):
        self.abrufen()

        def montag_abwaehlen(kind, tag):
            self.aendern({"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                        "benutzer": "anna-test", "wochentage": ["di", "mi", "do", "fr"]})

        self.anbieter.vor_hook = montag_abwaehlen
        status, antwort = self.bestellen(("anna", MONTAG))
        self.assertEqual(self.anbieter.bestellt, set())
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abbestellen_ohne_erkennbaren_preis_ist_bestaetigbar(self):
        from lunchloop.dienst import bestaetigte_preise
        eingabe = {"bestaetigt": {"preise": [{"kind": "anna", "datum": "2026-12-07", "preis_cent": None}]}}
        self.assertEqual(bestaetigte_preise(eingabe), {("anna", "2026-12-07"): None})
        self.assertIsNone(bestaetigte_preise({"bestaetigt": {"preise": [{"kind": "anna", "datum": "2026-12-07", "preis_cent": "3"}]}}))


class MenueJeKind(DienstBasis):
    def test_standardmenue_wird_gespeichert_geaendert_und_geprueft(self):
        eingabe = {"kind": "ben", "name": "Ben", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "ben-test"}
        status, antwort = self.aendern({**eingabe, "menue": "Glutenfreies Menü"})
        self.assertEqual(status, HTTPStatus.OK)
        ben = {k["id"]: k for k in antwort["kinder"]}["ben"]
        anna = {k["id"]: k for k in antwort["kinder"]}["anna"]
        self.assertEqual((ben["menue"], ben["menue_wirksam"], anna["menue"], anna["menue_wirksam"]), ("Glutenfreies Menü", "Glutenfreies Menü", None, "Tagesessen Kita"))
        status, antwort = self.aendern(eingabe)  # nicht angegeben: bleibt
        self.assertEqual({k["id"]: k["menue"] for k in antwort["kinder"]}["ben"], "Glutenfreies Menü")
        status, antwort = self.aendern({**eingabe, "menue": "<b>"})
        self.assertEqual(status, HTTPStatus.BAD_REQUEST)
        self.assertEqual({k["id"]: k["menue"] for k in self.dienst.kinder_json()}["ben"], "Glutenfreies Menü")
        status, antwort = self.aendern({**eingabe, "menue": ""})  # leer: wieder das Menü aus den Einstellungen
        self.assertEqual({k["id"]: k["menue"] for k in antwort["kinder"]}["ben"], None)

    def _ben_vegetarisch(self):
        self.aendern({"kind": "ben", "name": "Ben", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "ben-test", "menue": "Vegetarische Alternative"})

    def _abrufen_mit_menues(self, jetzt=JETZT, wochen=None):
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), jetzt, None, wochen or [mensamax.montag(date(2026, 12, 4)), MONTAG],
                               anbieter=self.dienst.speicher.anbieter_parameter())

    def test_abruf_und_bestellen_nutzen_je_kind_das_eigene_menue(self):
        self._ben_vegetarisch()
        self.anbieter.menue_je_kind = {"anna": "Tagesessen Kita", "ben": "Vegetarische Alternative"}  # MensaMax hat je Kind genau diese Zeile
        self._abrufen_mit_menues()
        self.assertEqual(self.anbieter.menue_gelesen, {"anna": "Tagesessen Kita", "ben": "Vegetarische Alternative"})
        status, antwort = self.bestellen(("anna", MONTAG), ("ben", MONTAG))
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(self.anbieter.menue_gesendet, {("anna", MONTAG): "Tagesessen Kita", ("ben", MONTAG): "Vegetarische Alternative"})
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG), ("ben", MONTAG)})
        status, _ = self.bestellen(("anna", MONTAG), ("ben", MONTAG), kennung="auftrag-0001")  # Wiederholung derselben Kennung
        self.assertEqual(len(self.anbieter.gesendet), 2)  # sendet nichts erneut
        self.assertEqual((mensamax.menue_von("Eins", "ben"), mensamax.menue_von({"anna": "X"}, "ben")), ("Eins", mensamax.MENUE))

    def test_fehlt_dem_kind_die_menuezeile_bleibt_der_stand_unbekannt_und_nichts_wird_gesendet(self):
        self._ben_vegetarisch()
        self.anbieter.menue_je_kind = {"anna": "Tagesessen Kita", "ben": "Tagesessen Kita"}  # Ben hat dort keine „Vegetarische Alternative“
        self._abrufen_mit_menues()
        uebersicht = {k["id"]: {t["datum"]: t["status"] for t in k["tage"]} for k in self.dienst.uebersicht(MONTAG)["kinder"]}
        self.assertEqual(uebersicht["anna"]["2026-12-07"], "nicht_bestellt")
        self.assertEqual(uebersicht["ben"]["2026-12-07"], "unbekannt")  # nie „nicht bestellt“
        self.bestellen(("anna", MONTAG), ("ben", MONTAG))
        self.assertEqual(self.anbieter.gesendet, [("anna", MONTAG, "bestellen")])  # für Ben wurde nichts gesendet
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG)})

    def test_automatik_bestellt_je_kind_aus_dem_eigenen_menue(self):
        self._ben_vegetarisch()
        self.anbieter.menue_je_kind = {"anna": "Tagesessen Kita", "ben": "Vegetarische Alternative"}
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})
        ziel = date(2026, 12, 14)
        self._abrufen_mit_menues(montag, [ziel])
        self.assertEqual(self.dienst.automatik_pruefen(), "fertig")
        self.assertEqual({k for k, _, _ in self.anbieter.gesendet}, {"anna", "ben"})
        self.assertEqual({k: m for (k, _), m in self.anbieter.menue_gesendet.items()}, {"anna": "Tagesessen Kita", "ben": "Vegetarische Alternative"})
        zahl = len(self.anbieter.gesendet)
        self.dienst.automatik_pruefen()
        self.assertEqual(len(self.anbieter.gesendet), zahl)  # Wiederholung sendet nichts erneut

    def test_automatik_sendet_nichts_fuer_ein_kind_dessen_menuezeile_fehlt(self):
        self._ben_vegetarisch()
        self.anbieter.menue_je_kind = {"anna": "Tagesessen Kita", "ben": "Tagesessen Kita"}
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})
        self._abrufen_mit_menues(montag, [date(2026, 12, 14)])
        self.dienst.automatik_pruefen()
        self.assertNotIn("ben", {k for k, _, _ in self.anbieter.gesendet})  # kein Kind wird aus dem falschen Menü bestellt

    def test_menuewechsel_eines_kindes_vor_dem_klick_sendet_nichts(self):
        self.abrufen()
        # Der Dienst lehnt diese Änderung während der Bestellung ab (Konto/Menü fest); geschrieben wird sie hier direkt im Speicher,
        # etwa von einer zweiten Instanz. Auch dann darf der Kern nicht aus dem neuen Menü klicken.
        self.anbieter.vor_hook = lambda kind, tag: self.dienst.speicher.kind_speichern(
            "anna", "Anna", MensaMaxKonto("anna", "Testprojekt", "KitaSonne", "anna-test"), menue="Allergikeressen")
        self.bestellen(("anna", MONTAG))
        self.assertEqual(self.anbieter.bestellt, set())
        self.assertEqual(self.anbieter.gesendet, [])


class MenueJeTag(DienstBasis):
    """Schritt 2: Menü je einzelnem Tag (Auswahl in der Wochenansicht, gilt nur für diesen Tag)."""

    def setUp(self):
        super().setUp()
        self.anbieter.zeilen = {"Vegetarische Alternative": ("Gemüsebratling", 360), "Allergikeressen": ("Seelachs", 420)}
        self.abrufen()

    def test_uebersicht_zeigt_die_angebote_und_das_bestellte_menue(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.anbieter.bestellt_menue = {("anna", MONTAG): "Allergikeressen"}
        self.abrufen()
        je_kind = {k["id"]: {t["datum"]: t for t in k["tage"]} for k in self.dienst.uebersicht(MONTAG)["kinder"]}
        anna = je_kind["anna"]["2026-12-07"]
        self.assertEqual(anna["bestellt_menue"], "Allergikeressen")
        self.assertEqual({a["menue"]: (a["gericht"], a["preis_cent"]) for a in anna["angebote"]},
                         {"Tagesessen Kita": ("Nudeln", 380), "Vegetarische Alternative": ("Gemüsebratling", 360), "Allergikeressen": ("Seelachs", 420)})
        self.assertIsNone(je_kind["ben"]["2026-12-07"]["bestellt_menue"])

    def test_woche_ohne_standardmenue_laesst_die_alternativen_waehlen_und_bestellen(self):
        # Review PR #17 (Codex): „Keine Ausgabe“ der Standardzeile gilt nur für diese Zeile, nicht für den ganzen Tag.
        self.anbieter.ohne_standard = {MONTAG + timedelta(days=i) for i in range(5)}
        self.abrufen()
        je_kind = {k["id"]: {t["datum"]: t for t in k["tage"]} for k in self.dienst.uebersicht(MONTAG)["kinder"]}
        anna = je_kind["anna"]["2026-12-07"]
        self.assertEqual(anna["status"], "kein_angebot")
        self.assertIsNone(anna["keine_ausgabe"])
        self.assertEqual({a["menue"] for a in anna["angebote"]}, {"Vegetarische Alternative", "Allergikeressen"})  # die Alternativen bleiben
        status, antwort = self.bestellen(("anna", MONTAG, "Allergikeressen"))
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(self.anbieter.menue_gesendet, {("anna", MONTAG): "Allergikeressen"})

    def test_bestellen_sendet_das_gewaehlte_menue_und_das_standardmenue_ohne_wahl(self):
        status, antwort = self.bestellen(("anna", MONTAG, "Vegetarische Alternative"), ("ben", MONTAG))
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(self.anbieter.menue_gesendet, {("anna", MONTAG): "Vegetarische Alternative", ("ben", MONTAG): "Tagesessen Kita"})
        self.assertEqual(self.anbieter.bestellt_menue[("anna", MONTAG)], "Vegetarische Alternative")
        self.assertEqual(antwort["summe_cent"], 360 + 380)
        self.assertEqual(antwort["unklar"], [])
        # Beim erneuten Lesen zeigt die Übersicht das bestellte Menü.
        je_kind = {k["id"]: {t["datum"]: t for t in k["tage"]} for k in self.dienst.uebersicht(MONTAG)["kinder"]}
        self.assertEqual((je_kind["anna"]["2026-12-07"]["status"], je_kind["anna"]["2026-12-07"]["bestellt_menue"]), ("bestellt", "Vegetarische Alternative"))

    def test_wiederholte_kennung_sendet_das_menue_nicht_ein_zweites_mal(self):
        self.bestellen(("anna", MONTAG, "Allergikeressen"), kennung="auftrag-menue-1")
        gesendet = list(self.anbieter.gesendet)
        status, antwort = self.bestellen(("anna", MONTAG, "Allergikeressen"), kennung="auftrag-menue-1")
        self.assertEqual(status, HTTPStatus.OK)
        self.assertTrue(antwort["wiederholt"])
        self.assertEqual(self.anbieter.gesendet, gesendet)

    def test_vorschau_zeigt_menue_gericht_und_preis_und_warnt_vor_nicht_angebotenem(self):
        status, vorschau = self.vorschau_mit_konten({"aktion": "bestellen", "tage": [
            {"kind": "anna", "datum": "2026-12-07", "menue": "Allergikeressen"},
            {"kind": "anna", "datum": "2026-12-08", "menue": "Glutenfreies Menü"},
            {"kind": "ben", "datum": "2026-12-07"}]})
        self.assertEqual(status, HTTPStatus.OK, vorschau)
        je = {(k["kind"], t["datum"]): t for k in vorschau["kinder"] for t in k["tage"]}
        anna = je[("anna", "2026-12-07")]
        self.assertEqual((anna["art"], anna["menue"], anna["gericht"], anna["preis_cent"]), ("bestellen", "Allergikeressen", "Seelachs", 420))
        self.assertEqual(je[("anna", "2026-12-08")]["art"], "pruefen")
        self.assertIn("Glutenfreies Menü", je[("anna", "2026-12-08")]["text"])
        self.assertNotIn("menue", je[("ben", "2026-12-07")])
        self.assertEqual(vorschau["summe_cent"], 420 + 380)

    def test_unbekannter_menuename_oder_zwei_menues_fuer_denselben_tag_werden_abgelehnt(self):
        for ungueltig in ("", "x" * 61, " Allergikeressen", 5):
            status, _ = self.vorschau_mit_konten({"aktion": "bestellen", "tage": [{"kind": "anna", "datum": "2026-12-07", "menue": ungueltig}]})
            self.assertEqual(status, HTTPStatus.BAD_REQUEST, ungueltig)
        tage = [{"kind": "anna", "datum": "2026-12-07", "menue": "Allergikeressen"}, {"kind": "anna", "datum": "2026-12-07", "menue": "Vegetarische Alternative"}]
        status, _ = self.vorschau_mit_konten({"aktion": "bestellen", "tage": tage})
        self.assertEqual(status, HTTPStatus.BAD_REQUEST)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_anderes_menue_als_bestaetigt_sendet_nichts(self):
        tage = [{"kind": "anna", "datum": "2026-12-07", "menue": "Allergikeressen"}]
        _, vorschau = self.vorschau_mit_konten({"aktion": "bestellen", "tage": tage})
        bestaetigt = {"aktion": "bestellen", "tage": [{"kind": "anna", "datum": "2026-12-07", "menue": "Vegetarische Alternative"}],
                      "summe_cent": vorschau["summe_cent"], "preise": [{"kind": "anna", "datum": "2026-12-07", "preis_cent": 420}],
                      "konto_stand": vorschau["konto_stand"]}
        status, _ = self.dienst.bestellen({"anfrage_id": "auftrag-menue-2", "aktion": "bestellen", "tage": tage, "bestaetigt": bestaetigt})
        self.assertIn(status, (HTTPStatus.BAD_REQUEST, HTTPStatus.CONFLICT))
        # Ohne „menue“ in der Bestätigung (Standardmenü bestätigt, anderes angefordert) ebenso.
        bestaetigt["tage"] = [{"kind": "anna", "datum": "2026-12-07"}]
        status, _ = self.dienst.bestellen({"anfrage_id": "auftrag-menue-3", "aktion": "bestellen", "tage": tage, "bestaetigt": bestaetigt})
        self.assertIn(status, (HTTPStatus.BAD_REQUEST, HTTPStatus.CONFLICT))
        self.assertEqual(self.anbieter.gesendet, [])

    def test_stand_hat_sich_seit_der_vorschau_geaendert_sendet_nichts(self):
        tage = [{"kind": "anna", "datum": "2026-12-07", "menue": "Vegetarische Alternative"}]
        _, vorschau = self.vorschau_mit_konten({"aktion": "bestellen", "tage": tage})
        bestaetigt = {"aktion": "bestellen", "tage": tage, "summe_cent": vorschau["summe_cent"],
                      "preise": [{"kind": "anna", "datum": "2026-12-07", "preis_cent": 360}], "konto_stand": vorschau["konto_stand"]}
        self.anbieter.bestellt, self.anbieter.bestellt_menue = {("anna", MONTAG)}, {("anna", MONTAG): "Allergikeressen"}  # inzwischen anderes Menü bestellt
        self.abrufen()
        status, _ = self.dienst.bestellen({"anfrage_id": "auftrag-menue-4", "aktion": "bestellen", "tage": tage, "bestaetigt": bestaetigt})
        self.assertEqual(status, HTTPStatus.CONFLICT)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abbestellen_storniert_das_bestellte_menue_und_nennt_es_in_der_vorschau(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", MONTAG)}
        self.anbieter.bestellt_menue = {("anna", MONTAG): "Allergikeressen"}
        self.abrufen()
        tage = self.vorschau_tage(("anna", MONTAG), ("ben", MONTAG))
        self.assertEqual(tage[("anna", "2026-12-07")]["menue"], "Allergikeressen")
        self.assertEqual(tage[("ben", "2026-12-07")]["menue"], "Tagesessen Kita")
        status, antwort = self.bestellen(("anna", MONTAG), aktion="abbestellen")
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(self.anbieter.menue_gesendet[("anna", MONTAG)], "Allergikeressen")
        self.assertEqual(self.anbieter.bestellt, {("ben", MONTAG)})

    def test_tag_ohne_standardmenue_bietet_die_anderen_menues_zur_wahl_an(self):
        self.anbieter.ohne_standard = {MONTAG}
        self.abrufen()
        je_kind = {k["id"]: {t["datum"]: t for t in k["tage"]} for k in self.dienst.uebersicht(MONTAG)["kinder"]}
        montag = je_kind["anna"]["2026-12-07"]
        self.assertEqual(montag["status"], "kein_angebot")
        self.assertEqual({a["menue"] for a in montag["angebote"]}, {"Vegetarische Alternative", "Allergikeressen"})
        # Ohne Wahl lässt sich der Tag nicht bestellen, mit Wahl eines angebotenen Menüs schon.
        tage = self.vorschau_tage(("anna", MONTAG), aktion="bestellen")
        self.assertEqual(tage[("anna", "2026-12-07")]["art"], "pruefen")
        status, antwort = self.bestellen(("anna", MONTAG, "Allergikeressen"))
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(self.anbieter.menue_gesendet, {("anna", MONTAG): "Allergikeressen"})
        self.assertEqual(antwort["summe_cent"], 420)

    def test_ein_anderes_bestelltes_menue_wird_nicht_ueberbestellt(self):
        self.anbieter.bestellt, self.anbieter.bestellt_menue = {("anna", MONTAG)}, {("anna", MONTAG): "Allergikeressen"}
        self.abrufen()
        tage = self.vorschau_tage(("anna", MONTAG), aktion="bestellen")
        self.assertEqual(tage[("anna", "2026-12-07")]["art"], "bestellt")  # schon bestellt, auch wenn ein anderes Menü
        self.assertEqual(self.anbieter.gesendet, [])


class Dritte(DienstBasis):
    def test_menuewechsel_vor_dem_klick_sendet_nichts(self):
        self.abrufen()
        # Der Dienst sperrt diese Änderung während der Bestellung (Review PR #37); geschrieben wird sie hier direkt im Speicher, etwa
        # von einer zweiten Instanz. Auch dann klickt der Kern nicht aus dem neuen Menü.
        self.anbieter.vor_hook = lambda kind, tag: menue_direkt(self.dienst, "Mittag Kita")
        self.bestellen(("anna", MONTAG))
        self.assertEqual(self.anbieter.bestellt, set())
        self.assertEqual(self.anbieter.gesendet, [])

    def test_wiederholung_nach_entfernen_des_kindes_liefert_das_gespeicherte_ergebnis(self):
        self.abrufen()
        tage = [{"kind": "anna", "datum": "2026-12-07"}]
        status, vorschau = self.vorschau_mit_konten({"aktion": "bestellen", "tage": tage})
        t = vorschau["kinder"][0]["tage"][0]
        eingabe = {"anfrage_id": "auftrag-entfernt-1", "aktion": "bestellen", "tage": tage,
                   "bestaetigt": {"aktion": "bestellen", "tage": tage, "summe_cent": vorschau["summe_cent"],
                                  "preise": [{"kind": "anna", "datum": t["datum"], "preis_cent": t["preis_cent"]}],
                                  "konto_stand": vorschau["konto_stand"]}}
        status, _ = self.dienst.bestellen(eingabe)
        self.assertEqual(status, HTTPStatus.CREATED)
        self.assertEqual(self.dienst.kind_entfernen("anna")[0], HTTPStatus.OK)
        gesendet = list(self.anbieter.gesendet)
        status, antwort = self.dienst.bestellen(eingabe)
        self.assertEqual(status, HTTPStatus.OK)
        self.assertTrue(antwort["wiederholt"])
        self.assertEqual(self.anbieter.gesendet, gesendet)
        eingabe["anfrage_id"] = "auftrag-entfernt-2"  # unbekannte Kennung: weiterhin eine Fehlermeldung
        self.assertEqual(self.dienst.bestellen(eingabe)[0], HTTPStatus.BAD_REQUEST)

    def test_fehlerhafte_preiseintraege_sind_eingabefehler_kein_serverfehler(self):
        self.abrufen()
        tage = [{"kind": "anna", "datum": "2026-12-07"}]
        _, vorschau = self.vorschau_mit_konten({"aktion": "bestellen", "tage": tage})
        for preise in ([None], [{"kind": ["anna"], "datum": "2026-12-07", "preis_cent": 380}],
                       [{"kind": "anna", "datum": 5, "preis_cent": 380}], ["x"]):
            eingabe = {"anfrage_id": "auftrag-preise-1", "aktion": "bestellen", "tage": tage,
                       "bestaetigt": {"aktion": "bestellen", "tage": tage, "summe_cent": vorschau["summe_cent"], "preise": preise,
                                      "konto_stand": vorschau["konto_stand"]}}
            self.assertEqual(self.dienst.bestellen(eingabe)[0], HTTPStatus.BAD_REQUEST, preise)
        self.assertEqual(self.anbieter.gesendet, [])


class Vierte(DienstBasis):
    def test_seitenpause_sperrt_auch_abbestellungen(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        self.dienst.speicher.seitencheck_setzen("Seite geändert: Aktion Bestellen fehlt.", JETZT)
        status, _ = self.bestellen(("anna", MONTAG), aktion="abbestellen")
        self.assertEqual(status, HTTPStatus.CONFLICT)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG)})

    def test_pause_waehrend_des_abbestellens_stoppt_vor_dem_klick(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        self.anbieter.vor_hook = lambda kind, tag: self.dienst.speicher.seitencheck_setzen("Seite geändert: x.", JETZT)
        self.bestellen(("anna", MONTAG), aktion="abbestellen")
        self.assertEqual(self.anbieter.gesendet, [])

    def test_nur_der_erste_gleichzeitige_versuch_fuehrt_aus(self):
        kennung = "auftrag-gleichzeitig-1"
        with self.dienst.auftrag_laufend(kennung, []) as erster, self.dienst.auftrag_laufend(kennung, []) as zweiter:
            self.assertIsNone(self.dienst._frueherer_auftrag(kennung, erster))
            status, antwort = self.dienst._frueherer_auftrag(kennung, zweiter)
            self.assertEqual((status, antwort["status"]), (HTTPStatus.ACCEPTED, "laeuft"))

    def test_menuewechsel_vor_dem_ersten_klick_der_automatik_setzt_neu_an(self):
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})
        ziel = date(2026, 12, 14)
        alt = self.dienst.anbieter.als_parameter()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), montag, None, [ziel])
        self.dienst.einstellungen_speichern({"menue": "Mittag Kita"})  # Menü B ist schon abgerufen
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), montag, None, [ziel])
        self.dienst.einstellungen_speichern({"menue": alt["menue"]})
        echt = buchen_modul.ausfuehren
        gewechselt = {"menue": "Mittag Kita"}

        def wechseln_und_ausfuehren(*args, **kwargs):
            menue_direkt(self.dienst, gewechselt["menue"])  # am gesperrten Dienst vorbei (siehe test_menuewechsel_vor_dem_klick_sendet_nichts)
            return echt(*args, **kwargs)

        with patch.object(buchen_modul, "ausfuehren", wechseln_und_ausfuehren):
            self.assertEqual(self.dienst.automatik_pruefen(), "spaeter")
        self.assertEqual(self.anbieter.gesendet, [])
        self.dienst.einstellungen_speichern({"menue": alt["menue"]})  # zurück auf das abgerufene Menü
        self.dienst._auto["naechster_versuch"] = None
        self.assertEqual(self.dienst.automatik_pruefen(), "fertig")
        self.assertTrue(self.anbieter.gesendet)


class Fuenfte(DienstBasis):
    def test_fehlgeschlagener_automatikabruf_entwertet_den_stand_der_zielwoche(self):
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})
        ziel = date(2026, 12, 14)
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), montag, None, [ziel])
        vorher = self.dienst.uebersicht(ziel)
        self.assertIn("nicht_bestellt", {t["status"] for k in vorher["kinder"] for t in k["tage"] if t["gewaehlt"]})
        with patch.object(abruf, "playwright_pruefen", side_effect=abruf.AbrufFehler("Playwright fehlt.")):
            self.assertEqual(self.dienst.automatik_pruefen(), "spaeter")
        nachher = self.dienst.uebersicht(ziel)
        for kind in nachher["kinder"]:
            self.assertNotIn("nicht_bestellt", {t["status"] for t in kind["tage"] if t["gewaehlt"]}, kind["id"])

    def test_beendeter_versuch_wird_nach_identitaet_abgemeldet(self):
        kennung = "auftrag-identitaet-1"
        with self.dienst.auftrag_laufend(kennung, []) as erster:
            with self.dienst.auftrag_laufend(kennung, []):
                pass  # ein identischer zweiter Versuch endet zuerst
            self.assertTrue(self.dienst.ist_erster_versuch(kennung, erster))
            self.assertTrue(self.dienst.auftrag_laeuft(kennung))
        self.assertFalse(self.dienst.auftrag_laeuft(kennung))

    def test_kontowechsel_loescht_das_alte_kennwort_nicht_mehr_benoetigt(self):
        status, _ = self.aendern({"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                                "benutzer": "anna-neu", "kennwort": "neues-kennwort"})
        self.assertEqual(status, HTTPStatus.OK)
        self.dienst.kind_entfernen("anna")
        self.dienst.kind_entfernen("ben")
        self.assertEqual(self.dienst.geheim().werte, {})

    def test_konto_und_menue_bleiben_waehrend_einer_bestellung_des_kindes_fest(self):
        # Aus homebase: Ein laufender Auftrag hält Konto und Standardmenü des Kindes bis zum Ende fest (sonst bricht er die übrigen
        # Tage mit „Konto geändert“ ab). Name und Wochentage bleiben änderbar, das andere Kind ebenso.
        anna = {"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "anna-test"}
        with self.dienst.auftrag_laufend("auftrag-konto-1", [("anna", MONTAG)]):
            status, antwort_ = self.aendern({**anna, "benutzer": "anna-neu", "kennwort": "neues-kennwort"})
            self.assertEqual(status, HTTPStatus.CONFLICT, antwort_)
            self.assertIn("Gerade läuft oder wartet eine Bestellung", antwort_["fehler"])
            self.assertEqual(self.aendern({**anna, "menue": "Vegetarische Alternative"})[0], HTTPStatus.CONFLICT)
            self.assertEqual(self.aendern({**anna, "name": "Anna S.", "wochentage": ["mo", "di"]})[0], HTTPStatus.OK)
            self.assertEqual(self.aendern({"kind": "ben", "name": "Ben", "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                           "benutzer": "ben-neu", "kennwort": "neues-kennwort"})[0], HTTPStatus.OK)
            self.assertEqual(self.dienst.geheim().lesen(MensaMaxKonto("anna", "Testprojekt", "KitaSonne", "anna-neu").geheimnis), None)
        self.assertEqual(self.aendern({**anna, "benutzer": "anna-neu", "kennwort": "neues-kennwort"})[0], HTTPStatus.OK)  # danach erlaubt

    def test_menuewechsel_eines_anderen_kindes_bricht_den_auftrag_nicht_ab(self):
        # Review PR #37 (P2): Bens Menü wird während Annas Auftrag geändert (erlaubt, Ben bestellt gerade nicht). Annas Klicks hängen
        # nur an Annas Menü und an der Adresse: beide Tage werden gebucht.
        self.abrufen()
        geaendert = []

        def ben_aendern(kind, tag):
            if not geaendert:
                geaendert.append(self.aendern({"kind": "ben", "name": "Ben", "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                               "benutzer": "ben-test", "menue": "Allergikeressen"})[0])

        self.anbieter.vor_hook = ben_aendern
        self.bestellen(("anna", MONTAG), ("anna", DIENSTAG))
        self.assertEqual(geaendert, [HTTPStatus.OK])
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG), ("anna", DIENSTAG)})

    def test_adresse_und_standardmenue_bleiben_waehrend_einer_bestellung_fest(self):
        # Review PR #37 (P2): Das Standardmenü der Einstellungen gilt für jedes Kind ohne eigenes Menü, die Adresse für alle.
        with self.dienst.auftrag_laufend("auftrag-einst-1", [("anna", MONTAG)]):
            status, antwort_ = self.dienst.einstellungen_speichern({"menue": "Vegetarische Alternative"})
            self.assertEqual(status, HTTPStatus.CONFLICT, antwort_)
            self.assertIn("Gerade läuft oder wartet eine Bestellung", antwort_["fehler"])
            self.assertEqual(self.dienst.einstellungen_speichern({"menue": self.dienst.anbieter.menue})[0], HTTPStatus.OK)  # unverändert
        self.assertEqual(self.dienst.einstellungen_speichern({"menue": "Vegetarische Alternative"})[0], HTTPStatus.OK)  # danach erlaubt

    def test_loeschfrist_laeuft_hoechstens_einmal_je_stunde_beim_klaeren(self):
        with patch.object(self.dienst.speicher, "aufraeumen", wraps=self.dienst.speicher.aufraeumen) as aufraeumen:
            self.dienst.buchungen_klaeren()
            self.dienst.buchungen_klaeren()
            self.assertEqual(aufraeumen.call_count, 1)
            self.dienst._aufgeraeumt -= timedelta(hours=1)
            self.dienst.buchungen_klaeren()
            self.assertEqual(aufraeumen.call_count, 2)


class Sechste(DienstBasis):
    def test_uebersicht_liest_offene_auftraege_vor_den_essensdaten(self):
        self.abrufen()
        laufend = self.dienst.auftrag_laufend("auftrag-rennen-1", [("anna", MONTAG)])
        laufend.__enter__()
        original = self.dienst.speicher.daten

        def daten_dann_auftrag_beendet():
            stand = original()  # alter Stand ...
            laufend.__exit__(None, None, None)  # ... und der Auftrag endet danach
            return stand

        with patch.object(self.dienst.speicher, "daten", daten_dann_auftrag_beendet):
            uebersicht = self.dienst.uebersicht(MONTAG)
        anna = next(k for k in uebersicht["kinder"] if k["id"] == "anna")
        self.assertEqual(next(t["status"] for t in anna["tage"] if t["datum"] == MONTAG.isoformat()), "unbekannt")


class Siebte(DienstBasis):
    def test_kind_zwischen_kontenabfrage_und_abruf_setzt_die_automatik_neu_an(self):
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})
        echt = abruf.mensamax_abrufen
        neu = {"kind": "carla", "name": "Carla", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "carla-test",
               "kennwort": "kennwort-carla"}

        def kind_anlegen_dann_abrufen(*args, **kwargs):
            self.dienst.kind_speichern(neu)  # direkt vor dem Abruf
            return echt(*args, **kwargs)

        with patch.object(abruf, "mensamax_abrufen", kind_anlegen_dann_abrufen):
            self.assertEqual(self.dienst.automatik_pruefen(), "spaeter")
        self.assertEqual(self.anbieter.gesendet, [])
        self.dienst._auto["naechster_versuch"] = None
        self.assertEqual(self.dienst.automatik_pruefen(), "fertig")
        self.assertEqual({k for k, _, _ in self.anbieter.gesendet}, {"anna", "ben", "carla"})


class Achte(DienstBasis):
    def test_vorschau_prueft_die_gemerkte_kontozuordnung(self):
        self.abrufen()
        gemerkt = self.konten()  # beim Ankreuzen aus der öffentlichen Übersicht gemerkt
        tage = [{"kind": "anna", "datum": "2026-12-07"}, {"kind": "ben", "datum": "2026-12-07"}]
        self.assertEqual(self.dienst.vorschau({"aktion": "bestellen", "tage": tage, "konten": gemerkt})[0], HTTPStatus.OK)
        self.aendern({"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                    "benutzer": "anna-neu", "kennwort": "neues-kennwort"})  # Konto in einem anderen Fenster gewechselt
        status, antwort = self.dienst.vorschau({"aktion": "bestellen", "tage": tage, "konten": gemerkt})
        self.assertEqual(status, HTTPStatus.CONFLICT)
        self.assertEqual(antwort["verworfen"], ["anna"])
        self.assertEqual(self.dienst.vorschau({"aktion": "bestellen", "tage": tage, "konten": {"anna": 5}})[0], HTTPStatus.BAD_REQUEST)
        self.assertEqual(self.dienst.vorschau({"aktion": "bestellen", "tage": tage})[0], HTTPStatus.BAD_REQUEST)  # ohne Zuordnung nie
        self.assertEqual(self.dienst.vorschau({"aktion": "bestellen", "tage": tage, "konten": {"ben": gemerkt["ben"]}})[0],
                         HTTPStatus.BAD_REQUEST)  # sie muss für jedes gewählte Kind da sein


class Neunte(DienstBasis):
    def test_ungeklaerte_manuelle_buchung_bleibt_auch_nach_kontowechsel_unklar(self):
        self.abrufen()
        self.anbieter.nach_senden_defekt = {("anna", MONTAG)}  # Nachlesen schlägt fehl: Ausgang unklar
        status, antwort = self.bestellen(("anna", MONTAG), kennung="auftrag-unklar-1")
        self.assertEqual([z["kind"] for z in antwort["unklar"]], ["anna"])
        self.aendern({"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                    "benutzer": "anna-neu", "kennwort": "neues-kennwort"})
        _, spaeter = self.dienst.auftrag_status("auftrag-unklar-1")
        self.assertEqual([z["kind"] for z in spaeter["ergebnis"]["unklar"]], ["anna"])
        self.assertEqual(spaeter["ergebnis"]["nicht_gebucht"], [])

    def test_automatikpraefix_ist_unabhaengig_von_der_schreibweise_reserviert(self):
        tage = [{"kind": "anna", "datum": "2026-12-07"}]
        eingabe = {"anfrage_id": "AUTO-2026-12-07", "aktion": "bestellen", "tage": tage, "bestaetigt": {}}
        self.assertEqual(self.dienst.bestellen(eingabe)[0], HTTPStatus.BAD_REQUEST)
        self.assertEqual(self.dienst.auftrag_status("Auto-2026-12-07")[0], HTTPStatus.BAD_REQUEST)
        self.dienst.speicher.bestellanfrage_speichern("AUTO-2026-12-07", {"gebucht": []}, JETZT)  # schon früher gespeichert
        self.dienst.speicher.bestellanfrage_speichern("auto-2026-12-07", {"gebucht": []}, JETZT)
        kennungen = [k for k, _, _ in self.dienst.speicher.bestellanfragen("auto-", 10)]
        self.assertEqual(kennungen, ["auto-2026-12-07"])


class Kinder(DienstBasis):
    def kind(self, **felder):
        eingabe = {"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "anna-test"}
        return self.aendern({**eingabe, **felder})

    def test_wochentage_bleiben_beim_aendern_ohne_angabe(self):
        self.kind(wochentage=["mo"])
        status, _ = self.kind(kennwort="neues-kennwort")
        self.assertEqual(status, HTTPStatus.OK)
        self.assertEqual(next(k for k in self.dienst.speicher.kinder() if k["id"] == "anna")["wochentage"], ["mo"])

    def test_leere_wochentage_werden_abgelehnt_nicht_ersetzt(self):
        self.kind(wochentage=["mo"])
        status, antwort = self.kind(wochentage=[])
        self.assertEqual(status, HTTPStatus.BAD_REQUEST)
        self.assertEqual(next(k for k in self.dienst.speicher.kinder() if k["id"] == "anna")["wochentage"], ["mo"])

    def test_abgelehnte_aenderung_laesst_das_kennwort_unberuehrt(self):
        geheimnis = next(k for k in self.dienst.speicher.mensamax_stand()[0] if k.kind == "anna").geheimnis
        status, _ = self.kind(name="", kennwort="ueberschrieben")
        self.assertEqual(status, HTTPStatus.BAD_REQUEST)
        self.assertEqual(self.dienst.geheim().lesen(geheimnis), "kennwort-anna")

    def test_anlegen_ueberschreibt_kein_vorhandenes_kind(self):
        status, _ = self.kind(neu=True, benutzer="anderer", kennwort="x")
        self.assertEqual(status, HTTPStatus.CONFLICT)
        self.assertEqual(next(k for k in self.dienst.kinder_json() if k["id"] == "anna")["benutzer"], "anna-test")

    def test_automatik_aenderungen_ueberschreiben_sich_nicht(self):
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450})
        self.dienst.automatik_speichern({"preis_max_cent": 400})
        self.dienst.automatik_speichern({"ein": False})
        self.dienst.automatik_speichern({"wochen_voraus": 3})
        a = self.dienst.automatik
        self.assertEqual((a.ein, a.preis_max_cent, a.wochen_voraus), (False, 400, 3))


class Staende(DienstBasis):
    def test_menuewechsel_waehrend_des_abrufs_speichert_nichts(self):
        alt = self.dienst.anbieter.als_parameter()
        self.dienst.einstellungen_speichern({"menue": "Mittag Kita"})
        meldungen = abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG], anbieter=alt)
        self.assertTrue(all("Stand unbekannt" in m for m in meldungen))
        self.assertEqual(self.anbieter.lesen_aufrufe, [])

    def test_fehlgeschlagener_abruf_macht_den_alten_stand_unbekannt(self):
        self.abrufen()
        vorher = self.dienst.uebersicht(MONTAG)
        self.assertIn("nicht_bestellt", {t["status"] for k in vorher["kinder"] for t in k["tage"]})
        with patch.object(self.dienst, "geheim", side_effect=RuntimeError("kaputt")):
            self.dienst.browser_sperre.acquire()
            self.dienst._abruf_lauf({"zustand": "laeuft"}, JETZT, [mensamax.montag(date(2026, 11, 30)), MONTAG], None, threading.Event(), 2)
        nachher = self.dienst.uebersicht(MONTAG)
        self.assertNotIn("nicht_bestellt", {t["status"] for k in nachher["kinder"] for t in k["tage"] if t["gewaehlt"]})


class Automatik(DienstBasis):
    def test_automatik_bestellt_am_montag_die_zielwoche_nur_bestellen_und_wiederholt_nichts(self):
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        status, _ = self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})
        self.assertEqual(status, HTTPStatus.OK)
        ziel = date(2026, 12, 14)
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), montag, None, [ziel])
        self.assertEqual(self.dienst.automatik_pruefen(), "fertig")
        self.assertTrue(self.anbieter.gesendet)
        self.assertTrue(all(aktion == "bestellen" for _, _, aktion in self.anbieter.gesendet))
        self.assertTrue(all(ziel <= tag < date(2026, 12, 19) for _, tag, _ in self.anbieter.gesendet))
        self.assertEqual({k for k, _, _ in self.anbieter.gesendet}, {"anna", "ben"})
        zahl = len(self.anbieter.gesendet)
        self.dienst.automatik_pruefen()
        self.assertEqual(len(self.anbieter.gesendet), zahl)  # zweiter Lauf sendet nichts erneut

    def test_automatik_laesst_ueber_die_app_abbestellte_tage_aus_bis_sie_wieder_bestellt_sind(self):
        self.dienst.jetzt_fest = JETZT.replace(day=7, hour=7)
        ziel = date(2026, 12, 14)
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), self.dienst.jetzt_fest, None, [ziel])
        beide = (("anna", ziel), ("ben", ziel))
        for paare, aktion in ((beide, "bestellen"), (beide, "abbestellen"), (beide[1:], "bestellen")):
            self.assertEqual(self.bestellen(*paare, aktion=aktion)[0], HTTPStatus.CREATED)
        von_hand = len(self.anbieter.gesendet)
        self.assertEqual(self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})[0], HTTPStatus.OK)
        self.assertEqual(self.dienst.automatik_pruefen(), "fertig")
        self.assertEqual({(k, t) for k, t, _ in self.anbieter.gesendet[von_hand:]},
                         {(k, ziel + timedelta(days=i)) for k in ("anna", "ben") for i in range(1, 5)})
        ergebnis = self.dienst.automatik_als_json()["ergebnisse"][0]
        gruende = {(u["kind"], u["datum"]): u["grund"] for u in ergebnis["uebersprungen"]}
        self.assertEqual((gruende[("anna", "2026-12-14")], gruende[("ben", "2026-12-14")]), ("in LunchLoop abbestellt", "schon bestellt"))
        self.assertEqual(self.bestellen(("anna", ziel))[0], HTTPStatus.CREATED)  # von Hand jederzeit wieder bestellbar
        self.assertIn(("anna", ziel), self.anbieter.bestellt)

    def test_nach_angenommenem_beenden_startet_weder_automatik_noch_bestellung(self):
        # Review PR #10 (P2): Prüfen und Annehmen in einem Schritt; danach beginnt nichts Neues mehr, beide Kinder unberührt
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), montag, None, [date(2026, 12, 14)])
        self.abrufen()
        self.assertIsNone(self.dienst.beenden_anfordern())
        self.assertIsNone(self.dienst.automatik_pruefen())
        self.assertIsNone(self.dienst.automatik_pruefen())  # wiederholt: weiterhin nichts
        status, antwort = self.bestellen(("anna", MONTAG), ("ben", DIENSTAG))
        self.assertEqual(status, HTTPStatus.CONFLICT)
        self.assertIn("beendet", antwort["fehler"])
        self.assertEqual(self.anbieter.gesendet, [])

    def test_beenden_wird_waehrend_einer_bestellung_abgelehnt_und_danach_angenommen(self):
        with self.dienst.auftrag_laufend("auftrag-laeuft", [("anna", MONTAG)]):
            self.assertIn("Bestellung", self.dienst.beenden_anfordern())
        self.assertIsNone(self.dienst.beenden_anfordern())

    def test_abgelehnte_bestellungen_der_automatik_werden_gezaehlt(self):
        # Review PR #6 (P2): „fertig“ mit Ablehnungen nennt in der Windows-Meldung die Zahl, nie Namen
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})
        ziel = date(2026, 12, 14)
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), montag, None, [ziel])
        self.anbieter.ablehnen = {("anna", ziel), ("ben", ziel + timedelta(days=1))}
        self.assertEqual(self.dienst.automatik_pruefen(), "fertig")
        self.assertEqual(self.dienst.automatik_offen(), 2)

    def test_nach_lesefehler_steht_kein_tag_zugleich_unklar_und_nicht_gebucht(self):
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})
        ziel = date(2026, 12, 14)
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), montag, None, [ziel])
        echt = buchen_modul.ausfuehren

        def lesefehler_vor_senden(*args, **kwargs):
            # Der Browser scheitert, bevor etwas gesendet wird: der Stand der Zielwoche wird unlesbar
            self.dienst._abruf_fehler_eintragen([mensamax.montag(ziel)], None, montag, "Browser nicht startbar.")
            self.anbieter.seitenfehler = "Browser nicht startbar."
            return echt(*args, **kwargs)

        with patch.object(buchen_modul, "ausfuehren", lesefehler_vor_senden):
            for _ in range(6):  # bis der letzte Versuch das Ergebnis abschließt
                self.dienst._auto["naechster_versuch"] = None
                self.dienst.automatik_pruefen()
        self.assertTrue(self.dienst.automatik_als_json()["ergebnisse"])
        for erg in self.dienst.automatik_als_json()["ergebnisse"]:
            unklar = {(z["kind"], z["datum"]) for z in erg["unklar"]}
            nicht = {(z["kind"], z["datum"]) for z in erg["nicht_gebucht"]}
            self.assertEqual(unklar & nicht, set())

    def test_ausgabe_nennt_einen_ungelesenen_tag_nach_dem_klaeren_nie_auch_als_nicht_gebucht(self):
        # Zustand nach „ergebnis_erneuern“: Bens ungelesener Montag steht in beiden Listen des gespeicherten Ergebnisses
        ben = {"kind": "ben", "name": "Ben", "datum": MONTAG.isoformat(), "titel": "Montag", "grund": "nicht gesendet"}
        anna = {"kind": "anna", "name": "Anna", "datum": MONTAG.isoformat(), "titel": "Montag", "grund": "MensaMax hat abgelehnt"}
        self.dienst.speicher.bestellanfrage_ersetzen("auto-2026-12-07", {"stand_unbekannt": [ben], "nicht_gebucht": [ben, anna], "gebucht": [],
                                                                         "lauf_fertig": True}, JETZT)
        ergebnis = self.dienst.automatik_als_json()["ergebnisse"][0]
        self.assertEqual([z["kind"] for z in ergebnis["unklar"]], ["ben"])
        self.assertEqual([z["kind"] for z in ergebnis["nicht_gebucht"]], ["anna"])

    def test_ausgabe_nennt_einen_schon_bestellten_tag_nur_einmal(self):
        anna = {"kind": "anna", "name": "Anna", "datum": MONTAG.isoformat(), "titel": "Montag", "grund": "nicht gesendet"}
        self.dienst.speicher.bestellanfrage_ersetzen("auto-2026-12-07", {"uebersprungen": [{**anna, "grund": "schon bestellt"}],
                                                                         "nicht_gebucht": [anna], "gebucht": [], "lauf_fertig": True}, JETZT)
        ergebnis = self.dienst.automatik_als_json()["ergebnisse"][0]
        self.assertEqual([z["kind"] for z in ergebnis["uebersprungen"]], ["anna"])
        self.assertEqual(ergebnis["nicht_gebucht"], [])

    def test_wartende_manuelle_bestellung_verdraengt_keinen_tag_aus_der_automatik(self):
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})
        ziel = date(2026, 12, 14)
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), montag, None, [ziel])
        with self.dienst.auftrag_laufend("auftrag-wartet-1", [("anna", ziel)]):  # meldet sich an, hält die Browsersperre noch nicht
            self.assertEqual(self.dienst.automatik_pruefen(), "fertig")
        self.assertIn(("anna", ziel), {(k, t) for k, t, _ in self.anbieter.gesendet})

    def test_automatik_mit_geaenderter_seite_klickt_nicht(self):
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), montag, None, [date(2026, 12, 14)])
        self.dienst.speicher.seitencheck_setzen("Seite geändert: Aktion Bestellen fehlt.", montag)
        self.assertEqual(self.dienst.automatik_pruefen(), "pause")
        self.assertEqual(self.anbieter.gesendet, [])

    def test_automatik_stoppt_bei_menuewechsel_nach_dem_abruf(self):
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})
        ziel = date(2026, 12, 14)
        echt = abruf.mensamax_abrufen

        def abrufen_und_menue_wechseln(*args, **kwargs):
            meldungen = echt(*args, **kwargs)
            self.dienst.einstellungen_speichern({"menue": "Mittag Kita"})
            return meldungen

        with patch.object(abruf, "mensamax_abrufen", abrufen_und_menue_wechseln):
            self.assertEqual(self.dienst.automatik_pruefen(), "spaeter")
        self.assertEqual(self.anbieter.gesendet, [])


class Zwoelfte(DienstBasis):
    def test_offener_auftrag_aus_vergangener_woche_blockiert_das_entfernen_nicht(self):
        alt = "2026-11-23"  # Woche vor der laufenden: MensaMax zeigt sie nicht mehr
        speicher = self.dienst.speicher
        self.assertIsNone(speicher.buchung_planen("auftrag-alt-01", "bestellen", [("anna", alt, 300)], JETZT, speicher.mensamax_kennzeichen()))
        speicher.buchung_senden("auftrag-alt-01", "anna", alt, JETZT)
        self.assertEqual(self.dienst.kind_entfernen("anna", {k["id"]: k["zuordnung"] for k in self.dienst.kinder_json()}["anna"])[0],
                         HTTPStatus.CONFLICT)
        self.dienst.buchungen_klaeren()
        (zeile,) = speicher.buchungen("auftrag-alt-01")
        self.assertEqual(zeile["zustand"], "nicht_gebucht")  # kein Erfolg behauptet
        self.assertIn("MensaMax", zeile["grund"])
        status, _ = self.dienst.kind_entfernen("anna", {k["id"]: k["zuordnung"] for k in self.dienst.kinder_json()}["anna"])
        self.assertEqual(status, HTTPStatus.OK)

    def test_offener_auftrag_der_laufenden_woche_bleibt_offen(self):
        speicher = self.dienst.speicher
        speicher.buchung_planen("auftrag-neu-01", "bestellen", [("anna", MONTAG.isoformat(), 300)], JETZT, speicher.mensamax_kennzeichen())
        speicher.buchung_senden("auftrag-neu-01", "anna", MONTAG.isoformat(), JETZT)
        buchen_modul.klaeren(speicher, speicher.daten(), lambda: set(), JETZT)
        self.assertEqual(speicher.buchungen("auftrag-neu-01")[0]["zustand"], "gesendet")

    def test_vorlaufaenderung_bei_leerer_automatikplanung_laesst_die_neue_zielwoche_offen(self):
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})
        ziel = date(2026, 12, 14)
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), montag, None, [ziel])
        echt = buchen_modul.planen

        def vorlauf_aendern_und_leer_planen(speicher, kennung, aktion, vorschau, auswahl, *rest):
            neu = automatik_modul.pruefen(self.dienst.automatik, {"wochen_voraus": 2})  # ein anderer Aufruf, gleich nach der Vorschau
            speicher.automatik_speichern(automatik_modul.als_json(neu))
            return echt(speicher, kennung, aktion, vorschau, [], *rest)

        with patch.object(buchen_modul, "planen", vorlauf_aendern_und_leer_planen):
            self.assertEqual(self.dienst.automatik_pruefen(), "fertig")
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertFalse(self.dienst.automatik_woche_gelaufen(montag))  # die Woche gilt nicht als erledigt
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), montag, None, [date(2026, 12, 21)])
        self.dienst._auto["naechster_versuch"] = None
        self.assertEqual(self.dienst.automatik_pruefen(), "fertig")
        self.assertTrue(self.anbieter.gesendet)  # die neue Zielwoche wurde bestellt

    def test_leerer_lauf_mit_geaendertem_vorlauf_haelt_seine_alte_zielwoche_wiederholbar(self):
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})
        ziel = date(2026, 12, 14)
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), montag, None, [ziel])
        echt = buchen_modul.planen

        def vorlauf_aendern_und_leer_planen(speicher, kennung, aktion, vorschau, auswahl, *rest):
            speicher.automatik_speichern(automatik_modul.als_json(automatik_modul.pruefen(self.dienst.automatik, {"wochen_voraus": 2})))
            return echt(speicher, kennung, aktion, vorschau, [], *rest)

        with patch.object(buchen_modul, "planen", vorlauf_aendern_und_leer_planen):
            self.dienst.automatik_pruefen()
        self.dienst.automatik_speichern({"wochen_voraus": 1})  # der Vorlauf ist wieder wie vorher: die alte Zielwoche ist wieder fällig
        self.assertIsNotNone(self.dienst.automatik_ziel(ziel))

    def test_geschlossener_auftrag_ohne_abruf_nach_dem_senden_laesst_den_tag_unbekannt(self):
        speicher = self.dienst.speicher
        self.dienst.einstellungen_speichern({"mensamax_max_alter_stunden": 168})
        alt = "2026-12-04"  # Freitag
        freitag = JETZT.replace(day=4, hour=7)
        self.dienst.jetzt_fest = freitag
        abruf.mensamax_abrufen(speicher, self.dienst.geheim(), freitag, None, [date(2026, 11, 30)])  # Stand vor dem Senden
        gesendet = freitag.replace(hour=12)
        speicher.buchung_planen("auftrag-vw-0001", "bestellen", [("anna", alt, 300)], gesendet, speicher.mensamax_kennzeichen())
        speicher.buchung_senden("auftrag-vw-0001", "anna", alt, gesendet)  # danach wird der Dienst beendet
        self.dienst.jetzt_fest = JETZT.replace(day=7, hour=8)  # Montag: die Woche ist vorbei, der Abruf ist jünger als 168 Stunden
        self.dienst.buchungen_klaeren()
        self.assertEqual(speicher.buchungen("auftrag-vw-0001")[0]["zustand"], "nicht_gebucht")
        anna = next(k for k in self.dienst.uebersicht(date(2026, 11, 30))["kinder"] if k["id"] == "anna")
        self.assertEqual(next(t for t in anna["tage"] if t["datum"] == alt)["status"], "unbekannt")
        zuordnung = {k["id"]: k["zuordnung"] for k in self.dienst.kinder_json()}["anna"]
        self.assertEqual(self.dienst.kind_entfernen("anna", zuordnung)[0], HTTPStatus.OK)


    def test_leerer_lauf_mit_erhoehter_preisgrenze_gilt_nicht_als_erledigt(self):
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 1, "wochen_voraus": 1})  # 0,01 €: die Vorschau schließt alles aus
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), montag, None, [date(2026, 12, 14)])
        echt = buchen_modul.planen

        def grenze_erhoehen_und_planen(speicher, *args):
            speicher.automatik_speichern(automatik_modul.als_json(automatik_modul.pruefen(self.dienst.automatik, {"preis_max_cent": 450})))
            return echt(speicher, *args)

        with patch.object(buchen_modul, "planen", grenze_erhoehen_und_planen):
            self.dienst.automatik_pruefen()
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertFalse(self.dienst.automatik_woche_gelaufen(montag))
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), montag, None, [date(2026, 12, 14)])
        self.dienst._auto["naechster_versuch"] = None
        self.dienst.automatik_pruefen()
        self.assertTrue(self.anbieter.gesendet)  # mit der erhöhten Grenze wird bestellt

    def test_gespeichertes_ergebnis_ohne_buchungszeilen_zeigt_ungelesene_tage_als_unklar(self):
        ergebnis = {"simulation": False, "aktion": "bestellen", "gebucht": [], "unklar": [], "summe_cent": 0,
                    "nicht_gebucht": [{"kind": "anna", "name": "Anna", "datum": MONTAG.isoformat(), "titel": "Mo", "grund": "x"}]}
        self.dienst.speicher.bestellanfrage_speichern("auftrag-roh-01", ergebnis, JETZT)  # ohne Abruf: der Tag ist ungelesen
        status, antwort = self.dienst.auftrag_status("auftrag-roh-01")
        self.assertEqual(status, HTTPStatus.OK)
        self.assertEqual(antwort["ergebnis"]["nicht_gebucht"], [])
        self.assertEqual([z["kind"] for z in antwort["ergebnis"]["unklar"]], ["anna"])

    def test_gelesener_nachweis_nach_dem_senden_gilt_auch_nach_dem_wochenwechsel(self):
        speicher = self.dienst.speicher
        freitag = JETZT.replace(day=4, hour=7)
        self.anbieter.bestellt = {("anna", date(2026, 12, 4))}  # MensaMax zeigt die Bestellung
        speicher.buchung_planen("auftrag-nw-0001", "bestellen", [("anna", "2026-12-04", 300)], freitag, speicher.mensamax_kennzeichen())
        speicher.buchung_senden("auftrag-nw-0001", "anna", "2026-12-04", freitag)
        abruf.mensamax_abrufen(speicher, self.dienst.geheim(), freitag.replace(hour=12), None, [date(2026, 11, 30)])  # Nachweis NACH dem Senden
        self.dienst.jetzt_fest = JETZT.replace(day=7, hour=8)  # Montag: Wochenwechsel
        self.dienst.buchungen_klaeren()
        self.assertEqual(speicher.buchungen("auftrag-nw-0001")[0]["zustand"], "bestaetigt")


    def test_klaeren_liest_tagesstand_und_quelle_aus_einer_transaktion(self):
        speicher = self.dienst.speicher
        menue_a = self.dienst.anbieter.als_parameter()["menue"]
        freitag = JETZT.replace(day=4, hour=7)
        speicher.buchung_planen("auftrag-mq-0001", "bestellen", [("anna", "2026-12-04", 300)], freitag, speicher.mensamax_kennzeichen())
        speicher.buchung_senden("auftrag-mq-0001", "anna", "2026-12-04", freitag)  # gesendet im Menü A
        self.dienst.einstellungen_speichern({"menue": "Mittag Kita"})  # jetzt Menü B: dort ist der Tag bestellt, in A nicht
        self.anbieter.bestellt = {("anna", date(2026, 12, 4))}
        abruf.mensamax_abrufen(speicher, self.dienst.geheim(), freitag.replace(hour=12), None, [date(2026, 11, 30)])
        self.dienst.jetzt_fest = freitag.replace(hour=13)
        echt, wechsler = speicher.daten, []

        def daten_lesen_dann_zurueckwechseln(*args, **kwargs):
            ergebnis = echt(*args, **kwargs)  # Stand aus Menü B ...
            if not wechsler:  # ... dann wechselt ein anderer Aufruf zurück auf Menü A
                wechsler.append(threading.Thread(target=self.dienst.einstellungen_speichern, args=({"menue": menue_a},)))
                wechsler[0].start()
                wechsler[0].join(0.5)  # bei einer Transaktion um alles bleibt der Wechsel gesperrt, bis das Klären fertig ist
            return ergebnis

        with patch.object(speicher, "daten", daten_lesen_dann_zurueckwechseln):
            self.dienst.buchungen_klaeren()
        wechsler[0].join(5)
        self.assertNotEqual(speicher.buchungen("auftrag-mq-0001")[0]["zustand"], "bestaetigt")  # Menü B sagt nichts über Menü A

    def test_leerer_lauf_mit_menuewechsel_gilt_nicht_als_erledigt(self):
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})
        ziel = date(2026, 12, 14)
        menue_a = self.dienst.anbieter.als_parameter()["menue"]
        self.anbieter.bestellt = {(k, ziel + timedelta(days=i)) for k in ("anna", "ben") for i in range(5)}  # im alten Menü ist alles bestellt
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), montag, None, [ziel])
        echt = buchen_modul.planen

        def menue_wechseln_und_planen(speicher, *args):
            menue_direkt(self.dienst, "Mittag Kita")  # am gesperrten Dienst vorbei
            return echt(speicher, *args)

        with patch.object(buchen_modul, "planen", menue_wechseln_und_planen):
            self.dienst.automatik_pruefen()
        self.assertFalse(self.dienst.automatik_woche_gelaufen(montag))
        self.assertIsNotNone(self.dienst.automatik_ziel(ziel))


    def _geschlossen_ohne_nachweis(self):
        """Eine am Freitag gesendete Bestellung, nur mit Abruf VOR dem Senden, wurde am Montag ohne Nachweis geschlossen."""
        speicher = self.dienst.speicher
        self.dienst.einstellungen_speichern({"mensamax_max_alter_stunden": 168})
        freitag = JETZT.replace(day=4, hour=7)
        self.dienst.jetzt_fest = freitag
        abruf.mensamax_abrufen(speicher, self.dienst.geheim(), freitag, None, [date(2026, 11, 30)])
        gesendet = freitag.replace(hour=12)
        speicher.buchung_planen("auftrag-nn-0001", "bestellen", [("anna", "2026-12-04", 300)], gesendet, speicher.mensamax_kennzeichen())
        speicher.buchung_senden("auftrag-nn-0001", "anna", "2026-12-04", gesendet)
        self.dienst.jetzt_fest = JETZT.replace(day=7, hour=8)
        self.dienst.buchungen_klaeren()
        self.assertEqual(speicher.buchungen("auftrag-nn-0001")[0]["zustand"], "nicht_gebucht")

    def test_vorschau_behandelt_tag_ohne_nachweis_wie_die_uebersicht_als_unbekannt(self):
        self._geschlossen_ohne_nachweis()
        self.dienst.jetzt_fest = JETZT.replace(day=4, hour=14)  # Vorschau für den Freitag selbst (noch nicht vorbei)
        for aktion in ("bestellen", "abbestellen"):
            status, v = self.dienst.vorschau({"aktion": aktion, "tage": [{"kind": "anna", "datum": "2026-12-04"}], "konten": self.konten()})
            self.assertEqual(status, HTTPStatus.OK, v)
            tag = v["kinder"][0]["tage"][0]
            self.assertNotIn(tag["art"], ("bestellen", "abbestellen"), (aktion, tag))  # nichts wird auf einen ungeklärten Stand hin gesendet
            self.assertNotIn("nichts bestellt", tag["text"].lower())

    def test_leerer_lauf_mit_neu_gewaehltem_wochentag_gilt_nicht_als_erledigt(self):
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})
        ziel = date(2026, 12, 14)
        self.anbieter.bestellt = {(k, ziel + timedelta(days=i)) for k in ("anna", "ben") for i in range(5)}  # alles schon bestellt: leere Planung
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), montag, None, [ziel])
        echt = buchen_modul.planen

        def wochentag_aendern_und_planen(speicher, *args):
            self.aendern({"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "anna-test",
                          "wochentage_an": ["sa"]})  # ein anderes Fenster wählt einen weiteren Wochentag
            return echt(speicher, *args)

        with patch.object(buchen_modul, "planen", wochentag_aendern_und_planen):
            self.dienst.automatik_pruefen()
        self.assertFalse(self.dienst.automatik_woche_gelaufen(montag))
        self.assertIsNotNone(self.dienst.automatik_ziel(ziel))


if __name__ == "__main__":
    unittest.main()


class Elfte(DienstBasis):
    def test_manuelle_bestellung_nennt_einen_ungelesenen_tag_als_unbekannt_nicht_als_nicht_gebucht(self):
        self.abrufen()
        self.anbieter.bestellt = {("anna", MONTAG)}  # inzwischen anderweitig bestellt
        self.anbieter.seitenfehler_kinder = {"anna"}  # die Wochenseite ist beim Ausführen nicht lesbar
        status, ergebnis = self.bestellen(("anna", MONTAG))
        self.assertEqual(status, HTTPStatus.CREATED)
        self.assertEqual(ergebnis["nicht_gebucht"], [])
        self.assertEqual([z["kind"] for z in ergebnis["unklar"]], ["anna"])
        spaeter = self.dienst.auftrag_status("auftrag-0001")[1]["ergebnis"]  # auch die spätere Auftragsabfrage
        self.assertEqual(spaeter["nicht_gebucht"], [])
        self.assertEqual([z["kind"] for z in spaeter["unklar"]], ["anna"])

    def test_scheitert_das_loeschen_des_kennworts_bleibt_das_kind_und_es_laesst_sich_wiederholen(self):
        with patch.object(self.dienst.geheim(), "loeschen", side_effect=geheim.GeheimFehler("Anmeldespeicher nicht änderbar.")):
            status, antwort = self.dienst.kind_entfernen("anna")
        self.assertEqual(status, HTTPStatus.CONFLICT)
        self.assertIn("nicht entfernt", antwort["fehler"])
        self.assertIn("anna", [k["id"] for k in self.dienst.kinder_json()])
        self.assertEqual(self.dienst.kind_entfernen("anna")[0], HTTPStatus.OK)
        self.assertEqual(self.dienst.geheim().werte.get("anna"), None)

    def test_bearbeiten_mit_veralteter_zuordnung_wird_abgelehnt_und_aendert_nichts(self):
        alt = {k["id"]: k for k in self.dienst.kinder_json()}["anna"]["zuordnung"]
        self.aendern({"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                    "benutzer": "anna-ersatz", "kennwort": "neu"})  # in einem anderen Fenster gewechselt
        status, _ = self.dienst.kind_speichern({"kind": "anna", "name": "Anna B.", "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                                "benutzer": "anna-test", "zuordnung": alt})
        self.assertEqual(status, HTTPStatus.CONFLICT)
        anna = {k["id"]: k for k in self.dienst.kinder_json()}["anna"]
        self.assertEqual((anna["name"], anna["benutzer"]), ("Anna", "anna-ersatz"))
        status, _ = self.dienst.kind_speichern({"kind": "anna", "name": "Anna B.", "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                                "benutzer": "anna-ersatz", "zuordnung": anna["zuordnung"]})
        self.assertEqual(status, HTTPStatus.OK)

    def test_farbe_und_foto_je_kind(self):
        konto = {"projekt": "Testprojekt", "einrichtung": "KitaSonne"}
        anna, ben = ({"kind": k, "name": k.title(), **konto, "benutzer": f"{k}-test"} for k in ("anna", "ben"))
        foto = "data:image/jpeg;base64,/9j/4P/Z"  # erfunden: nur Anfang und Ende eines JPEG
        zeichen = lambda: [(k["farbe"], k["foto"]) for k in self.dienst.uebersicht(MONTAG)["kinder"]]  # noqa: E731
        zuordnungen = [k["zuordnung"] for k in self.dienst.kinder_json()]
        self.assertEqual(zeichen(), [(None, None), (None, None)])
        self.assertEqual(self.aendern({**ben, "farbe": "pink", "foto": foto})[0], HTTPStatus.OK)
        self.assertEqual(zeichen(), [(None, None), ("pink", foto)])
        self.assertEqual(self.aendern({**ben, "name": "Ben B."})[0], HTTPStatus.OK)  # nicht angegeben: beides bleibt
        for falsch in ({"farbe": "lila"}, {"foto": "https://example.org/x.jpg"}, {"farbe": "rot", "foto": "x"}):
            with self.subTest(falsch=falsch):
                self.assertEqual(self.aendern({**ben, "name": "Falsch", **falsch})[0], HTTPStatus.BAD_REQUEST)
        self.assertEqual(zeichen(), [(None, None), ("pink", foto)])
        self.assertEqual([k["name"] for k in self.dienst.kinder_json()], ["Anna", "Ben B."])
        self.assertEqual(self.aendern({**ben, "farbe": None, "foto": None})[0], HTTPStatus.OK)
        self.assertEqual(self.aendern({**anna, "farbe": "blau"})[0], HTTPStatus.OK)
        self.assertEqual(zeichen(), [("blau", None), (None, None)])
        self.assertEqual([k["zuordnung"] for k in self.dienst.kinder_json()], zuordnungen)  # das Konto gilt als unverändert

    def test_bearbeiten_ohne_kennung_wird_abgelehnt(self):
        status, _ = self.dienst.kind_speichern({"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                                "benutzer": "anna-test"})
        self.assertEqual(status, HTTPStatus.BAD_REQUEST)

    def test_scheitert_das_loeschen_des_alten_kennworts_beim_kontowechsel_bleibt_alles_unveraendert(self):
        konto = {"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "anna-ersatz", "kennwort": "neu"}
        with patch.object(self.dienst.geheim(), "loeschen", side_effect=geheim.GeheimFehler("Anmeldespeicher nicht änderbar.")):
            status, antwort = self.aendern(konto)
        self.assertEqual(status, HTTPStatus.CONFLICT)
        self.assertEqual({k["id"]: k["benutzer"] for k in self.dienst.kinder_json()}["anna"], "anna-test")
        self.assertEqual(self.aendern(konto)[0], HTTPStatus.OK)  # die Wiederholung gelingt
        self.assertEqual(len(self.dienst.geheim().werte), 2)  # ein Eintrag je Kind, kein Rest des alten Kontos

    def test_manuelles_ergebnis_nennt_den_vor_der_vorschau_ungelesenen_tag_eines_kindes_als_unbekannt(self):
        self.abrufen()
        self.dienst._abruf_fehler_eintragen([mensamax.montag(MONTAG)], "ben", JETZT, "Browser nicht startbar.")  # Ben schon vor der Vorschau unlesbar
        eintrag = {"kind": "ben", "name": "Ben", "datum": MONTAG.isoformat(), "titel": "Montag", "grund": "Stand unbekannt"}
        ergebnis = self.dienst._einordnen("auftrag-ungelesen-1", {"gebucht": [], "nicht_gebucht": [eintrag], "unklar": []})
        self.assertEqual(ergebnis["nicht_gebucht"], [])
        self.assertEqual([z["kind"] for z in ergebnis["unklar"]], ["ben"])

    def test_ergebnis_fuehrt_jeden_kind_tag_nur_in_einer_liste(self):
        z = {"kind": "anna", "name": "Anna", "datum": MONTAG.isoformat(), "titel": "Montag", "grund": "x"}
        e = Dienst._eindeutig({"gebucht": [z], "unklar": [z], "nicht_gebucht": [z], "uebersprungen": [z], "stand_unbekannt": [z]})
        self.assertEqual((len(e["gebucht"]), e["unklar"], e["nicht_gebucht"], e["stand_unbekannt"]), (1, [], [], []))
        e = Dienst._eindeutig({"gebucht": [], "unklar": [z], "nicht_gebucht": [z], "uebersprungen": []})
        self.assertEqual((len(e["unklar"]), e["nicht_gebucht"]), (1, []))

    def test_scheitert_das_alte_kennwort_beim_kontowechsel_wird_der_neue_eintrag_zurueckgenommen(self):
        konto = {"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "anna-ersatz", "kennwort": "neu"}
        vorher = dict(self.dienst.geheim().werte)
        echt = self.dienst.geheim().loeschen

        def nur_alten_nicht_loeschen(name):
            if any(k.endswith(name) for k in vorher):  # nur die vorhandenen (alten) Einträge sind nicht löschbar
                raise geheim.GeheimFehler("nicht änderbar.")
            return echt(name)

        with patch.object(self.dienst.geheim(), "loeschen", side_effect=nur_alten_nicht_loeschen):
            self.assertEqual(self.aendern(konto)[0], HTTPStatus.CONFLICT)
        self.assertEqual(self.dienst.geheim().werte, vorher)  # weder ein halber Wechsel noch ein verwaister neuer Eintrag

    def test_veralteter_tagesstand_ist_in_der_manuellen_auskunft_stand_unbekannt(self):
        self.abrufen()
        self.dienst.jetzt_fest = JETZT + timedelta(days=8)  # beide Abrufe sind inzwischen älter als das eingestellte Höchstalter
        z = {"kind": "ben", "name": "Ben", "datum": MONTAG.isoformat(), "titel": "Montag", "grund": "nicht gesendet"}
        e = self.dienst._einordnen("auftrag-alt-0001", {"gebucht": [], "nicht_gebucht": [z], "unklar": []})
        self.assertEqual(e["nicht_gebucht"], [])
        self.assertEqual([x["kind"] for x in e["unklar"]], ["ben"])

    def test_lehnt_sqlite_den_kontowechsel_ab_bleibt_die_alte_anmeldung_nutzbar(self):
        konto = {"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "anna-ersatz", "kennwort": "neu"}
        vorher = dict(self.dienst.geheim().werte)
        with patch.object(self.dienst.speicher, "kind_speichern", side_effect=sqlite3.OperationalError("abgelehnt")):
            with self.assertRaises(sqlite3.OperationalError):
                self.aendern(konto)
        self.assertEqual(self.dienst.geheim().werte, vorher)
        self.assertEqual({k["id"]: k["kennwort_vorhanden"] for k in self.dienst.kinder_json()}["anna"], True)

    def test_lehnt_sqlite_das_loeschen_ab_bleibt_das_kennwort_erhalten(self):
        vorher = dict(self.dienst.geheim().werte)
        with patch.object(self.dienst.speicher, "kind_entfernen", side_effect=sqlite3.OperationalError("abgelehnt")):
            with self.assertRaises(sqlite3.OperationalError):
                self.dienst.kind_entfernen("anna")
        self.assertEqual(self.dienst.geheim().werte, vorher)

    def test_wochentage_aenderungen_werden_auf_den_aktuellen_stand_angewendet(self):
        basis = {"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "anna-test"}
        self.aendern({**basis, "wochentage": ["di", "mi", "do", "fr"]})  # Fenster B: Montag aus
        status, _ = self.aendern({**basis, "wochentage_aus": ["di"]})  # Fenster A (älterer Stand): Dienstag aus
        self.assertEqual(status, HTTPStatus.OK)
        self.assertEqual({k["id"]: k["wochentage"] for k in self.dienst.kinder_json()}["anna"], ["mi", "do", "fr"])  # Montag bleibt aus
        self.assertEqual(self.aendern({**basis, "wochentage_aus": ["mi", "do", "fr"]})[0], HTTPStatus.BAD_REQUEST)  # nie alle Tage weg

    def test_lehnt_sqlite_die_bearbeitung_desselben_kontos_ab_bleibt_das_bisherige_kennwort(self):
        konto = {"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "anna-test", "kennwort": "vertippt"}
        vorher = dict(self.dienst.geheim().werte)
        with patch.object(self.dienst.speicher, "kind_speichern", side_effect=sqlite3.OperationalError("gesperrt")):
            with self.assertRaises(sqlite3.OperationalError):
                self.aendern(konto)
        self.assertEqual(self.dienst.geheim().werte, vorher)

    def test_ungueltige_wochentagsaenderungen_werden_abgelehnt_nicht_ignoriert(self):
        basis = {"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "anna-test"}
        for feld in ("wochentage_aus", "wochentage_an"):
            self.assertEqual(self.aendern({**basis, feld: ["dienstag"]})[0], HTTPStatus.BAD_REQUEST, feld)
        self.assertEqual(self.aendern({**basis, "wochentage_aus": ["di", 5]})[0], HTTPStatus.BAD_REQUEST)
        self.assertEqual({k["id"]: k["wochentage"] for k in self.dienst.kinder_json()}["anna"], ["mo", "di", "mi", "do", "fr"])


class Dreizehnte(DienstBasis):
    def test_automatik_speichern_mit_veralteter_revision_wird_abgelehnt_auch_nach_ein_aus_ein(self):
        alt = self.dienst.automatik_als_json()["revision"]
        self.assertEqual(self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 2, "revision": alt})[0], HTTPStatus.OK)
        self.assertEqual(self.dienst.automatik_speichern({"ein": False, "revision": self.dienst.automatik_als_json()["revision"]})[0], HTTPStatus.OK)
        self.assertEqual(self.dienst.automatik_speichern({"ein": True, "revision": self.dienst.automatik_als_json()["revision"]})[0], HTTPStatus.OK)
        # Fenster A kennt nur den Stand von vorher: gleicher Inhalt wie jetzt, aber andere Revision
        status, antwort_ = self.dienst.automatik_speichern({"ein": False, "revision": alt})
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort_)
        self.assertTrue(self.dienst.automatik_als_json()["ein"])

    def test_automatik_speichern_ohne_revision_bleibt_moeglich(self):
        self.assertEqual(self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 2})[0], HTTPStatus.OK)

    def test_auftraege_liste_zeigt_manuelle_bestellung_und_ihr_ergebnis(self):
        self.abrufen()
        status, _ = self.bestellen(("anna", MONTAG), kennung="auftrag-liste-01")
        self.assertEqual(status, HTTPStatus.CREATED)
        liste = self.dienst.auftraege()
        self.assertEqual([a["id"] for a in liste], ["auftrag-liste-01"])
        self.assertEqual(liste[0]["status"], "fertig")
        self.assertIn("ergebnis", liste[0])


class Fristabfrage(DienstBasis):
    """Abbestellen nach Ablauf der Bestellfrist (aus homebase 56c8ef7..00299cb): MensaMax fragt nach, LunchLoop sagt „Nein“, außer
    nach „Trotzdem abbestellen“ für genau diesen Tag."""

    def setUp(self):
        super().setUp()
        self.zeit = JETZT

    def abrufen(self):
        """Wie die Oberfläche nach einem Ergebnis: eine Minute später frisch lesen (erst ein neuerer Abruf belegt einen gesendeten Tag)."""
        self.zeit += timedelta(minutes=1)
        self.dienst.jetzt_fest = self.zeit
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), self.zeit, None, [mensamax.montag(date(2026, 12, 4)), MONTAG])

    def test_trotzdem_abbestellen_nur_mit_freigabe_und_nur_beim_abbestellen(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", MONTAG)}
        self.anbieter.frist_meldung = {("anna", MONTAG)}
        self.abrufen()
        status, e = self.bestellen(("anna", MONTAG), aktion="abbestellen")
        self.assertEqual(status, HTTPStatus.CREATED, e)
        self.assertEqual(e["nicht_gebucht"][0]["grund"], mensamax.FRIST_NEIN)
        self.assertEqual((self.anbieter.trotz, self.anbieter.bestellt), ([[]], {("anna", MONTAG), ("ben", MONTAG)}))
        self.abrufen()  # wie die Oberfläche: nach dem Ergebnis frisch lesen
        for zusatz, aktion in (({"trotz_frist": "ja"}, "abbestellen"), ({"trotz_frist": True}, "abbestellen"),
                               ({"trotz_frist": ["2026-12-08"]}, "abbestellen"), ({"trotz_frist": ["2026-12-07"]}, "bestellen")):
            status, e = self.bestellen(("anna", MONTAG), aktion=aktion, zusatz=zusatz)
            self.assertEqual(status, HTTPStatus.BAD_REQUEST, (zusatz, aktion, e))
        self.assertEqual(self.anbieter.trotz, [[]])  # nichts gesendet
        status, e = self.bestellen(("anna", MONTAG), aktion="abbestellen", zusatz={"trotz_frist": ["2026-12-07"]})
        self.assertEqual(status, HTTPStatus.CREATED, e)
        self.assertEqual([g["kind"] for g in e["gebucht"]], ["anna"])
        self.assertEqual((self.anbieter.trotz[-1], self.anbieter.bestellt), ([MONTAG], {("ben", MONTAG)}))

    def test_nachfrage_von_mensamax_warnt_beim_naechsten_mal_nur_fuer_dieses_kind(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", MONTAG)}
        self.anbieter.frist_meldung = {("anna", MONTAG)}
        self.abrufen()
        tage = self.vorschau_tage(("anna", MONTAG), ("ben", MONTAG))
        self.assertEqual([t["bestellfrist_vorbei"] for t in tage.values()], [False, False])
        self.bestellen(("anna", MONTAG), aktion="abbestellen")
        self.abrufen()
        tage = self.vorschau_tage(("anna", MONTAG), ("ben", MONTAG))
        self.assertEqual({k: t["bestellfrist_vorbei"] for (k, _), t in tage.items()}, {"anna": True, "ben": False})

    def test_ja_ohne_wirkung_beendet_die_empfehlung(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.anbieter.frist_meldung = {("anna", MONTAG)}
        self.abrufen()
        self.bestellen(("anna", MONTAG), aktion="abbestellen")
        self.abrufen()
        self.assertTrue(self.vorschau_tage(("anna", MONTAG))[("anna", "2026-12-07")]["bestellfrist_vorbei"])
        self.anbieter.ablehnen = {("anna", MONTAG)}  # „Ja“ ohne Wirkung
        status, e = self.bestellen(("anna", MONTAG), aktion="abbestellen", zusatz={"trotz_frist": ["2026-12-07"]})
        self.assertEqual((status, [n["kind"] for n in e["nicht_gebucht"] + e["unklar"]]), (HTTPStatus.CREATED, ["anna"]))
        self.abrufen()
        self.assertFalse(self.vorschau_tage(("anna", MONTAG))[("anna", "2026-12-07")]["bestellfrist_vorbei"])

    def test_unlesbares_protokoll_bedeutet_nur_keine_zusaetzliche_warnung(self):
        with patch.object(self.dienst.speicher, "frist_gemeldet", side_effect=sqlite3.OperationalError("gesperrt")):
            self.assertEqual(self.dienst.frist_gemeldet(), frozenset())

    def test_uebersicht_meldet_je_tag_ob_die_hinterlegte_frist_vorbei_ist(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        ohne = self.dienst.uebersicht(MONTAG)["kinder"][0]["tage"][0]
        self.assertEqual((ohne["frist_bestellen_vorbei"], ohne["frist_abbestellen_vorbei"]), (False, False))  # ohne hinterlegte Frist prüft MensaMax
        status, e = self.dienst.einstellungen_speichern({"bestellen_tage_vorher": 4, "bestellen_bis": "06:00",
                                                         "abbestellen_tage_vorher": 1, "abbestellen_bis": "08:00"})
        self.assertEqual(status, HTTPStatus.OK, e)
        tage = {t["datum"]: t for t in self.dienst.uebersicht(MONTAG)["kinder"][0]["tage"]}
        # Jetzt Donnerstag 03.12. 07:00. Montag 07.12.: Bestellfrist Do 06:00 vorbei, Abbestellfrist Sa 08:00 nicht. Dienstag 08.12.: beide offen.
        self.assertEqual((tage["2026-12-07"]["frist_bestellen_vorbei"], tage["2026-12-07"]["frist_abbestellen_vorbei"]), (True, False))
        self.assertEqual((tage["2026-12-08"]["frist_bestellen_vorbei"], tage["2026-12-08"]["frist_abbestellen_vorbei"]), (False, False))

    def test_vorschau_kennzeichnet_abgelaufene_bestellfrist_beim_abbestellen(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("anna", DIENSTAG)}
        self.abrufen()
        status, e = self.dienst.einstellungen_speichern({"bestellen_tage_vorher": 4, "bestellen_bis": "06:00",
                                                         "abbestellen_tage_vorher": 0, "abbestellen_bis": "08:00"})
        self.assertEqual(status, HTTPStatus.OK, e)
        tage = self.vorschau_tage(("anna", MONTAG), ("anna", DIENSTAG))
        # Jetzt Donnerstag 07:00: Bestellfrist für Montag (Do 06:00) vorbei, für Dienstag (Fr 06:00) nicht
        self.assertEqual({d: (t["art"], t["bestellfrist_vorbei"]) for (_, d), t in tage.items()},
                         {"2026-12-07": ("abbestellen", True), "2026-12-08": ("abbestellen", False)})


class Vierzehnte(DienstBasis):
    def test_nach_dem_letzten_fehlgeschlagenen_versuch_heisst_das_ergebnis_aufgegeben(self):
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})
        ergebnisse = []
        with patch.object(abruf, "playwright_pruefen", side_effect=abruf.AbrufFehler("Playwright fehlt.")):
            for _ in range(automatik_modul.VERSUCHE + 1):
                self.dienst._auto["naechster_versuch"] = None
                ergebnis = self.dienst.automatik_pruefen()
                ergebnisse.append(ergebnis)
                if ergebnis != "spaeter":
                    break
        self.assertEqual(ergebnisse[-1], "aufgegeben")  # nie „fertig“: bestellt wurde nichts
        self.assertEqual(ergebnisse[:-1], ["spaeter"] * (len(ergebnisse) - 1))
        self.assertEqual(self.anbieter.gesendet, [])

    def test_bleibt_der_mensamax_stand_in_allen_versuchen_unbekannt_heisst_das_ergebnis_aufgegeben(self):
        montag = JETZT.replace(day=7, hour=7)
        self.dienst.jetzt_fest = montag
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 1})
        ergebnisse = []
        with patch.object(abruf, "mensamax_abrufen", return_value=["Anna: Stand unbekannt (MensaMax nicht lesbar)"]):
            for _ in range(automatik_modul.VERSUCHE + 1):
                self.dienst._auto["naechster_versuch"] = None
                ergebnis = self.dienst.automatik_pruefen()
                ergebnisse.append(ergebnis)
                if ergebnis != "spaeter":
                    break
        self.assertEqual(ergebnisse, ["spaeter"] * (automatik_modul.VERSUCHE - 1) + ["aufgegeben"])  # nie „fertig“ ohne gesendete Bestellung
        self.assertEqual(self.anbieter.gesendet, [])
