# Neu für LunchLoop (Paket 2): Bestellablauf im Dienst statt in der Oberfläche (lunchloop/bestellkern/ablauf.py).
"""Ungelesene Tage in einem Durchgang bestellen (je Woche lesen und gleich klicken), und die kombinierte Aktion (erst abbestellen, dann bestellen) laufen im Dienst.
Mensahaus wird simuliert, nie angesprochen. Erfundene Daten für zwei Kinder."""

import sqlite3
import threading
import time
import unittest
from contextlib import contextmanager
from datetime import date, timedelta
from http import HTTPStatus
from unittest.mock import patch

from lunchloop import dienst as dienst_modul
from lunchloop.bestellkern import ablauf, abruf, buchungen, seitencheck, warteschlange

from .test_dienst import JETZT, DienstBasis
from .kern import test_buchen as kern_buchen
from .kern.test_buchen import MONTAG, DIENSTAG

WOCHE3 = date(2026, 12, 14)  # beim Abruf der Tests nicht gelesen: „Stand unbekannt“
WOCHE3_DI = date(2026, 12, 15)


class LesenDannBestellen(DienstBasis):
    def bestaetigung(self, *paare):
        """Vorschau der sicheren Tage (wie die Oberfläche) und die passende Bestätigung."""
        tage = [{"kind": k, "datum": t.isoformat()} for k, t in paare]
        if not tage:
            return [], None
        status, v = self.vorschau_mit_konten({"aktion": "bestellen", "tage": tage})
        self.assertEqual(status, HTTPStatus.OK, v)
        gewaehlt = [(k["kind"], t) for k in v["kinder"] for t in k["tage"] if t["art"] == "bestellen"]
        return tage, {"aktion": "bestellen", "summe_cent": v["summe_cent"], "konto_stand": v["konto_stand"],
                      "tage": [{"kind": k, "datum": t["datum"], **({"menue": t["menue"]} if t.get("menue") else {})} for k, t in gewaehlt],
                      "preise": [{"kind": k, "datum": t["datum"], "preis_cent": t["preis_cent"]} for k, t in gewaehlt]}

    def lesen_bestellen(self, sicher=(), lesen=(), kennung="auftrag-lesen-1", bestaetigt="auto"):
        tage, b = self.bestaetigung(*sicher) if bestaetigt == "auto" else ([{"kind": k, "datum": t.isoformat()} for k, t in sicher], bestaetigt)
        eingabe = {"anfrage_id": kennung, "aktion": "bestellen", "lesen": [{"kind": k, "datum": t.isoformat()} for k, t in lesen],
                   "konten": self.konten()}
        if tage:
            eingabe.update(tage=tage, bestaetigt=b)
        return self.dienst.bestellen(eingabe)

    def test_ungelesene_tage_in_einem_durchgang_zwei_kinder(self):
        # Entscheidung des Nutzers vom 21.12.2026: je Woche lesen und gleich klicken, kein eigener Lesedurchgang davor.
        self.abrufen()
        vorher = len(self.anbieter.lesen_aufrufe)
        status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("anna", WOCHE3), ("ben", WOCHE3_DI)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(len(self.anbieter.lesen_aufrufe), vorher)  # nichts vorab gelesen
        self.assertEqual(len(self.anbieter.aufrufe), 1)
        self.assertTrue(self.anbieter.aufrufe[0]["preis_offen"])
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG), ("anna", WOCHE3), ("ben", WOCHE3_DI)})
        self.assertEqual({(g["kind"], g["datum"], g["preis_cent"]) for g in antwort["gebucht"]},
                         {("anna", "2026-12-07", 380), ("anna", "2026-12-14", 380), ("ben", "2026-12-15", 380)})
        self.assertFalse(any("grund" in g for g in antwort["gebucht"]))  # gleicher Preis: kein Hinweis
        self.assertEqual(antwort["ohne_preis"], 0)
        self.assertEqual(antwort["summe_cent"], 3 * 380)
        # Der gelesene Stand der Woche ist gespeichert: Die Übersicht kennt WOCHE3 jetzt.
        status_w3 = {k["id"]: {t["datum"]: t["status"] for t in k["tage"]} for k in self.dienst.uebersicht(WOCHE3)["kinder"]}
        self.assertEqual(status_w3["anna"]["2026-12-14"], "bestellt")

    def test_nur_ungelesene_tage_ohne_bestaetigung(self):
        status, antwort = self.lesen_bestellen(lesen=[("ben", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(self.anbieter.bestellt, {("ben", WOCHE3)})

    def test_schon_bestellter_tag_wird_uebersprungen_der_rest_bestellt(self):
        self.anbieter.bestellt = {("anna", WOCHE3)}
        status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3), ("ben", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual([(k, t) for k, t, _ in self.anbieter.gesendet], [("ben", WOCHE3)])
        self.assertIn(("anna", "2026-12-14", "schon bestellt"), {(u["kind"], u["datum"], u["grund"]) for u in antwort["uebersprungen"]})
        self.assertEqual(antwort["nicht_gebucht"], [])

    def test_alles_schon_bestellt_sendet_nichts(self):
        self.anbieter.bestellt = {("anna", WOCHE3)}
        status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(antwort["gebucht"], [])
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abweichender_preis_wird_bestellt_und_danach_gemeldet(self):
        # „Preisabweichungen etc. sind akzeptabel, weise nur danach darauf hin.“ Auch für einen schon bestätigten sicheren Tag.
        self.abrufen()
        tage, b = self.bestaetigung(("anna", MONTAG))
        self.anbieter.preise[MONTAG] = 410  # MensaMax zeigt beim Klick einen anderen Preis als die Vorschau
        self.anbieter.preise[WOCHE3_DI] = 395
        status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("ben", WOCHE3_DI)], bestaetigt=b)
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        gebucht = {(g["kind"], g["datum"]): g for g in antwort["gebucht"]}
        self.assertEqual(gebucht[("anna", "2026-12-07")]["preis_cent"], 410)
        self.assertEqual(gebucht[("anna", "2026-12-07")]["grund"], "Bestellt zu 4,10 € statt 3,80 € laut Vorschau.")
        self.assertEqual(gebucht[("ben", "2026-12-15")]["preis_cent"], 395)
        self.assertNotIn("grund", gebucht[("ben", "2026-12-15")])  # ungelesener Tag: kein Preis in der Vorschau, also keine Abweichung
        self.assertEqual(antwort["summe_cent"], 410 + 395)
        # Wiederholung derselben Kennung liefert dasselbe Ergebnis mit Hinweis, ohne neu zu senden.
        status, wieder = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("ben", WOCHE3_DI)], bestaetigt=b)
        self.assertTrue(wieder["wiederholt"])
        self.assertEqual({g["datum"]: g.get("grund") for g in wieder["gebucht"]}, {g["datum"]: g.get("grund") for g in antwort["gebucht"]})
        self.assertEqual(len(self.anbieter.gesendet), 2)

    def test_angenommener_preis_bleibt_nach_einem_ausfall_nach_dem_klick_erhalten(self):
        # Codex-Review PR #39: Der Preis, zu dem gesendet wurde, steht schon mit „gesendet“ im Protokoll. Fällt danach der Browser
        # aus, bestätigt die spätere Klärung den Tag mit diesem Preis und dem Hinweis, nie mit dem alten Preis der Vorschau.
        self.abrufen()
        tage, b = self.bestaetigung(("anna", MONTAG))
        self.anbieter.preise[MONTAG] = 410
        self.anbieter.preise[WOCHE3_DI] = None
        self.anbieter.absturz_nach_senden = True
        for kennung, sicher, lesen, bestaetigt in (("auftrag-absturz-1", [("anna", MONTAG)], [("ben", WOCHE3_DI)], b),
                                                    ("auftrag-absturz-2", [], [("ben", WOCHE3_DI)], "auto")):  # Ben im ersten Lauf nie gesendet
            status, antwort = self.lesen_bestellen(sicher=sicher, lesen=lesen, bestaetigt=bestaetigt, kennung=kennung)
            self.assertEqual(status, HTTPStatus.CREATED, antwort)
            self.assertEqual(antwort["gebucht"], [])  # der Browser fiel nach dem Klick aus
        zeilen = {(z["kind"], z["datum"]): z for k in ("auftrag-absturz-1", "auftrag-absturz-2") for z in self.dienst.speicher.buchungen(k)}
        self.assertEqual((zeilen[("anna", "2026-12-07")]["zustand"], zeilen[("anna", "2026-12-07")]["preis_cent"]), ("unklar", 410))
        self.assertEqual((zeilen[("ben", "2026-12-15")]["zustand"], zeilen[("ben", "2026-12-15")]["preis_cent"]), ("unklar", None))
        # MensaMax hat beide Bestellungen ausgeführt; ein späterer Abruf klärt sie.
        self.anbieter.absturz_nach_senden = False
        self.anbieter.bestellt |= {("anna", MONTAG), ("ben", WOCHE3_DI)}
        spaeter = JETZT + timedelta(minutes=5)
        self.dienst.jetzt_fest = spaeter
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), spaeter, None, [MONTAG, WOCHE3])
        self.dienst.buchungen_klaeren()
        anna = self.dienst.speicher.bestellanfrage_laden("auftrag-absturz-1")
        self.assertEqual([(g["kind"], g["datum"], g["preis_cent"], g["grund"]) for g in anna["gebucht"]],
                         [("anna", "2026-12-07", 410, "Bestellt zu 4,10 € statt 3,80 € laut Vorschau.")])
        self.assertEqual(anna["summe_cent"], 410)
        ben = self.dienst.speicher.bestellanfrage_laden("auftrag-absturz-2")
        self.assertEqual([(g["kind"], g["datum"], g["preis_cent"]) for g in ben["gebucht"]], [("ben", "2026-12-15", None)])
        self.assertIn("nicht erkennbar", ben["gebucht"][0]["grund"])
        self.assertEqual(ben["ohne_preis"], 1)

    def test_bericht_nach_app_abbruch_vor_dem_ersten_teilabschluss_ist_vollstaendig(self):
        # Review PR #39: Die Grundlage mit den ausgelassenen Tagen und dem Kennzeichen des Durchgangs ist schon bei der Planung gespeichert.
        # Anna hat am 14.12. noch eine andere offene Aktion (nichts gesendet); die App endet nach „gesendet“ bei Bens Klick.
        speicher = self.dienst.speicher
        self.assertIsNone(speicher.buchung_planen("andere-0001", "bestellen", [("anna", WOCHE3.isoformat(), 380)], JETZT,
                                                  speicher.mensamax_kennzeichen()))

        class AppBeendet(BaseException):
            pass

        def beenden(kind, tag):
            raise AppBeendet()

        self.anbieter.beim_klick = beenden
        with self.assertRaises(AppBeendet):
            self.lesen_bestellen(lesen=[("anna", WOCHE3), ("ben", WOCHE3_DI)], kennung="auftrag-app-ende")
        self.dienst._laufend.clear()  # die App ist beendet: kein Auftrag läuft mehr
        self.anbieter.beim_klick = None
        self.anbieter.bestellt.add(("ben", WOCHE3_DI))  # MensaMax hat Bens Klick ausgeführt
        spaeter = JETZT + timedelta(minutes=5)
        self.dienst.jetzt_fest = spaeter
        abruf.mensamax_abrufen(speicher, self.dienst.geheim(), spaeter, None, [WOCHE3])
        self.dienst.buchungen_klaeren()
        bericht = self.dienst.buchung_ergebnis("auftrag-app-ende")
        self.assertTrue(bericht["durchgang"])
        self.assertEqual([(g["kind"], g["datum"], g["preis_cent"]) for g in bericht["gebucht"]], [("ben", "2026-12-15", 380)])
        anna = [z for liste in ("nicht_gebucht", "unklar", "stand_unbekannt", "uebersprungen") for z in bericht.get(liste, [])
                if (z["kind"], z["datum"]) == ("anna", "2026-12-14")]
        self.assertEqual(len(anna), 1, bericht)
        self.assertIn("offen", anna[0]["grund"])

    def test_unbekannter_preis_wird_bestellt_und_gemeldet(self):
        self.anbieter.preise[WOCHE3] = None
        status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3), ("ben", WOCHE3_DI)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        gebucht = {(g["kind"], g["datum"]): g for g in antwort["gebucht"]}
        self.assertIsNone(gebucht[("anna", "2026-12-14")]["preis_cent"])
        self.assertIn("nicht erkennbar", gebucht[("anna", "2026-12-14")]["grund"])
        self.assertEqual(antwort["ohne_preis"], 1)

    def test_geaenderte_seite_stoppt_auch_das_andere_kind(self):
        # Entwicklungsrichtlinien: Unbekannte Seitenstruktur stoppt alle Klicks (mensamax.buchen: seitenstopp für alle weiteren Kinder).
        self.anbieter.seitenfehler_kinder = {"anna"}
        status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3), ("ben", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual((self.anbieter.gesendet, antwort["gebucht"]), ([], []))
        offen = antwort["nicht_gebucht"] + antwort["unklar"]
        self.assertEqual(sorted((z["kind"], z["datum"]) for z in offen), [("anna", "2026-12-14"), ("ben", "2026-12-14")])

    def test_anmeldefehler_bei_einem_kind_haelt_das_andere_nicht_auf(self):
        self.anbieter.anmeldefehler_kinder = {"anna"}
        status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3), ("ben", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual([(k, t) for k, t, _ in self.anbieter.gesendet], [("ben", WOCHE3)])
        self.assertEqual([(g["kind"], g["datum"]) for g in antwort["gebucht"]], [("ben", "2026-12-14")])
        self.assertIn(("anna", "2026-12-14"), {(z["kind"], z["datum"]) for z in antwort["nicht_gebucht"] + antwort["unklar"]})

    def test_ausfall_des_browsers_sendet_nichts_und_meldet_keinen_erfolg(self):
        self.dienst.buchen_fn = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("kaputt"))
        status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3), ("ben", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(antwort["gebucht"], [])
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(len(antwort["nicht_gebucht"]) + len(antwort["unklar"]), 2)

    def test_uebersprungene_tage_halten_spaetere_teile_nicht_auf(self):
        self.anbieter.bestellt = {("anna", WOCHE3)}
        with patch.object(buchungen, "BLOCKGROESSE", 1):
            status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3), ("ben", WOCHE3_DI)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(len(self.anbieter.aufrufe), 2)
        self.assertEqual([(k, t) for k, t, _ in self.anbieter.gesendet], [("ben", WOCHE3_DI)])

    def test_geaenderte_seite_stoppt_alle_spaeteren_teile_desselben_auftrags(self):
        # Review PR #39 (P1): Auch ohne gesendeten Tag hebt ein späterer Teil den Seitenstopp nie auf (dort ist die Seite vielleicht
        # wieder lesbar, die Pause würde aufgehoben). Drei Teile, nur der erste sieht die geänderte Seite: nichts wird gesendet.
        echt = self.anbieter

        def erster_teil_mit_geaenderter_seite(*args, **kwargs):
            echt.seitenfehler = seitencheck.meldung([seitencheck.MARKIERUNG]) if not echt.aufrufe else None
            return echt(*args, **kwargs)

        self.dienst.buchen_fn = erster_teil_mit_geaenderter_seite
        with patch.object(buchungen, "BLOCKGROESSE", 1):
            status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3), ("anna", WOCHE3_DI), ("ben", WOCHE3_DI)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual((len(echt.aufrufe), echt.gesendet, antwort["gebucht"]), (1, [], []))
        gruende = {(z["kind"], z["datum"]): z["grund"] for z in antwort["nicht_gebucht"] + antwort["unklar"]}
        self.assertEqual(set(gruende), {("anna", "2026-12-14"), ("anna", "2026-12-15"), ("ben", "2026-12-15")})
        self.assertIn("geänderte Seite", gruende[("ben", "2026-12-15")])

    def test_schon_bestellte_tage_halten_drei_teile_nicht_auf(self):
        self.anbieter.bestellt = {("anna", WOCHE3)}
        with patch.object(buchungen, "BLOCKGROESSE", 1):
            status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3), ("anna", WOCHE3_DI), ("ben", WOCHE3_DI)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(len(self.anbieter.aufrufe), 3)
        self.assertEqual(sorted((k, t) for k, t, _ in self.anbieter.gesendet), [("anna", WOCHE3_DI), ("ben", WOCHE3_DI)])

    def test_gesendeter_aber_nicht_bestaetigter_tag_stoppt_spaetere_teile(self):
        self.anbieter.ablehnen = {("anna", WOCHE3)}  # MensaMax zeigt nach dem Klick keine Änderung
        with patch.object(buchungen, "BLOCKGROESSE", 1):
            status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3), ("ben", WOCHE3_DI)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual([(k, t) for k, t, _ in self.anbieter.gesendet], [("anna", WOCHE3)])
        # Bens Woche wurde nie gelesen: „Stand unbekannt“ (unklar), mit dem Grund, nie „nicht bestellt“.
        self.assertIn("vorherige Teil", {z["kind"]: z["grund"] for liste in ("nicht_gebucht", "unklar") for z in antwort[liste]}["ben"])

    def test_offener_tag_haelt_die_uebrigen_nicht_auf(self):
        self.dienst.speicher.buchung_planen("auftrag-alt-0001", "bestellen", [("anna", WOCHE3.isoformat(), 380)], dienst_modul.regeln.lokal(
            self.dienst.jetzt()), self.dienst.speicher.mensamax_kennzeichen())
        status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3), ("ben", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual([(k, t) for k, t, _ in self.anbieter.gesendet], [("ben", WOCHE3)])
        alle = {(z["kind"], z["datum"]): z["grund"] for liste in ("nicht_gebucht", "unklar") for z in antwort[liste]}
        self.assertIn("noch eine Bestellung oder Abbestellung offen", alle[("anna", "2026-12-14")])

    def test_abbruch_vor_dem_ersten_klick_sendet_nichts(self):
        # Review PR #38 (Codex, Runde 1): abgebrochen, bevor der Browser startet.
        echt = abruf.playwright_pruefen

        def abbrechen_dann_pruefen():
            self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-lesen-1")[1], {"abgebrochen": True})
            return echt()

        with patch.object(abruf, "playwright_pruefen", abbrechen_dann_pruefen):
            status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3), ("ben", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(antwort["fehler"], ablauf.ABGEBROCHEN_NICHTS)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.anbieter.aufrufe, [])
        status, _ = self.lesen_bestellen(lesen=[("anna", WOCHE3)])  # dieselbe Kennung sendet nie
        self.assertEqual(status, HTTPStatus.CONFLICT)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abbruch_vor_dem_eintreffen_des_auftrags_verwirft_die_kennung(self):
        self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-lesen-1")[1], {"abgebrochen": True})
        status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3)])  # kommt später an
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.dienst.auftrag_status("auftrag-lesen-1")[1]["status"], "unbekannt")

    def test_paralleler_versuch_entfernt_den_abbruch_nicht(self):
        # Review PR #38 (Codex, Runde 2): Eine gleichzeitige Wiederholung derselben Kennung endet mit 202, während der erste läuft.
        echt = abruf.playwright_pruefen
        antworten = []

        def wiederholung_dann_abbruch():
            antworten.append(self.lesen_bestellen(lesen=[("anna", WOCHE3)]))  # derselbe Auftrag noch einmal (läuft schon)
            antworten.append(self.dienst.bestellung_abbrechen("auftrag-lesen-1")[1])
            return echt()

        with patch.object(abruf, "playwright_pruefen", wiederholung_dann_abbruch):
            status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3)])
        self.assertEqual(antworten[0][0], HTTPStatus.ACCEPTED)
        self.assertEqual(antworten[1], {"abgebrochen": True})
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.dienst._stopp, set())

    def test_abbruch_nach_dem_ersten_klick_stoppt_die_weiteren(self):
        def abbrechen(kind, tag):
            self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-lesen-1")[1], {"abgebrochen": True})

        self.anbieter.beim_klick = abbrechen
        status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3), ("ben", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(len(self.anbieter.gesendet), 1)
        self.assertTrue(antwort["abgebrochen"])
        self.assertEqual([z["grund"] for z in antwort["nicht_gebucht"]], [ablauf.ABGEBROCHEN_GRUND])
        self.assertEqual(self.dienst._stopp, set())

    def test_falsche_summe_der_bekannten_tage_sendet_nichts(self):
        # Review PR #38: Die bestätigte Summe der bekannten Tage muss zu ihren Einzelpreisen passen.
        self.abrufen()
        tage, b = self.bestaetigung(("anna", MONTAG))
        vorher = len(self.anbieter.lesen_aufrufe)
        status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("ben", WOCHE3)], bestaetigt={**b, "summe_cent": 0})
        self.assertEqual(status, HTTPStatus.BAD_REQUEST, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(len(self.anbieter.lesen_aufrufe), vorher)  # abgelehnt, bevor gelesen wird

    def test_fremde_preise_eines_ungelesenen_tages_zaehlen_nie_zur_summe(self):
        # Review PR #38 (Runde 2): ein zusätzlicher Preis für einen nicht bestätigten Tag gleicht keine falsche Summe aus.
        self.abrufen()
        tage, b = self.bestaetigung(("anna", MONTAG))
        manipuliert = {**b, "summe_cent": 0, "preise": b["preise"] + [{"kind": "ben", "datum": WOCHE3.isoformat(), "preis_cent": -b["summe_cent"]}]}
        status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("ben", WOCHE3)], bestaetigt=manipuliert)
        self.assertEqual(status, HTTPStatus.BAD_REQUEST, antwort)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abbruch_nach_dem_bestellen_aendert_nichts(self):
        status, _ = self.lesen_bestellen(lesen=[("anna", WOCHE3)])
        self.assertEqual(status, HTTPStatus.CREATED)
        self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-lesen-1")[1], {"abgebrochen": False})
        self.assertEqual(self.dienst.auftrag_status("auftrag-lesen-1")[1]["status"], "fertig")
        self.assertEqual(self.dienst.bestellung_abbrechen("x")[0], HTTPStatus.BAD_REQUEST)

    def test_geaendertes_konto_sendet_nichts(self):
        self.abrufen()
        konten = self.konten()
        status, antwort = self.dienst.bestellen({"anfrage_id": "auftrag-konto-1", "aktion": "bestellen",
                                                 "lesen": [{"kind": "anna", "datum": WOCHE3.isoformat()}],
                                                 "konten": {**konten, "anna": "anderes-konto"}})
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(antwort["verworfen"], ["anna"])
        self.assertEqual(self.anbieter.gesendet, [])
        # Abgelehnt heißt endgültig (Review PR #38, Runde 3): dieselbe Kennung mit passender Zuordnung sendet nie ohne neue Auswahl.
        status, antwort = self.dienst.bestellen({"anfrage_id": "auftrag-konto-1", "aktion": "bestellen",
                                                 "lesen": [{"kind": "anna", "datum": WOCHE3.isoformat()}], "konten": konten})
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_alte_kontobestaetigung_der_bekannten_tage_sendet_nichts(self):
        # Review PR #38 (Runde 4): aktuelle Einzelkennzeichen in „konten“ ersetzen nie die Kontozuordnung der bestätigten Vorschau.
        self.abrufen()
        tage, b = self.bestaetigung(("anna", MONTAG))
        status, antwort = self.aendern({"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                        "benutzer": "anna-neu", "kennwort": "neues-kennwort"})
        self.assertEqual(status, HTTPStatus.OK, antwort)
        self.abrufen()
        eingabe = {"anfrage_id": "auftrag-konto-alt", "aktion": "bestellen", "tage": tage, "bestaetigt": b,
                   "lesen": [{"kind": "ben", "datum": WOCHE3_DI.isoformat()}], "konten": self.konten()}
        status, antwort = self.dienst.bestellen(eingabe)
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        status, _ = self.dienst.bestellen(eingabe)  # auch eine Wiederholung sendet nie
        self.assertEqual(status, HTTPStatus.CONFLICT)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abgelehnt_wegen_seitenpause_bleibt_auch_nach_der_freigabe_gesperrt(self):
        # Review PR #38 (Runde 4): Pause, Freigabe, Wiederholung derselben Anfrage ergibt keine Klicks.
        self.abrufen()
        self.dienst.speicher.seitencheck_setzen("Seite geändert: Aktion Bestellen fehlt.", self.dienst.jetzt())
        status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("ben", WOCHE3)], kennung="auftrag-lesen-pause")
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.dienst.speicher.seitencheck_setzen(None, self.dienst.jetzt())
        self.assertIsNone(automatik_pause(self.dienst))
        status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("ben", WOCHE3)], kennung="auftrag-lesen-pause")
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_belegter_browser_verwirft_den_durchgang(self):
        # Review PR #38 (Runde 4), im Durchgang übernommen: „nichts gesendet“ ist endgültig, auch wenn der Browser belegt war.
        with patch.object(self.dienst, "browser_belegen", side_effect=dienst_modul.Belegt()):
            status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3)], kennung="auftrag-belegt-1")
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3)], kennung="auftrag-belegt-1")
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_ablehnung_im_durchgang_bleibt_endgueltig(self):
        # Review PR #38 (Runde 5), im Durchgang übernommen: Der Anmeldespeicher fällt aus; die Wiederholung (ohne Statusabfrage) sendet nie.
        self.abrufen()
        echt, aufrufe = self.dienst.geheim, []

        def geheim():
            aufrufe.append(1)
            if len(aufrufe) == 1:
                raise dienst_modul.geheim_modul.GeheimFehler("Anmeldespeicher nicht erreichbar.")
            return echt()

        with patch.object(self.dienst, "geheim", side_effect=geheim):
            status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("ben", WOCHE3)], kennung="auftrag-lesen-spaet")
            self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
            status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("ben", WOCHE3)], kennung="auftrag-lesen-spaet")
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abbruch_nach_dem_start_des_durchgangs_haelt_auch_nach_einem_speicherfehler(self):
        # Review PR #38 (Runde 9), im Durchgang übernommen: Der Durchgang läuft schon als Versuch, hat aber noch nicht geplant, als der
        # Abbruch kommt. Ein Datenbankfehler beim späteren Verwerfen darf die bestätigte Sperre nicht aufheben; die Wiederholung ohne
        # Statusabfrage bestellt nie.
        self.abrufen()
        echt_versuch, echt_verwerfen = self.dienst._durchgang_erster_versuch, self.dienst._verwerfen

        def erster_versuch(anfrage_id, *rest):
            self.assertEqual(self.dienst.bestellung_abbrechen(anfrage_id)[1], {"abgebrochen": True})
            return echt_versuch(anfrage_id, *rest)

        def verwerfen(kennung):
            raise sqlite3.OperationalError("database is locked")

        with patch.object(self.dienst, "_durchgang_erster_versuch", side_effect=erster_versuch), \
                patch.object(self.dienst, "_verwerfen", side_effect=verwerfen):
            try:
                self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("ben", WOCHE3)], kennung="auftrag-durchgang-abbruch")
            except sqlite3.OperationalError:
                pass
        status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("ben", WOCHE3)], kennung="auftrag-durchgang-abbruch")
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abbruch_vor_dem_planen_antwortet_mit_abbruch(self):
        # Review PR #38 (Runde 9): Der Abbruch hat die laufende Kennung schon verworfen; die Planung meldet den Abbruch, nicht „zu spät“.
        self.abrufen()
        echt = self.dienst._durchgang_erster_versuch

        def erster_versuch(anfrage_id, *rest):
            self.assertEqual(self.dienst.bestellung_abbrechen(anfrage_id)[1], {"abgebrochen": True})
            with self.dienst._laufend_sperre:
                self.dienst._stopp.add(anfrage_id)  # wie nach dem Abbruch
            with patch.object(self.dienst, "_gestoppt", side_effect=lambda k: False):  # erst die Planung soll es bemerken
                return echt(anfrage_id, *rest)

        with patch.object(self.dienst, "_durchgang_erster_versuch", side_effect=erster_versuch):
            status, antwort = self.lesen_bestellen(lesen=[("ben", WOCHE3)], kennung="auftrag-durchgang-plan")
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertTrue(antwort.get("abgebrochen"), antwort)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_wiederholte_kennung_sendet_nie_ein_zweites_mal(self):
        status, _ = self.lesen_bestellen(lesen=[("anna", WOCHE3)], kennung="auftrag-lesen-fest")
        self.assertEqual(status, HTTPStatus.CREATED)
        gesendet = list(self.anbieter.gesendet)
        status, antwort = self.lesen_bestellen(lesen=[("anna", WOCHE3)], kennung="auftrag-lesen-fest")
        self.assertEqual(status, HTTPStatus.OK, antwort)
        self.assertTrue(antwort["wiederholt"])
        self.assertEqual(self.anbieter.gesendet, gesendet)

    def test_gewaehltes_menue_eines_ungelesenen_tages_wird_gesendet(self):
        self.anbieter.zeilen = {"Vegetarische Alternative": ("Gemüsebratling", 360)}
        status, antwort = self.dienst.bestellen({
            "anfrage_id": "auftrag-menue-lesen", "aktion": "bestellen", "konten": self.konten(),
            "lesen": [{"kind": "anna", "datum": WOCHE3.isoformat(), "menue": "Vegetarische Alternative"},
                      {"kind": "ben", "datum": WOCHE3.isoformat()}]})
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(self.anbieter.menue_gesendet, {("anna", WOCHE3): "Vegetarische Alternative", ("ben", WOCHE3): "Tagesessen Kita"})

    def test_menue_eines_bekannten_tages_muss_zur_bestaetigung_passen(self):
        # Review PR #39 (P1): Ein bekannter Tag wird nur mit dem bestätigten Menü gesendet. Fehlt das Menü in der Auswahl oder weicht
        # es ab, wird nichts gesendet (auch kein ungelesener Tag).
        self.anbieter.zeilen = {"Vegetarische Alternative": ("Gemüsebratling", 360), "Allergikeressen": ("Seelachs", 420)}
        self.abrufen()
        status, v = self.vorschau_mit_konten({"aktion": "bestellen", "tage": [{"kind": "anna", "datum": MONTAG.isoformat(),
                                                                                "menue": "Vegetarische Alternative"}]})
        self.assertEqual(status, HTTPStatus.OK, v)
        tag = next(t for k in v["kinder"] for t in k["tage"] if t["art"] == "bestellen")
        self.assertEqual(tag["menue"], "Vegetarische Alternative")
        b = {"aktion": "bestellen", "summe_cent": v["summe_cent"], "konto_stand": v["konto_stand"],
             "tage": [{"kind": "anna", "datum": tag["datum"], "menue": tag["menue"]}],
             "preise": [{"kind": "anna", "datum": tag["datum"], "preis_cent": tag["preis_cent"]}]}
        for nummer, auswahl in enumerate(({"kind": "anna", "datum": MONTAG.isoformat()},
                                          {"kind": "anna", "datum": MONTAG.isoformat(), "menue": "Allergikeressen"})):
            with self.subTest(auswahl=auswahl):
                status, antwort = self.dienst.bestellen({"anfrage_id": f"auftrag-menue-{nummer}", "aktion": "bestellen", "tage": [auswahl],
                                                         "bestaetigt": b, "lesen": [{"kind": "ben", "datum": WOCHE3.isoformat()}],
                                                         "konten": self.konten()})
                self.assertEqual(status, HTTPStatus.BAD_REQUEST, antwort)
                self.assertIn("Bestätigung passt nicht", antwort["fehler"])
                self.assertEqual(self.anbieter.gesendet, [])
        # Ein bestätigtes Standardmenü ohne Angabe gegenüber einer gewählten anderen Zeile: ebenso abgelehnt.
        tage, ohne = self.bestaetigung(("anna", DIENSTAG))
        status, antwort = self.dienst.bestellen({"anfrage_id": "auftrag-menue-9", "aktion": "bestellen", "konten": self.konten(),
                                                 "tage": [{"kind": "anna", "datum": DIENSTAG.isoformat(), "menue": "Allergikeressen"}],
                                                 "bestaetigt": ohne, "lesen": [{"kind": "ben", "datum": WOCHE3.isoformat()}]})
        self.assertEqual(status, HTTPStatus.BAD_REQUEST, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        # Passend: das bestätigte Menü wird gesendet.
        status, antwort = self.dienst.bestellen({"anfrage_id": "auftrag-menue-ok", "aktion": "bestellen", "konten": self.konten(),
                                                 "tage": [{"kind": "anna", "datum": MONTAG.isoformat(), "menue": "Vegetarische Alternative"}],
                                                 "bestaetigt": b, "lesen": [{"kind": "ben", "datum": WOCHE3.isoformat()}]})
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(self.anbieter.menue_gesendet[("anna", MONTAG)], "Vegetarische Alternative")

    def test_einzelpreise_muessen_zu_den_bestaetigten_tagen_gehoeren(self):
        # Review PR #39: Ein Einzelpreis für einen anderen Kind-Tag (bei gleicher Summe) ließe Annas Montag als „ungelesen“ ohne
        # Preishinweis durch. Die Schlüssel der Preise müssen genau die bestätigten Tage sein, sonst wird nichts gesendet.
        self.abrufen()
        tage, b = self.bestaetigung(("anna", MONTAG))
        self.anbieter.preise[MONTAG] = 410
        for nummer, preise in enumerate(([{"kind": "ben", "datum": MONTAG.isoformat(), "preis_cent": 380}],
                                         b["preise"] + [{"kind": "ben", "datum": MONTAG.isoformat(), "preis_cent": 0}])):
            with self.subTest(preise=preise):
                status, antwort = self.lesen_bestellen(sicher=[("anna", MONTAG)], lesen=[("ben", WOCHE3_DI)],
                                                       bestaetigt={**b, "preise": preise}, kennung=f"auftrag-preis-{nummer}")
                self.assertEqual(status, HTTPStatus.BAD_REQUEST, antwort)
                self.assertEqual(self.anbieter.gesendet, [])

    def test_bekannter_tag_hinter_der_zwoelf_wochen_grenze_sendet_nichts(self):
        # Review PR #39: Die Grenze gilt für alle Kind-Tage des Durchgangs, auch für einen als bekannt übermittelten Tag.
        self.abrufen()
        _, b = self.bestaetigung(("anna", MONTAG))
        fern = "2027-03-15"
        status, antwort = self.dienst.bestellen({
            "anfrage_id": "auftrag-grenze-1", "aktion": "bestellen", "konten": self.konten(),
            "tage": [{"kind": "anna", "datum": fern}],
            "bestaetigt": {"aktion": "bestellen", "summe_cent": 380, "konto_stand": b["konto_stand"],
                           "tage": [{"kind": "anna", "datum": fern}], "preise": [{"kind": "anna", "datum": fern, "preis_cent": 380}]},
            "lesen": [{"kind": "ben", "datum": WOCHE3.isoformat()}]})
        self.assertEqual(status, HTTPStatus.BAD_REQUEST, antwort)
        self.assertIn("außerhalb der Wochen", antwort["fehler"])
        self.assertEqual((self.anbieter.gesendet, self.anbieter.aufrufe), ([], []))

    def test_ungueltige_angaben(self):
        konten = self.konten()
        faelle = [
            {"anfrage_id": "auftrag-x-0001", "aktion": "abbestellen", "lesen": [{"kind": "anna", "datum": "2026-12-14"}], "konten": konten},
            {"anfrage_id": "auftrag-x-0002", "aktion": "bestellen", "lesen": [{"kind": "zoe", "datum": "2026-12-14"}], "konten": konten},
            {"anfrage_id": "auftrag-x-0003", "aktion": "bestellen", "lesen": [{"kind": "anna", "datum": "2027-06-14"}], "konten": konten},
            {"anfrage_id": "auftrag-x-0004", "aktion": "bestellen", "lesen": [{"kind": "anna", "datum": "2026-12-14"}]},
            {"anfrage_id": "auftrag-x-0005", "aktion": "bestellen", "lesen": [{"kind": "anna", "datum": "2026-12-14"}], "konten": konten,
             "bestaetigt": {}},
            {"anfrage_id": "auftrag-x-0006", "aktion": "bestellen", "lesen": [{"kind": "anna", "datum": "2026-12-14"}], "konten": konten,
             "trotz_frist": []},
            {"anfrage_id": "auftrag-x-0007", "aktion": "bestellen", "lesen": "2026-12-14", "konten": konten},
        ]
        for eingabe in faelle:
            with self.subTest(eingabe["anfrage_id"]):
                status, _ = self.dienst.bestellen(eingabe)
                self.assertEqual(status, HTTPStatus.BAD_REQUEST)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.anbieter.lesen_aufrufe, [])

    def test_hoechstens_200_tage_zusammen(self):
        with self.assertRaises(ValueError):
            ablauf.lesen_eingabe({"lesen": [{"kind": "anna", "datum": "2026-12-14"}]}, ["anna"], "bestellen",
                                 [(f"k{i}", date(2026, 12, 7)) for i in range(200)])
        self.assertEqual(len(ablauf.lesen_eingabe({"lesen": [{"kind": "anna", "datum": "2026-12-14"}]}, ["anna"], "bestellen",
                                                  [(f"k{i}", date(2026, 12, 7)) for i in range(199)])), 1)


class DurchgangRegeln(unittest.TestCase):
    """Die reinen Regeln des Durchgangs: Plan ohne Stand aus MensaMax und Hinweis bei abweichendem Preis."""

    def test_plan_prueft_nur_regeln_ohne_mensamax_stand(self):
        from lunchloop.bestellkern import regeln, vorschau
        from .kern.test_buchen import JETZT
        daten = {"kinder": [{"id": "anna", "name": "Anna", "wochentage": ["mo", "di", "mi", "do", "fr"]},
                            {"id": "ben", "name": "Ben", "wochentage": ["mo"]}], "essen": {}}
        einst = regeln.Einstellungen()
        vergangen = JETZT.date() - timedelta(days=1)
        plan = vorschau.durchgang_vorschau(daten, [("anna", WOCHE3), ("ben", WOCHE3), ("ben", WOCHE3_DI), ("anna", vergangen),
                                                   ("anna", WOCHE3_DI)], JETZT, einst,
                                           preise={("anna", "2026-12-14"): 380}, offen={("anna", "2026-12-15")})
        arten = {(k["kind"], t["datum"]): (t["art"], t["preis_cent"]) for k in plan["kinder"] for t in k["tage"]}
        self.assertEqual(arten[("anna", "2026-12-14")], ("bestellen", 380))
        self.assertEqual(arten[("ben", "2026-12-14")], ("bestellen", None))  # ungelesen: kein Preis, trotzdem geplant
        self.assertEqual(arten[("ben", "2026-12-15")][0], "ausgelassen")  # kein gewählter Wochentag
        self.assertEqual(arten[("anna", vergangen.isoformat())][0], "pruefen")
        self.assertEqual(arten[("anna", "2026-12-15")][0], "pruefen")  # noch eine Aktion offen
        self.assertTrue(plan["durchgang"])

    def test_preis_hinweis(self):
        from lunchloop.bestellkern import buchungen as b
        self.assertIsNone(b.preis_hinweis(380, 380))
        self.assertIsNone(b.preis_hinweis(None, 395))  # ungelesener Tag
        self.assertEqual(b.preis_hinweis(380, 410), "Bestellt zu 4,10 € statt 3,80 € laut Vorschau.")
        self.assertIn("nicht erkennbar", b.preis_hinweis(380, None))
        self.assertIn("nicht erkennbar", b.preis_hinweis(None, None))

    def test_lesen_wochen(self):
        heute = date(2026, 12, 3)
        self.assertEqual(ablauf.lesen_wochen([("anna", date(2026, 12, 16)), ("ben", date(2026, 12, 14))], heute, 12), [date(2026, 12, 14)])
        with self.assertRaises(ValueError):
            ablauf.lesen_wochen([("anna", date(2026, 11, 27))], heute, 12)
        with self.assertRaises(ValueError):
            ablauf.lesen_wochen([("anna", date(2027, 3, 1))], heute, 12)

    def test_beides_weiter(self):
        self.assertTrue(ablauf.beides_weiter({"gebucht": [{"kind": "anna"}], "nicht_gebucht": [], "unklar": []}))
        for liste in ("nicht_gebucht", "unklar", "stand_unbekannt", "uebersprungen"):
            self.assertFalse(ablauf.beides_weiter({liste: [{"kind": "anna"}]}))


class Einreihen(DienstBasis):
    """Kern 1.16.0 (Wunsch des Nutzers vom 25.12.2026): Weitere Bestellungen warten, bis die vorige fertig ist, und werden dann neu geprüft."""

    def setUp(self):
        super().setUp()
        self.abrufen()
        self.weiter, self.begonnen = threading.Event(), threading.Event()
        self.antworten, self.faeden = {}, []
        self.addCleanup(self.aufraeumen)

        def buchen(*angaben, **weitere):  # der Browserlauf der ersten Bestellung hängt vor dem ersten Klick (ohne Schreibsperre)
            if not self.begonnen.is_set():
                self.begonnen.set()
                self.weiter.wait(20)
            return self.anbieter(*angaben, **weitere)
        self.dienst.buchen_fn = buchen

    def aufraeumen(self):
        self.weiter.set()
        for faden in self.faeden:
            faden.join(20)

    def starten(self, kennung, senden):
        """Schickt eine Bestellung ab wie eine Seite und merkt den Ausgang wie der Server."""
        def lauf():
            status, daten = senden()
            self.dienst.abschluss_merken(kennung, status, daten)
            self.antworten[kennung] = (status, daten)
        faden = threading.Thread(target=lauf)
        self.faeden.append(faden)
        faden.start()

    def eine(self, kennung, *paare, aktion="bestellen"):
        self.starten(kennung, lambda: self.bestellen(*paare, aktion=aktion, kennung=kennung))

    def bis(self, bedingung):
        ende = time.monotonic() + 15
        while not bedingung():
            self.assertLess(time.monotonic(), ende, self.dienst.bestellungen())
            time.sleep(0.01)

    def wartende(self):
        return [b["id"] for b in self.dienst.bestellungen()["laufend"] if b["wartet"]]

    def erste_und(self, *weitere):
        """Startet auftrag-eins (Anna, Montag) und reiht die weiteren nacheinander ein."""
        self.eine("auftrag-eins", ("anna", MONTAG))
        self.assertTrue(self.begonnen.wait(15))
        for nr, (kennung, *paare) in enumerate(weitere, 1):
            self.eine(kennung, *paare)
            self.bis(lambda: len(self.wartende()) == nr)

    def fertig(self):
        self.weiter.set()
        for faden in self.faeden:
            faden.join(20)
            self.assertFalse(faden.is_alive())

    def test_weitere_bestellungen_laufen_nacheinander_in_ihrer_reihenfolge(self):
        self.erste_und(("auftrag-zwei", ("ben", MONTAG)), ("auftrag-drei", ("anna", DIENSTAG), ("ben", DIENSTAG)))
        stand = self.dienst.bestellungen()["laufend"]
        self.assertEqual([(b["id"], b["wartet"], b["gesamt"], b["bearbeitet"]) for b in stand],
                         [("auftrag-eins", False, 1, 0), ("auftrag-zwei", True, 1, 0),
                          ("auftrag-drei", True, 2, 0)])
        self.assertEqual([k["vorgemerkt_cent"] for k in self.dienst.uebersicht(MONTAG)["kinder"]], [760, 760])
        self.assertFalse(any("angehalten" in b for b in stand))
        self.assertEqual(self.dienst.laufende_tage()[("ben", MONTAG.isoformat())], "bestellen")
        self.assertIsNotNone(self.dienst.beenden_anfordern())  # auch eine wartende Bestellung hält das Beenden auf
        self.assertEqual(self.dienst.auftrag_status("auftrag-zwei")[1], {"status": "laeuft"})  # Nachlesen verwirft sie nicht
        self.fertig()
        self.assertEqual([a[0] for a in self.antworten.values()], [HTTPStatus.CREATED] * 3)
        self.assertEqual([(k, t) for k, t, _ in self.anbieter.gesendet], [("anna", MONTAG), ("ben", MONTAG), ("anna", DIENSTAG), ("ben", DIENSTAG)])
        self.assertEqual({f["id"] for f in self.dienst.bestellungen()["fertig"]}, {"auftrag-eins", "auftrag-zwei", "auftrag-drei"})
        self.assertEqual(self.dienst.speicher.warteschlange_laden(), [])

    def test_wartende_bestellung_laesst_sich_einzeln_abbrechen(self):
        self.erste_und(("auftrag-zwei", ("ben", MONTAG)), ("auftrag-drei", ("ben", DIENSTAG)))
        self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-zwei"), (HTTPStatus.OK, {"abgebrochen": True}))
        self.bis(lambda: "auftrag-zwei" in self.antworten)  # sofort, nicht erst nach der ersten
        self.assertEqual(self.antworten["auftrag-zwei"], (HTTPStatus.CONFLICT, {"fehler": ablauf.ABGEBROCHEN_NICHTS, "abgebrochen": True}))
        self.assertEqual(self.wartende(), ["auftrag-drei"])
        self.fertig()
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG), ("ben", DIENSTAG)})
        self.assertEqual(self.bestellen(("ben", MONTAG), kennung="auftrag-zwei")[0], HTTPStatus.CONFLICT)  # verworfen, nie nachgeholt
        self.assertNotIn(("ben", MONTAG), self.anbieter.bestellt)

    def test_abbruch_der_ersten_laesst_die_naechste_starten(self):
        self.erste_und(("auftrag-zwei", ("ben", MONTAG)))
        self.dienst.bestellung_abbrechen("auftrag-eins")
        self.fertig()
        self.assertEqual(self.anbieter.bestellt, {("ben", MONTAG)})

    def test_waehrend_eines_klicks_der_vorigen_gilt_eine_neue_bestellung_schon_als_wartend(self):
        self.dienst.buchen_fn = self.anbieter  # hier hängt der Klick selbst, er hält die Schreibsperre
        self.anbieter.beim_klick = lambda kind, tag: (self.begonnen.set(), self.weiter.wait(20)) if kind == "anna" else None
        self.erste_und(("auftrag-zwei", ("ben", MONTAG)))
        self.fertig()
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG), ("ben", MONTAG)})

    def test_dieselben_tage_werden_vor_dem_start_neu_geprueft_und_nie_doppelt_bestellt(self):
        self.erste_und(("auftrag-zwei", ("anna", MONTAG), ("ben", MONTAG)))
        self.fertig()
        self.assertEqual(self.antworten["auftrag-zwei"][0], HTTPStatus.CONFLICT)
        self.assertIn("Stand hat sich seit der Vorschau geändert", self.antworten["auftrag-zwei"][1]["fehler"])
        self.assertEqual([(k, t) for k, t, _ in self.anbieter.gesendet], [("anna", MONTAG)])
        self.assertEqual([a["id"] for a in self.dienst.abschluesse()], ["auftrag-zwei"])  # der Grund erscheint als Hinweis

    def test_fehlende_bestaetigung_haelt_die_reihe_an_bis_jemand_fortsetzt(self):
        self.anbieter.nach_senden_defekt = {("anna", MONTAG)}
        self.erste_und(("auftrag-zwei", ("ben", MONTAG)), ("auftrag-drei", ("ben", DIENSTAG)))
        self.assertEqual(self.dienst.bestellung_fortsetzen("auftrag-zwei"), (HTTPStatus.OK, {"fortgesetzt": False}))  # nichts angehalten
        self.weiter.set()
        self.bis(lambda: "auftrag-eins" in self.antworten)
        stand = self.dienst.bestellungen()["laufend"]
        self.assertEqual([(b["id"], b.get("angehalten")) for b in stand], [("auftrag-zwei", warteschlange.ANGEHALTEN), ("auftrag-drei", None)])
        time.sleep(0.7)  # länger als zwei Prüfungen der Reihe: Es gibt kein Ereignis dafür, dass nichts geschieht
        self.assertEqual([(k, t) for k, t, _ in self.anbieter.gesendet], [("anna", MONTAG)])
        self.assertEqual(self.dienst.bestellung_fortsetzen("auftrag-fremd")[1], {"fortgesetzt": False})
        self.assertEqual(self.dienst.bestellung_fortsetzen("auftrag-zwei")[1], {"fortgesetzt": True})
        self.fertig()
        self.assertEqual({("ben", MONTAG), ("ben", DIENSTAG)} - self.anbieter.bestellt, set())
        self.assertEqual(self.dienst.bestellung_fortsetzen(None)[0], HTTPStatus.BAD_REQUEST)

    def test_angehaltene_reihe_endet_mit_ihrer_letzten_bestellung(self):
        self.anbieter.nach_senden_defekt = {("anna", MONTAG)}
        self.erste_und(("auftrag-zwei", ("ben", MONTAG)))
        self.weiter.set()
        self.bis(lambda: "auftrag-eins" in self.antworten)
        self.dienst.bestellung_abbrechen("auftrag-zwei")
        self.fertig()
        self.assertEqual(self.bestellen(("ben", DIENSTAG))[0], HTTPStatus.CREATED)  # eine neue Bestellung wartet nicht

    def test_kombinierte_aktion_wartet_als_ganzes_und_nichts_laeuft_dazwischen(self):
        self.anbieter.bestellt = {("ben", MONTAG)}
        self.abrufen()
        self.eine("auftrag-eins", ("anna", MONTAG))
        self.assertTrue(self.begonnen.wait(15))
        self.starten("auftrag-beides-1", lambda: Beides.beides_von(self, "auftrag-beides-1", ("ben", MONTAG), ("ben", DIENSTAG)))
        self.bis(lambda: self.wartende() == ["auftrag-beides-1"])
        self.assertEqual(self.dienst.laufende_tage()[("ben", MONTAG.isoformat())], "abbestellen")
        self.eine("auftrag-drei", ("anna", DIENSTAG))
        self.bis(lambda: len(self.wartende()) == 2)
        self.fertig()
        self.assertEqual(self.anbieter.gesendet, [("anna", MONTAG, "bestellen"), ("ben", MONTAG, "abbestellen"), ("ben", DIENSTAG, "bestellen"),
                                                  ("anna", DIENSTAG, "bestellen")])

    def test_wartende_kombinierte_aktion_abbrechen_sendet_keinen_teil(self):
        self.anbieter.bestellt = {("ben", MONTAG)}
        self.abrufen()
        self.eine("auftrag-eins", ("anna", MONTAG))
        self.assertTrue(self.begonnen.wait(15))
        self.starten("auftrag-beides-1", lambda: Beides.beides_von(self, "auftrag-beides-1", ("ben", MONTAG), ("ben", DIENSTAG)))
        self.bis(lambda: self.wartende() == ["auftrag-beides-1"])
        self.dienst.bestellung_abbrechen("auftrag-beides-1")
        self.bis(lambda: "auftrag-beides-1" in self.antworten)
        self.assertEqual(self.antworten["auftrag-beides-1"], (HTTPStatus.CONFLICT, {"fehler": ablauf.ABGEBROCHEN_NICHTS, "abgebrochen": True}))
        self.fertig()
        self.assertEqual(self.anbieter.gesendet, [("anna", MONTAG, "bestellen")])

    def test_ungelesene_tage_warten_auch_und_ein_abruf_dazwischen_wird_abgewartet(self):
        self.erste_und()
        eingabe = {"anfrage_id": "auftrag-lesen-1", "aktion": "bestellen", "lesen": [{"kind": "ben", "datum": WOCHE3.isoformat()}], "konten": self.konten()}
        self.starten("auftrag-lesen-1", lambda: self.dienst.bestellen(eingabe))
        self.bis(lambda: self.wartende() == ["auftrag-lesen-1"])
        echt, versuche = self.dienst.browser_belegen, []

        def belegen():  # nach der ersten Bestellung ist kurz ein Abruf schneller
            versuche.append(1)
            if len(versuche) == 1:
                raise dienst_modul.Belegt()
            return echt()
        with patch.object(self.dienst, "browser_belegen", belegen):
            self.fertig()
        self.assertEqual(len(versuche), 2)
        self.assertEqual(self.antworten["auftrag-lesen-1"][0], HTTPStatus.CREATED)
        self.assertIn(("ben", WOCHE3), self.anbieter.bestellt)

    def test_wartet_auf_eine_laufende_automatische_bestellung(self):
        with self.dienst.auftrag_laufend("auto-2026-12-07", [("anna", DIENSTAG)]):
            self.eine("auftrag-eins", ("ben", MONTAG))
            self.bis(lambda: self.wartende() == ["auftrag-eins"])
            self.assertEqual(self.anbieter.gesendet, [])
        self.fertig()
        self.assertIn(("ben", MONTAG), self.anbieter.bestellt)

    def test_volle_reihe_lehnt_ab_ohne_zu_senden(self):
        tage = [MONTAG + timedelta(days=i) for i in range(1, 3)] + [MONTAG]
        self.erste_und(*[(f"auftrag-w{nr}", ("ben", tag)) for nr, tag in enumerate(tage)])
        self.assertEqual(self.bestellen(("anna", DIENSTAG), kennung="auftrag-voll"), (HTTPStatus.CONFLICT, {"fehler": warteschlange.VOLL}))
        self.fertig()
        self.assertNotIn(("anna", DIENSTAG), self.anbieter.bestellt)

    def test_nach_einem_neustart_wird_nichts_nachgeholt_und_der_grund_genannt(self):
        speicher = self.dienst.speicher
        self.weiter.set()
        self.assertEqual(self.bestellen(("anna", MONTAG), kennung="auftrag-eins")[0], HTTPStatus.CREATED)
        speicher.warteschlange_setzen([["auftrag-eins"], ["auftrag-zwei"], ["auftrag-b", "auftrag-b-ab", "auftrag-b-be"]])  # so endete der Prozess
        self.dienst.wartende_abschliessen()
        offen = self.dienst.abschluesse()
        self.assertEqual([a["id"] for a in offen], ["auftrag-zwei", "auftrag-b"])  # die erste hatte schon gesendet: das klärt das Protokoll
        self.assertIn("neu gestartet", offen[0]["text"])
        for kennung in ("auftrag-zwei", "auftrag-b-be"):
            self.assertTrue(speicher.anfrage_verworfen(kennung))
        # Review PR #65, Runde 1: Der erste Start kann ein Hintergrundlauf ohne Fenster sein. Erst das Zeigen beendet die Meldung.
        self.dienst.abschluss_quittieren("auftrag-zwei")
        self.dienst._abschluesse.clear()  # der nächste Prozess
        self.dienst.wartende_abschliessen()
        self.assertEqual([a["id"] for a in self.dienst.abschluesse()], ["auftrag-b"])
        self.assertEqual(self.bestellen(("ben", MONTAG), kennung="auftrag-vier")[0], HTTPStatus.CREATED)  # eine neue Bestellung löscht sie nicht
        self.dienst.abschluss_quittieren("auftrag-b")
        self.assertEqual(speicher.warteschlange_laden(), [])

    def test_unklare_automatik_haelt_die_wartende_bestellung_an(self):
        # Review PR #65, Runde 1
        with patch.object(self.dienst, "_bestaetigung_fehlt", side_effect=lambda kennungen: kennungen == ("auto-2026-12-07",)):
            with self.dienst.auftrag_laufend("auto-2026-12-07", [("anna", DIENSTAG)]):
                self.eine("auftrag-eins", ("anna", MONTAG))
                self.bis(lambda: self.wartende() == ["auftrag-eins"])
            self.bis(lambda: self.dienst.bestellungen()["laufend"][0].get("angehalten"))
            self.assertEqual(self.anbieter.gesendet, [])
            self.assertIn("fortsetzen oder abbrechen", self.dienst.beenden_anfordern())
            self.assertEqual(self.dienst.bestellung_fortsetzen("auftrag-eins")[1], {"fortgesetzt": True})
            self.fertig()
        self.assertEqual(len(self.anbieter.gesendet), 1)

    def test_unklare_automatik_haelt_auch_eine_bestellung_an_die_nur_noch_auf_den_browser_wartet(self):
        # Review PR #65, Runde 2: Die Automatik liest erst (nur der Browser ist belegt) und sendet danach.
        for beides in (False, True):
            kennung = f"auftrag-spaet-{beides}"
            self.anbieter.bestellt, self.anbieter.gesendet = {("ben", MONTAG)}, []
            self.abrufen()
            with self.subTest(beides=beides), patch.object(self.dienst, "_bestaetigung_fehlt", side_effect=lambda k: k == ("auto-2026-12-14",)):
                with self.dienst.browser_belegen():
                    with self.dienst.auftrag_laufend("auto-2026-12-07", [("anna", DIENSTAG)]):  # diese bleibt nicht unklar
                        if beides:
                            self.starten(kennung, lambda: Beides.beides_von(self, kennung, ("ben", MONTAG), ("ben", DIENSTAG)))
                        else:
                            self.eine(kennung, ("anna", MONTAG))
                        self.bis(lambda: self.wartende() == [kennung])
                    self.bis(lambda: self.dienst.eingereihte()[0].dran)
                    with self.dienst.auftrag_laufend("auto-2026-12-14", [("anna", DIENSTAG)]):
                        pass
                self.assertEqual(self.dienst.bestellungen()["laufend"][0].get("angehalten"), warteschlange.ANGEHALTEN)
                time.sleep(0.7)  # länger als eine Prüfung der Reihe: Es gibt kein Ereignis dafür, dass nichts geschieht
                self.assertEqual(self.anbieter.gesendet, [])
                self.assertEqual(self.dienst.bestellung_fortsetzen(kennung)[1], {"fortgesetzt": True})
                self.fertig()
            self.assertEqual(len(self.anbieter.gesendet), 2 if beides else 1)

    def test_unklare_automatik_zwischen_den_teilen_haelt_den_zweiten_teil_sichtbar_an(self):
        self.anbieter.bestellt = {("ben", MONTAG)}
        self.abrufen()
        kennung, echt, laeufe = "auftrag-teile-1", self.dienst.browser_belegen, []

        @contextmanager
        def belegen():  # beim zweiten Teil war die Automatik schneller am Browser und endete ohne Bestätigung
            laeufe.append(1)
            if len(laeufe) == 2:
                with self.dienst.auftrag_laufend("auto-2026-12-14", [("anna", DIENSTAG)]):
                    pass
            with echt():
                yield
        with patch.object(self.dienst, "_bestaetigung_fehlt", side_effect=lambda k: k == ("auto-2026-12-14",)), \
                patch.object(self.dienst, "browser_belegen", belegen):
            self.weiter.set()
            self.starten(kennung, lambda: Beides.beides_von(self, kennung, ("ben", MONTAG), ("ben", DIENSTAG)))
            self.bis(lambda: any(b.get("angehalten") for b in self.dienst.bestellungen()["laufend"]))
            self.assertEqual(self.anbieter.gesendet, [("ben", MONTAG, "abbestellen")])
            self.assertEqual(self.dienst.bestellung_fortsetzen(kennung)[1], {"fortgesetzt": True})
            self.fertig()
        self.assertEqual(self.anbieter.gesendet, [("ben", MONTAG, "abbestellen"), ("ben", DIENSTAG, "bestellen")])

    def test_unklare_automatik_ohne_wartende_bestellung_haelt_keine_spaetere_an(self):
        # Review PR #65, Runde 2
        with patch.object(self.dienst, "_bestaetigung_fehlt", side_effect=lambda k: k == ("auto-2026-12-07",)):
            with self.dienst.auftrag_laufend("auto-2026-12-07", [("anna", DIENSTAG)]):
                self.eine("auftrag-eins", ("anna", MONTAG))
                self.bis(lambda: self.wartende() == ["auftrag-eins"])
                self.dienst.bestellung_abbrechen("auftrag-eins")
                self.bis(lambda: "auftrag-eins" in self.antworten)
            self.eine("auftrag-zwei", ("ben", MONTAG))
            self.fertig()
        self.assertEqual([(k, t) for k, t, _ in self.anbieter.gesendet], [("ben", MONTAG)])

    def test_beenden_nennt_auch_bei_einer_kombinierten_aktion_die_angehaltene_reihe(self):
        # Review PR #65, Runde 2: Sie steht beim Warten nicht unter den laufenden Aufträgen.
        self.anbieter.bestellt = {("ben", MONTAG)}
        self.anbieter.nach_senden_defekt = {("anna", MONTAG)}
        self.abrufen()
        self.erste_und()
        self.starten("auftrag-beides-1", lambda: Beides.beides_von(self, "auftrag-beides-1", ("ben", MONTAG), ("ben", DIENSTAG)))
        self.bis(lambda: self.wartende() == ["auftrag-beides-1"])
        self.weiter.set()
        self.bis(lambda: "auftrag-eins" in self.antworten)
        self.assertIn("fortsetzen oder abbrechen", self.dienst.beenden_anfordern())
        self.dienst.bestellung_abbrechen("auftrag-beides-1")
        self.fertig()

    def test_konto_und_menue_bleiben_auch_fuer_wartende_bestellungen_fest(self):
        # Review PR #65, Runde 3: Eine wartende kombinierte Aktion wurde übersehen, und bei angehaltener Reihe half Warten nicht.
        ben = {"kind": "ben", "name": "Ben", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "ben-test", "menue": "Allergikeressen"}
        self.anbieter.bestellt = {("ben", MONTAG)}
        self.anbieter.nach_senden_defekt = {("anna", MONTAG)}
        self.abrufen()
        self.erste_und()
        self.starten("auftrag-beides-1", lambda: Beides.beides_von(self, "auftrag-beides-1", ("ben", MONTAG), ("ben", DIENSTAG)))
        self.bis(lambda: self.wartende() == ["auftrag-beides-1"])
        self.assertIn("in einer Minute", self.aendern(ben)[1]["fehler"])
        self.weiter.set()
        self.bis(lambda: "auftrag-eins" in self.antworten)
        for status, daten in (self.aendern(ben), self.dienst.einstellungen_speichern({"menue": "Vegetarische Alternative"})):
            self.assertEqual(status, HTTPStatus.CONFLICT, daten)
            self.assertIn("fortsetzen oder abbrechen", daten["fehler"])
        self.dienst.bestellung_abbrechen("auftrag-beides-1")
        self.fertig()
        self.assertEqual(self.aendern(ben)[0], HTTPStatus.OK)

    def test_bestellung_ohne_bestaetigten_tag_kommt_nicht_in_die_reihe(self):
        # Review PR #65, Runde 6: Die kombinierte legte bestellungen() und status() lahm, die einzelne stand unsichtbar in der Reihe.
        self.anbieter.bestellt = {("ben", MONTAG)}
        self.abrufen()
        self.erste_und()
        for bestaetigte in ([], [{"kind": "ben", "datum": (MONTAG + timedelta(days=2)).isoformat()}]):  # nichts oder nur ein Tag außerhalb der Auswahl
            ab, be = Beides.teil(self, "abbestellen", ("ben", MONTAG)), Beides.teil(self, "bestellen", ("ben", DIENSTAG))
            for teil in (ab, be):
                teil["bestaetigt"]["tage"] = bestaetigte
            for status, daten in (self.dienst.beides({"anfrage_id": "auftrag-leer-beides", "abbestellen": ab, "bestellen": be}),
                                  self.dienst.bestellen({"anfrage_id": "auftrag-leer-eins", "aktion": "bestellen", **be})):
                self.assertEqual(status, HTTPStatus.BAD_REQUEST, daten)
                self.assertIn("kein bestätigter Tag", daten["fehler"])
        self.assertEqual([b["id"] for b in self.dienst.bestellungen()["laufend"]], ["auftrag-eins"])
        self.fertig()
        self.assertEqual([(k, t) for k, t, _ in self.anbieter.gesendet], [("anna", MONTAG)])

    def test_kind_mit_wartender_bestellung_laesst_sich_nicht_entfernen(self):
        # Review PR #65, Runde 4: Danach verfiel die ganze wartende Bestellung, auch Annas Tag.
        self.erste_und(("auftrag-zwei", ("anna", DIENSTAG), ("ben", MONTAG)))
        status, daten = self.dienst.kind_entfernen("ben")
        self.assertEqual(status, HTTPStatus.CONFLICT, daten)
        self.assertIn("wartet eine Bestellung für dieses Kind", daten["fehler"])
        self.fertig()
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG), ("anna", DIENSTAG), ("ben", MONTAG)})
        self.assertEqual(self.dienst.kind_entfernen("ben")[0], HTTPStatus.OK)

    def test_volle_angehaltene_reihe_nennt_fortsetzen_statt_warten(self):
        # Review PR #65, Runde 4
        self.anbieter.nach_senden_defekt = {("anna", MONTAG)}
        self.erste_und(*[(f"auftrag-w{nr}", ("ben", MONTAG + timedelta(days=nr))) for nr in range(3)])
        self.weiter.set()
        self.bis(lambda: "auftrag-eins" in self.antworten)
        self.assertEqual(self.bestellen(("ben", MONTAG + timedelta(days=3)), kennung="auftrag-voll"), (HTTPStatus.CONFLICT, {"fehler": warteschlange.VOLL_ANGEHALTEN}))
        for nr in range(3):
            self.dienst.bestellung_abbrechen(f"auftrag-w{nr}")
        self.fertig()

    def test_guthaben_nach_einer_bestellung_ueber_zwei_wochen_ist_das_zuletzt_gelesene(self):
        # Review PR #65, Runde 2: Gespeichert wurde das der ersten Woche, für Ben (nur zweite Woche) gar keines.
        self.weiter.set()
        stand = {"anna": 2350, "ben": 2350}

        def buchen(konten, geheim_, auftraege, *angaben, **weitere):  # MensaMax bucht Woche für Woche ab
            ergebnis = self.anbieter(konten, geheim_, auftraege, *angaben, **weitere)
            for kind, e in ergebnis.items():
                for montag in sorted(e["wochen"]):
                    stand[kind] -= 380 * len(auftraege[kind][montag])
                    e["wochen"][montag]["woche"]["guthaben_cent"] = stand[kind]
            return ergebnis
        self.dienst.buchen_fn = buchen
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG, WOCHE3])
        self.assertEqual(self.bestellen(("anna", MONTAG), ("anna", WOCHE3), ("ben", WOCHE3))[0], HTTPStatus.CREATED)
        self.assertEqual({k["id"]: k["guthaben_cent"] for k in self.dienst.uebersicht(MONTAG)["kinder"]}, {"anna": 1590, "ben": 1970})

    def test_bestaetigte_tage_erscheinen_schon_waehrend_der_bestellung(self):
        # Wunsch des Nutzers vom 27.12.2026: nicht erst am Ende der ganzen Bestellung. Guthaben und vorgemerkte Kosten ergeben dabei immer dasselbe.
        self.weiter.set()
        stand = {"anna": 2350, "ben": 2350}
        echte_auswertung = kern_buchen.auswertung

        def auswertung(montag, bestellt, preise, kind, *weitere):
            woche = echte_auswertung(montag, bestellt, preise, kind, *weitere)
            woche["guthaben_cent"] = stand[kind] - 380 * sum(k == kind for k, _ in bestellt)
            return woche
        staende = []

        def fertig(kind, montag):
            kinder = self.dienst.uebersicht(MONTAG, 3)["kinder"]
            staende.append(({(k["id"], t["datum"]): t.get("auftrag") or t["status"] for k in kinder for t in k["tage"]
                             if (k["id"], date.fromisoformat(t["datum"])) in paare},
                            {k["id"]: k["guthaben_cent"] - k["vorgemerkt_cent"] for k in kinder}, self.dienst.bestellungen()["laufend"][0]["abgeschlossen"]))
            self.assertTrue(self.dienst.kind_bestellt_gerade("anna"))  # Konto und Menü bleiben bis zum Ende gesperrt
        paare = [("anna", MONTAG), ("anna", WOCHE3), ("ben", MONTAG)]
        with patch.object(kern_buchen, "auswertung", auswertung):
            abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG, WOCHE3])
            self.anbieter.nach_woche = fertig
            self.assertEqual(self.bestellen(*paare)[0], HTTPStatus.CREATED)
        self.assertEqual([list(s[0].values()) for s in staende], [["bestellt", "bestellen", "bestellen"], ["bestellt", "bestellt", "bestellen"], ["bestellt"] * 3])
        self.assertEqual([s[1] for s in staende], [{"anna": 2350 - 760, "ben": 2350 - 380}] * 3)
        self.assertEqual([s[2] for s in staende], [1, 2, 3])

    def test_hoechstens_drei_warten_auch_auf_die_automatik(self):
        # Review PR #65, Runde 1: Ohne laufende Bestellung von Hand warteten vier.
        with self.dienst.auftrag_laufend("auto-2026-12-07", [("ben", DIENSTAG)]):
            for nr, paar in enumerate((("anna", MONTAG), ("ben", MONTAG), ("anna", DIENSTAG)), 1):
                self.eine(f"auftrag-voll-{nr}", paar)
                self.bis(lambda: len(self.wartende()) == nr)
            status, daten = self.bestellen(("ben", DIENSTAG + timedelta(days=1)), kennung="auftrag-voll-4")
            self.assertEqual((status, daten["fehler"]), (HTTPStatus.CONFLICT, warteschlange.VOLL))
        self.fertig()
        self.assertEqual(len(self.anbieter.gesendet), 3)


class Beides(DienstBasis):
    def beides_von(self, kennung, ab, be):
        return self.dienst.beides({"anfrage_id": kennung, "abbestellen": Beides.teil(self, "abbestellen", ab), "bestellen": Beides.teil(self, "bestellen", be)})

    def teil(self, aktion, *paare):
        tage = [{"kind": k, "datum": t.isoformat()} for k, t in paare]
        status, v = self.vorschau_mit_konten({"aktion": aktion, "tage": tage})
        self.assertEqual(status, HTTPStatus.OK, v)
        gewaehlt = [(k["kind"], t) for k in v["kinder"] for t in k["tage"] if t["art"] == aktion]
        return {"tage": tage, "bestaetigt": {
            "aktion": aktion, "summe_cent": v["summe_cent"], "konto_stand": v["konto_stand"],
            "tage": [{"kind": k, "datum": t["datum"], **({"menue": t["menue"]} if t.get("menue") else {})} for k, t in gewaehlt],
            "preise": [{"kind": k, "datum": t["datum"], "preis_cent": t["preis_cent"]} for k, t in gewaehlt]}}

    def beides(self, kennung="auftrag-beides-1"):
        return self.dienst.beides({"anfrage_id": kennung, "abbestellen": self.teil("abbestellen", ("anna", MONTAG)),
                                   "bestellen": self.teil("bestellen", ("ben", DIENSTAG))})

    def test_erst_abbestellen_dann_bestellen_zwei_kinder(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        status, antwort = self.beides()
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual([(k, t, a) for k, t, a in self.anbieter.gesendet], [("anna", MONTAG, "abbestellen"), ("ben", DIENSTAG, "bestellen")])
        self.assertEqual(self.anbieter.bestellt, {("ben", DIENSTAG)})
        self.assertIsNotNone(antwort["bestellen"])
        for endung in (ablauf.BEIDES_ENDUNG_AB, ablauf.BEIDES_ENDUNG_BE):
            self.assertEqual(self.dienst.auftrag_status("auftrag-beides-1" + endung)[1]["status"], "fertig")
        gesendet = list(self.anbieter.gesendet)
        status, antwort = self.beides()  # dieselbe Kennung: gespeicherte Ergebnisse, nie ein zweites Senden
        self.assertEqual(status, HTTPStatus.OK, antwort)
        self.assertTrue(antwort["wiederholt"])
        self.assertEqual(self.anbieter.gesendet, gesendet)

    def test_bestellungen_nennen_beide_teile_als_einen_auftrag_mit_fortschritt(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        staende = []

        def beim_klick(kind, tag):
            tage = {(k["id"], t["datum"]): t for k in self.dienst.uebersicht(MONTAG)["kinder"] for t in k["tage"]}
            staende.append((self.dienst.bestellungen()["laufend"], {s: (t["status"], t["auftrag"]) for s, t in tage.items() if "auftrag" in t}))
        self.anbieter.beim_klick = beim_klick
        self.assertEqual(self.dienst.bestellungen(), {"laufend": [], "fertig": []})
        status, antwort = self.beides()
        self.dienst.abschluss_merken("auftrag-beides-1", status, antwort)  # wie der Server
        kopf = {"id": "auftrag-beides-1", "aktion": "beides", "automatik": False, "abbruch": False, "gesamt": 2,
                "wartet": False, "kinder": ["anna", "ben"], "von": MONTAG.isoformat(), "bis": DIENSTAG.isoformat()}
        self.assertEqual([s[0] for s in staende], [[{**kopf, "bearbeitet": 1, "abgeschlossen": 0}], [{**kopf, "bearbeitet": 2, "abgeschlossen": 1}]])
        # Beide Teile von Anfang an, nie „bestellt“, bevor MensaMax es bestätigt; die bestätigte Abbestellung ist danach nicht mehr in Arbeit (Kern 1.20.0).
        ben = {("ben", DIENSTAG.isoformat()): ("unbekannt", "bestellen")}
        self.assertEqual([tage for _, tage in staende], [{("anna", MONTAG.isoformat()): ("unbekannt", "abbestellen"), **ben}, ben])
        self.assertEqual(self.dienst.laufende_tage(), {})
        ende = self.dienst.bestellungen()
        self.assertEqual(ende["laufend"], [])
        self.assertEqual([(f["id"], f["beides"], f["abgebrochen"], f["stopp"]) for f in ende["fertig"]], [("auftrag-beides-1", True, False, None)])
        # Die Zahlen für den Text der Meldung, nie Namen
        null = {"nicht_gebucht": 0, "unklar": 0, "stand_unbekannt": 0, "uebersprungen": 0}
        self.assertEqual(ende["fertig"][0]["teile"], [{"aktion": "abbestellen", "gebucht": 1, **null}, {"aktion": "bestellen", "gebucht": 1, **null}])
        self.assertEqual(self.dienst.abschluesse(), [])  # dort steht nur, was nichts gesendet hat
        self.dienst.abschluss_quittieren("auftrag-beides-1")
        status, antwort = self.beides()  # Wiederholung: liest nur
        self.dienst.abschluss_merken("auftrag-beides-1", status, antwort)
        self.assertEqual(self.dienst.bestellungen()["fertig"], [])

    def test_zahlen_eines_fertigen_auftrags_folgen_der_spaeteren_klaerung(self):
        # Review PR #75: Die Meldung blieb bei „unklar, bitte prüfen“, obwohl ein Abruf den Tag längst bestätigt hatte.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        self.anbieter.nach_senden_defekt = {("ben", DIENSTAG)}
        status, antwort = self.beides()
        self.dienst.abschluss_merken("auftrag-beides-1", status, antwort)
        zahlen = lambda: [(t["aktion"], t["gebucht"], t["unklar"]) for t in self.dienst.bestellungen()["fertig"][0]["teile"]]  # noqa: E731
        self.assertEqual(zahlen(), [("abbestellen", 1, 0), ("bestellen", 0, 1)])
        self.anbieter.nach_senden_defekt = set()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), self.dienst.jetzt() + timedelta(minutes=5), None, [MONTAG])
        self.dienst.buchungen_klaeren()  # wie nach jedem Abruf der App
        self.assertEqual([zahlen(), zahlen()], [[("abbestellen", 1, 0), ("bestellen", 1, 0)]] * 2)

    def test_nicht_bestaetigtes_abbestellen_stoppt_das_bestellen(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        self.anbieter.ablehnen = {("anna", MONTAG)}
        status, antwort = self.beides()
        self.assertEqual(antwort["stopp"], ablauf.BEIDES_GESTOPPT)
        self.assertIsNone(antwort["bestellen"])
        self.assertNotIn(("ben", DIENSTAG, "bestellen"), self.anbieter.gesendet)
        self.assertEqual(self.dienst.auftrag_status("auftrag-beides-1" + ablauf.BEIDES_ENDUNG_BE)[1]["status"], "unbekannt")
        self.assertIn(status, (HTTPStatus.CREATED, HTTPStatus.OK))

    def test_abgelehntes_abbestellen_sendet_gar_nichts(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        self.dienst.speicher.seitencheck_setzen("Seite geändert: Aktion Bestellen fehlt.", self.dienst.jetzt())
        teile = {"abbestellen": self.teil("abbestellen", ("anna", MONTAG)), "bestellen": self.teil("bestellen", ("ben", DIENSTAG))}
        status, antwort = self.dienst.beides({"anfrage_id": "auftrag-beides-1", **teile})
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        # Review PR #38: Nach Freigabe der Seite sendet dieselbe Anfrage nie, auch nicht nur das Abbestellen. (Vor jedem Nachlesen
        # geprüft: Das Nachlesen einer unbekannten Kennung verwirft sie selbst.)
        self.dienst.speicher.seitencheck_setzen(None, self.dienst.jetzt())
        self.assertIsNone(automatik_pause(self.dienst))
        status, antwort = self.dienst.beides({"anfrage_id": "auftrag-beides-1", **teile})
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        for endung in (ablauf.BEIDES_ENDUNG_AB, ablauf.BEIDES_ENDUNG_BE):
            self.assertEqual(self.dienst.auftrag_status("auftrag-beides-1" + endung)[1]["status"], "unbekannt")

    def test_bestellteil_gilt_bis_zum_senden_als_laufend(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        gesehen = []
        echt_beim_klick = None

        def beim_klick(kind, tag):  # während das Abbestellen klickt, fragt die Oberfläche nach dem Bestellteil
            if kind == "anna":
                gesehen.append(self.dienst.auftrag_status("auftrag-beides-1" + ablauf.BEIDES_ENDUNG_BE)[1]["status"])
            if echt_beim_klick:
                echt_beim_klick(kind, tag)

        self.anbieter.beim_klick = beim_klick
        status, antwort = self.beides()
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(gesehen, ["laeuft"])
        self.assertIn(("ben", DIENSTAG), self.anbieter.bestellt)

    def test_endgueltig_ungesendeter_bestellteil_wird_nie_nachgeholt(self):
        # Review PR #38 (Codex, Runde 1): Nach dem Abbestellen belegt ein anderer Abruf den Browser; der Bestellteil bleibt ungesendet.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        teile = {"abbestellen": self.teil("abbestellen", ("anna", MONTAG)), "bestellen": self.teil("bestellen", ("ben", DIENSTAG))}
        echt, aufrufe = self.dienst.browser_belegen, []

        def zweiter_belegt():
            aufrufe.append(1)
            if len(aufrufe) == 2:
                raise dienst_modul.Belegt()
            return echt()

        with patch.object(self.dienst, "browser_belegen", zweiter_belegt):
            status, antwort = self.dienst.beides({"anfrage_id": "auftrag-beides-2", **teile})
        self.assertIsNone(antwort["bestellen"], antwort)
        self.assertIn("nicht gesendet", antwort["stopp"])
        status, antwort = self.dienst.beides({"anfrage_id": "auftrag-beides-2", **teile})  # Wiederholung derselben Anfrage
        self.assertIsNone(antwort["bestellen"], antwort)
        self.assertNotIn(("ben", DIENSTAG), self.anbieter.bestellt)
        self.assertEqual(self.dienst.auftrag_status("auftrag-beides-2" + ablauf.BEIDES_ENDUNG_BE)[1]["status"], "unbekannt")

    def test_laufender_bestellteil_bleibt_laufend(self):
        # Review PR #38 (Codex, Runde 1): Eine Wiederholung, während der Bestellteil noch läuft, ist kein Stopp.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        echt = self.dienst.bestellen

        def bestellteil_laeuft(eingabe):
            if eingabe.get("aktion") == "bestellen":
                return HTTPStatus.ACCEPTED, {"status": "laeuft", "anfrage_id": eingabe["anfrage_id"]}
            return echt(eingabe)

        with patch.object(self.dienst, "bestellen", bestellteil_laeuft):
            status, antwort = self.beides()
        self.assertEqual(status, HTTPStatus.ACCEPTED, antwort)
        self.assertEqual(antwort, {"status": "laeuft", "anfrage_id": "auftrag-beides-1"})


    def test_abbruch_waehrend_des_abbestellens_sendet_das_bestellen_nie(self):
        # Entscheidung des Nutzers vom 20.12.2026: Gesendetes bleibt, danach wird weder bestellt noch abbestellt.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()

        def abbrechen(kind, tag):
            self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-beides-1"), (HTTPStatus.OK, {"abgebrochen": True}))

        self.anbieter.beim_klick = abbrechen
        status, antwort = self.beides()
        self.assertIn(status, (HTTPStatus.CREATED, HTTPStatus.OK), antwort)
        self.assertEqual(self.anbieter.gesendet, [("anna", MONTAG, "abbestellen")])  # der laufende Klick bleibt
        self.assertIsNone(antwort["bestellen"])
        self.assertEqual(antwort["stopp"], ablauf.BEIDES_ABGEBROCHEN)
        self.assertTrue(antwort["abgebrochen"])
        self.assertEqual(self.dienst.auftrag_status("auftrag-beides-1" + ablauf.BEIDES_ENDUNG_BE)[1]["status"], "unbekannt")
        self.anbieter.beim_klick = None
        status, antwort = self.beides()  # eine Wiederholung holt das Bestellen nie nach
        self.assertEqual(self.anbieter.gesendet, [("anna", MONTAG, "abbestellen")])
        self.assertEqual(self.dienst._stopp, set())

    def test_abbruch_waehrend_des_bestellteils_behaelt_das_gesendete(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        klicks = []

        def abbrechen(kind, tag):
            klicks.append((kind, tag))
            if kind == "ben":
                self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-beides-1")[1], {"abgebrochen": True})

        self.anbieter.beim_klick = abbrechen
        status, antwort = self.dienst.beides({"anfrage_id": "auftrag-beides-1", "abbestellen": self.teil("abbestellen", ("anna", MONTAG)),
                                              "bestellen": self.teil("bestellen", ("ben", MONTAG), ("ben", DIENSTAG))})
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual([(k, t) for k, t, _ in self.anbieter.gesendet], [("anna", MONTAG), ("ben", MONTAG)])
        self.assertTrue(antwort["abgebrochen"])
        self.assertEqual([(z["kind"], z["grund"]) for z in antwort["bestellen"]["nicht_gebucht"]], [("ben", ablauf.ABGEBROCHEN_GRUND)])
        self.assertEqual(self.dienst._stopp, set())

    def test_frueher_abbruch_vor_dem_start_des_abbestellteils_sendet_nichts(self):
        # Review PR #38 (Codex, Runde 4): Der Abbruch kommt, nachdem die Teile vorgemerkt sind, aber bevor das Abbestellen als laufend gilt.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        echt = self.dienst.bestellen

        def erst_abbrechen(eingabe):
            if eingabe.get("aktion") == "abbestellen":
                self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-beides-1")[1], {"abgebrochen": True})
            return echt(eingabe)

        with patch.object(self.dienst, "bestellen", erst_abbrechen):
            status, antwort = self.beides()
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertTrue(antwort["abgebrochen"])
        self.assertEqual(self.anbieter.gesendet, [])
        for endung in (ablauf.BEIDES_ENDUNG_AB, ablauf.BEIDES_ENDUNG_BE):
            self.assertEqual(self.dienst.auftrag_status("auftrag-beides-1" + endung)[1]["status"], "unbekannt")
        self.assertEqual(self.dienst._stopp, set())

    def test_abbruch_vor_dem_eintreffen_verwirft_beide_teile(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-beides-1")[1], {"abgebrochen": True})
        status, antwort = self.beides()
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_unvollstaendiger_bestellteil_storniert_nie(self):
        # Review PR #38: Beide Teile werden vor dem ersten Klick geprüft.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        ab = self.teil("abbestellen", ("anna", MONTAG))
        for bestellen in ({}, {"tage": [{"kind": "ben", "datum": DIENSTAG.isoformat()}]}):
            with self.subTest(bestellen=bestellen):
                status, antwort = self.dienst.beides({"anfrage_id": "auftrag-beides-7", "abbestellen": ab, "bestellen": bestellen})
                self.assertEqual(status, HTTPStatus.BAD_REQUEST, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertIn(("anna", MONTAG), self.anbieter.bestellt)

    def test_widerspruechlicher_bestellteil_storniert_nie(self):
        # Review PR #38 (Runde 2): formal gültig, aber nicht mehr die aktuelle Vorschau: vor dem ersten Klick abgelehnt.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        ab = self.teil("abbestellen", ("anna", MONTAG))
        be = self.teil("bestellen", ("ben", DIENSTAG))
        faelle = {"preise": {"preise": []}, "summe": {"summe_cent": 0}, "konto": {"konto_stand": "veraltet"}}
        for name, aenderung in faelle.items():
            with self.subTest(name):
                status, antwort = self.dienst.beides({"anfrage_id": f"auftrag-beides-{name}", "abbestellen": ab,
                                                      "bestellen": {**be, "bestaetigt": {**be["bestaetigt"], **aenderung}}})
                self.assertIn(status, (HTTPStatus.CONFLICT, HTTPStatus.BAD_REQUEST), antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertIn(("anna", MONTAG), self.anbieter.bestellt)

    def test_abgelehnte_vorschau_sperrt_beide_teile_auch_nach_rueckkehr_zum_alten_stand(self):
        # Review PR #38 (Runde 3): eine verspätete Kopie derselben Anfrage sendet nach der Ablehnung nie ohne neue Bestätigung.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-beides-alt", "abbestellen": self.teil("abbestellen", ("anna", MONTAG)),
                   "bestellen": self.teil("bestellen", ("ben", DIENSTAG))}
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", DIENSTAG)}  # inzwischen anderswo bestellt
        self.abrufen()
        status, antwort = self.dienst.beides(anfrage)
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.anbieter.bestellt = {("anna", MONTAG)}  # zurück zum alten Stand
        self.abrufen()
        status, antwort = self.dienst.beides(anfrage)
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG)})

    def test_einzelauftrag_mit_veralteter_vorschau_bleibt_gesperrt(self):
        # Review PR #38 (Runde 3), gleiche Regel ohne Doppelauftrag
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-einzeln-alt", "aktion": "bestellen", **self.teil("bestellen", ("ben", DIENSTAG))}
        self.anbieter.bestellt = {("ben", DIENSTAG)}
        self.abrufen()
        self.assertEqual(self.dienst.bestellen(anfrage)[0], HTTPStatus.CONFLICT)
        self.anbieter.bestellt = set()
        self.abrufen()
        status, antwort = self.dienst.bestellen(anfrage)
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_verworfener_bestellteil_verhindert_das_abbestellen(self):
        # Review PR #38 (Runde 3): beide Teile gemeinsam auswerten, nie nur abbestellen.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        self.assertEqual(self.dienst.auftrag_status("auftrag-beides-1" + ablauf.BEIDES_ENDUNG_BE)[1]["status"], "unbekannt")  # verwirft
        status, antwort = self.beides()
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG)})
        status, _ = self.beides()  # auch eine Wiederholung storniert nicht
        self.assertEqual(status, HTTPStatus.CONFLICT)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abbruch_waehrend_der_vorpruefung_bleibt_wirksam(self):
        # Review PR #38 (Runde 4): ein bestätigter Abbruch während der ersten Prüfung von <id>-ab darf nicht weggeräumt werden.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-beides-1", "abbestellen": self.teil("abbestellen", ("anna", MONTAG)),
                   "bestellen": self.teil("bestellen", ("ben", DIENSTAG))}
        echt, echt_stoppen, ergebnis, faeden = self.dienst._frueherer_auftrag, self.dienst._stoppen, [], []
        vorgemerkt = threading.Event()

        def stoppen(kennungen):
            getroffen = echt_stoppen(kennungen)
            vorgemerkt.set()
            return getroffen

        def frueherer_auftrag(kennung, versuch=None):
            if kennung.endswith(ablauf.BEIDES_ENDUNG_AB) and not faeden:
                # Die Prüfung hält die Schreibsperre: Bestätigt wird erst danach (Review PR #38, Runde 10), vorgemerkt aber sofort
                faeden.append(threading.Thread(target=lambda: ergebnis.append(self.dienst.bestellung_abbrechen("auftrag-beides-1"))))
                faeden[0].start()
                self.assertTrue(vorgemerkt.wait(5))
            return echt(kennung, versuch)

        with patch.object(self.dienst, "_frueherer_auftrag", side_effect=frueherer_auftrag), \
                patch.object(self.dienst, "_stoppen", side_effect=stoppen):
            status, antwort = self.dienst.beides(anfrage)
            faeden[0].join(5)
        self.assertEqual([e[1] for e in ergebnis], [{"abgebrochen": True}])
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG)})

    def test_parallele_kopie_bei_belegtem_browser_bestellt_nie_nur_ab(self):
        # Review PR #38 (Runde 5): Die erste Kopie wird abgelehnt (Browser belegt); während sie aufräumt, startet eine zweite Kopie und
        # beginnt das Abbestellen. Ohne gemeinsame Gesamtkennung bestellte die zweite nur ab. Erwartet: keine Klicks.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-beides-1", "abbestellen": self.teil("abbestellen", ("anna", MONTAG)),
                   "bestellen": self.teil("bestellen", ("ben", DIENSTAG))}
        echt_bestellen, zweite, faeden = self.dienst.bestellen, [], []
        klickt, weiter = threading.Event(), threading.Event()

        def beim_klick(kind, tag):  # die zweite Kopie steht vor ihrem ersten Klick, bis die erste fertig aufgeräumt hat
            klickt.set()
            weiter.wait(5)

        def bestellen(eingabe):  # die erste Kopie hat ihre Ablehnung, räumt aber noch nicht auf
            ergebnis = echt_bestellen(eingabe)
            if not faeden:
                self.dienst.browser_sperre.release()  # der andere Abruf ist vorbei
                def zweite_kopie():
                    zweite.append(self.dienst.beides(anfrage))
                    klickt.set()  # fertig ohne Klick: auch dann geht es weiter

                faeden.append(threading.Thread(target=zweite_kopie))
                faeden[0].start()
                klickt.wait(5)  # bis die zweite Kopie klickt oder fertig ist
            return ergebnis

        self.anbieter.beim_klick = beim_klick
        self.assertTrue(self.dienst.browser_sperre.acquire(blocking=False))  # ein anderer Abruf läuft
        with patch.object(self.dienst, "bestellen", side_effect=bestellen):
            status, antwort = self.dienst.beides(anfrage)
        weiter.set()
        faeden[0].join(5)
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertIn(zweite[0][0], (HTTPStatus.ACCEPTED, HTTPStatus.CONFLICT), zweite)
        status, antwort = self.dienst.beides(anfrage)  # später wiederholt
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG)})

    def test_einzelauftrag_bei_belegtem_browser_bleibt_gesperrt(self):
        # Review PR #38 (Runde 5), gleiche Regel ohne Doppelauftrag
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-einzeln-belegt", "aktion": "bestellen", **self.teil("bestellen", ("ben", DIENSTAG))}
        self.assertTrue(self.dienst.browser_sperre.acquire(blocking=False))
        try:
            self.assertEqual(self.dienst.bestellen(anfrage)[0], HTTPStatus.CONFLICT)
        finally:
            self.dienst.browser_sperre.release()
        status, antwort = self.dienst.bestellen(anfrage)
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_bestaetigter_abbruch_haelt_auch_nach_einem_speicherfehler(self):
        # Review PR #38 (Runde 6): Abbruch während des Abbestellens, danach ein vorübergehender Datenbankfehler beim Verwerfen des
        # Bestellteils. Die Wiederholung derselben Kennung (ohne Statusabfrage) darf den Bestellteil nie nachholen.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-beides-1", "abbestellen": self.teil("abbestellen", ("anna", MONTAG)),
                   "bestellen": self.teil("bestellen", ("ben", DIENSTAG))}

        def abbrechen(kind, tag):
            self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-beides-1")[1], {"abgebrochen": True})

        echt_verwerfen = self.dienst._ungesendet_verwerfen

        def verwerfen(kennung):
            if kennung.endswith(ablauf.BEIDES_ENDUNG_BE):
                raise sqlite3.OperationalError("database is locked")
            return echt_verwerfen(kennung)

        self.anbieter.beim_klick = abbrechen
        with patch.object(self.dienst, "_ungesendet_verwerfen", side_effect=verwerfen), self.assertRaises(sqlite3.OperationalError):
            self.dienst.beides(anfrage)
        self.anbieter.beim_klick = None
        status, antwort = self.dienst.beides(anfrage)
        self.assertIsNone(antwort.get("bestellen"), antwort)
        self.assertEqual(self.anbieter.gesendet, [("anna", MONTAG, "abbestellen")])
        self.assertEqual(self.anbieter.bestellt, set())

    def test_abbruch_ueber_die_zweite_pruefung_sperrt_den_bestellteil_ebenso(self):
        # Review PR #38 (Runde 7): Der Abbruch trifft den Auftrag erst bei der zweiten Prüfung (unter der Schreibsperre); auch dann ist
        # der Bestellteil vor der Bestätigung dauerhaft gesperrt, und eine Wiederholung nach einem Speicherfehler bestellt nie.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-beides-1", "abbestellen": self.teil("abbestellen", ("anna", MONTAG)),
                   "bestellen": self.teil("bestellen", ("ben", DIENSTAG))}
        echt_stoppen, echt_verwerfen, pruefungen = self.dienst._stoppen, self.dienst._ungesendet_verwerfen, []

        def stoppen(kennungen):  # die erste, schnelle Prüfung kommt zu früh
            pruefungen.append(1)
            return False if len(pruefungen) == 1 else echt_stoppen(kennungen)

        def abbrechen(kind, tag):
            with patch.object(self.dienst, "_stoppen", side_effect=stoppen):
                self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-beides-1")[1], {"abgebrochen": True})
            self.assertEqual(len(pruefungen), 2)

        def verwerfen(kennung):
            if kennung.endswith(ablauf.BEIDES_ENDUNG_BE):
                raise sqlite3.OperationalError("database is locked")
            return echt_verwerfen(kennung)

        self.anbieter.beim_klick = abbrechen
        with patch.object(self.dienst, "_ungesendet_verwerfen", side_effect=verwerfen), self.assertRaises(sqlite3.OperationalError):
            self.dienst.beides(anfrage)
        self.anbieter.beim_klick = None
        status, antwort = self.dienst.beides(anfrage)
        self.assertIsNone(antwort.get("bestellen"), antwort)
        self.assertEqual(self.anbieter.gesendet, [("anna", MONTAG, "abbestellen")])

    def test_spaeter_abbruch_bei_wiederholung_liefert_den_gespeicherten_bestellteil(self):
        # Review PR #38 (Runde 8): Beide Teile sind schon bestätigt; ein Abbruch während der Wiederholung darf den Bestellteil nicht als
        # „nicht gesendet“ melden.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-beides-1", "abbestellen": self.teil("abbestellen", ("anna", MONTAG)),
                   "bestellen": self.teil("bestellen", ("ben", DIENSTAG))}
        status, erst = self.dienst.beides(anfrage)
        self.assertEqual(status, HTTPStatus.CREATED, erst)
        gesendet = list(self.anbieter.gesendet)
        echt = self.dienst.bestellen

        def bestellen(eingabe):  # gleich nach dem Lesen des gespeicherten Abbestellteils kommt der Abbruch
            ergebnis = echt(eingabe)
            if eingabe["anfrage_id"].endswith(ablauf.BEIDES_ENDUNG_AB):
                self.dienst.bestellung_abbrechen("auftrag-beides-1")
            return ergebnis

        with patch.object(self.dienst, "bestellen", side_effect=bestellen):
            status, antwort = self.dienst.beides(anfrage)
        self.assertEqual(status, HTTPStatus.OK, antwort)
        self.assertIsNotNone(antwort["bestellen"], antwort)
        self.assertNotIn("stopp", antwort)
        self.assertEqual({(g["kind"], g["datum"]) for g in antwort["bestellen"]["gebucht"]}, {("ben", DIENSTAG.isoformat())})
        self.assertEqual(self.anbieter.gesendet, gesendet)

    def test_abbruch_nach_dem_start_des_bestellteils_haelt_auch_nach_einem_speicherfehler(self):
        # Review PR #38 (Runde 9): Der Bestellteil läuft schon als Versuch, hat aber noch nicht geklickt, als der Abbruch kommt. Ein
        # Datenbankfehler beim späteren Verwerfen darf die bestätigte Sperre nicht aufheben; die Wiederholung ohne Statusabfrage bestellt nie.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-beides-1", "abbestellen": self.teil("abbestellen", ("anna", MONTAG)),
                   "bestellen": self.teil("bestellen", ("ben", DIENSTAG))}
        echt_versuch, echt_verwerfen = self.dienst._bestellen_erster_versuch, self.dienst._verwerfen

        def erster_versuch(anfrage_id, *rest):
            if anfrage_id.endswith(ablauf.BEIDES_ENDUNG_BE):
                self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-beides-1")[1], {"abgebrochen": True})
            return echt_versuch(anfrage_id, *rest)

        def verwerfen(kennung):
            if kennung.endswith(ablauf.BEIDES_ENDUNG_BE):
                raise sqlite3.OperationalError("database is locked")
            return echt_verwerfen(kennung)

        with patch.object(self.dienst, "_bestellen_erster_versuch", side_effect=erster_versuch), \
                patch.object(self.dienst, "_verwerfen", side_effect=verwerfen):
            try:
                self.dienst.beides(anfrage)
            except sqlite3.OperationalError:
                pass
        status, antwort = self.dienst.beides(anfrage)
        self.assertIsNone(antwort.get("bestellen"), antwort)
        self.assertEqual(self.anbieter.gesendet, [("anna", MONTAG, "abbestellen")])
        self.assertEqual(self.anbieter.bestellt, set())

    def test_beenden_wartet_auch_zwischen_den_teilen(self):
        # Review PR #38 (Runde 9): Zwischen Abbestellen und Bestellen läuft kein Teil, die kombinierte Aktion aber schon.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.abrufen()
        echt, gruende = self.dienst.bestellen, []

        def bestellen(eingabe):
            ergebnis = echt(eingabe)
            if eingabe["anfrage_id"].endswith(ablauf.BEIDES_ENDUNG_AB):
                gruende.append(self.dienst.beenden_anfordern())
            return ergebnis

        with patch.object(self.dienst, "bestellen", side_effect=bestellen):
            status, antwort = self.beides()
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(len(gruende), 1)
        self.assertIn("Bestellung", gruende[0] or "")
        self.assertIn(("ben", DIENSTAG, "bestellen"), self.anbieter.gesendet)

    def test_abbruch_zwischen_letzter_pruefung_und_klick_wird_erst_nach_dem_klick_bestaetigt(self):
        # Review PR #38 (Runde 10): Der Abbruch kommt, nachdem die Prüfung vor dem ersten Klick gelaufen ist, aber bevor „gesendet“
        # gespeichert ist. Er darf erst nach diesem Klick bestätigt werden, und danach sendet kein weiterer Tag.
        self.abrufen()
        anfrage = {"anfrage_id": "auftrag-zwei-kinder", "aktion": "bestellen", **self.teil("bestellen", ("anna", MONTAG), ("ben", DIENSTAG))}
        vorgemerkt, bestaetigt, antworten, beim_klick_bestaetigt = threading.Event(), threading.Event(), [], []
        echt_stoppen, echt_senden = self.dienst._stoppen, self.dienst.speicher.buchung_senden

        def stoppen(kennungen):
            getroffen = echt_stoppen(kennungen)
            vorgemerkt.set()
            return getroffen

        def abbrechen():
            antworten.append(self.dienst.bestellung_abbrechen("auftrag-zwei-kinder"))
            bestaetigt.set()

        def senden(*args):
            if not antworten and not vorgemerkt.is_set():  # nur beim ersten Tag: die Prüfung ist durch, der Abbruch kommt jetzt
                threading.Thread(target=abbrechen, daemon=True).start()
                self.assertTrue(vorgemerkt.wait(5))
            return echt_senden(*args)

        self.anbieter.beim_klick = lambda kind, tag: beim_klick_bestaetigt.append(bestaetigt.is_set())
        with patch.object(self.dienst, "_stoppen", side_effect=stoppen), \
                patch.object(self.dienst.speicher, "buchung_senden", side_effect=senden):
            status, antwort = self.dienst.bestellen(anfrage)
            self.assertTrue(bestaetigt.wait(5))
        self.assertEqual(antworten[0][1], {"abgebrochen": True})
        self.assertEqual(beim_klick_bestaetigt, [False])  # der eine Klick lag vor der Bestätigung
        self.assertEqual(len(self.anbieter.gesendet), 1, self.anbieter.gesendet)
        self.assertEqual(sum(len(antwort.get(f, [])) for f in ("gebucht", "unklar")), 1, antwort)

    def test_zusammen_hoechstens_200_tage(self):
        def teil(aktion, kind, start, anzahl):
            tage = [{"kind": kind, "datum": (start + timedelta(days=i)).isoformat()} for i in range(anzahl)]
            return {"tage": tage, "bestaetigt": {"aktion": aktion, "summe_cent": 0, "konto_stand": "x", "tage": tage,
                                                 "preise": [{**t, "preis_cent": None} for t in tage]}}
        status, antwort = self.dienst.beides({"anfrage_id": "auftrag-beides-8", "abbestellen": teil("abbestellen", "anna", MONTAG, 101),
                                              "bestellen": teil("bestellen", "ben", MONTAG, 100)})
        self.assertEqual(status, HTTPStatus.BAD_REQUEST, antwort)
        self.assertIn("200", antwort["fehler"])
        self.assertEqual(self.anbieter.gesendet, [])

    def test_ungueltige_angaben(self):
        teil = self.teil("bestellen", ("ben", DIENSTAG))
        faelle = [
            {"anfrage_id": "kurz", "abbestellen": teil, "bestellen": teil},
            {"anfrage_id": "x" * 62, "abbestellen": teil, "bestellen": teil},
            {"anfrage_id": "auftrag-beides-9", "bestellen": teil},
            {"anfrage_id": "auftrag-beides-9", "abbestellen": {**teil, "anfrage_id": "fremd-123"}, "bestellen": teil},
            {"anfrage_id": "auftrag-beides-9", "abbestellen": teil, "bestellen": {**teil, "lesen": [{"kind": "ben", "datum": "2026-12-14"}]}},
            {"anfrage_id": "auftrag-beides-9", "abbestellen": teil, "bestellen": teil, "extra": 1},
        ]
        for eingabe in faelle:
            with self.subTest(eingabe):
                status, _ = self.dienst.beides(eingabe)
                self.assertEqual(status, HTTPStatus.BAD_REQUEST)
        self.assertEqual(self.anbieter.gesendet, [])


def automatik_pause(dienst):
    from lunchloop.bestellkern import automatik
    return automatik.pause_grund(dienst.speicher)


class BestellungAbbrechen(DienstBasis):
    """Abbruch eines laufenden Auftrags von Hand (Entscheidung des Nutzers vom 20.12.2026): Schon gesendete Tage bleiben, jeder weitere
    Tag wird nicht gesendet, und das Ergebnis ist der Bericht. Schließen des Fensters bricht nichts ab (dafür gibt es keinen Weg)."""

    def test_gesendetes_bleibt_und_danach_wird_nichts_mehr_gesendet_zwei_kinder(self):
        self.abrufen()
        mittwoch = MONTAG + timedelta(days=2)

        def abbrechen(kind, tag):
            if not self.anbieter.gesendet:
                self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-stopp-1")[1], {"abgebrochen": True})

        self.anbieter.beim_klick = abbrechen
        status, antwort = self.bestellen(("anna", MONTAG), ("anna", mittwoch), ("ben", MONTAG), ("ben", DIENSTAG), kennung="auftrag-stopp-1")
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(len(self.anbieter.gesendet), 1)
        self.assertEqual(len(antwort["gebucht"]), 1)
        self.assertEqual({z["grund"] for z in antwort["nicht_gebucht"]}, {ablauf.ABGEBROCHEN_GRUND})
        self.assertEqual(len(antwort["nicht_gebucht"]), 3)
        self.assertTrue(antwort["abgebrochen"])
        self.assertEqual(self.dienst._stopp, set())
        self.anbieter.beim_klick = None
        status, antwort = self.bestellen(("anna", MONTAG), kennung="auftrag-stopp-1")  # dieselbe Kennung: Bericht, kein zweites Senden
        self.assertEqual(status, HTTPStatus.OK, antwort)
        self.assertTrue(antwort["wiederholt"])
        self.assertEqual(len(self.anbieter.gesendet), 1)
        self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-stopp-1")[1], {"abgebrochen": False})  # fertig: bleibt unberührt

    def test_abbruch_vor_dem_ersten_klick_sendet_nichts_und_verwirft_die_kennung(self):
        self.abrufen()
        echt = abruf.playwright_pruefen

        def abbrechen_dann_pruefen():
            self.assertEqual(self.dienst.bestellung_abbrechen("auftrag-stopp-2")[1], {"abgebrochen": True})
            return echt()

        with patch.object(abruf, "playwright_pruefen", abbrechen_dann_pruefen):
            status, antwort = self.bestellen(("anna", MONTAG), ("ben", MONTAG), aktion="bestellen", kennung="auftrag-stopp-2")
        self.assertEqual(status, HTTPStatus.CONFLICT, antwort)
        self.assertEqual(antwort, {"fehler": ablauf.ABGEBROCHEN_NICHTS, "abgebrochen": True})
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.dienst.auftrag_status("auftrag-stopp-2")[1]["status"], "unbekannt")
        status, _ = self.bestellen(("anna", MONTAG), kennung="auftrag-stopp-2")  # kommt später noch einmal: sendet nie
        self.assertEqual(status, HTTPStatus.CONFLICT)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abbruch_gilt_nur_fuer_den_eigenen_auftrag(self):
        self.abrufen()

        def fremden_abbrechen(kind, tag):
            self.dienst.bestellung_abbrechen("auftrag-fremd-1")  # ein anderer, nie eingetroffener Auftrag

        self.anbieter.beim_klick = fremden_abbrechen
        status, antwort = self.bestellen(("anna", MONTAG), ("ben", MONTAG), kennung="auftrag-stopp-3")
        self.assertEqual(status, HTTPStatus.CREATED, antwort)
        self.assertEqual(len(self.anbieter.gesendet), 2)
        self.assertNotIn("abgebrochen", antwort)

    def test_abschluss_ohne_eintrag_wird_vorgehalten_bis_er_gezeigt_ist(self):
        # Review PR #38: Ein Ausgang ohne Eintrag unter „Meldungen“ geht nach dem Schließen des App-Fensters nicht verloren.
        self.dienst.abschluss_merken("auftrag-zu-1", HTTPStatus.CONFLICT, {"fehler": "Ein anderer MensaMax-Abruf läuft gerade. Es wurde nichts gesendet."})
        self.dienst.abschluss_merken("auftrag-zu-2", HTTPStatus.BAD_REQUEST, {"fehler": "Ungültige Auswahl."})  # Eingabefehler: nicht
        self.dienst.abschluss_merken("auftrag-zu-3", HTTPStatus.ACCEPTED, {"status": "laeuft"})  # läuft noch: nicht
        self.assertEqual([(a["id"], a["text"]) for a in self.dienst.status()["abschluesse"]], [("auftrag-zu-1", "Ein anderer MensaMax-Abruf läuft gerade. Es wurde nichts gesendet.")])
        self.assertEqual(self.dienst.abschluss_quittieren("auftrag-zu-1")[0], HTTPStatus.OK)
        self.assertEqual(self.dienst.abschluesse(), [])
        self.assertEqual(self.dienst.abschluss_quittieren(None)[0], HTTPStatus.BAD_REQUEST)

    def test_ungueltige_kennung(self):
        for kennung in (None, "kurz", "x" * 65, 12345678):
            with self.subTest(kennung):
                self.assertEqual(self.dienst.bestellung_abbrechen(kennung)[0], HTTPStatus.BAD_REQUEST)


if __name__ == "__main__":
    unittest.main()
