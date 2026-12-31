# Neu für LunchLoop (Etappe 4b): Browsertests der Oberfläche in Handy- und PC-Breite gegen den simulierten Anbieter. Erfundene Daten.
"""Oberfläche: Einrichtung, Wochenübersicht, Bestellen mit Vorschau für zwei Kinder, Abbestellen, Pause, Automatik."""

import json
import re
import struct
import tempfile
import threading
import time
import unittest
import zlib
from datetime import date, timedelta
from http import HTTPStatus
from unittest.mock import patch

from lunchloop import __version__, geheim, server, speicher
from lunchloop.bestellkern import abruf, mensamax
from lunchloop.bestellkern.buchungen import konto_stand
from lunchloop.dienst import Dienst

from .kern.hilfen import JETZT, browser_starten, expect, sync_playwright
from .kern.test_buchen import Anbieter, DIENSTAG, MONTAG

BREITEN = {"handy": {"width": 375, "height": 760}, "pc": {"width": 1280, "height": 800}}


def filter_aufklappen(seite):
    """Am Handy liegen Kinder, Zeitraum und Wochentage zugeklappt hinter einem Knopf; am PC sind sie immer offen."""
    knopf = seite.locator("#filter-umschalten")
    knopf.wait_for(state="attached")
    if knopf.is_visible() and knopf.get_attribute("aria-expanded") == "false":
        knopf.click()


def browserlauf_abwarten(dienst):
    """Ein Abruf oder Auftrag, den der Test zuletzt gestartet hat, schreibt sonst noch in den Ordner, während er gelöscht wird."""
    if dienst.browser_sperre.acquire(timeout=10):
        dienst.browser_sperre.release()


@unittest.skipIf(sync_playwright is None, "Playwright fehlt")
class Oberflaeche(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = browser_starten(cls.pw)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        self.anbieter = Anbieter()
        self.dienst = Dienst(ordner.name, geheim=geheim.Speicherintern(), jetzt_fn=lambda: JETZT, buchen_fn=self.anbieter)
        self.dienst.erststart_quittieren()  # der Hinweis beim ersten Start hat einen eigenen Test; sonst verdeckt er jede Ansicht
        patcher = patch.object(mensamax, "lesen", self.anbieter.lesen)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(browserlauf_abwarten, self.dienst)  # nach dem Server, vor dem Simulator und dem Ordner
        self.http, self.app, _ = server.starten(self.dienst)
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)

    def aendern(self, eingabe):
        """Bearbeitet ein vorhandenes Kind wie die Oberfläche: mit der Kennung des gerade geöffneten Stands."""
        zuordnung = {k["id"]: k["zuordnung"] for k in self.dienst.kinder_json()}.get(eingabe["kind"])
        return self.dienst.kind_speichern({**eingabe, **({"zuordnung": zuordnung} if zuordnung else {})})

    def kinder_anlegen(self):
        for kind, name in (("anna", "Anna"), ("ben", "Ben")):
            self.dienst.kind_speichern({"kind": kind, "name": name, "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                        "benutzer": f"{kind}-test", "kennwort": f"kennwort-{kind}"})
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [mensamax.montag(date(2026, 11, 30)), MONTAG])

    def seite(self, breite, woche="2026-12-07"):
        """Öffnet die Oberfläche; die meisten Tests arbeiten mit der Woche ab Montag 07.12. (woche=None: es bleibt bei der aktuellen Woche)."""
        kontext = self.browser.new_context(viewport=BREITEN[breite])
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.set_default_timeout(8000)
        seite.goto(self.app.startadresse())
        if woche:
            self.zur_woche(seite, woche)
        return seite

    def zur_woche(self, seite, woche="2026-12-07"):
        """Öffnet eine Woche über die Übersicht (wie ein Klick darauf). Ohne Kind gibt es keine Wochen: dann bleibt alles stehen."""
        try:
            seite.locator(f'[data-montag="{woche}"]').wait_for(timeout=2500)
        except Exception:
            return
        seite.locator(f'[data-montag="{woche}"]').click()
        seite.locator(f'[data-montag="{woche}"][aria-current="true"]').wait_for()

    def kinder_oeffnen(self, seite):
        seite.get_by_role("link", name="Einstellungen").click()
        seite.get_by_role("link", name="Kinder", exact=True).click()

    def kein_seitwaerts_scrollen(self, seite):
        self.assertTrue(seite.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))

    def test_fortschritt_grosser_auftrag(self):
        weiter = threading.Event()
        self.anbieter.beim_klick = lambda kind, tag: weiter.wait(25) if len(self.anbieter.gesendet) == 40 else None
        self.kinder_anlegen()
        wochen = [MONTAG + timedelta(weeks=i) for i in range(12)]
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, wochen)
        seite = self.seite("pc")
        seite.get_by_role("radio", name="12 Wochen", exact=True).check()
        expect(seite.locator("tr.wochenzeile")).to_have_count(12)
        seite.locator("#aktion").click()
        expect(seite.locator("#bestaetigen")).to_contain_text("120 Essen bestellen")
        seite.locator("#bestaetigen").click()
        try:
            seite.get_by_role("button", name="41 von 120 bearbeitet").wait_for(timeout=20000)
        finally:
            weiter.set()
        seite.get_by_role("heading", name="Ergebnis").wait_for(timeout=30000)
        self.assertEqual(len(self.anbieter.aufrufe), 3)
        self.assertEqual(len(set(self.anbieter.gesendet)), 120)

    def test_fristen_in_einstellungen_speichern_und_loeschen(self):
        for breite in BREITEN:
            with self.subTest(breite=breite):
                seite = self.seite(breite, woche=None)
                hauptmenue = seite.get_by_role("navigation", name="Hauptmenü")
                expect(hauptmenue.get_by_role("link", name="Kinder")).to_have_count(0)
                expect(hauptmenue.get_by_role("link", name="Automatik")).to_be_visible()
                einstellungen = hauptmenue.get_by_role("link", name="Einstellungen")
                expect(seite.get_by_role("link", name="Kinder")).to_have_attribute("aria-current", "page")
                expect(einstellungen).to_have_attribute("aria-current", "page")
                expect(einstellungen.locator("svg.symbol")).to_be_visible()
                seite.get_by_role("link", name="Fristen").click()
                expect(seite.get_by_role("link", name="Fristen")).to_have_attribute("aria-current", "page")
                expect(seite.get_by_role("heading", name="Einstellungen", level=1)).to_be_visible()
                expect(einstellungen).to_have_attribute("aria-current", "page")
                if breite == "handy":
                    symbole = seite.locator(".navigation svg").all()
                    self.assertEqual(len({symbol.bounding_box()["y"] for symbol in symbole}), 1)
                expect(seite.get_by_role("link", name="MensaMax öffnen")).to_have_count(0)
                infos = seite.get_by_role("link", name="MensaMax Infos")
                infos.click()
                expect(infos).to_have_attribute("aria-current", "page")
                expect(einstellungen).to_have_attribute("aria-current", "page")
                expect(seite.get_by_role("button", name="Fristen speichern")).to_have_count(0)
                expect(seite.get_by_role("heading", name="Kontakt")).to_be_visible()
                self.kein_seitwaerts_scrollen(seite)
                self.assertEqual(seite.get_by_role("link", name="MensaMax öffnen").get_attribute("href"),
                                 "https://mensahaus.de/mensamax/index.aspx")
                neu = seite.get_by_role("link", name="Changelog", exact=True)
                neu.click()
                expect(neu).to_have_attribute("aria-current", "page")
                expect(einstellungen).to_have_attribute("aria-current", "page")
                expect(seite.get_by_text(f"Installiert ist Version {__version__}.")).to_be_visible()
                eintraege = seite.locator('[data-version="0.1.0"] li').filter(visible=True)
                expect(eintraege).to_have_count(1)
                technisch = seite.get_by_label("Technische Änderungen anzeigen")
                expect(technisch).not_to_be_checked()
                technisch.check()
                expect(eintraege).to_have_count(3)
                expect(seite.get_by_role("heading", name="Nächste Version")).to_have_count(0)
                self.kein_seitwaerts_scrollen(seite)
                seite.get_by_role("link", name="Fristen").click()
                tage = seite.get_by_label("Kalendertage vor dem Essen (0 bis 14)")
                uhr = seite.get_by_label("Bis Uhrzeit")
                tage.nth(0).fill("2")
                uhr.nth(0).fill("09:30")
                tage.nth(1).fill("1")
                uhr.nth(1).fill("08:00")
                seite.get_by_role("button", name="Fristen speichern").click()
                seite.get_by_text("Fristen gespeichert.").wait_for()
                seite.reload()
                self.assertEqual(tage.nth(0).input_value(), "2")
                self.assertEqual(uhr.nth(1).input_value(), "08:00")
                self.kein_seitwaerts_scrollen(seite)
                for feld in (tage.nth(0), tage.nth(1), uhr.nth(0), uhr.nth(1)):
                    feld.fill("")
                seite.get_by_role("button", name="Fristen speichern").click()
                seite.get_by_text("Fristen gespeichert.").wait_for()
                self.assertIsNone(self.dienst.einstellungen.bestellen_tage_vorher)

    def test_einrichtung_legt_kind_an_und_zeigt_kein_kennwort(self):
        for breite in BREITEN:
            with self.subTest(breite=breite):
                self.setUp()  # frischer Dienst je Breite
                seite = self.seite(breite)
                seite.get_by_role("button", name="Kind hinzufügen").click()
                for name, wert in (("kind", "anna"), ("name", "Anna"), ("projekt", "Testprojekt"), ("einrichtung", "KitaSonne"),
                                   ("benutzer", "anna-test"), ("kennwort", "geheim-xyz")):
                    seite.locator(f'dialog [name="{name}"]').fill(wert)
                seite.get_by_role("button", name="Speichern").click()
                seite.get_by_text("Kennwort gespeichert").wait_for()
                self.assertNotIn("geheim-xyz", seite.content())
                self.assertNotIn("geheim-xyz", json.dumps(self.dienst.status()))
                self.kein_seitwaerts_scrollen(seite)

    @staticmethod
    def png(breite, hoehe, farbe):
        """Kleines erfundenes Bild; farbe(x, y) liefert (r, g, b)."""
        teil = lambda art, daten: struct.pack(">I", len(daten)) + art + daten + struct.pack(">I", zlib.crc32(art + daten))  # noqa: E731
        zeilen = b"".join(b"\0" + b"".join(bytes(farbe(x, y)) for x in range(breite)) for y in range(hoehe))
        return b"\x89PNG\r\n\x1a\n" + teil(b"IHDR", struct.pack(">IIBBBBB", breite, hoehe, 8, 2, 0, 0, 0)) + teil(b"IDAT", zlib.compress(zeilen)) + teil(b"IEND", b"")

    def test_farbe_und_foto_eines_kindes_einstellen(self):
        self.kinder_anlegen()
        bild = self.png(60, 120, lambda x, y: (220, 30, 30) if y < 60 else (30, 30, 220))  # Hochformat: oben rot, unten blau
        mitte = """(e) => new Promise((fertig) => { const b = new Image(); b.onload = () => { const c = document.createElement("canvas"); c.width = b.width; c.height = b.height;
            const s = c.getContext("2d"); s.drawImage(b, 0, 0); fertig([b.width, b.height, ...[0.05, 0.95].map((y) => { const p = s.getImageData(b.width / 2, b.height * y, 1, 1).data; return p[0] > p[2] ? "rot" : "blau"; })]); }; b.src = e.src; })"""
        for breite in BREITEN:
            with self.subTest(breite=breite):
                self.dienst.kind_speichern({"kind": "ben", "name": "Ben", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "ben-test", "farbe": None, "foto": None,
                                            "zuordnung": self.dienst.kinder_json()[1]["zuordnung"]})
                seite = self.seite(breite, None)
                seite.goto(seite.url.split("#")[0] + "#/kinder")
                seite.get_by_role("button", name="Ändern").nth(1).click()
                probe = seite.locator("dialog .foto-probe .kuerzel")
                expect(probe).to_have_class(re.compile("farbe-orange"))  # Vorgabe nach der Reihenfolge
                seite.get_by_role("radio", name="Grün").check()
                expect(probe).to_have_class(re.compile("farbe-gruen"))
                datei = seite.locator("[data-foto-datei]")
                datei.set_input_files({"name": "x.jpg", "mimeType": "image/jpeg", "buffer": b"kein Bild"})
                expect(seite.locator(".foto-meldung")).to_contain_text("lässt sich nicht öffnen")
                datei.set_input_files({"name": "x.png", "mimeType": "image/png", "buffer": bild})
                self.assertEqual(probe.locator("img").evaluate(mitte), [192, 192, "rot", "blau"])  # die Mitte des Bildes
                expect(seite.locator(".foto-meldung")).to_be_hidden()
                flaeche = seite.locator(".foto-flaeche")
                flaeche.scroll_into_view_if_needed()
                kasten = flaeche.bounding_box()
                x, y = kasten["x"] + kasten["width"] / 2, kasten["y"] + kasten["height"] / 2
                seite.mouse.move(x, y)
                seite.mouse.down()
                seite.mouse.move(x, y + 150, steps=3)  # nach unten gezogen: der obere Teil des Bildes kommt in den Ausschnitt
                seite.mouse.up()
                self.assertEqual(probe.locator("img").evaluate(mitte)[2:], ["rot", "rot"])
                self.kein_seitwaerts_scrollen(seite)
                self.assertTrue(seite.locator("#fenster form").evaluate("(f) => [...f.children].every((e) => e.getBoundingClientRect().right <= f.getBoundingClientRect().right)"))
                self.assertTrue(seite.locator("#fenster").evaluate("(f) => f.scrollWidth <= f.clientWidth"))  # das Fenster selbst lässt sich nicht verschieben
                seite.get_by_role("button", name="Speichern").click()
                expect(seite.locator("#fenster")).to_be_hidden()
                kind = self.dienst.kinder_json()[1]
                self.assertEqual(kind["farbe"], "gruen")
                self.assertLess(len(kind["foto"]), 45000)
                expect(seite.locator("#inhalt .kuerzel.farbe-gruen.mit-foto img")).to_have_count(1)
                seite.goto(seite.url.split("#")[0] + "#/woche")
                self.zur_woche(seite, "2026-12-07")
                expect(seite.locator(".wochenblock.zeigt .kuerzel.farbe-gruen.mit-foto img")).to_have_count(1)
                expect(seite.locator(".wochenblock.zeigt .kuerzel.farbe-blau")).to_have_text("A")
                # Entfernen und zurück zur Vorgabe
                seite.goto(seite.url.split("#")[0] + "#/kinder")
                seite.get_by_role("button", name="Ändern").nth(1).click()
                seite.get_by_role("button", name="Foto entfernen").click()
                seite.get_by_role("radio", name="Automatisch").check()
                seite.get_by_role("button", name="Speichern").click()
                expect(seite.locator("#fenster")).to_be_hidden()
                self.assertEqual([self.dienst.kinder_json()[1][f] for f in ("farbe", "foto")], [None, None])

    def test_speichern_wartet_auf_ein_foto_das_noch_geoeffnet_wird(self):
        # Review PR #51: Ein großes Foto ging ohne Meldung verloren, wenn man sofort speicherte.
        self.kinder_anlegen()
        seite = self.seite("handy", None)
        seite.goto(seite.url.split("#")[0] + "#/kinder")
        seite.evaluate("""() => { const echt = window.createImageBitmap; window.createImageBitmap = async (...a) => {
            await new Promise((weiter) => { window.oeffnen = weiter; }); return echt(...a); }; }""")
        foto = {"name": "x.png", "mimeType": "image/png", "buffer": self.png(40, 40, lambda x, y: (220, 30, 30))}
        kaputt = {"name": "x.jpg", "mimeType": "image/jpeg", "buffer": b"kein Bild"}

        def waehlen(datei, knopf):
            seite.get_by_role("button", name="Ändern").nth(1).click()
            seite.locator("[data-foto-datei]").set_input_files(datei)
            expect(seite.locator(".foto-meldung")).to_have_text("Foto wird geöffnet …")
            seite.locator("#fenster").get_by_role("button", name=knopf).click()
            if knopf == "Speichern":
                expect(seite.locator("#fenster")).to_be_visible()
        waehlen(kaputt, "Speichern")
        seite.evaluate("window.oeffnen()")
        expect(seite.locator(".foto-meldung")).to_contain_text("lässt sich nicht öffnen")
        expect(seite.locator("#fenster")).to_be_visible()  # nichts gespeichert, das Formular bleibt
        seite.locator("#fenster").get_by_role("button", name="Abbrechen").click()
        waehlen(foto, "Speichern")
        seite.locator("#fenster").get_by_role("button", name="Abbrechen").click()  # abgebrochen, bevor das Foto offen war
        seite.evaluate("window.oeffnen()")
        seite.evaluate("new Promise((f) => setTimeout(f, 100))")
        self.assertIsNone(self.dienst.kinder_json()[1]["foto"])
        waehlen(foto, "Speichern")
        seite.evaluate("window.oeffnen()")
        expect(seite.locator("#fenster")).to_be_hidden()
        self.assertTrue(self.dienst.kinder_json()[1]["foto"])

    def test_automatische_farbe_weicht_gewaehlten_aus(self):
        self.kinder_anlegen()
        self.dienst.kind_speichern({"kind": "ben", "name": "Ben", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "ben-test", "farbe": "blau",
                                    "zuordnung": self.dienst.kinder_json()[1]["zuordnung"]})
        seite = self.seite("pc")
        self.assertEqual(seite.locator(".wochenblock.zeigt .kuerzel").evaluate_all("(k) => k.map((e) => e.className.match(/farbe-\\w+/)[0])"), ["farbe-orange", "farbe-blau"])

    def test_kuerzel_wird_aus_dem_namen_gebildet_und_vereinheitlicht(self):
        """Großbuchstaben, Umlaute und Leerzeichen im Namen oder im Kürzel führen nicht zur Ablehnung (erfundene Kinder)."""
        seite = self.seite("pc")
        for name, kuerzel, erwartet in (("Lena Müller", None, "lena-mueller"), ("Jonas", "Jonas K.", "jonas-k")):
            with self.subTest(name=name):
                seite.get_by_role("button", name="Kind hinzufügen").click()
                seite.locator('dialog [name="name"]').fill(name)
                if kuerzel is None:
                    self.assertEqual(seite.locator('dialog [name="kind"]').input_value(), erwartet)
                else:
                    seite.locator('dialog [name="kind"]').fill(kuerzel)
                for feld, wert in (("projekt", "Testprojekt"), ("einrichtung", "KitaSonne"), ("benutzer", f"{erwartet}-test"),
                                   ("kennwort", "erfunden-xyz")):
                    seite.locator(f'dialog [name="{feld}"]').fill(wert)
                seite.get_by_role("button", name="Speichern").click()
                seite.get_by_role("heading", name=name).wait_for()
                self.assertIn(erwartet, [k["id"] for k in self.dienst.kinder_json()])
        self.assertEqual(seite.evaluate("kuerzelAus('Émile-Zoë  Straß!')"), "emile-zoe-strass")
        self.assertEqual(seite.evaluate("kuerzelAus('A'.repeat(29) + ' Bcd')"), "a" * 29)  # gekürzt auf 30, ohne Bindestrich am Ende
        self.assertEqual(seite.evaluate("kuerzelAus('B'.repeat(40))"), "b" * 30)

    def test_bestellen_mit_vorschau_nur_gewaehlter_tag_beider_kinder(self):
        self.kinder_anlegen()
        for breite in BREITEN:
            with self.subTest(breite=breite):
                self.setUp()  # frischer Dienst je Breite
                self.kinder_anlegen()
                seite = self.seite(breite)
                seite.locator('[id="w-anna|2026-12-07"]').check()
                seite.locator('[id="w-ben|2026-12-08"]').check()
                self.kein_seitwaerts_scrollen(seite)
                seite.locator("#aktion").click()
                seite.get_by_role("button", name="2 Essen bestellen").wait_for()
                self.assertEqual(self.anbieter.gesendet, [])  # Vorschau sendet nichts
                seite.get_by_role("button", name="2 Essen bestellen").click()
                seite.get_by_text("Von MensaMax bestätigt").wait_for()
                self.assertEqual(sorted((k, t.isoformat()) for k, t, _ in self.anbieter.gesendet), [("anna", "2026-12-07"), ("ben", "2026-12-08")])
                seite.get_by_role("button", name="Schließen", exact=True).click()
                seite.get_by_text("Bestellt", exact=True).first.wait_for()
                self.kein_seitwaerts_scrollen(seite)

    def test_beenden_fragt_vorher_und_zeigt_danach_den_hinweis(self):
        for breite in BREITEN:
            with self.subTest(breite=breite):
                self.setUp()
                seite = self.seite(breite)
                seite.get_by_role("link", name="Automatik").click()  # ein Eintrag im Verlauf für „Zurück“ weiter unten
                seite.locator("#auto-speichern").wait_for()
                seite.get_by_role("button", name="LunchLoop beenden").click()
                seite.get_by_role("button", name="Abbrechen").click()

                self.assertFalse(self.app.beenden.is_set())
                seite.get_by_role("button", name="LunchLoop beenden").click()
                expect(seite.get_by_role("dialog")).to_contain_text("Aufgabenplanung")
                seite.get_by_role("button", name="Beenden", exact=True).click()
                expect(seite.locator("#inhalt")).to_contain_text("LunchLoop ist beendet")
                self.assertTrue(self.app.beenden.is_set())
                expect(seite.get_by_role("button", name="LunchLoop beenden")).to_be_hidden()
                expect(seite.locator("#darstellung")).to_be_hidden()
                seite.go_back()  # vorherige Ansicht (nur die Adresse ändert sich): kein Neuladen, kein Verbindungsfehler
                expect(seite).not_to_have_url(re.compile("#/automatik"))
                expect(seite.locator("#inhalt")).to_contain_text("LunchLoop ist beendet")
                expect(seite.locator("#banner")).to_be_hidden()
                self.kein_seitwaerts_scrollen(seite)

    def test_sammelkaesten_ohne_waehlbare_tage_verschwinden_und_es_gibt_keine_anzeigefilter(self):
        # Bastian: Anzeigefilter braucht es nicht; ein gesperrtes Sammelkästchen soll nicht tot aussehen.
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.get_by_role("radio", name="2 Wochen", exact=True).check()
        seite.locator("tr.wochenzeile").nth(1).wait_for()
        self.assertEqual(seite.get_by_role("radio", name=re.compile("Nur offene|Nur bestellte|Anderes Menü|Alle Tage")).count(), 0)
        for knopf in ("Alle offenen", "Alle bestellten"):
            self.assertEqual(seite.get_by_role("button", name=knopf).count(), 0)  # die Knöpfe gibt es nicht mehr (Bastian, 18.12.)
        ben = seite.get_by_label("Ben: alle Tage wählen")
        self.assertTrue(ben.is_visible())
        seite.locator('[data-kind-chip="ben"]').uncheck()  # Ben ist nicht mehr gewählt: unter seiner Spalte ist nichts wählbar
        expect(ben).to_be_disabled()
        self.assertFalse(ben.is_visible())  # das gesperrte Kästchen verschwindet, statt tot zu wirken
        self.assertTrue(seite.get_by_label("Anna: alle Tage wählen").is_visible())

    def test_automatik_erklaert_zeitpunkt_und_ob_die_app_laufen_muss(self):
        # Bastian: ein Erklärtext, wie und wann die Automatik läuft.
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.get_by_role("link", name="Automatik").click()
        text = seite.locator("#auto-erklaerung")
        text.wait_for()
        for teil in ("Jeden Montag ab 6:30 Uhr", "Muss die App laufen?", "Windows-Aufgabe", "nie ab", "Höchstpreis", "in LunchLoop abbestellt hast"):
            expect(text).to_contain_text(teil)
        expect(text).to_contain_text("4 Wochen nach der laufenden")  # Standard: vier Wochen im Voraus
        seite.locator("#auto-wochen").fill("1")
        self.kein_seitwaerts_scrollen(seite)

    def test_vorschau_ist_eine_wochenliste_mit_kosten_und_nennt_nur_abweichungen(self):
        # Wunsch vom 24.12.2026: ein Quadrat je Kind und Tag wie in der Übersicht, Wiederholtes nur einmal, Abweichungen ohne Aufklappen sichtbar.
        self.anbieter.zeilen = {"Allergikeressen": ("Seelachs", 420)}
        self.anbieter.preise = {MONTAG + timedelta(days=9): 450}
        self.kinder_anlegen()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG, MONTAG + timedelta(days=7)])
        for breite in BREITEN:
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                self.eigener_zeitraum(seite, "2026-12-07", "2026-12-18")
                seite.locator('[data-menue-wahl="anna|2026-12-08"]').click()
                self.menue_uebernehmen(seite, "Allergikeressen")
                self.offene_waehlen(seite)
                seite.locator("#aktion").click()
                fenster = seite.locator("dialog[open]")
                expect(fenster.locator("[data-tag]")).to_have_count(20)
                seite.wait_for_function("() => document.getAnimations().length === 0")
                expect(fenster.locator(".v-grund")).to_have_text("Tagesessen Kita · je 3,80 €")
                expect(fenster.locator(".v-hinweise li")).to_have_text(["Anna Di 8.: Allergikeressen · Seelachs · 4,20 €", "Anna Mi 16.; Ben Mi 16.: 4,50 € statt sonst 3,80 €"])
                expect(fenster.locator(".v-summe")).to_have_text(["10 Essen · 38,40 €", "10 Essen · 39,40 €"])
                expect(fenster.locator(".einzelheiten:visible")).to_have_count(0)
                self.assertLess(fenster.locator(".wochenblock").first.bounding_box()["height"], 210)
                if breite != "pc":
                    self.assertTrue(fenster.locator("[data-tag], .v-kindwoche").evaluate_all("f => f.every((q) => q.getBoundingClientRect().height >= 44)"))
                    self.assertTrue(fenster.locator("[data-tag]").evaluate_all("f => f.every((q) => q.getBoundingClientRect().width >= 44)"))
                self.assertTrue(fenster.locator(".v-liste").evaluate("l => l.scrollWidth <= l.clientWidth"))

                # Ein Tipp auf das Quadrat wählt den Tag ab, einer auf das Zeichen die ganze Woche des Kindes; Zahl und Summe folgen.
                tag = fenster.locator('[data-tag="ben|2026-12-07"]')
                tag.click()
                expect(tag.locator("input")).not_to_be_checked()
                expect(tag.locator(".wahl-marke")).to_be_hidden()
                fenster.locator(".v-kindwoche").nth(2).click()
                expect(fenster.locator(".v-summe")).to_have_text(["9 Essen · 34,60 €", "5 Essen · 19,70 €"])
                expect(seite.locator("#bestaetigen")).to_have_text("14 Essen bestellen (54,30 €)")
                self.assertTrue(fenster.get_by_role("checkbox", name="KW 50 · bestellen").evaluate("k => k.indeterminate"))

                kopf = fenster.get_by_role("button", name="KW 50, 07.12. bis 11.12.: 9 Essen, 34,60 €. Einzelheiten")
                kopf.click()
                expect(kopf).to_have_attribute("aria-expanded", "true")
                liste = fenster.locator(".einzelheiten").first
                expect(liste.locator('[data-einzel="anna|2026-12-08"]')).to_have_text("Anna: Seelachs · Allergikeressen4,20 €")
                expect(liste.locator('[data-einzel="ben|2026-12-07"]')).to_contain_text("abgewählt")
                expect(liste.locator('[data-einzel="anna|2026-12-09 ben|2026-12-09"]')).to_contain_text("3,80 €")
                tag.click()  # wieder angewählt: die offenen Einzelheiten folgen
                expect(liste).not_to_contain_text("abgewählt")
        self.assertEqual(self.anbieter.gesendet, [])

    def test_vorschau_zeigt_tage_ohne_aktion_gesperrt_mit_grund(self):
        self.kinder_anlegen()
        seite = self.seite("handy")

        def frist(route):  # die Frist lief ab, während das Fenster offen war
            antwort = route.fetch()
            daten = antwort.json()
            daten["kinder"][0]["tage"][0].update(art="pruefen", text="Bestellfrist abgelaufen")
            daten["kinder"][1]["tage"][0].update(text="noch kein Gericht angezeigt, Bestellen möglich")
            route.fulfill(response=antwort, json=daten)
        seite.route("**/api/vorschau", frist)
        for kind in ("anna", "ben"):
            seite.locator(f'[id="w-{kind}|2026-12-07"]').check()
        seite.locator("#aktion").click()
        fenster = seite.locator("dialog[open]")
        expect(fenster.locator(".v-hinweise li")).to_have_text(["Anna Mo 7.: Nichts tun: Bestellfrist abgelaufen", "Ben Mo 7.: noch kein Gericht angezeigt, Bestellen möglich"])
        self.assertNotIn("gewaehlt", fenster.locator('[data-tag="anna|2026-12-07"]').get_attribute("class").split())
        expect(fenster.locator('[data-tag="anna|2026-12-07"] .wahl-marke')).to_have_count(0)
        expect(fenster.locator(".v-summe")).to_have_text("1 Essen · 3,80 €")

    def test_vorschau_nennt_die_kinder_auch_bei_gleichem_buchstaben_und_ungelesenen_tagen(self):
        # Review PR #58: In den Zeilen steht nur ein Buchstabe, und ohne Guthabenblock stand kein Name im Fenster.
        self.kinder_anlegen()
        self.dienst.kind_speichern({"kind": "ben", "name": "Anton", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "ben-test",
                                    "zuordnung": self.dienst.speicher.mensamax_zuordnungen()["ben"]})
        for breite in BREITEN:
            with self.subTest(breite=breite):
                seite = self.seite(breite, "2026-12-14")
                for kind in ("anna", "ben"):
                    seite.locator(f'[id="w-{kind}|2026-12-14"]').check()
                seite.locator("#aktion").click()
                legende = seite.locator("#wochen-lesen .v-legende > span")
                expect(legende).to_have_text(["AAnna", "AAnton"])
                zeichen = seite.locator("#wochen-lesen .v-kindwoche .kuerzel")
                self.assertEqual(legende.locator(".kuerzel").evaluate_all("z => z.map((k) => getComputedStyle(k).backgroundColor)"),
                                 zeichen.evaluate_all("z => z.map((k) => getComputedStyle(k).backgroundColor)"))
                self.assertTrue(seite.locator(".v-liste").evaluate("l => l.scrollWidth <= l.clientWidth"))

    def test_vorschau_beim_abbestellen_nennt_gericht_menue_und_fehlenden_preis(self):
        # Review PR #58: Das Gericht ist aus der Übersicht bekannt, das Standardmenü steht nur bei Kindern mit einem Tag damit, ein fehlender Preis nennt Kind und Tag.
        self.menues_bestellen()
        seite = self.seite("handy")

        def ohne_preis(route):
            antwort = route.fetch()
            daten = antwort.json()
            daten["kinder"][0]["tage"][1]["preis_cent"] = None
            daten["ohne_preis"] = 1
            route.fulfill(response=antwort, json=daten)
        seite.route("**/api/vorschau", ohne_preis)
        for schluessel in ("anna|2026-12-07", "anna|2026-12-08", "ben|2026-12-07"):
            seite.locator(f'[id="w-{schluessel}"]').check()
        seite.locator("#aktion").click()
        teil = seite.locator("#wochen-abbestellen")
        expect(teil.locator(".v-grund")).to_have_text("Anna: Tagesessen Kita · je 3,80 €")
        expect(teil.locator(".v-hinweise li")).to_have_text(["Ben Mo 7.: Allergikeressen · Seelachs · 4,20 €", "Anna Di 8.: Preis nicht erkennbar"])
        teil.locator(".block-kopf").click()
        expect(teil.locator('[data-einzel="anna|2026-12-07"]')).to_contain_text("Nudeln")
        expect(teil.locator('[data-einzel="ben|2026-12-07"]')).to_contain_text("Seelachs")
        expect(teil).not_to_contain_text("Gericht nicht bekannt")
        self.assertEqual(self.anbieter.gesendet, [])

    def test_vorschau_feste_aktionen_und_klick_daneben(self):
        self.kinder_anlegen()
        for breite, thema in (("pc", "light"), ("handy", "dark")):
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                seite.emulate_media(color_scheme=thema)
                self.offene_waehlen(seite)
                seite.locator('[data-montag="2026-12-14"]').first.click()
                seite.locator('[data-montag="2026-12-14"][aria-current="true"]').wait_for()
                seite.set_viewport_size({"width": 320, "height": 420} if breite == "handy" else {"width": 1280, "height": 300})  # so niedrig, dass die Liste scrollt
                for _ in range(2):
                    seite.locator("#aktion").click()
                    liste = seite.locator("dialog[open] .v-liste")
                    expect(liste.locator("[data-tag]")).to_have_count(10)
                    seite.wait_for_function("() => document.getAnimations().length === 0")  # das Fenster steht (am Handy gleitet es von unten herein)
                    self.assertTrue(liste.evaluate("l => l.scrollWidth <= l.clientWidth && l.scrollHeight > l.clientHeight"))
                    knoepfe = seite.locator(".v-aktionen")
                    leiste = knoepfe.bounding_box()
                    liste.evaluate("l => l.scrollTop = l.scrollHeight")
                    self.assertEqual(leiste, knoepfe.bounding_box())
                    letzter = liste.locator(".v-abwahl").last
                    box = letzter.bounding_box()
                    self.assertLessEqual(box["y"] + box["height"], leiste["y"])
                    letzter.click(trial=True)
                    for knopf in knoepfe.locator("button").all():
                        expect(knopf).to_be_in_viewport(ratio=1)
                    seite.mouse.click(2, 2)
                    expect(seite.locator("dialog[open]")).to_have_count(0)
                filter_aufklappen(seite)
                seite.locator("#eigener-zeitraum").click()
                expect(seite.locator("#kalender")).to_be_visible()
                seite.mouse.click(2, 2)
                expect(seite.locator("#kalender")).to_be_hidden()
                self.assertEqual(seite.evaluate("zustand.auswahl.size"), 10)
                self.assertFalse(self.anbieter.bestellt)

    def wahl(self, seite):
        return seite.evaluate("[zustand.von, zustand.spanne, zustand.eigen, [...zustand.kinderAus], [...zustand.wochentageAus], zustand.auswahl.size]")

    def filter_stellen(self, seite):
        """Zwei Wochen, ohne Ben und ohne Freitag, mit einem angehakten Tag."""
        filter_aufklappen(seite)
        seite.locator('#zeitraum-wahl .chip:has(input[value="2"])').click()
        expect(seite.locator("tr.wochenzeile")).to_have_count(2)
        seite.locator('.chip:has([data-kind-chip="ben"])').click()
        seite.locator('.chip:has([data-wochentag="fr"])').click()
        seite.evaluate("zustand.auswahl.add('anna|2026-12-08')")

    def test_zeitraum_und_filter_bleiben_beim_neuladen(self):
        # Rückmeldung des Nutzers vom 25.12.2026: Nach dem Aktualisieren der Seite waren die Filter weg.
        self.kinder_anlegen()
        for breite in BREITEN:
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                self.filter_stellen(seite)
                gestellt = ["2026-12-07", 2, None, ["ben"], ["fr"]]
                self.assertEqual(self.wahl(seite), [*gestellt, 1])
                for ansicht in ("#/woche", "#/meldungen"):  # auch wenn dazwischen eine andere Seite neu geladen wird
                    seite.evaluate("(a) => { location.hash = a; }", ansicht)
                    seite.reload()
                    seite.reload()
                    seite.evaluate("location.hash = '#/woche'")
                    expect(seite.locator("tr.wochenzeile")).to_have_count(2)
                    self.assertEqual(self.wahl(seite), [*gestellt, 0])
                filter_aufklappen(seite)
                seite.locator("#eigener-zeitraum").click()
                seite.locator('[data-kal="2026-12-09"]').click()
                seite.locator('[data-kal="2026-12-17"]').click()
                seite.locator("#kal-uebernehmen").click()
                expect(seite.locator("#eigener-zeitraum")).to_contain_text("Eigener Zeitraum:")
                seite.reload()
                expect(seite.locator("#eigener-zeitraum")).to_contain_text("Eigener Zeitraum:")
                self.assertEqual(self.wahl(seite), ["2026-12-07", 2, {"von": "2026-12-09", "bis": "2026-12-17"}, ["ben"], ["fr"], 0])
        self.assertFalse(self.anbieter.gesendet)

    def test_gemerkter_zeitraum_veraltet_oder_unbrauchbar(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.filter_stellen(seite)
        seite.reload()
        expect(seite.locator("tr.wochenzeile")).to_have_count(2)
        def neu_laden(wert):
            # Danach schreibt die Seite beim Verlassen nichts mehr: Der Wert steht genau so da.
            seite.evaluate("(w) => { sessionStorage.setItem('lunchloop-essen-wahl', w); Storage.prototype.setItem = Storage.prototype.removeItem = () => {}; }", wert)
            seite.reload()
            seite.locator(".ueberblick").wait_for()
            return self.wahl(seite)
        heute = "2026-11-30"
        basis = {"von": heute, "gewaehltIn": heute, "spanne": 2, "eigen": None, "kinderAus": ["ben"], "wochentageAus": ["fr"]}
        # Seit einer früheren Woche offen: Der Zeitraum beginnt wieder mit der laufenden. Selbst zurückgeblättert bleibt.
        alt = {"gewaehltIn": "2026-11-16"}
        self.assertEqual(neu_laden(json.dumps({**basis, **alt, "von": "2026-11-23"})), [heute, 2, None, ["ben"], ["fr"], 0])
        self.assertEqual(neu_laden(json.dumps({**basis, **alt, "von": "2026-11-16", "eigen": {"von": "2026-11-17", "bis": "2026-11-20"}})), [heute, 2, None, ["ben"], ["fr"], 0])
        self.assertEqual(neu_laden(json.dumps({**basis, "von": "2026-11-23"})), ["2026-11-23", 2, None, ["ben"], ["fr"], 0])
        for wert in ("kaputt", "[]", json.dumps({**basis, "von": "morgen"}), json.dumps({**basis, "spanne": 99}), json.dumps({**basis, "kinderAus": None})):
            with self.subTest(wert=wert):
                self.assertEqual(neu_laden(wert), [heute, 1, None, [], [], 0])

    def test_neuladen_nach_einem_wochenwechsel_bei_offenem_fenster(self):
        # Review PR #63: Der Abgleich nach dem Wochenende ließ die vergangene Woche wie selbst zurückgeblättert aussehen.
        self.kinder_anlegen()
        def essen(neu=False):
            if neu:
                seite.reload()
            seite.locator(".ueberblick").wait_for()
            seite.evaluate("statusLaden().then(neuLaden)")
            seite.evaluate("neuLaden()")
            return self.wahl(seite)[:2]
        seite = self.seite("pc", woche=None)
        self.assertEqual(essen(), ["2026-11-30", 1])
        self.assertEqual(essen(neu=True), ["2026-11-30", 1])
        self.dienst.jetzt_fest = JETZT + timedelta(weeks=1)
        self.assertEqual(essen(), ["2026-11-30", 1])  # offen bleibt sie stehen wie bisher
        self.assertEqual(essen(neu=True), ["2026-12-07", 1])
        self.assertEqual(essen(neu=True), ["2026-12-07", 1])
        seite.get_by_role("button", name="Woche zurück").click()  # selbst zurückgeblättert bleibt
        seite.wait_for_function("() => zustand.von === '2026-11-30' && !zustand.laedt")
        self.assertEqual(essen(), ["2026-11-30", 1])
        self.assertEqual(essen(neu=True), ["2026-11-30", 1])

    def test_vorschau_abwahl_aktualisiert_preis_und_sendet_nur_den_rest(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        for tag in ("anna|2026-12-07", "ben|2026-12-07", "anna|2026-12-08"):
            seite.locator(f'[id="w-{tag}"]').check()
        self.aktion_waehlen(seite, "beides")
        seite.locator("#aktion").click()
        seite.get_by_role("checkbox", name="Anna Mo., 07.12. · abbestellen").uncheck()
        expect(seite.locator("#bestaetigen")).to_have_text("2 Essen bestellen (7,60 €)")
        seite.get_by_role("checkbox", name="Anna Di., 08.12. · bestellen").uncheck()
        expect(seite.locator("#bestaetigen")).to_have_text("1 Essen bestellen (3,80 €)")
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 3)
        with seite.expect_request("**/api/bestellen") as anfrage:
            seite.locator("#bestaetigen").click()
        self.assertEqual(anfrage.value.post_data_json["tage"], [{"kind": "ben", "datum": "2026-12-07"}])
        expect(seite.locator("#abwahl-frage")).to_have_count(0)
        seite.get_by_text("Von MensaMax bestätigt").wait_for()
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG), ("ben", MONTAG)})

    def test_abwahl_ungelesener_tage_und_letzter_tag_schliesst_ohne_bestellung(self):
        self.kinder_anlegen()
        seite = self.seite("handy")
        filter_aufklappen(seite)
        seite.get_by_role("radio", name="2 Wochen", exact=True).check()
        seite.locator('[id="w-anna|2026-12-14"]').check()
        seite.locator('[id="w-ben|2026-12-07"]').check()
        seite.locator("#aktion").click()
        seite.locator("#wochen-lesen .v-abwahl").click()
        expect(seite.locator("#bestaetigen")).to_have_text("1 Essen bestellen (3,80 €)")
        expect(seite.locator("#wochen-lesen .v-abwahl")).not_to_be_checked()
        seite.locator(".v-abwahl:checked").uncheck()
        expect(seite.locator("#bestaetigen")).to_have_text("Keine Tage gewählt")
        expect(seite.locator("#bestaetigen")).to_be_disabled()
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 2)
        seite.mouse.click(2, 2)
        expect(seite.locator("#abwahl-frage")).to_contain_text("2 Tage wirklich abwählen?")
        seite.get_by_role("button", name="Abwahl übernehmen").click()
        expect(seite.locator("#fenster")).to_be_hidden()
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
        self.assertFalse(self.anbieter.bestellt)

    def test_abwahl_entwurf_zurueck_behalten_und_erneut_anwaehlen(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        for kind in ("anna", "ben"):
            seite.locator(f'[id="w-{kind}|2026-12-07"]').check()
        seite.locator("#aktion").click()
        feld = seite.locator(".v-abwahl").first
        feld.uncheck()
        expect(seite.locator("#bestaetigen")).to_have_text("1 Essen bestellen (3,80 €)")
        seite.get_by_role("button", name="Abbrechen").click()
        expect(seite.locator("#abwahl-frage")).to_contain_text("1 Tag wirklich abwählen?")
        self.assertEqual(seite.locator("#abwahl-frage .f-fuss button").all_inner_texts(), ["Zurück zur Vorschau", "Bisherige Auswahl behalten", "Abwahl übernehmen"])
        seite.get_by_role("button", name="Zurück zur Vorschau").click()
        expect(feld).not_to_be_checked()
        feld.check()
        expect(seite.locator("#bestaetigen")).to_have_text("2 Essen bestellen (7,60 €)")
        seite.set_viewport_size({"width": 375, "height": 760})  # am Handy nebeneinander (Review PR #73)
        self.assertEqual(seite.evaluate("(() => { const [a, b] = [...document.querySelectorAll('.v-aktionen button')].map((k) => k.getBoundingClientRect()); return a.right <= b.left; })()"), True)
        seite.keyboard.press("Escape")
        expect(seite.locator("dialog[open]")).to_have_count(0)
        seite.locator("#aktion").click()
        feld.uncheck()
        seite.get_by_role("button", name="Abbrechen", exact=True).click()
        seite.get_by_role("button", name="Bisherige Auswahl behalten").click()
        expect(seite.locator("dialog[open]")).to_have_count(0)
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 2)
        self.assertFalse(self.anbieter.bestellt)

    def test_abwahl_nur_die_letzte_vorschau_gilt_und_fehler_sperrt_bestellung(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        for kind in ("anna", "ben"):
            seite.locator(f'[id="w-{kind}|2026-12-07"]').check()
        seite.locator("#aktion").click()
        feld = seite.locator(".v-abwahl").first
        feld.wait_for()
        gehalten = []
        seite.route("**/api/vorschau", lambda route: gehalten.append(route), times=1)
        feld.uncheck()
        self.warten_auf(seite, gehalten)
        expect(seite.locator("#bestaetigen")).to_be_disabled()
        feld.check()
        expect(seite.locator("#bestaetigen")).to_have_text("2 Essen bestellen (7,60 €)")
        with seite.expect_response("**/api/vorschau"):
            gehalten[0].continue_()
        expect(seite.locator("#bestaetigen")).to_have_text("2 Essen bestellen (7,60 €)")
        seite.route("**/api/vorschau", lambda route: route.fulfill(status=500, json={"fehler": "Kein aktueller Stand."}))
        feld.uncheck()
        expect(seite.locator("#bestaetigen")).to_have_text("Vorschau nicht möglich")
        expect(seite.locator("#bestaetigen")).to_be_disabled()
        expect(seite.locator("#fenster")).to_contain_text("Kein aktueller Stand.")
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 2)
        self.assertFalse(self.anbieter.gesendet)

    def test_vorschau_abbrechen_sendet_nichts(self):
        self.kinder_anlegen()
        seite = self.seite("handy")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator("#aktion").click()
        seite.get_by_role("button", name="Abbrechen").click()
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abbestellen_nur_gewaehltes_kind(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        self.aktion_waehlen(seite, "abbestellen")
        seite.locator("#aktion").click()
        seite.get_by_role("button", name="1 Essen abbestellen").click()
        seite.get_by_text("Von MensaMax bestätigt").wait_for()
        self.assertEqual(self.anbieter.bestellt, {("ben", MONTAG)})

    def test_gemischte_auswahl_bestellt_und_bestellt_ab_je_mit_eigener_zahl(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()  # bestellt: zum Abbestellen
        seite.locator('[id="w-ben|2026-12-07"]').check()  # nicht bestellt: zum Bestellen
        self.assertIn("1 bestellen", seite.locator("#aktion").get_attribute("aria-label"))  # der Hauptknopf bestellt, abbestellen steht im Menü des Pfeils
        self.assertIn("1 Tag", seite.locator("#modus-abbestellen").get_attribute("aria-label"))
        self.assertIn("Abbestellen", seite.locator("#modus-abbestellen").get_attribute("aria-label"))
        seite.locator("#aktion").click()
        seite.get_by_role("button", name="1 Essen bestellen").click()
        seite.get_by_text("Von MensaMax bestätigt").wait_for()
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG), ("ben", MONTAG)})  # Anna blieb unberührt
        seite.get_by_role("button", name="Schließen", exact=True).click()
        seite.locator("#aktion").wait_for()
        self.assertEqual(seite.evaluate("[...zustand.auswahl]"), ["anna|2026-12-07"])  # die Auswahl zum Abbestellen bleibt stehen
        expect(seite.locator("#aktion")).to_have_attribute("aria-label", re.compile(r"^1 abbestellen"))  # nur noch Abbestellen übrig: der Hauptknopf zeigt es von selbst
        expect(seite.locator("#modus-bestellen")).to_be_disabled()

    def test_einzelner_bestellter_tag_laesst_sich_abbestellen(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("anna", MONTAG + timedelta(days=1))}
        self.kinder_anlegen()
        seite = self.seite("handy")
        seite.locator('[id="w-anna|2026-12-08"]').check()
        self.aktion_waehlen(seite, "abbestellen")
        seite.locator("#aktion").click()
        seite.get_by_role("button", name="1 Essen abbestellen").click()
        seite.get_by_text("Von MensaMax bestätigt").wait_for()
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG)})

    def test_leiste_ohne_auswahl_bestellt_nur_ab_was_in_der_woche_bestellt_ist(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.assertIn("offene bestellen", seite.locator("#aktion").get_attribute("aria-label"))  # ohne Wahl nie von selbst abbestellen
        self.assertIn("2 Tage", seite.locator("#modus-abbestellen").get_attribute("aria-label"))
        self.aktion_waehlen(seite, "abbestellen")
        self.assertIn("2 bestellte abbestellen", seite.locator("#aktion").get_attribute("aria-label"))
        seite.locator("#aktion").click()
        seite.get_by_role("button", name="2 Essen abbestellen").wait_for()
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG), ("ben", MONTAG)})  # die Vorschau sendet nichts

    def test_tag_nach_ablauf_der_frist_ist_gesperrt_und_bleibt_aus_der_spaltenwahl(self):
        self.kinder_anlegen()
        status, e = self.dienst.einstellungen_speichern({"bestellen_tage_vorher": 4, "bestellen_bis": "06:00"})  # Montag 07.12.: Frist Do 06:00 vorbei
        self.assertEqual(status, 200, e)
        seite = self.seite("pc")
        zeile = seite.locator('[data-zeile="anna|2026-12-07"]')
        zeile.wait_for()
        self.assertEqual(seite.locator('[id="w-anna|2026-12-07"]').count(), 0)  # nicht wählbar
        expect(zeile).to_contain_text("Frist vorbei")
        self.assertEqual(seite.locator('[id="w-anna|2026-12-08"]').count(), 1)  # Dienstag ist noch offen
        seite.get_by_role("checkbox", name="Anna: alle Tage wählen").check()
        auswahl = seite.evaluate("[...zustand.auswahl]")
        self.assertNotIn("anna|2026-12-07", auswahl)
        self.assertIn("anna|2026-12-08", auswahl)

    def test_leiste_sagt_frist_vorbei_statt_kein_angebot_wenn_alle_angebotenen_essen_gesperrt_sind(self):
        self.kinder_anlegen()
        status, e = self.dienst.einstellungen_speichern({"bestellen_tage_vorher": 4, "bestellen_bis": "06:00"})  # Montag 07.12.: Frist vorbei
        self.assertEqual(status, 200, e)
        seite = self.seite("pc")
        seite.locator('[data-zeile="anna|2026-12-07"]').wait_for()
        for tag in ("di", "mi", "do", "fr"):
            seite.locator(f'[data-wochentag="{tag}"]').uncheck()  # nur der gesperrte Montag bleibt im Zeitraum
        expect(seite.locator("#auswahlsumme")).to_have_text("Frist vorbei")  # das Essen wird angeboten, ist aber nicht mehr änderbar
        expect(seite.locator("#auswahlsumme")).not_to_contain_text("Kein Angebot")

    def test_bestellter_tag_nach_ablauf_der_abbestellfrist_ist_gesperrt(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("anna", MONTAG + timedelta(days=1))}
        self.kinder_anlegen()
        status, e = self.dienst.einstellungen_speichern({"abbestellen_tage_vorher": 4, "abbestellen_bis": "06:00"})  # Montag: Frist vorbei, Dienstag noch offen
        self.assertEqual(status, 200, e)
        seite = self.seite("pc")
        zeile = seite.locator('[data-zeile="anna|2026-12-07"]')
        zeile.wait_for()
        self.assertEqual(seite.locator('[id="w-anna|2026-12-07"]').count(), 0)
        expect(zeile).to_contain_text("Frist vorbei")
        self.assertEqual(seite.locator('[id="w-anna|2026-12-08"]').count(), 1)
        self.assertIn("1 Tag", seite.locator("#modus-abbestellen").get_attribute("aria-label"))  # ohne Auswahl zählt nur der noch frei wählbare Tag

    def test_zeitraum_waehlt_keinen_tag_mit_abgelaufener_frist(self):
        self.kinder_anlegen()
        self.dienst.einstellungen_speichern({"bestellen_tage_vorher": 4, "bestellen_bis": "06:00"})  # Montag 07.12. gesperrt, Dienstag offen
        seite = self.seite("pc")
        self.eigener_zeitraum(seite, "2026-12-07", "2026-12-08")
        self.offene_waehlen(seite)
        seite.get_by_text("Gewählt 2").wait_for()  # nur Dienstag, für beide Kinder
        self.assertEqual(sorted(seite.evaluate("[...zustand.auswahl]")), ["anna|2026-12-08", "ben|2026-12-08"])

    def test_guthabenwarnung_erscheint_auch_wenn_zuerst_keine_aufgabe_da_war(self):
        self.kinder_anlegen()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG + timedelta(days=7 * i) for i in range(-1, 3)])  # alle vier Wochen gelesen: nichts ist unbekannt
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').wait_for()
        self.assertEqual(seite.locator(".aufgaben:visible").count(), 0)  # zunächst keine Aufgabe: die Liste ist ausgeblendet
        # 7 Tage × 3,80 € übersteigen das Guthaben von 23,50 €: die Warnung folgt der Auswahl, nicht erst der nächsten Aktualisierung
        seite.evaluate("""() => { for (const d of ['2026-12-03', '2026-12-04', '2026-12-07', '2026-12-08', '2026-12-09', '2026-12-10', '2026-12-11']) zustand.auswahl.add('anna|' + d); auswahlAktualisieren(); }""")
        expect(seite.get_by_text("Guthaben von Anna reicht nicht")).to_be_visible()

    def test_guthabenwarnung_bleibt_bei_zusaetzlichem_ungelesenem_tag(self):
        self.kinder_anlegen()
        konten = self.dienst.speicher.mensamax_kennzeichen()
        with self.dienst.speicher._verbindung() as db:
            db.execute("INSERT INTO abruf_guthaben VALUES (?, ?, ?, ?)",
                       ("anna", (JETZT + timedelta(seconds=1)).isoformat(), 0, konten["anna"]))
        seite = self.seite("pc")
        seite.get_by_role("radio", name="2 Wochen", exact=True).check()
        for kind in ("anna", "ben"):
            seite.locator(f'[id="w-{kind}|2026-12-07"]').check()
        warnung = seite.get_by_text("Guthaben von Anna reicht nicht")
        expect(warnung).to_be_visible()
        for kind in ("anna", "ben"):
            seite.locator(f'[id="w-{kind}|2026-12-14"]').check()
        expect(warnung).to_be_visible()
        expect(seite.locator(".aufgaben")).not_to_contain_text("Guthaben von Ben")
        expect(seite.locator("#modus-bestellen")).to_contain_text("Anna Betrag offen")
        seite.locator('[id="w-anna|2026-12-07"]').uncheck()
        expect(warnung).to_have_count(0)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_bestellvorschau_warnt_je_kind_mit_bezahlbarem_zeitraum(self):
        self.kinder_anlegen()
        konten = self.dienst.speicher.mensamax_kennzeichen()
        with self.dienst.speicher._verbindung() as db:
            for kind, betrag in (("anna", 760), ("ben", 0)):
                db.execute("INSERT INTO abruf_guthaben VALUES (?, ?, ?, ?)",
                           (kind, (JETZT + timedelta(seconds=1)).isoformat(), betrag, konten[kind]))
        for breite in BREITEN:
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                seite.emulate_media(color_scheme="dark" if breite == "handy" else "light")
                for kind, datum in (("anna", "2026-12-07"), ("anna", "2026-12-08"),
                                    ("anna", "2026-12-09"), ("ben", "2026-12-07")):
                    seite.locator(f'[id="w-{kind}|{datum}"]').check()
                seite.locator("#aktion").click()
                anna = seite.locator('dialog [data-guthaben-warnung="anna"]')
                ben = seite.locator('dialog [data-guthaben-warnung="ben"]')
                expect(anna).to_contain_text("08.12.")
                expect(anna).to_contain_text("Guthaben (Stand 0")
                expect(anna).to_contain_text("voraussichtlich nur bis einschließlich Di., 08.12. MensaMax")
                expect(ben).to_contain_text("voraussichtlich für kein ausgewähltes Essen. MensaMax")
                self.assertEqual(self.anbieter.gesendet, [])
                self.kein_seitwaerts_scrollen(seite)
                seite.get_by_role("button", name="Abbrechen").click()

    def test_guthabenhinweis_bei_unbekanntem_stand_und_genau_passendem_betrag(self):
        seite = self.seite("pc", woche=None)
        texte = seite.evaluate("""() => {
          const v = {kinder: [{kind: 'anna', name: 'Anna', tage: [
            {datum: '2026-12-07', art: 'bestellen', preis_cent: 420},
            {datum: '2026-12-08', art: 'bestellen', preis_cent: 380}]}]};
          const k = {id: 'anna', guthaben_cent: 800, guthaben_abgerufen: '2026-12-03T07:00'};
          return [guthabenHinweise(v, [k]).length,
                  guthabenHinweise(v, [{...k, guthaben_cent: null}])[0].textContent,
                  guthabenHinweise(v, [{...k, guthaben_cent: 420}])[0].textContent];
        }""")
        self.assertEqual(texte[0], 0)
        self.assertIn("Guthaben ist unbekannt", texte[1])
        self.assertIn("07.12.", texte[2])

    def test_wochenblock_nennt_den_status_je_kind_als_text(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        name = seite.locator('[data-montag="2026-12-07"]').get_attribute("aria-label")
        self.assertIn("Anna: Bestellt 1 (Montag Tagesessen Kita), Nicht bestellt 4", name)
        self.assertIn("Ben: Nicht bestellt 5", name)
        self.assertNotIn("..", name)

    def test_uebersicht_springt_in_die_woche_und_zeigt_gewaehlte_tage_anderer_wochen(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        for breite in BREITEN:
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                seite.locator('[id="w-anna|2026-12-08"]').check()
                seite.locator('[data-montag="2026-12-14"]').click()
                seite.locator('[data-zeile="anna|2026-12-14"]').wait_for()
                self.assertEqual(seite.locator('[data-montag="2026-12-14"]').get_attribute("aria-current"), "true")
                self.assertEqual(seite.locator('[data-zeile="anna|2026-12-08"]').count(), 0)  # eine andere Woche
                self.assertIn("Gewählt 1", seite.locator(".auswahl-stand").text_content())  # die Auswahl bleibt über Wochen bestehen
                self.assertEqual(seite.locator('[data-quadrat="anna|2026-12-08"]').get_attribute("class").count("gewaehlt"), 1)
                self.assertIn("Bestellt", seite.locator('[data-quadrat="anna|2026-12-07"]').get_attribute("title"))  # Status auch als Text
                seite.get_by_role("button", name="Eine Woche zurück").click()
                seite.locator('[data-zeile="anna|2026-12-08"]').wait_for()
                self.kein_seitwaerts_scrollen(seite)

    def test_geaenderte_seite_zeigt_pause_und_sperrt_bestellen(self):
        self.kinder_anlegen()
        self.dienst.speicher.seitencheck_setzen("Seite geändert: Aktion Bestellen fehlt.", JETZT)
        seite = self.seite("handy")
        seite.get_by_text("Mensahaus hat seine Seite geändert").wait_for()
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator("#aktion").click()
        self.assertTrue(seite.get_by_role("button", name="1 Essen bestellen").is_disabled())
        self.assertEqual(self.anbieter.gesendet, [])

    def test_automatik_einschalten_braucht_preisgrenze(self):
        seite = self.seite("handy")
        seite.get_by_role("link", name="Automatik").click()
        seite.locator("#auto-ein").check()
        seite.locator("#auto-speichern").click()
        seite.get_by_text("Preisgrenze").first.wait_for()
        self.assertFalse(self.dienst.automatik.ein)
        seite.locator("#auto-preis").fill("4.50")
        seite.locator("#auto-speichern").click()
        seite.get_by_text("Gespeichert.").wait_for()
        self.assertTrue(self.dienst.automatik.ein)
        self.assertEqual(seite.locator("#auto-preis").input_value(), "4.50")
        seite.get_by_text("Nächster Lauf").wait_for()  # zeigt den gespeicherten Stand, nicht „Die Automatik ist aus“

    def test_verpasste_wochen_nachholen_ist_ein_eigener_schalter_und_zeigt_offenes_und_ergebnis(self):
        self.kinder_anlegen()
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 4})
        seite = self.seite("handy")
        seite.get_by_role("link", name="Automatik").click()
        schalter = seite.get_by_label("Verpasste Wochen nachholen")
        expect(schalter).not_to_be_checked()
        schalter.check()
        seite.locator("#auto-speichern").click()
        seite.get_by_text("Gespeichert.").wait_for()
        expect(seite.get_by_label("Verpasste Wochen nachholen")).to_be_checked()
        self.assertTrue(self.dienst.nachholen().ein and self.dienst.automatik.ein)
        self.assertEqual(seite.locator("#auto-nachzuholen").count(), 0)
        self.dienst.automatik_pruefen()  # Woche des Einschaltens
        self.dienst.jetzt_fest = JETZT + timedelta(days=14)
        self.dienst._verpasste_merken()
        seite.reload()
        expect(seite.locator("#auto-nachzuholen")).to_contain_text("Wird nachgeholt: Woche ab Mo")
        self.kein_seitwaerts_scrollen(seite)
        self.dienst.automatik_pruefen()
        seite.reload()
        seite.get_by_role("heading", name="nachgeholt").wait_for()
        self.assertEqual(seite.locator("#auto-nachzuholen").count(), 0)
        seite.get_by_role("link", name="Meldungen").click()
        seite.get_by_text("Verpasste Wochen nachgeholt.").wait_for()
        self.kein_seitwaerts_scrollen(seite)

    def test_alle_wochentage_abwaehlen_wird_abgelehnt(self):
        self.kinder_anlegen()
        seite = self.seite("handy")
        self.kinder_oeffnen(seite)
        seite.get_by_role("button", name="Ändern").first.click()
        for k in ("mo", "di", "mi", "do", "fr"):
            seite.locator(f'dialog [name="tag-{k}"]').uncheck()
        seite.get_by_role("button", name="Speichern").click()
        seite.get_by_text("mindestens einen Wochentag").wait_for()

    def test_anlegen_mit_vergebenem_kuerzel_wird_abgelehnt(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.kinder_oeffnen(seite)
        seite.get_by_role("button", name="Kind hinzufügen").click()
        for name, wert in (("kind", "anna"), ("name", "Anders"), ("projekt", "Testprojekt"), ("einrichtung", "KitaSonne"),
                           ("benutzer", "anders"), ("kennwort", "x")):
            seite.locator(f'dialog [name="{name}"]').fill(wert)
        seite.get_by_role("button", name="Speichern").click()
        seite.get_by_text("schon vergeben").wait_for()
        self.assertEqual(next(k for k in self.dienst.kinder_json() if k["id"] == "anna")["name"], "Anna")

    def test_standardmenue_je_kind_wird_gewaehlt_und_in_woche_und_vorschau_gezeigt(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.kinder_oeffnen(seite)
        seite.get_by_role("button", name="Ändern").nth(1).click()
        seite.locator('dialog [name="menue"]').select_option("Vegetarische Alternative")
        seite.get_by_role("button", name="Speichern").click()
        seite.locator('[data-menue="ben"]').get_by_text("Vegetarische Alternative").wait_for()
        self.assertEqual({k["id"]: k["menue"] for k in self.dienst.kinder_json()}, {"anna": None, "ben": "Vegetarische Alternative"})
        self.assertIn("wie in den Einstellungen", seite.locator('[data-menue="anna"]').text_content())
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [mensamax.montag(date(2026, 11, 30)), MONTAG],
                               anbieter=self.dienst.speicher.anbieter_parameter())  # der Menüwechsel entwertet Bens alten Stand: neu lesen
        seite.get_by_role("link", name="Essen").click()
        self.zur_woche(seite)
        seite.locator('[data-menue-kopf="ben"]').wait_for()  # verschiedene Menüs: jede Spalte nennt ihres
        self.assertEqual(seite.locator('[data-menue-kopf="anna"]').text_content(), "Tagesessen Kita")
        seite.locator('[id="w-ben|2026-12-07"]').check()
        seite.locator("#aktion").click()
        expect(seite.locator("dialog .v-grund")).to_contain_text("Vegetarische Alternative")

    @staticmethod
    def menue_uebernehmen(seite, name):
        """Menüfenster: Menü ankreuzen und „Übernehmen“ drücken (ein Pfeiltastendruck allein ändert nichts)."""
        seite.get_by_role("radio", name=re.compile(name)).first.check()
        seite.locator("#menue-uebernehmen").click()

    @staticmethod
    def warten_auf(seite, liste, anzahl=1, sekunden=10):
        """Wartet begrenzt, bis `liste` (zurückgehaltene Anfragen) `anzahl` Einträge hat; fehlt eine Anfrage, scheitert der Test sofort statt den Lauf zu blockieren."""
        ende = time.monotonic() + sekunden
        while len(liste) < anzahl:
            if time.monotonic() > ende:
                raise AssertionError(f"Es kamen nur {len(liste)} von {anzahl} erwarteten Anfragen an.")
            seite.wait_for_timeout(50)

    @staticmethod
    def aktion_waehlen(seite, modus):
        """Wählt im Menü des Pfeil-Knopfs „bestellen“, „abbestellen“ oder „beides“ (der Hauptknopf führt dann diese Aktion aus)."""
        seite.locator("#aktion-menue").click()
        seite.locator(f"#modus-{modus}").click()

    @staticmethod
    def auswahl_aufheben(seite):
        """Rotes Kreuz in der Leiste, danach die Rückfrage bestätigen."""
        seite.get_by_role("button", name="Auswahl aufheben").click()
        seite.locator("#aufheben-bestaetigen").click()

    @staticmethod
    def offene_waehlen(seite):
        """Wählt alle offenen (nicht bestellten) Tage der Ansicht wie die Kästchen in der Tafel (die Knöpfe „Alle offenen/bestellten“ gibt es nicht mehr)."""
        seite.evaluate("""() => {
            const passt = (id, datum) => document.querySelector(`[data-zeile="${id}|${datum}"]`).dataset.status === 'nicht_bestellt';
            const zellen = zellenImBereich(passt);
            if (zellen.length && !zellen.every((z) => zustand.auswahl.has(z.dataset.zeile))) gruppeUmschalten(passt);  // nur hinzufügen, nie abwählen
        }""")

    @staticmethod
    def eigener_zeitraum(seite, von, bis):
        """Kalender „Eigener Zeitraum“: Beginn und Ende anklicken (blättert bei Bedarf zum Monat) und übernehmen."""
        filter_aufklappen(seite)
        seite.locator("#eigener-zeitraum").click()
        for tag in (von, bis):
            ziel = seite.locator(f'[data-kal="{tag}"]')
            for _ in range(24):
                if ziel.count():
                    break
                seite.get_by_role("button", name="Späterer Monat").click()
            ziel.click()
        seite.locator("#kal-uebernehmen").click()
        seite.locator("#kalender").wait_for(state="hidden")
        seite.wait_for_function("() => zustand.laedt !== true")  # die Ansicht ist mit dem neuen Zeitraum aufgebaut

    def test_menue_je_tag_wird_in_der_woche_gewaehlt_in_der_vorschau_gezeigt_und_gesendet(self):
        self.anbieter.zeilen = {"Vegetarische Alternative": ("Gemüsebratling", 360), "Allergikeressen": ("Seelachs", 420)}
        self.kinder_anlegen()
        for breite in BREITEN:
            with self.subTest(breite=breite):
                self.anbieter.bestellt, self.anbieter.bestellt_menue, self.anbieter.gesendet = set(), {}, []
                abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [mensamax.montag(date(2026, 11, 30)), MONTAG])
                seite = self.seite(breite)
                chip = seite.locator('[data-menue-wahl="anna|2026-12-07"]')
                self.assertEqual(chip.text_content(), "Tagesessen Kita")  # ohne Wahl gilt das Standardmenü
                chip.click()
                self.menue_uebernehmen(seite, "Allergikeressen")
                self.assertEqual(chip.text_content(), "Allergikeressen")
                zelle = seite.locator('[data-zeile="anna|2026-12-07"]')
                self.assertIn("Seelachs", zelle.text_content())
                self.assertIn("4,20", zelle.text_content())
                self.assertTrue(seite.locator('[id="w-anna|2026-12-07"]').is_checked())  # die Wahl kreuzt den Tag an
                self.assertEqual(seite.evaluate("[...zustand.auswahl]"), ["anna|2026-12-07"])  # Ben bleibt unberührt
                self.assertEqual(seite.locator('[data-menue-wahl="ben|2026-12-07"]').text_content(), "Tagesessen Kita")
                self.kein_seitwaerts_scrollen(seite)
                seite.locator("#aktion").click()
                seite.locator("#bestaetigen").wait_for()
                expect(seite.locator("dialog .v-hinweise")).to_have_text("Anna Mo 7.: Allergikeressen · Seelachs · 4,20 €")  # das Gericht steht vor dem Senden da
                expect(seite.locator("dialog .v-grund")).to_have_count(0)  # das Standardmenü wird hier gar nicht bestellt
                self.assertIn("(4,20", seite.locator("#bestaetigen").text_content())
                self.assertEqual(self.anbieter.gesendet, [])  # die Vorschau sendet nichts
                seite.locator("#bestaetigen").click()
                seite.get_by_text("Von MensaMax bestätigt").wait_for()
                self.assertEqual(self.anbieter.menue_gesendet[("anna", MONTAG)], "Allergikeressen")
                self.assertEqual(self.anbieter.bestellt_menue[("anna", MONTAG)], "Allergikeressen")
                seite.get_by_role("button", name="Schließen", exact=True).click()
                # Danach zeigt die Woche das bestellte Menü, die Übersicht nennt es im Hinweis des Quadrats.
                seite.locator('[data-menue-bestellt="anna|2026-12-07"]').wait_for()
                self.assertEqual(seite.locator('[data-menue-bestellt="anna|2026-12-07"]').text_content(), "Menü: Allergikeressen")
                self.assertIn("Allergikeressen", seite.locator('[data-quadrat="anna|2026-12-07"]').get_attribute("title"))
                self.assertEqual(seite.locator('[data-menue-wahl="anna|2026-12-07"]').count(), 0)  # bestellte Tage haben keine Menüwahl
                self.assertEqual(seite.evaluate("zustand.menueTag"), {})

    def test_menue_je_tag_zurueck_zum_standardmenue_sendet_ohne_menuewahl(self):
        self.anbieter.zeilen = {"Allergikeressen": ("Seelachs", 420)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[data-menue-wahl="ben|2026-12-08"]').click()
        self.menue_uebernehmen(seite, "Allergikeressen")
        self.assertEqual(seite.evaluate("zustand.menueTag"), {"ben|2026-12-08": "Allergikeressen"})
        seite.locator('[data-menue-wahl="ben|2026-12-08"]').click()
        self.menue_uebernehmen(seite, "Tagesessen Kita")
        self.assertEqual(seite.evaluate("zustand.menueTag"), {})
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").wait_for()
        seite.locator("#bestaetigen").click()
        seite.get_by_text("Von MensaMax bestätigt").wait_for()
        self.assertEqual(set(self.anbieter.menue_gesendet.values()), {"Tagesessen Kita"})

    def test_tag_ohne_standardmenue_wird_mit_der_menuewahl_bestellbar(self):
        self.anbieter.zeilen = {"Vegetarische Alternative": ("Gemüsebratling", 360), "Allergikeressen": ("Seelachs", 420)}
        self.anbieter.ohne_standard = {MONTAG}
        self.kinder_anlegen()
        seite = self.seite("pc")
        zelle = seite.locator('[data-zeile="anna|2026-12-07"]')
        self.assertEqual(zelle.locator(".status").text_content().strip(), "Kein Angebot")
        self.assertEqual(zelle.locator("input[type=checkbox]").count(), 0)  # ohne Wahl nichts zu bestellen
        chip = seite.locator('[data-menue-wahl="anna|2026-12-07"]')
        self.assertEqual(chip.text_content(), "Menü wählen")
        chip.click()
        self.menue_uebernehmen(seite, "Allergikeressen")
        zelle = seite.locator('[data-zeile="anna|2026-12-07"]')
        self.assertEqual(zelle.locator(".status").text_content().strip(), "Nicht bestellt")
        self.assertTrue(seite.locator('[id="w-anna|2026-12-07"]').is_checked())
        self.assertIn("Seelachs", zelle.text_content())
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").wait_for()
        expect(seite.locator("dialog .v-hinweise")).to_contain_text("Anna Mo 7.: Allergikeressen · Seelachs")
        seite.locator("#bestaetigen").click()
        seite.get_by_text("Von MensaMax bestätigt").wait_for()
        self.assertEqual(self.anbieter.menue_gesendet[("anna", MONTAG)], "Allergikeressen")

    def test_menuefenster_zeigt_nach_neuem_abruf_die_aktuellen_angebote(self):
        self.anbieter.zeilen = {"Allergikeressen": ("Seelachs", 420)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[data-menue-wahl="anna|2026-12-07"]').wait_for()
        self.anbieter.zeilen = {"Allergikeressen": ("Seelachs", 450), "Vegetarische Alternative": ("Gemüsebratling", 360)}  # MensaMax ändert Preis und Angebot
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [mensamax.montag(date(2026, 11, 30)), MONTAG])
        self.assertFalse(seite.evaluate("statusZeilenAktualisieren()"))  # abweichender Stand: die Ansicht wird neu aufgebaut
        seite.evaluate("neuLaden()")
        seite.locator('[data-zeile="anna|2026-12-07"][data-angebote*="450"]').wait_for()
        seite.locator('[data-menue-wahl="anna|2026-12-07"]').click()
        self.assertEqual(seite.locator("dialog[open]").get_by_role("radio").count(), 3)
        self.assertIn("4,50", seite.locator("dialog[open]").text_content())

    def test_menuefenster_aendert_nichts_ohne_uebernehmen_auch_nicht_mit_pfeiltasten(self):
        self.anbieter.zeilen = {"Vegetarische Alternative": ("Gemüsebratling", 360), "Allergikeressen": ("Seelachs", 420)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[data-menue-wahl="anna|2026-12-07"]').click()
        radio = seite.get_by_role("radio", name=re.compile("Tagesessen Kita")).first
        radio.focus()
        seite.keyboard.press("ArrowDown")  # Pfeiltaste wählt im Browser das nächste Menü an
        self.assertTrue(seite.locator("dialog[open]").is_visible())  # das Fenster bleibt offen
        self.assertEqual(seite.evaluate("zustand.menueTag"), {})
        seite.locator("#menue-uebernehmen").click()
        self.assertEqual(len(seite.evaluate("zustand.menueTag")), 1)
        self.assertEqual(seite.locator("dialog[open]").count(), 0)
        seite.locator('[data-menue-wahl="anna|2026-12-07"]').click()
        seite.get_by_role("button", name="Abbrechen").click()
        self.assertEqual(len(seite.evaluate("zustand.menueTag")), 1)

    def test_verschwundenes_gewaehltes_menue_waehlt_den_tag_ab_und_sagt_es(self):
        self.anbieter.zeilen = {"Allergikeressen": ("Seelachs", 420)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[data-menue-wahl="anna|2026-12-07"]').click()
        self.menue_uebernehmen(seite, "Allergikeressen")
        self.assertEqual(seite.evaluate("zustand.menueTag"), {"anna|2026-12-07": "Allergikeressen"})
        self.assertTrue(seite.locator('[data-zeile="anna|2026-12-07"] input[type=checkbox]').is_checked())
        self.anbieter.zeilen = {}  # MensaMax bietet das gewählte Menü nicht mehr an, das Standardmenü bleibt
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [mensamax.montag(date(2026, 11, 30)), MONTAG])
        seite.evaluate("neuLaden()")
        hinweis = seite.locator('[data-menue-verfallen="anna|2026-12-07"]')
        hinweis.wait_for()
        self.assertIn("Allergikeressen", hinweis.text_content())
        self.assertEqual(seite.evaluate("zustand.menueTag"), {})
        self.assertFalse(seite.locator('[data-zeile="anna|2026-12-07"] input[type=checkbox]').is_checked())  # nichts wird still mit dem Standardmenü bestellt
        seite.locator('[data-zeile="anna|2026-12-07"] input[type=checkbox]').check()  # bewusst neu angekreuzt: Hinweis weg
        self.assertEqual(seite.locator('[data-menue-verfallen]').count(), 0)

    def test_ohne_weitere_menues_gibt_es_keine_menuewahl(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[data-zeile="anna|2026-12-07"]').wait_for()
        self.assertEqual(seite.locator("[data-menue-wahl]").count(), 0)

    def test_darstellung_hell_dunkel_system(self):
        seite = self.seite("handy")
        seite.locator("#darstellung").select_option("dunkel")
        self.assertEqual(seite.evaluate("document.documentElement.dataset.theme"), "dark")
        seite.locator("#darstellung").select_option("system")
        self.assertIsNone(seite.evaluate("document.documentElement.dataset.theme"))

    def test_eigener_zeitraum_zaehlt_vorher_und_ein_abgewaehltes_kind_faellt_heraus(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.eigener_zeitraum(seite, "2026-12-07", "2026-12-08")
        expect(seite.locator("#aktion")).to_contain_text("4 offene bestellen")  # die Wirkung steht vor jedem Klick in der Leiste
        self.offene_waehlen(seite)
        seite.get_by_text("Gewählt 4").wait_for()
        seite.locator('[data-kind-chip]').nth(1).uncheck()  # Ben abwählen: seine Tage fallen aus der Auswahl
        seite.get_by_text("Gewählt 2").wait_for()
        self.assertEqual(sorted(seite.evaluate("[...zustand.auswahl]")), ["anna|2026-12-07", "anna|2026-12-08"])

    def test_spaltenkasten_waehlt_alle_tage_des_kindes_auch_bestellte_und_alle_offenen_nur_offene(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.get_by_role("checkbox", name="Anna: alle Tage wählen").check()
        auswahl = seite.evaluate("[...zustand.auswahl]")
        self.assertIn("anna|2026-12-07", auswahl)  # der bestellte Tag lässt sich so zum Abbestellen wählen
        self.assertTrue(all(a.startswith("anna|") for a in auswahl))  # Ben bleibt unberührt
        self.assertEqual(seite.locator(".auswahl-stand").text_content(), f"Gewählt {len(auswahl)}")
        self.assertIn("1 Tag", seite.locator("#modus-abbestellen").get_attribute("aria-label"))  # der bestellte Tag ist gewählt und steht im Menü zum Abbestellen bereit
        self.auswahl_aufheben(seite)
        expect(seite.locator(".auswahl-stand")).not_to_contain_text("Gewählt")  # die Ansicht ist neu aufgebaut
        self.offene_waehlen(seite)
        offene = seite.evaluate("[...zustand.auswahl]")
        self.assertNotIn("anna|2026-12-07", offene)  # schon bestellt: nicht dabei
        self.assertIn("ben|2026-12-07", offene)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_leiste_ohne_auswahl_meint_die_offenen_tage_der_woche_und_zeigt_zuerst_die_vorschau(self):
        self.kinder_anlegen()
        for breite in BREITEN:
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                self.assertIn("offene bestellen", seite.locator("#aktion").get_attribute("aria-label"))
                self.assertTrue(seite.locator("#modus-abbestellen").is_disabled())  # nichts bestellt: es gibt nichts abzubestellen
                seite.locator("#aktion").click()
                seite.locator("#bestaetigen").wait_for()  # die Vorschau steht, gesendet ist nichts
                self.assertEqual(self.anbieter.gesendet, [])
                woche = seite.locator("#fenster [data-tag]").evaluate_all("zeilen => zeilen.map(z => z.dataset.tag)")
                self.assertEqual(set(woche), {f"{kind}|2026-12-{tag:02d}" for kind in ("anna", "ben") for tag in range(7, 12)})
                self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
                self.assertEqual(self.anbieter.bestellt, set())
                self.kein_seitwaerts_scrollen(seite)

    def test_zeitraumvorschau_ohne_aenderung_setzt_keine_haekchen(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.eigener_zeitraum(seite, "2026-12-07", "2026-12-08")
        for aktion, anzahl in (("bestellen", 3), ("abbestellen", 1), ("beides", 4)):
            with self.subTest(aktion=aktion):
                self.aktion_waehlen(seite, aktion)
                seite.locator("#aktion").click()
                expect(seite.locator("dialog[open] .v-abwahl:checked")).to_have_count(anzahl)
                seite.get_by_role("button", name="Abbrechen").click()
                expect(seite.locator("dialog[open]")).to_have_count(0)
                self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
                expect(seite.locator("#wochenkarte [data-zeile] input:checked")).to_have_count(0)
                expect(seite.locator("#auswahl-leeren")).to_be_hidden()
        self.assertFalse(self.anbieter.gesendet)

    def test_zeitraumvorschau_speichert_nur_bestaetigte_aenderungen(self):
        self.kinder_anlegen()
        seite = self.seite("handy")
        self.eigener_zeitraum(seite, "2026-12-07", "2026-12-08")
        for speichern in (False, True):
            seite.locator("#aktion").click()
            seite.locator('dialog[open] [data-tag="anna|2026-12-07"] .v-abwahl').uncheck()
            expect(seite.locator("#bestaetigen")).to_contain_text("3 Essen bestellen")
            seite.keyboard.press("Escape")
            self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
            seite.get_by_role("button", name="Abwahl übernehmen" if speichern else "Bisherige Auswahl behalten").click()
            expect(seite.locator("dialog[open]")).to_have_count(0)
            expect(seite.locator("#wochenkarte [data-zeile] input:checked")).to_have_count(3 if speichern else 0)
        self.assertEqual(seite.evaluate("[...zustand.auswahl].sort()"), ["anna|2026-12-08", "ben|2026-12-07", "ben|2026-12-08"])
        self.assertFalse(self.anbieter.gesendet)

    def test_zeitraumvorschau_ueberschreibt_keine_spaetere_manuelle_wahl(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        gehalten = []
        seite.route("**/api/vorschau", lambda route: gehalten.append(route), times=1)
        seite.evaluate("""() => {
            const original = vorschau;
            vorschau = (...argumente) => (window.vorschauFertig = original(...argumente));
        }""")
        seite.locator("#aktion").click()
        self.warten_auf(seite, gehalten)
        seite.locator('[id="w-ben|2026-12-07"]').check()
        gehalten[0].continue_()
        seite.evaluate("window.vorschauFertig")
        expect(seite.locator("dialog[open]")).to_have_count(0)
        self.assertEqual(seite.evaluate("[...zustand.auswahl]"), ["ben|2026-12-07"])
        self.assertFalse(self.anbieter.gesendet)

    def test_zeitraumvorschau_mit_ungelesenem_tag_bestellt_nur_die_bestaetigten(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.eigener_zeitraum(seite, "2026-12-11", "2026-12-14")
        seite.locator("#aktion").click()
        expect(seite.locator("#bestaetigen")).to_have_text("2 bestellen + 2 lesen und bestellen")
        seite.mouse.click(2, 2)
        expect(seite.locator("dialog[open]")).to_have_count(0)
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
        seite.locator("#aktion").click()
        seite.locator('dialog[open] [data-tag="anna|2026-12-14"] .v-abwahl').uncheck()
        expect(seite.locator("#bestaetigen")).to_have_text("2 bestellen + 1 lesen und bestellen")
        seite.locator("#bestaetigen").click()
        seite.get_by_text("Von MensaMax bestätigt").wait_for()
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG + timedelta(days=4)), ("ben", MONTAG + timedelta(days=4)), ("ben", MONTAG + timedelta(days=7))})

    def test_aufgaben_verschwinden_ohne_gueltigen_stand(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[data-zeile="anna|2026-12-07"] .status').wait_for()
        self.assertGreater(seite.locator("[data-quadrat].nicht_bestellt").count(), 0)
        offen = seite.locator("[data-quadrat].nicht_bestellt:not(.starr)").first
        schluessel = offen.get_attribute("data-quadrat")
        self.assertIn("nicht bestellt", offen.get_attribute("aria-label").lower())
        self.assertEqual(offen.get_attribute("aria-disabled"), "false")
        seite.route("**/api/status", lambda route: route.fulfill(status=500, body="{}", content_type="application/json"))
        seite.evaluate("statusLaden().then((ok) => ok || zeilenUnbekannt())")
        seite.locator(".zelle .status", has_text="Stand unbekannt").first.wait_for()
        self.assertEqual(seite.locator("[data-quadrat].nicht_bestellt").count(), 0)  # auch die Übersicht sagt dann nie „nicht bestellt“
        self.assertEqual(seite.locator('[data-zeile="anna|2026-12-07"] .status').text_content(), "Stand unbekannt")
        expect(seite.locator("#auswahlzahl")).to_have_text("Stand unbekannt")  # auch die Aktionsleiste nennt dann keine Zahlen und Summen
        expect(seite.locator("#aktion")).to_be_disabled()
        expect(seite.locator("#aktion-menue")).to_be_disabled()  # auch das Menü des Pfeils ist gesperrt
        self.assertNotIn("nicht bestellt", seite.locator('[data-montag="2026-12-07"]').get_attribute("aria-label").lower())
        self.assertIn("Stand unbekannt", seite.locator('[data-montag="2026-12-07"]').get_attribute("aria-label"))
        quadrat = seite.locator(f'[data-quadrat="{schluessel}"]')  # auch der Knopf im Vorleser: kein alter Status, nicht bedienbar
        self.assertNotIn("nicht bestellt", quadrat.get_attribute("aria-label").lower())
        self.assertIn("Stand unbekannt", quadrat.get_attribute("aria-label"))
        self.assertEqual(quadrat.get_attribute("aria-disabled"), "true")
        seite.unroute_all(behavior="ignoreErrors")
        seite.evaluate("statusZeilenAktualisieren()")  # wieder ein gültiger Stand: die Leiste rechnet wieder
        expect(seite.locator("#aktion")).to_be_enabled()

    def test_automatik_zeigt_ohne_pause_kein_null(self):
        seite = self.seite("pc")
        seite.get_by_role("link", name="Automatik").click()
        seite.locator("#auto-speichern").wait_for()
        self.assertNotIn("null", seite.locator("#inhalt").inner_text())

    def test_zeitraum_kreuzt_alle_kinder_an(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.eigener_zeitraum(seite, "2026-12-07", "2026-12-08")
        self.offene_waehlen(seite)
        seite.get_by_text("Gewählt 4").wait_for()

    def test_gewaehltes_tagesmenue_bleibt_im_eigenen_zeitraum_sichtbar_und_gilt_in_der_vorschau(self):
        # Review PR #17: Was die Tafel als Menü zeigt, gilt auch in der Vorschau, nie ein unsichtbarer Rest einer früheren Wahl.
        self.anbieter.zeilen = {"Allergikeressen": ("Seelachs", 420)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[data-menue-wahl="anna|2026-12-07"]').click()
        self.menue_uebernehmen(seite, "Allergikeressen")
        seite.locator('[id="w-anna|2026-12-07"]').uncheck()
        self.assertEqual(seite.evaluate("zustand.menueTag"), {"anna|2026-12-07": "Allergikeressen"})  # die Wahl bleibt beim Abwählen stehen
        self.eigener_zeitraum(seite, "2026-12-07", "2026-12-08")
        self.assertEqual(seite.locator('[data-menue-wahl="anna|2026-12-07"]').text_content(), "Allergikeressen")  # und ist in der Zelle zu sehen
        self.offene_waehlen(seite)
        seite.get_by_text("Gewählt 4").wait_for()
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").wait_for()
        expect(seite.locator("dialog .v-hinweise li")).to_have_text(["Anna Mo 7.: Allergikeressen · Seelachs · 4,20 €"])  # nur Montag weicht ab
        self.assertIn("(15,60", seite.locator("#bestaetigen").text_content())  # 4,20 € + 3 × 3,80 €

    def test_zeitraum_rechnet_schon_gewaehlte_tagesmenues_mit_ihrem_preis(self):
        # Review PR #17: Der Preis in der Leiste gilt für dieselben Menüs wie die folgende Vorschau.
        self.anbieter.zeilen = {"Allergikeressen": ("Seelachs", 420)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[data-menue-wahl="anna|2026-12-07"]').click()
        self.menue_uebernehmen(seite, "Allergikeressen")  # Anna, Montag: 4,20 €, schon angekreuzt
        self.eigener_zeitraum(seite, "2026-12-07", "2026-12-07")
        self.offene_waehlen(seite)
        seite.get_by_text("Gewählt 2").wait_for()
        self.assertIn("8,00", seite.locator("#aktion").text_content())  # 4,20 € Allergikeressen + 3,80 € Standardmenü
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").wait_for()
        self.assertIn("(8,00", seite.locator("#bestaetigen").text_content())  # dieselbe Summe wie in der Leiste

    def test_zeitraum_ueber_mehr_wochen_zeigt_und_zaehlt_alle_gewaehlten_tage(self):
        self.kinder_anlegen()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG + timedelta(days=7 * i) for i in range(1, 4)])  # die Wochen bis Ende Dezember sind gelesen
        seite = self.seite("pc")
        self.eigener_zeitraum(seite, "2026-12-07", "2026-12-28")
        self.offene_waehlen(seite)
        seite.get_by_text("Gewählt 32").wait_for()
        seite.locator('[data-montag="2026-12-28"]').click()  # die letzte Woche aus der Übersicht öffnen
        seite.locator('[data-montag="2026-12-28"][aria-current="true"]').wait_for()
        seite.locator('[id="w-anna|2026-12-28"]').wait_for()
        self.assertTrue(seite.locator('[id="w-anna|2026-12-28"]').is_checked())  # auch die letzte Woche ist sichtbar und einzeln änderbar
        seite.locator('[id="w-anna|2026-12-28"]').uncheck()
        seite.get_by_text("Gewählt 31").wait_for()
        seite.locator("#aktion").click()
        fenster = seite.locator("dialog[open]")
        expect(fenster).not_to_contain_text(re.compile("außerhalb", re.I))  # alle Wochen stehen gleich da, egal welche gerade offen ist
        for woche in ("KW 50", "KW 51", "KW 52"):
            expect(fenster).to_contain_text(woche)
        fenster.get_by_role("checkbox", name="Anna Mo., 14.12. · bestellen").uncheck()
        expect(fenster.locator("#bestaetigen")).to_contain_text("30 Essen bestellen")
        fenster.get_by_role("checkbox", name="KW 52 · bestellen").uncheck()
        expect(fenster.locator("#bestaetigen")).to_contain_text("20 Essen bestellen")
        woche = fenster.get_by_role("checkbox", name="KW 51 · bestellen")
        self.assertTrue(woche.evaluate("k => k.indeterminate"))
        woche.click()  # teilweise gewählt: erst wieder alle anhaken
        woche.uncheck()
        fenster.get_by_role("checkbox", name="KW 50 · bestellen").uncheck()
        expect(fenster.locator("#bestaetigen")).to_contain_text("1 Essen bestellen")
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 31)
        seite.keyboard.press("Escape")
        expect(seite.locator("#abwahl-frage")).to_contain_text("30 Tage wirklich abwählen?")
        seite.get_by_role("button", name="Abwahl übernehmen").click()
        self.assertEqual(seite.evaluate("[...zustand.auswahl]"), ["ben|2026-12-28"])  # nur dieser Tag bleibt gewählt

    def test_quadrate_der_uebersicht_waehlen_tage_und_der_kopf_wechselt_die_woche(self):
        self.kinder_anlegen()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG + timedelta(days=7 * i) for i in range(1, 4)])
        seite = self.seite("pc")
        tag = seite.locator('[data-quadrat="anna|2026-12-15"]')  # Dienstag der Folgewoche, noch nicht bestellt
        self.assertEqual(tag.get_attribute("aria-pressed"), "false")
        tag.click()
        self.assertEqual(tag.get_attribute("aria-pressed"), "true")
        self.assertIn("gewaehlt", tag.get_attribute("class"))
        self.assertTrue(seite.evaluate("zustand.auswahl.has('anna|2026-12-15')"))
        seite.locator(".auswahlleiste").get_by_text("Gewählt 1").wait_for()
        tag.click()  # zweiter Klick wählt wieder ab
        self.assertEqual(tag.get_attribute("aria-pressed"), "false")
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
        # Der Buchstabe eines Kindes wählt die ganze Woche dieses Kindes, ein zweiter Klick hebt sie auf.
        seite.get_by_role("button", name="Ben: Tage der KW 51 wählen oder abwählen").click()
        self.assertEqual(seite.evaluate("[...zustand.auswahl].sort().join()"), ",".join(f"ben|2026-12-{d}" for d in (14, 15, 16, 17, 18)))
        seite.get_by_role("button", name="Ben: Tage der KW 51 wählen oder abwählen").click()
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
        # Ein Tag, an dem nichts zu tun ist (hinter dem lesbaren Bereich: Stand unbekannt), lässt sich nicht wählen.
        seite.evaluate("async () => { zustand.status.abrufbar_bis = '2026-12-07'; await neuLaden(); }")  # MensaMax zeigt weiter entfernte Wochen noch nicht
        starr = seite.locator('[data-quadrat="anna|2027-02-15"]')
        self.assertEqual(starr.get_attribute("aria-disabled"), "true")
        starr.dispatch_event("click")  # auch ein erzwungener Klick ändert nichts
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
        # Der Kopf des Blocks wechselt weiter zur Woche und wählt nichts.
        seite.locator('[data-montag="2026-12-14"]').click()
        seite.locator('[data-montag="2026-12-14"][aria-current="true"]').wait_for()
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)

    def test_uebersicht_waehlt_keine_tage_abgewaehlter_wochentage(self):
        self.kinder_anlegen()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG + timedelta(days=7 * i) for i in range(1, 4)])
        seite = self.seite("pc")
        seite.locator('[data-wochentag="mo"]').uncheck()
        montag = seite.locator('[data-quadrat="ben|2026-12-14"]')
        self.assertEqual(montag.get_attribute("aria-disabled"), "true")  # der Montag ist abgewählt: auch das Quadrat wählt ihn nicht
        montag.dispatch_event("click")
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
        seite.evaluate("zustand.auswahl.add('ben|2026-12-14')")  # ein schon gewählter, ausgeblendeter Montag bleibt unberührt
        buchstabe = seite.get_by_role("button", name="Ben: Tage der KW 51 wählen oder abwählen")
        buchstabe.click()
        self.assertEqual(seite.evaluate("[...zustand.auswahl].sort().join()"), ",".join(f"ben|2026-12-{d}" for d in (14, 15, 16, 17, 18)))
        buchstabe.click()
        self.assertEqual(seite.evaluate("[...zustand.auswahl].join()"), "ben|2026-12-14")

    def test_abruf_der_uebersicht_haengt_nicht_an_der_vergangenen_tabellenwoche(self):
        self.kinder_anlegen()
        seite = self.seite("pc", woche=None)
        anfragen = []
        seite.on("request", lambda a: anfragen.append(a.post_data) if a.url.endswith("/api/abruf") and a.method == "POST" else None)
        seite.get_by_role("button", name="Eine Woche zurück").click()
        seite.locator('tr.wochenzeile, [data-montag="2026-11-23"]').first.wait_for()
        seite.wait_for_function("() => zustand.von === '2026-11-23' && zustand.laedt !== true")
        seite.locator("#abrufen").click()  # die angezeigte Woche liegt vor heute: nichts zu lesen
        expect(seite.locator("#abrufstand")).to_contain_text("außerhalb der abrufbaren Wochen")
        self.assertEqual(anfragen, [])
        with seite.expect_request(lambda a: a.url.endswith("/api/abruf") and a.method == "POST"):
            seite.locator("#abrufen-alle").click()  # die Übersicht hat noch elf abrufbare Wochen
        eingabe = json.loads(anfragen[0])
        self.assertEqual((eingabe["datum"], eingabe["wochen"]), ("2026-11-30", 11))
        for _ in range(200):
            if self.dienst.abruf_status()[1].get("zustand") != "laeuft":
                break
            seite.wait_for_timeout(50)

    def test_tagesquadrate_und_wochenwahl_der_uebersicht_sind_auf_schmalen_geraeten_44_px_gross(self):
        self.kinder_anlegen()
        for breite in (320, 375, 640, 768):  # Handy, kleines Tablet; bei 640 und 768 darf es nicht auf die Mausgröße zurückfallen
            with self.subTest(breite=breite):
                kontext = self.browser.new_context(viewport={"width": breite, "height": 900})
                self.addCleanup(kontext.close)
                seite = kontext.new_page()
                seite.set_default_timeout(8000)
                seite.goto(self.app.startadresse())
                seite.locator('[data-quadrat="anna|2026-12-08"]').wait_for()
                kleine = seite.evaluate("""() => {
                    const zu_klein = [];
                    for (const k of document.querySelectorAll(".wochenbloecke [data-quadrat], .wochenbloecke .wochenwahl, .wochenbloecke .block-kopf")) {
                        const r = k.getBoundingClientRect();
                        const buchstabe = k.classList.contains("wochenwahl");  // vor den Kästchen: 44 px hoch, mindestens 28 px breit (bei 320 px ist nicht mehr Platz)
                        if (r.height < 43.9 || (buchstabe && r.width < 27.9) || (!buchstabe && !k.classList.contains("block-kopf") && r.width < 43.9)) zu_klein.push([k.className, k.dataset.quadrat || "", Math.round(r.width * 10) / 10, Math.round(r.height * 10) / 10]);
                    }
                    return zu_klein;
                }""")
                self.assertEqual(kleine, [])
                self.kein_seitwaerts_scrollen(seite)
                self.assertEqual(seite.evaluate("[...document.querySelectorAll('.wochenblock')].filter((b) => b.scrollWidth > b.clientWidth + 1).length"), 0)  # nichts ragt aus dem Block

    def test_auswahlfenster_behaelt_beim_abwaehlen_fokus_und_scrollposition(self):
        self.kinder_anlegen()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG + timedelta(days=7 * i) for i in range(1, 4)])
        seite = self.seite("pc")
        self.eigener_zeitraum(seite, "2026-12-07", "2026-12-28")
        self.offene_waehlen(seite)
        seite.get_by_text("Gewählt 32").wait_for()
        seite.locator('[data-montag="2026-12-28"]').click()
        seite.locator('[data-montag="2026-12-28"][aria-current="true"]').wait_for()
        seite.set_viewport_size({"width": 1280, "height": 200})  # niedriges Fenster: die Liste muss im Dialog scrollen
        seite.locator("#aktion").click()
        fenster = seite.locator("dialog[open]")
        fenster = fenster.locator(".v-liste")
        fenster.wait_for()
        self.assertTrue(fenster.evaluate("(f) => f.scrollHeight > f.clientHeight + 60"))
        fenster.evaluate("(f) => { f.scrollTop = 60; }")
        letzter = fenster.locator(".v-abwahl").last
        letzter.focus()
        seite.keyboard.press("Space")  # abwählen per Tastatur
        expect(seite.locator("#bestaetigen")).to_contain_text("31 Essen bestellen")
        expect(fenster.locator(".v-abwahl:checked")).to_have_count(31)
        zustand = fenster.evaluate("""(f) => ({oben: f.scrollTop, fokus: f.contains(document.activeElement) && document.activeElement.tagName,
            inChip: document.activeElement.classList.contains("v-abwahl") || document.activeElement.classList.contains("knopf")})""")
        self.assertGreaterEqual(zustand["oben"], 30)  # die Liste springt nicht nach oben
        self.assertEqual(zustand["fokus"], "INPUT")  # der Fokus bleibt im Fenster, nie auf der Seite
        self.assertTrue(zustand["inChip"])
        seite.keyboard.press("Escape")
        seite.get_by_role("button", name="Bisherige Auswahl behalten").click()
        expect(seite.locator("dialog[open]")).to_have_count(0)
        self.assertEqual(seite.evaluate("document.activeElement.id"), "aktion")  # zurück zum Knopf in der Leiste

    def test_uebersichtsabruf_und_nachsehen_sind_bei_laufendem_abruf_gesperrt(self):
        self.kinder_anlegen()

        def laeuft(route):  # ein anderes Fenster oder das gekoppelte Handy liest gerade
            antwort = route.fetch()
            daten = antwort.json()
            daten["abruf"] = {"zustand": "laeuft"}
            route.fulfill(response=antwort, json=daten)
        seite = self.seite("pc")
        seite.route("**/api/status", laeuft)
        seite.evaluate("statusLaden().then(() => neuLaden())")
        seite.wait_for_function("() => zustand.status && zustand.status.abruf && zustand.status.abruf.zustand === 'laeuft' && zustand.laedt !== true")
        expect(seite.locator("#abrufen")).to_be_disabled()
        expect(seite.locator("#abrufen-alle")).to_be_disabled()  # auch nach dem Neuaufbau der Ansicht
        # Jede neu gebaute Aufgabenliste (auch die der nächsten Aktualisierung) erzeugt „Jetzt nachsehen“ schon gesperrt.
        self.assertTrue(seite.evaluate("""() => {
            const u = structuredClone(zustand.uebersicht);
            const t = u.kinder[0].tage.find((x) => tagSichtbar(x) && x.status === 'nicht_bestellt' && x.datum >= zustand.von && x.datum <= bereichBis(zustand.von));
            t.status = 'unbekannt'; t.frist_bestellen_vorbei = true;  // ein lesbarer, ungelesener Tag ist keine Aufgabe mehr (er wird beim Bestellen gelesen); nach Fristende schon
            return aufgabenListe(u).querySelector('[data-abrufen]').disabled;
        }"""))
        seite.unroute_all(behavior="ignoreErrors")
        seite.evaluate("zustand.status.abruf = {zustand: 'fertig'}; abrufstandZeigen(zustand.status.abruf)")
        expect(seite.locator("#abrufen")).to_be_enabled()
        expect(seite.locator("#abrufen-alle")).to_be_enabled()

    def test_innere_auswahlliste_behaelt_beim_abwaehlen_ihre_scrollposition(self):
        self.kinder_anlegen()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG + timedelta(days=7 * i) for i in range(1, 4)])
        seite = self.seite("pc")
        self.eigener_zeitraum(seite, "2026-12-07", "2026-12-28")
        self.offene_waehlen(seite)
        seite.get_by_text("Gewählt 32").wait_for()
        seite.locator('[data-montag="2026-12-28"]').click()
        seite.locator('[data-montag="2026-12-28"][aria-current="true"]').wait_for()
        seite.set_viewport_size({"width": 1280, "height": 260})  # nur die Liste scrollt
        seite.locator("#aktion").click()
        liste = seite.locator("dialog[open] .v-liste")
        liste.wait_for()
        self.assertTrue(liste.evaluate("(l) => l.scrollHeight > l.clientHeight + 100"))
        mitte = seite.locator("dialog[open] .v-abwahl").nth(14)
        mitte.focus()
        # Der Knopf steht oben im sichtbaren Teil der Liste: ein Neuaufbau ohne gemerkte Position würde ihn nach unten schieben.
        liste.evaluate("(l) => { const c = document.activeElement; l.scrollTop = c.getBoundingClientRect().top - l.getBoundingClientRect().top + l.scrollTop - 4; }")
        vorher = liste.evaluate("(l) => l.scrollTop")
        self.assertGreater(vorher, 100)
        seite.keyboard.press("Space")
        expect(seite.locator("#bestaetigen")).to_contain_text("31 Essen bestellen")
        expect(liste.locator(".v-abwahl:checked")).to_have_count(31)
        nachher = seite.locator("dialog[open] .v-liste").evaluate("(l) => l.scrollTop")
        self.assertLessEqual(abs(nachher - vorher), 12, (vorher, nachher))  # die Liste bleibt stehen (ohne gemerkte Position rückt sie um etwa eine Zeile nach)

    def test_auswahlleiste_ist_eine_zeile_und_aendert_ihre_hoehe_nicht(self):
        self.kinder_anlegen()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG + timedelta(days=7 * i) for i in range(1, 4)])
        for breite in ("pc", "handy"):
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                hoehe = lambda: seite.locator(".auswahlleiste").evaluate("(l) => Math.round(l.getBoundingClientRect().height)")
                hoehen = [hoehe()]  # ohne Auswahl
                seite.locator('[id="w-anna|2026-12-07"]').check()
                seite.get_by_text("Gewählt 1").wait_for()
                hoehen.append(hoehe())  # Auswahl in der Ansicht
                self.offene_waehlen(seite)
                seite.evaluate("spanneSetzen(2)")
                seite.evaluate("spanneSetzen(1)")
                seite.locator('[data-montag="2026-12-14"]').first.click()  # eine andere Woche: Gewählte Tage, die gerade nicht zu sehen sind, stehen in Klammern
                seite.locator('[data-montag="2026-12-14"][aria-current="true"]').wait_for()
                expect(seite.locator("#auswahlzahl")).to_have_text("10 (10)")
                hoehen.append(hoehe())
                if breite == "pc":
                    self.assertLessEqual(max(hoehen) - min(hoehen), 1, hoehen)  # nichts springt, wenn sich die Zahlen ändern
                else:
                    self.assertLessEqual(max(hoehen), 76, hoehen)  # am Handy schwebt die Leiste: Sie bleibt niedrig und verschiebt nichts
                    for weite in (390, 320):  # breite Schriften des Geräts: Laufweite statt einer Schrift, die nicht überall installiert ist
                        seite.set_viewport_size({"width": weite, "height": 760})
                        seite.locator(".auswahlleiste").evaluate("(l) => { l.style.letterSpacing = '0.12em'; auswahlAktualisieren(); }")
                        self.assertLessEqual(hoehe(), 120, weite)
                        self.assertTrue(seite.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        kontext = self.browser.new_context(viewport={"width": 1800, "height": 900})  # breites Fenster: alles in einer Zeile
        self.addCleanup(kontext.close)
        breit = kontext.new_page(); breit.set_default_timeout(8000)
        breit.goto(self.app.startadresse())
        self.zur_woche(breit)
        breit.locator('[id="w-anna|2026-12-07"]').check()
        breit.get_by_text("Gewählt 1").wait_for()
        self.assertLess(breit.locator(".auswahlleiste").evaluate("(l) => l.getBoundingClientRect().height"), 75)

    def test_auswahlleiste_nutzt_beim_verkleinern_und_vergroessern_den_platz(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        for kind in ("anna", "ben"):
            seite.locator(f'[id="w-{kind}|2026-12-07"]').check()
        self.aktion_waehlen(seite, "beides")
        for breite in (1620, 1550, 900, 1280):
            with self.subTest(breite=breite):
                seite.set_viewport_size({"width": breite, "height": 800})
                if breite == 900:
                    expect(seite.locator("#aktion .kurz")).to_be_visible()
                    expect(seite.locator("#aktion .kurz")).to_contain_text("0,00 €")
                else:
                    expect(seite.locator("#aktion .lang")).to_be_visible()
                    self.assertIn("€", seite.locator("#aktion").inner_text())
                    self.assertLess(seite.locator(".auswahlleiste").bounding_box()["height"], 75)
                self.kein_seitwaerts_scrollen(seite)

    def test_auswahlleiste_haelt_hoehe_beim_wechsel_der_aktion_in_mittleren_fensterbreiten(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("anna", MONTAG + timedelta(days=1))}
        self.kinder_anlegen()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG + timedelta(days=7)])
        # Weitere Runden mit breiterer Schrift: Die Prüfung gilt nicht nur für die Schrift dieses Rechners (in der CI sind die Texte breiter).
        for breite, spur in [(b, s_) for s_ in (0, 0.06, "dejavu") for b in (641, 700, 900, 1100, 1280, 1500, 1599, 1700)]:
            with self.subTest(breite=breite, buchstabenabstand=spur):
                kontext = self.browser.new_context(viewport={"width": breite, "height": 900})
                self.addCleanup(kontext.close)
                seite = kontext.new_page(); seite.set_default_timeout(8000)
                seite.goto(self.app.startadresse())
                self.zur_woche(seite)
                if spur == "dejavu":  # eine breite Schrift wie auf dem CI-Rechner (dort fehlt „Segoe UI“)
                    seite.evaluate("document.documentElement.style.setProperty('--font', \"'DejaVu Sans', sans-serif\")")
                elif spur:
                    seite.evaluate(f"document.body.style.letterSpacing = '{spur}em'")  # über das CSSOM, die Inhaltsrichtlinie erlaubt kein eingefügtes <style>
                seite.locator('[id="w-anna|2026-12-07"]').check()  # bestellt
                seite.locator('[id="w-ben|2026-12-07"]').check()  # offen
                seite.get_by_text("Gewählt 2").wait_for()
                seite.locator('[data-montag="2026-12-14"]').first.click()  # die gewählten Tage sind gerade nicht zu sehen
                seite.locator('[data-montag="2026-12-14"][aria-current="true"]').wait_for()
                hoehe = lambda: seite.locator(".auswahlleiste").evaluate("(l) => Math.round(l.getBoundingClientRect().height)")
                hoehen = {}
                for modus in ("bestellen", "abbestellen", "beides"):
                    self.aktion_waehlen(seite, modus)
                    hoehen[modus] = hoehe()
                    sichtbar = seite.locator("#aktion").inner_text().strip()  # innerText zählt nur, was wirklich angezeigt wird: der Hauptknopf ist nie leer
                    self.assertRegex(sichtbar, r"\d", (modus, breite, spur, sichtbar))
                    self.assertTrue(sichtbar.endswith("…") or "bestellen" in sichtbar, (modus, breite, spur, sichtbar))
                self.assertLessEqual(max(hoehen.values()) - min(hoehen.values()), 1, hoehen)  # der längere Hauptknopf schiebt die Tabelle nicht nach unten

    def test_vorschau_nennt_unpassende_gewaehlte_tage_in_einem_satz_ohne_unterschied_nach_ansicht(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", MONTAG), ("anna", MONTAG + timedelta(days=7))}
        self.kinder_anlegen()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG + timedelta(days=7)])
        for breite in BREITEN:
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                for tag in ("anna|2026-12-07", "ben|2026-12-07", "anna|2026-12-08"):
                    seite.locator(f'[id="w-{tag}"]').check()
                self.zur_woche(seite, "2026-12-14")
                for tag in ("anna|2026-12-14", "ben|2026-12-15"):
                    seite.locator(f'[id="w-{tag}"]').check()
                expect(seite.locator("#auswahlzahl")).to_have_text("5 (3)")
                expect(seite.locator(".auswahl-stand")).to_have_attribute("title", "5 gewählt, 3 davon liegen außerhalb der Ansicht")
                expect(seite.locator(".auswahl-stand")).to_have_text("Gewählt 5 (3), 3 davon liegen außerhalb der Ansicht")  # für den Vorleser
                for modus in ("bestellen", "abbestellen", "beides"):
                    self.aktion_waehlen(seite, modus)
                    seite.locator("#aktion").click()
                    fenster = seite.locator("dialog[open]")
                    expect(fenster).not_to_contain_text(re.compile("außerhalb", re.I))
                    expect(fenster.locator(".v-unveraendert")).to_have_text({
                        "bestellen": ["3 weitere gewählte Tage sind schon bestellt und bleiben unverändert."],
                        "abbestellen": ["2 weitere gewählte Tage sind nicht bestellt und bleiben unverändert."], "beides": []}[modus])
                    expect(fenster.locator(".v-abwahl")).to_have_count({"bestellen": 2, "abbestellen": 3, "beides": 5}[modus])
                    self.kein_seitwaerts_scrollen(seite)
                    seite.get_by_role("button", name="Abbrechen").click()
                self.assertEqual(seite.evaluate("zustand.auswahl.size"), 5)
                self.assertEqual(self.anbieter.gesendet, [])

    def test_haekchen_der_leiste_steht_nur_neben_einer_gueltigen_auswahl(self):
        self.kinder_anlegen()
        for breite in BREITEN:
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                stand, haken = seite.locator(".auswahl-stand"), seite.locator(".auswahl-stand .symbol")
                expect(haken).to_be_hidden()  # ohne Auswahl
                for kind in ("anna", "ben"):
                    seite.locator(f'[id="w-{kind}|2026-12-07"]').check()
                expect(haken).to_be_visible()
                seite.route("**/api/status", lambda route: route.fulfill(status=500, body="{}", content_type="application/json"))
                seite.evaluate("statusLaden().then((ok) => ok || zeilenUnbekannt())")
                expect(stand).to_have_text("Stand unbekannt")
                expect(haken).to_be_hidden()  # nie ein Haken neben einem ungültigen Stand

    def test_vorschau_nennt_nach_einem_abruffehler_keine_alten_aktionen(self):
        self.kinder_anlegen()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG + timedelta(days=7 * i) for i in range(1, 4)])
        seite = self.seite("pc")
        self.offene_waehlen(seite)
        seite.locator('[data-montag="2026-12-14"]').first.click()
        seite.locator("#aktion").click()
        fenster = seite.locator("dialog[open]")
        expect(fenster.locator("#wochen-bestellen .v-abwahl").first).to_be_checked()
        seite.route("**/api/uebersicht**", lambda route: route.fulfill(status=500, content_type="application/json", body='{"fehler": "MensaMax nicht erreichbar."}'))  # der Abruf bleibt kaputt, auch beim Schließen
        seite.evaluate("zeilenUnbekannt()")  # der Abruf scheitert: die alten Status gelten nicht mehr, auch nicht im offenen Fenster
        expect(fenster).to_contain_text("Stand unbekannt")
        expect(fenster.locator("#bestaetigen, .v-abwahl")).to_have_count(0)
        with seite.expect_response("**/api/uebersicht**"):
            seite.mouse.click(2, 2)
        expect(seite.get_by_role("button", name="Erneut laden")).to_be_visible()  # die Ansicht zeigt den Fehler statt eines alten Stands

    def test_auswahlleiste_nennt_je_kind_tage_zum_bestellen_und_zum_abbestellen(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator('[id="w-anna|2026-12-08"]').check()
        seite.locator('[id="w-ben|2026-12-07"]').check()
        seite.get_by_text("Gewählt 3").wait_for()
        summe = seite.locator("#auswahlsumme")
        expect(summe.locator(".je-kind").first).to_have_attribute("title", "Anna: 2 zu bestellen, 0 abzubestellen")
        self.assertEqual(summe.locator('.je-kind [aria-hidden="true"]').first.inner_text().replace("\n", " "), "Anna 2 / 0")
        self.assertNotIn("null", summe.text_content())  # kein „null“ aus dem Trennzeichen vor dem ersten Kind
        self.assertTrue(summe.text_content().startswith("Anna"), summe.text_content())
        self.assertEqual(summe.locator(".je-kind").nth(1).get_attribute("title"), "Ben: 1 zu bestellen, 0 abzubestellen")
        self.assertEqual(summe.locator(".je-kind .nur-vorleser").first.inner_text(), "Anna: 2 zu bestellen, 0 abzubestellen")

    def test_zahlen_je_kind_stehen_auch_ohne_auswahl_in_der_leiste(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        for breite in BREITEN:
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
                summe = seite.locator("#auswahlsumme")
                anna, ben = summe.locator(".je-kind").nth(0), summe.locator(".je-kind").nth(1)
                self.assertRegex(anna.get_attribute("title"), r"^Anna: \d+ zu bestellen, 1 abzubestellen$")
                self.assertRegex(ben.get_attribute("title"), r"^Ben: \d+ zu bestellen, 0 abzubestellen$")
                self.assertTrue(summe.text_content().startswith("Anna"), summe.text_content())
                self.assertNotIn("null", summe.text_content())
                kopf = seite.locator("#aktion").get_attribute("aria-label")  # dieselben Zahlen wie der Hauptknopf, der alle offenen Tage nimmt
                offene = int(re.search(r"Anna: (\d+) zu", anna.get_attribute("title")).group(1)) + int(re.search(r"Ben: (\d+) zu", ben.get_attribute("title")).group(1))
                self.assertTrue(kopf.startswith(f"{offene} offene bestellen"), kopf)

    def test_knopf_mit_pfeil_bestellt_standardmaessig_und_bietet_abbestellen_im_menue(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        haupt, pfeil, menue = seite.locator("#aktion"), seite.locator("#aktion-menue"), seite.locator("#aktionsmenue")
        self.assertIn("offene bestellen", haupt.get_attribute("aria-label"))  # Standard: Bestellen
        expect(menue).to_be_hidden()
        self.assertEqual(pfeil.get_attribute("aria-expanded"), "false")
        pfeil.click()
        expect(menue).to_be_visible()
        self.assertEqual(pfeil.get_attribute("aria-expanded"), "true")
        self.assertEqual(menue.locator("[role=menuitemradio]").count(), 3)
        self.assertEqual(seite.locator("#modus-bestellen").get_attribute("aria-checked"), "true")
        self.assertFalse(seite.locator("#modus-beides").is_disabled())  # es gibt offene und bestellte Tage
        seite.locator("#modus-beides").click()
        expect(menue).to_be_hidden()  # die Wahl schließt das Menü
        self.assertRegex(haupt.get_attribute("aria-label"), r"^\d+ bestellen · 1 abbestellen")
        self.assertEqual(self.anbieter.gesendet, [])  # eine Wahl im Menü sendet nie etwas
        pfeil.click()
        seite.locator("#modus-abbestellen").click()
        self.assertEqual(haupt.get_attribute("aria-label"), "1 bestellte abbestellen · +3,80 € …")
        self.assertEqual(haupt.locator(".kurz").text_content(), "1 abbestellen\n+3,80 € …")

    def test_menue_des_pfeils_bedienbar_mit_tastatur_und_schliesst_wieder(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        menue = seite.locator("#aktionsmenue")
        seite.locator("#aktion-menue").focus()
        seite.keyboard.press("ArrowDown")
        expect(menue).to_be_visible()
        self.assertEqual(seite.evaluate("document.activeElement.id"), "modus-bestellen")  # der gewählte Eintrag bekommt den Fokus
        seite.keyboard.press("ArrowDown")
        self.assertEqual(seite.evaluate("document.activeElement.id"), "modus-abbestellen")
        seite.keyboard.press("Escape")
        expect(menue).to_be_hidden()
        self.assertEqual(seite.evaluate("document.activeElement.id"), "aktion-menue")  # der Fokus kehrt zum Pfeil zurück
        self.assertEqual(seite.locator("#aktion").get_attribute("aria-label").split(" ")[1], "offene")  # Escape wählt nichts
        seite.locator("#aktion-menue").click()
        expect(menue).to_be_visible()
        seite.locator("h1").first.click()  # ein Klick daneben schließt das Menü
        expect(menue).to_be_hidden()
        seite.locator("#aktion-menue").focus()
        seite.keyboard.press("ArrowDown"); seite.keyboard.press("ArrowDown"); seite.keyboard.press("Enter")
        self.assertIn("bestellte abbestellen", seite.locator("#aktion").get_attribute("aria-label"))

    def test_wahl_im_menue_gilt_nur_fuer_eine_aktion(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator('[id="w-ben|2026-12-07"]').check()
        self.aktion_waehlen(seite, "abbestellen")
        seite.locator("#aktion").click()
        seite.get_by_role("button", name="1 Essen abbestellen").click()
        seite.get_by_text("Abbestellung von MensaMax bestätigt").wait_for()
        seite.get_by_role("button", name="Schließen", exact=True).click()
        self.assertEqual(seite.evaluate("zustand.aktionModus"), None)  # danach wieder der Standard
        expect(seite.locator("#aktion")).to_have_attribute("aria-label", re.compile(r"^1 bestellen"))  # Ben ist noch gewählt und offen; erst sein Tag zählt wieder
        expect(seite.locator("#modus-abbestellen")).to_be_disabled()

    def test_ohne_auswahl_wird_nie_von_selbst_abbestellt(self):
        self.anbieter.bestellt = {(kind, date(2026, 12, tag)) for kind in ("anna", "ben") for tag in range(7, 12)}  # die ganze Woche ist bestellt
        self.kinder_anlegen()
        seite = self.seite("pc")
        haupt = seite.locator("#aktion")
        self.assertIn("offene bestellen", haupt.get_attribute("aria-label"))
        expect(haupt).to_be_disabled()  # nichts mehr offen, und der Knopf wechselt nicht still auf Abbestellen
        self.assertFalse(seite.locator("#modus-abbestellen").is_disabled())

    def test_beides_warnt_bei_negativem_guthaben_nur_fuer_das_bestellende_kind(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", MONTAG)}
        self.kinder_anlegen()
        konten = self.dienst.speicher.mensamax_kennzeichen()
        with self.dienst.speicher._verbindung() as db:
            for kind, betrag in (("anna", -100), ("ben", -500)):
                db.execute("INSERT INTO abruf_guthaben VALUES (?, ?, ?, ?)",
                           (kind, (JETZT + timedelta(seconds=1)).isoformat(), betrag, konten[kind]))
        seite = self.seite("pc")
        for tag in ("anna|2026-12-07", "ben|2026-12-07", "anna|2026-12-08"):
            seite.locator(f'[id="w-{tag}"]').check()
        self.aktion_waehlen(seite, "beides")
        aufgaben = seite.locator(".aufgaben")
        expect(aufgaben).to_contain_text("Guthaben von Anna reicht nicht")
        expect(aufgaben).to_contain_text("2,80 € für 3,80 €")
        expect(aufgaben).not_to_contain_text("Guthaben von Ben")
        seite.locator("#aktion").click()
        expect(seite.locator('[data-guthaben-warnung="anna"]')).to_be_visible()
        expect(seite.locator('[data-guthaben-warnung="ben"]')).to_have_count(0)
        seite.get_by_role("button", name="Abbrechen").click()
        self.aktion_waehlen(seite, "abbestellen")
        expect(aufgaben).not_to_contain_text("Guthaben von Anna")
        self.assertEqual(self.anbieter.gesendet, [])

    def test_beides_verrechnet_abbestellungen_nur_im_eigenen_konto(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("anna", MONTAG + timedelta(days=1))}
        self.kinder_anlegen()
        konten = self.dienst.speicher.mensamax_kennzeichen()
        with self.dienst.speicher._verbindung() as db:
            for kind in ("anna", "ben"):
                db.execute("INSERT INTO abruf_guthaben VALUES (?, ?, ?, ?)",
                           (kind, (JETZT + timedelta(seconds=1)).isoformat(), 0, konten[kind]))
        for breite in BREITEN:
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                seite.emulate_media(color_scheme="dark" if breite == "handy" else "light")
                for tag in ("anna|2026-12-07", "anna|2026-12-08", "anna|2026-12-09", "ben|2026-12-07"):
                    seite.locator(f'[id="w-{tag}"]').check()
                seite.locator("#aktion-menue").click()
                beides = seite.locator("#modus-beides")
                expect(beides).to_contain_text("2 + 2 Tage · 0,00 €")
                expect(beides).to_contain_text("Anna +3,80 € · Ben -3,80 €")
                self.kein_seitwaerts_scrollen(seite)
                beides.click()
                expect(seite.locator(".aufgaben")).not_to_contain_text("Guthaben von Anna")
                expect(seite.locator(".aufgaben")).to_contain_text("Guthaben von Ben")
                for saldo in ("0,00 €", "+3,80 €"):
                    expect(seite.locator("#aktion")).to_contain_text("· " + saldo)
                    seite.locator("#aktion").click()
                    expect(seite.locator("#bestaetigen")).to_contain_text("(" + saldo + ")")
                    # Eine Zeile je Kind wie in der Auswahlleiste, ohne Überschrift, Reihenfolge und Gesamtsumme (die nennt der Knopf).
                    konten_kasten = seite.locator(".v-konten")
                    expect(konten_kasten.locator('[data-konto="anna"] [aria-hidden]')).to_have_text("1 / 2")
                    expect(konten_kasten.locator('[data-konto="anna"] .nur-vorleser')).to_have_text("1 zu bestellen, 2 abzubestellen")
                    expect(konten_kasten.locator('[data-konto="anna"]')).to_contain_text("· +3,80 €")
                    expect(konten_kasten.locator('[data-konto="anna"]')).to_contain_text("danach ca. 3,80 €")
                    self.assertEqual(konten_kasten.locator(":scope > *").count(), 2 if saldo == "0,00 €" else 1)
                    self.assertEqual(seite.locator('[data-guthaben-warnung="anna"]').count(), 0)
                    if saldo == "0,00 €":
                        expect(seite.locator('[data-guthaben-warnung="ben"]')).to_be_visible()
                    self.kein_seitwaerts_scrollen(seite)
                    seite.get_by_role("button", name="Abbrechen").click()
                    seite.locator('[id="w-ben|2026-12-07"]').uncheck()
                self.assertEqual(self.anbieter.gesendet, [])

    def test_bestellen_und_abbestellen_in_einem_zug_mit_einer_vorschau(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()  # bestellt: wird abbestellt
        seite.locator('[id="w-ben|2026-12-07"]').check()  # offen: wird bestellt
        self.aktion_waehlen(seite, "beides")
        seite.locator("#aktion").click()
        fenster = seite.locator("#fenster")
        fenster.get_by_role("heading", name="Abbestellen (1 Tag)", exact=True).wait_for()
        fenster.get_by_role("heading", name="Bestellen (1 Tag)", exact=True).wait_for()
        self.assertLess(fenster.locator("#vorschau-abbestellen").bounding_box()["y"], fenster.locator("#vorschau-bestellen").bounding_box()["y"])  # erst abbestellen
        self.assertEqual(fenster.locator(".v-wochen").count(), 2)
        self.assertEqual(self.anbieter.gesendet, [])  # die Vorschau sendet nichts
        with seite.expect_request(lambda a: a.url.endswith("/api/bestellen/beides")):  # ein Auftrag, die Reihenfolge prüft der Dienst
            fenster.get_by_role("button", name=re.compile(r"^1 Essen bestellen und 1 abbestellen")).click()
        fenster.get_by_role("heading", name="Ergebnis").wait_for()
        expect(fenster.locator("h3").nth(0)).to_have_text("Abbestellen")
        expect(fenster.locator("h3").nth(1)).to_have_text("Bestellen")
        expect(fenster).to_contain_text("Guthabenänderung aus bestätigten Essen: 0,00 €")
        expect(fenster).to_contain_text("Anna +3,80 €")
        expect(fenster).to_contain_text("Ben -3,80 €")
        self.assertIn("Abbestellung von MensaMax bestätigt", fenster.inner_text())
        self.assertIn("Von MensaMax bestätigt", fenster.inner_text())
        self.assertEqual(self.anbieter.gesendet, [("anna", MONTAG, "abbestellen"), ("ben", MONTAG, "bestellen")])  # erst abbestellen, dann bestellen
        self.assertEqual(self.anbieter.bestellt, {("ben", MONTAG)})
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
        self.assertNotIn("null", fenster.inner_text())

    def test_beides_bestellt_nicht_wenn_das_abbestellen_nicht_gesendet_wurde(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        anfragen = []
        def abfangen(route):  # der Dienst lehnt den ganzen Auftrag ab (etwa veraltete Vorschau des Abbestellens)
            anfragen.append(route.request.post_data_json)
            route.fulfill(status=409, content_type="application/json", body='{"fehler": "Die Vorschau ist veraltet."}')
        seite.route("**/api/bestellen/beides", abfangen)
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator('[id="w-ben|2026-12-07"]').check()
        self.aktion_waehlen(seite, "beides")
        seite.locator("#aktion").click()
        seite.get_by_role("button", name=re.compile(r"^1 Essen bestellen und 1 abbestellen")).click()
        seite.get_by_text("Die Vorschau ist veraltet.").wait_for()
        self.assertEqual(len(anfragen), 1)
        self.assertEqual((anfragen[0]["abbestellen"]["aktion"], anfragen[0]["bestellen"]["aktion"]), ("abbestellen", "bestellen"))
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(seite.evaluate("[...zustand.auswahl].sort()"), ["anna|2026-12-07", "ben|2026-12-07"])  # nichts ist verbraucht

    def test_beides_bestellt_nicht_wenn_der_ausgang_des_abbestellens_unklar_ist(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.anbieter.nach_senden_defekt = {("anna", MONTAG)}  # nach dem Abbestellklick ist die Woche nicht lesbar: keine Bestätigung
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator('[id="w-ben|2026-12-07"]').check()
        self.aktion_waehlen(seite, "beides")
        seite.locator("#aktion").click()
        seite.get_by_role("button", name=re.compile(r"^1 Essen bestellen und 1 abbestellen")).click()
        stopp = seite.locator("#ergebnis-stopp")
        stopp.wait_for()
        self.assertIn("nicht gesendet", stopp.inner_text())
        self.assertIn("Unklar", seite.locator("#fenster").inner_text())
        self.assertEqual([a for _, _, a in self.anbieter.gesendet], ["abbestellen"])  # das Bestellen ging nie raus
        self.assertEqual(seite.evaluate("[...zustand.auswahl]"), ["ben|2026-12-07"])  # Bens Tag bleibt gewählt, bestellt wurde nichts

    def test_beides_zeigt_den_fortschritt(self):
        # Review PR #38 (Codex, Runde 2): auch die kombinierte Aktion zeigt den Fortschritt ihrer Teile auf dem Knopf.
        self.kinder_anlegen()
        seite = self.seite("pc")
        stand = {"-ab": {"bearbeitet": 12, "gesamt": 41}, "-be": {"bearbeitet": 0, "gesamt": 0}}
        seite.route("**/api/fortschritt/**", lambda route: route.fulfill(json=stand["-be" if route.request.url.endswith("-be") else "-ab"]))
        seite.evaluate("() => { window.testKnopf = el('button', {}, 'Wird gesendet …'); document.body.append(testKnopf); window.testEnde = beidesFortschritt('auftrag-test-1', 41, 3, testKnopf); }")
        expect(seite.locator("body > button").last).to_have_text("Abbestellen: 12 von 41 bearbeitet …")
        stand["-ab"] = {"bearbeitet": 41, "gesamt": 41}
        expect(seite.locator("body > button").last).to_have_text("Abbestellen: Ergebnis wird geprüft …")
        stand["-be"] = {"bearbeitet": 1, "gesamt": 3}  # danach läuft der Bestellteil: sein Stand hat Vorrang
        expect(seite.locator("body > button").last).to_have_text("Bestellen: 1 von 3 bearbeitet …")
        seite.evaluate("testEnde()")
        self.assertEqual(seite.evaluate("String(beidesFortschritt('auftrag-test-2', 1, 0, testKnopf))"), "() => {}")  # bei einem einzelnen Essen kein Fortschritt

    def test_beides_ueberschreibt_kein_inzwischen_geoeffnetes_fenster(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        def abfangen(route):  # während des Auftrags öffnet sich ein anderes Fenster (hier stellvertretend ein Formular)
            seite.evaluate("fensterOeffnen('Fremdes Formular', el('p', {}, 'Ungespeicherte Eingabe'))")
            route.continue_()
        seite.route("**/api/bestellen/beides", abfangen)
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator('[id="w-ben|2026-12-07"]').check()
        self.aktion_waehlen(seite, "beides")
        seite.locator("#aktion").click()
        seite.get_by_role("button", name=re.compile(r"^1 Essen bestellen und 1 abbestellen")).click()
        seite.wait_for_function("() => meldungenOffen().length === 1")  # das Ergebnis erscheint nur als Meldung
        self.assertEqual([a for _, _, a in self.anbieter.gesendet], ["abbestellen", "bestellen"])
        self.assertEqual(seite.locator("#fenster-titel").text_content(), "Fremdes Formular")
        self.assertIn("Ungespeicherte Eingabe", seite.locator("#fenster").inner_text())
        expect(seite.locator(".kurzkarte")).to_have_count(0)  # unter einem Fenster liefe die kurze Meldung ungesehen ab
        seite.get_by_role("button", name="Fenster schließen").click()  # erst danach ist der Hinweis bedienbar
        seite.get_by_role("button", name="Ansehen").click()
        seite.get_by_role("heading", name="Ergebnis").wait_for()
        self.assertIn("Abbestellen", seite.locator("#fenster").inner_text())

    def test_beides_bestellt_nicht_wenn_das_abbestellen_regulaer_als_nicht_gesendet_antwortet(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.anbieter.ablehnen = {("anna", MONTAG)}  # MensaMax führt den Abbestellklick nicht aus
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator('[id="w-ben|2026-12-07"]').check()
        self.aktion_waehlen(seite, "beides")
        seite.locator("#aktion").click()
        seite.get_by_role("button", name=re.compile(r"^1 Essen bestellen und 1 abbestellen")).click()
        seite.locator("#ergebnis-stopp").wait_for()
        self.assertNotIn("bestellen", [a for _, _, a in self.anbieter.gesendet])
        self.assertNotIn(("ben", MONTAG), self.anbieter.bestellt)
        self.assertIn("ben|2026-12-07", seite.evaluate("[...zustand.auswahl]"))

    def test_menue_des_pfeils_oeffnet_mit_enter_und_leertaste_im_menue(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        for taste in ("Enter", "Space"):
            with self.subTest(taste=taste):
                seite.locator("#aktion-menue").focus()
                seite.keyboard.press(taste)
                expect(seite.locator("#aktionsmenue")).to_be_visible()
                self.assertEqual(seite.evaluate("document.activeElement.id"), "modus-bestellen")  # der Fokus liegt im Menü
                seite.keyboard.press("Escape")  # und Escape erreicht es
                expect(seite.locator("#aktionsmenue")).to_be_hidden()
                self.assertEqual(seite.evaluate("document.activeElement.id"), "aktion-menue")
        seite.locator("#aktion-menue").focus()
        seite.keyboard.press("Enter")
        seite.keyboard.press("Escape")
        seite.keyboard.press("Enter")
        seite.keyboard.press("ArrowDown")
        seite.keyboard.press("Enter")
        self.assertIn("bestellte abbestellen", seite.locator("#aktion").get_attribute("aria-label"))

    def test_per_maus_geoeffnetes_menue_schliesst_mit_escape_und_tab(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator("#aktion-menue").click()  # Maus: der Fokus bleibt auf dem Pfeil
        expect(seite.locator("#aktionsmenue")).to_be_visible()
        self.assertEqual(seite.evaluate("document.activeElement.id"), "aktion-menue")
        seite.keyboard.press("Escape")
        expect(seite.locator("#aktionsmenue")).to_be_hidden()
        self.assertEqual(seite.locator("#aktion-menue").get_attribute("aria-expanded"), "false")
        self.assertEqual(seite.evaluate("document.activeElement.id"), "aktion-menue")
        seite.locator("#aktion-menue").click()
        expect(seite.locator("#aktionsmenue")).to_be_visible()
        seite.keyboard.press("Tab")
        expect(seite.locator("#aktionsmenue")).to_be_hidden()
        self.assertEqual(seite.locator("#aktion-menue").get_attribute("aria-expanded"), "false")

    def test_kinderkuerzel_wie_constructor_stoert_die_zahlen_der_leiste_nicht(self):
        self.kinder_anlegen()
        status, antwort = self.dienst.kind_speichern({"kind": "constructor", "name": "Konstanze", "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                                      "benutzer": "konstanze-test", "kennwort": "kennwort-konstanze"})
        self.assertEqual(status, 200, antwort)
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [mensamax.montag(date(2026, 11, 30)), MONTAG])
        seite = self.seite("pc")
        seite.locator('[id="w-constructor|2026-12-07"]').wait_for()
        expect(seite.locator("#aktion .lang")).to_have_text("15 offene bestellen · 57,00 € …")  # drei Kinder mit je fünf Tagen
        expect(seite.locator("#auswahlsumme")).to_contain_text("Konstanze")
        seite.locator('[id="w-constructor|2026-12-07"]').check()
        expect(seite.locator("#auswahlsumme .je-kind", has_text="Konstanze")).to_have_attribute("title", "Konstanze: 1 zu bestellen, 0 abzubestellen")

    def test_abwaehlen_des_letzten_tags_setzt_die_aktionswahl_zurueck(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        self.aktion_waehlen(seite, "abbestellen")
        expect(seite.locator("#aktion .lang")).to_have_text("1 abbestellen · +3,80 € …")
        seite.locator('[id="w-anna|2026-12-07"]').uncheck()  # der letzte Haken fällt: die Wahl gehörte zu dieser Auswahl
        expect(seite.locator("#aktion .lang")).to_have_text(re.compile(r"^8 offene bestellen"))
        self.assertIsNone(seite.evaluate("zustand.aktionModus"))
        # Ohne Auswahl ausdrücklich gewählt, bleibt die Zeitraumaktion dagegen bestehen.
        self.aktion_waehlen(seite, "abbestellen")
        expect(seite.locator("#aktion .lang")).to_have_text("2 bestellte abbestellen · +7,60 € …")

    def test_beides_verwirft_die_vorschau_wenn_sich_die_auswahl_beim_laden_aendert(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("anna", MONTAG + timedelta(days=1))}
        self.kinder_anlegen()
        seite = self.seite("pc")
        gehalten, bestellt = [], []
        def vorschau_halten(route):
            if not gehalten:
                gehalten.append(route)  # die erste Vorschau (Abbestellen) hängt
            else:
                route.continue_()
        seite.route("**/api/vorschau", vorschau_halten)
        seite.on("request", lambda r: bestellt.append(r.url) if r.url.endswith("/api/bestellen") else None)
        seite.locator('[id="w-anna|2026-12-07"]').check()  # bestellt: wird abbestellt
        seite.locator('[id="w-ben|2026-12-08"]').check()  # offen: wird bestellt
        self.aktion_waehlen(seite, "beides")
        seite.locator("#aktion").click()
        self.warten_auf(seite, gehalten)  # die Anfrage ist unterwegs
        seite.locator('[id="w-anna|2026-12-07"]').uncheck()  # während des Ladens: anderer Tag
        seite.locator('[id="w-anna|2026-12-08"]').check()
        gehalten[0].continue_()
        seite.locator("#auswahl-geaendert").wait_for()
        expect(seite.locator("#auswahl-geaendert")).to_contain_text("Es wurde nichts gesendet")
        self.assertEqual(seite.locator("#bestaetigen").count(), 0)  # keine Vorschau mit den Teilen aus zwei Auswahlen
        self.assertEqual(bestellt, [])
        self.assertEqual(self.anbieter.gesendet, [])

    def test_beides_baut_beide_teile_aus_der_beim_start_gewaehlten_auswahl_auch_bei_hin_und_zurueck(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        gehalten, anfragen = [], []
        def vorschau_halten(route):
            anfragen.append((route.request.post_data_json["aktion"], sorted(t["datum"] for t in route.request.post_data_json["tage"])))
            gehalten.append(route)  # beide Vorschauen hängen, bis der Test sie freigibt
        seite.route("**/api/vorschau", vorschau_halten)
        seite.locator('[id="w-anna|2026-12-07"]').check()  # bestellt: wird abbestellt
        seite.locator('[id="w-ben|2026-12-07"]').check()  # offen: wird bestellt
        self.aktion_waehlen(seite, "beides")
        seite.locator("#aktion").click()
        self.warten_auf(seite, gehalten, 1)
        seite.locator('[id="w-ben|2026-12-07"]').uncheck()  # während des ersten Teils: anderer Tag
        seite.locator('[id="w-ben|2026-12-08"]').check()
        gehalten[0].continue_()
        self.warten_auf(seite, gehalten, 2)  # der zweite Teil ist unterwegs
        seite.locator('[id="w-ben|2026-12-08"]').uncheck()  # und wieder zurück zur ursprünglichen Auswahl
        seite.locator('[id="w-ben|2026-12-07"]').check()
        gehalten[1].continue_()
        seite.locator("#bestaetigen").wait_for()
        self.assertEqual(anfragen[1], ("bestellen", ["2026-12-07"]))  # nicht der inzwischen abgewählte Dienstag
        expect(seite.locator("#vorschau-bestellen")).to_have_text("Bestellen (1 Tag)")
        seite.locator("#bestaetigen").click()
        seite.get_by_role("heading", name="Ergebnis").wait_for()
        self.assertNotIn(("ben", MONTAG + timedelta(days=1)), self.anbieter.bestellt)
        self.assertIn(("ben", MONTAG), self.anbieter.bestellt)
        self.assertNotIn(("anna", MONTAG), self.anbieter.bestellt)

    def test_beides_liest_nach_verlorener_antwort_beide_teile_nach(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        anfragen = []
        def antwort_geht_verloren(route):
            anfragen.append(1)
            route.fetch()  # der Dienst führt beide Teile aus ...
            route.fulfill(status=500, body="{}", content_type="application/json")  # ... die Antwort kommt nie an
        seite.route("**/api/bestellen/beides", antwort_geht_verloren)
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator('[id="w-ben|2026-12-07"]').check()
        self.aktion_waehlen(seite, "beides")
        seite.locator("#aktion").click()
        seite.get_by_role("button", name=re.compile(r"^1 Essen bestellen und 1 abbestellen")).click()
        seite.get_by_role("heading", name="Ergebnis").wait_for(timeout=15000)  # nachgelesen, nie neu gesendet
        expect(seite.locator("#fenster")).to_contain_text("Abbestellung von MensaMax bestätigt")
        expect(seite.locator("#fenster")).to_contain_text("Von MensaMax bestätigt")
        self.assertEqual(anfragen, [1])
        self.assertEqual([a for _, _, a in self.anbieter.gesendet], ["abbestellen", "bestellen"])
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)

    def test_beides_nennt_nach_verlorener_antwort_dass_das_bestellen_ungesendet_blieb(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.anbieter.ablehnen = {("anna", MONTAG)}  # das Abbestellen wird nicht bestätigt: der Dienst sendet das Bestellen nie
        def antwort_geht_verloren(route):
            route.fetch()
            route.fulfill(status=500, body="{}", content_type="application/json")
        seite.route("**/api/bestellen/beides", antwort_geht_verloren)
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator('[id="w-ben|2026-12-07"]').check()
        self.aktion_waehlen(seite, "beides")
        seite.locator("#aktion").click()
        seite.get_by_role("button", name=re.compile(r"^1 Essen bestellen und 1 abbestellen")).click()
        seite.locator("#ergebnis-stopp").wait_for(timeout=15000)  # nachgelesenes Ergebnis des Abbestellens samt Stopp
        expect(seite.locator("#ergebnis-stopp")).to_contain_text("Das Bestellen wurde nicht gesendet")
        self.assertNotIn(("ben", MONTAG), self.anbieter.bestellt)
        self.assertIn("ben|2026-12-07", seite.evaluate("[...zustand.auswahl]"))

    def test_beides_zeigt_das_abbestellen_weiter_an_wenn_das_bestellen_scheitert(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        echt = self.dienst.bestellen
        def bestellteil_abgelehnt(eingabe):  # das Abbestellen gelingt, das Bestellen lehnt der Dienst danach ab (etwa veraltete Vorschau)
            if eingabe.get("aktion") == "bestellen":
                return 409, {"fehler": "Das Bestellen wurde abgelehnt."}
            return echt(eingabe)
        with patch.object(self.dienst, "bestellen", bestellteil_abgelehnt):
            seite.locator('[id="w-anna|2026-12-07"]').check()
            seite.locator('[id="w-ben|2026-12-07"]').check()
            self.aktion_waehlen(seite, "beides")
            seite.locator("#aktion").click()
            seite.get_by_role("button", name=re.compile(r"^1 Essen bestellen und 1 abbestellen")).click()
            seite.locator("#ergebnis-stopp").wait_for()
        expect(seite.locator("#ergebnis-stopp")).to_contain_text("Das Bestellen wurde abgelehnt.")
        expect(seite.locator("#fenster")).to_contain_text("Abbestellung von MensaMax bestätigt")  # das Abbestellen bleibt sichtbar
        self.assertEqual(self.anbieter.bestellt, set())  # das Abbestellen ist geschehen
        self.assertEqual(seite.evaluate("[...zustand.auswahl]"), ["ben|2026-12-07"])  # nur das Abbestellen ist verbraucht

    def test_aktionen_sitzen_rechts_und_springen_nicht_bei_einer_auswahl(self):
        self.kinder_anlegen()
        for breite in BREITEN:
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                lage = lambda: seite.locator(".auswahl-knoepfe").evaluate("(k) => { const r = k.getBoundingClientRect(), l = k.closest('.auswahlleiste').getBoundingClientRect(); return {x: Math.round(r.x), rechts: Math.round(l.right - r.right)}; }")
                ohne = lage()
                self.assertLessEqual(ohne["rechts"], 24, ohne)  # rechtsbündig, nicht links neben dem Text
                seite.locator('[id="w-anna|2026-12-07"]').check()
                seite.get_by_text("Gewählt 1").wait_for()
                self.assertLessEqual(abs(lage()["rechts"] - ohne["rechts"]), 1, (ohne, lage()))  # das Kreuz hält seinen Platz, die rechte Kante der Aktionen rutscht nicht
                self.kein_seitwaerts_scrollen(seite)

    def test_menue_des_pfeils_bleibt_im_sichtbaren_bereich(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        for breite in BREITEN:
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                seite.locator("#aktion-menue").click()
                seite.wait_for_function("() => document.getAnimations().length === 0")  # das Menü wächst aus dem Pfeil, gemessen wird am Ende
                kasten = seite.locator("#aktionsmenue").bounding_box()
                fenster = seite.viewport_size
                self.assertGreaterEqual(kasten["x"], 0, kasten)
                self.assertLessEqual(kasten["x"] + kasten["width"], fenster["width"], kasten)
                for eintrag in seite.locator(".menue-eintrag").all():
                    self.assertGreaterEqual(eintrag.bounding_box()["height"], 44)  # Berührungsfläche
                self.kein_seitwaerts_scrollen(seite)

    def test_knopf_fuer_alle_wochen_heisst_abrufen(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        knopf = seite.locator("#abrufen-alle")
        expect(knopf).to_have_text("12 Wochen abrufen")  # wie „MensaMax abrufen“ oben, nicht „lesen“
        self.assertIn("abrufen", knopf.get_attribute("title"))


    def test_rotes_kreuz_hebt_die_auswahl_erst_nach_rueckfrage_auf(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        kreuz = seite.locator("#auswahl-leeren")
        self.assertTrue(kreuz.is_hidden())  # ohne Auswahl gibt es nichts aufzuheben
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator('[id="w-ben|2026-12-07"]').check()
        expect(kreuz).to_be_visible()
        self.assertEqual(kreuz.get_attribute("aria-label"), "Auswahl aufheben")
        kreuz.click()
        expect(seite.locator("#fenster")).to_contain_text("2 gewählte Tage werden abgewählt")
        self.assertEqual(seite.evaluate("document.activeElement.id"), "aufheben-abbrechen")  # die sichere Wahl hat den Fokus
        seite.get_by_role("button", name="Abbrechen").click()
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 2)  # abgebrochen: nichts verloren
        self.assertEqual(seite.evaluate("document.activeElement.id"), "auswahl-leeren")  # der Fokus kehrt zum Kreuz zurück
        kreuz.click()
        seite.keyboard.press("Escape")
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 2)  # Escape bricht auch ab
        kreuz.click()
        seite.locator("#aufheben-bestaetigen").click()
        expect(seite.locator(".auswahl-stand")).not_to_contain_text("Gewählt")
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)

    def test_buchstabe_vor_den_kaestchen_waehlt_die_woche_und_der_kopf_hat_keine_zweiten_knoepfe(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.assertEqual(seite.locator(".block-kopfzeile button.wochenwahl").count(), 0)  # kein zweites Symbol je Kind im Kopf
        zeile = seite.locator('.wochenblock:has([data-montag="2026-12-07"]) .quadrate:has(> button.wochenwahl)').first  # über den Kindern steht die Zeile mit dem Datum
        buchstabe = zeile.locator("> button.wochenwahl")
        self.assertEqual(buchstabe.get_attribute("data-kind"), "anna")
        self.assertEqual(seite.locator(".wochenblock").first.locator(".quadrate > button.wochenwahl").count(), 2)  # ein Buchstabe je Kind
        buchstabe.click()
        self.assertEqual(seite.evaluate("[...zustand.auswahl].filter((s) => /^anna\\|2026-12-(07|08|09|10|11)$/.test(s)).length"), 5)
        buchstabe.click()
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)

    def abruf_haengt(self, bei=3):
        """Hält das Lesen vor der angegebenen Kind-Woche an, bei mehreren vor jeder: Rückgabe (weiter, erreicht)."""
        stellen = bei if isinstance(bei, tuple) else (bei,)
        weiter, erreicht, echt = threading.Event(), threading.Event(), self.anbieter.lesen
        self.addCleanup(weiter.set)

        def lesen(konten, geheim_, wochen, *angaben, fortschritt=None, abbruch=None, **zusatz):
            ergebnis, nr = {k.kind: {"wochen": {}} for k in konten}, 0
            for kind_nr, konto in enumerate(konten, 1):
                for woche_nr, w in enumerate(wochen, 1):
                    if abbruch():
                        return ergebnis
                    fortschritt(kind_nr, len(konten), woche_nr, len(wochen))
                    nr += 1
                    if nr in stellen:
                        erreicht.set()
                        weiter.wait(25)
                        if nr != stellen[-1]:
                            weiter.clear()
                    ergebnis[konto.kind]["wochen"].update(echt([konto], geheim_, [w], **zusatz)[konto.kind]["wochen"])
            return ergebnis
        patcher = patch.object(mensamax, "lesen", lesen)
        patcher.start()
        self.addCleanup(patcher.stop)
        return weiter, erreicht

    def test_abruf_zeigt_kind_und_woche_auch_in_einem_neuen_fenster_und_laesst_sich_dort_abbrechen(self):
        self.kinder_anlegen()
        for abbrechen in (False, True):
            with self.subTest(abbrechen=abbrechen):
                weiter, erreicht = self.abruf_haengt(bei=14)
                self.dienst.abruf_pause = 0
                seite = self.seite("pc")
                expect(seite.locator("#abruf-laeuft")).to_be_hidden()
                seite.locator("#abrufen-alle").click()
                self.assertTrue(erreicht.wait(15))
                for ansicht in (seite, self.seite("handy")):  # das startende und ein neu geöffnetes Fenster
                    leiste = ansicht.locator("#abruf-laeuft")
                    expect(leiste).to_contain_text("Kind 2 von 2, Woche 2 von 12")
                    self.assertEqual(leiste.locator("progress").evaluate("(b) => [b.value, b.max]"), [13, 24])
                    self.kein_seitwaerts_scrollen(ansicht)
                    expect(ansicht.locator("#abrufen")).to_be_disabled()
                if abbrechen:
                    knopf = leiste.locator("button")
                    knopf.focus()
                    seite.locator("#abruf-laeuft button").focus()  # hier nur mit Fokus, ohne zu drücken
                    knopf.press("Enter")  # das andere Fenster bricht ab
                    expect(knopf).to_have_text("Wird abgebrochen …")
                    expect(knopf).to_be_disabled()
                    expect(leiste).to_contain_text("Endet nach der aktuellen Woche")
                    expect(seite.locator("#abruf-laeuft button")).to_have_text("Wird abgebrochen …")
                weiter.set()
                for ansicht in (seite, leiste.page):
                    expect(ansicht.locator("#abruf-laeuft")).to_be_hidden(timeout=15000)
                    expect(ansicht.locator("#abrufstand")).to_contain_text("abgebrochen: 14 von 24 Kind-Wochen gelesen" if abbrechen else "abgerufen für 12 Wochen")
                    expect(ansicht.locator("#abrufen")).to_be_enabled()
                    if abbrechen:
                        expect(ansicht.locator("#abrufen")).to_be_focused()  # der Fokus fällt nicht auf den Seitenanfang

    def test_gelesene_woche_erscheint_waehrend_der_abruf_noch_laeuft(self):
        # Wunsch des Nutzers vom 27.12.2026, im startenden und in einem anderen Fenster; Auswahl und Fokus bleiben.
        self.kinder_anlegen()
        anderes = self.seite("handy")
        weiter, erreicht = self.abruf_haengt(bei=3)
        seite = self.seite("pc")
        for s in (seite, anderes):
            expect(s.locator('[data-quadrat="anna|2026-12-14"]')).to_have_class(re.compile("unbekannt|lesbar"))
        seite.locator('[id="w-ben|2026-12-08"]').check()
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", MONTAG)}
        seite.locator("#abrufen-alle").click()
        self.assertTrue(erreicht.wait(15))
        for s in (seite, anderes):
            s.evaluate("statusLaden()")
            expect(s.locator('[data-zeile="anna|2026-12-07"]')).to_have_attribute("data-status", "bestellt", timeout=15000)
            expect(s.locator("#abruf-laeuft")).to_contain_text("Kind 1 von 2, Woche 3 von 12")
            expect(s.locator('[data-zeile="ben|2026-12-07"]')).to_have_attribute("data-status", "nicht_bestellt")  # Ben ist noch nicht gelesen
        expect(seite.locator('[id="w-ben|2026-12-08"]')).to_be_checked()
        weiter.set()
        for s in (seite, anderes):
            expect(s.locator("#abruf-laeuft")).to_be_hidden(timeout=15000)
            expect(s.locator('[data-zeile="ben|2026-12-07"]')).to_have_attribute("data-status", "bestellt")

    def test_bestaetigte_woche_erscheint_waehrend_die_bestellung_noch_laeuft(self):
        # Wunsch des Nutzers vom 27.12.2026: Nur was MensaMax noch nicht bestätigt hat, heißt weiter „Wird bestellt“.
        self.kinder_anlegen()
        weiter, erreicht = threading.Event(), threading.Event()
        self.addCleanup(weiter.set)

        def haengt(kind, montag):  # Annas Woche ist bestätigt, Bens noch nicht begonnen
            if kind == "anna":
                erreicht.set()
                weiter.wait(30)
        seite, anderes = self.seite("pc"), self.seite("handy")
        self.absenden(seite, "anna|2026-12-07", "ben|2026-12-07")
        self.anbieter.nach_woche = haengt
        seite.locator("#bestaetigen").click()
        self.assertTrue(erreicht.wait(15))
        seite.evaluate("document.getElementById('fenster').close()")
        anderes.evaluate("statusLaden()")
        for s in (seite, anderes):
            expect(s.locator('[data-zeile="anna|2026-12-07"]')).to_have_attribute("data-status", "bestellt", timeout=15000)
            expect(s.locator('[data-zeile="ben|2026-12-07"]')).to_have_attribute("data-status", "wird_bestellt")
            expect(s.locator("#bestellung-laeuft")).to_contain_text("1 von 2 bearbeitet")
        weiter.set()
        for s in (seite, anderes):
            expect(s.locator('[data-zeile="ben|2026-12-07"]')).to_have_attribute("data-status", "bestellt", timeout=15000)

    def kreis_frei(self, seite, wahl="#laufkreis"):
        """Der Kreis ist ganz im Bild, und kein anderes Element verdeckt ihn."""
        expect(seite.locator(wahl)).to_be_visible()
        seite.wait_for_function("""(wahl) => { const k = document.querySelector(wahl), r = k.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
            return r.top >= 0 && r.bottom <= innerHeight && [[x, r.top + 3], [x, r.bottom - 3], [r.left + 3, y], [r.right - 3, y]].every((p) => k.contains(document.elementFromPoint(...p))); }""", arg=wahl)

    def test_kreis_zeigt_den_abruf_in_jedem_bereich_und_beim_scrollen(self):
        # Wünsche des Nutzers vom 27.12.2026: Stand überall sichtbar, als Kreis unten rechts; Antippen klappt die große Leiste auf.
        self.kinder_anlegen()
        weiter, erreicht = self.abruf_haengt(bei=14)
        self.dienst.abruf_pause = 0
        startend = self.seite("pc")
        expect(startend.locator(".laufkreis")).to_have_count(0)  # ohne Vorgang gibt es ihn nicht
        startend.locator("#abrufen-alle").click()
        self.assertTrue(erreicht.wait(15))
        seiten = [startend, self.seite("handy")]  # das startende und ein neu geöffnetes Fenster
        for seite in seiten:
            with self.subTest(breite=seite.viewport_size["width"]):
                schwebend, leiste, karte = (seite.locator(w) for w in ("#laufkreis", "#abruf-laeuft", "#laufkarte"))
                expect(leiste).to_contain_text("Kind 2 von 2, Woche 2 von 12")
                seite.evaluate("scrollTo(0, 0)")
                self.kein_seitwaerts_scrollen(seite)
                expect(schwebend).to_be_hidden()  # nie doppelt: Die Leiste ist im Bild
                # Auf keiner Stelle dazwischen fehlt beides: „Abbrechen“ der Leiste und der Kreis (Review homebase PR #104).
                luecken = seite.evaluate("""async () => {
                    const zuSehen = (k) => { if (!k?.getClientRects().length) return false; const r = k.getBoundingClientRect(), y = (r.top + r.bottom) / 2;
                      return y > 0 && y < innerHeight && k.contains(document.elementFromPoint(r.left + r.width / 2, y)); };
                    const bild = () => new Promise(requestAnimationFrame), fehlt = [];
                    const ende = document.querySelector("#abruf-laeuft").getBoundingClientRect().bottom + 20;
                    for (let y = 0; y <= ende; y += 5) {
                      scrollTo(0, y); await bild(); await bild(); await bild();
                      if (!["#abruf-abbrechen", "#laufkreis"].some((w) => zuSehen(document.querySelector(w)))) fehlt.push(y);
                    }
                    return fehlt; }""")
                self.assertEqual(luecken, [])
                hoehe = seite.evaluate("document.documentElement.scrollHeight")
                seite.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
                self.kreis_frei(seite)
                expect(schwebend).to_have_text("13/24")
                expect(schwebend).to_have_accessible_name("Abruf läuft, Kind 2 von 2, Woche 2 von 12")
                self.assertEqual(seite.evaluate("document.documentElement.scrollHeight"), hoehe)  # nichts verschiebt sich
                stelle = seite.evaluate("scrollY")
                for bereich in (None, "automatik", "meldungen", "info"):
                    if bereich:
                        seite.evaluate("(b) => { location.hash = '#/' + b; }", bereich)
                        expect(leiste).to_have_count(0)
                    self.kreis_frei(seite)
                    self.kein_seitwaerts_scrollen(seite)
                    schwebend.click()
                    expect(karte).to_contain_text("Kind 2 von 2, Woche 2 von 12")
                    expect(karte.get_by_role("button", name="Abruf abbrechen")).to_be_in_viewport(ratio=1)
                    expect(schwebend).to_have_attribute("aria-expanded", "true")
                    self.kreis_frei(seite)
                    if bereich is None:
                        self.assertEqual(seite.evaluate("scrollY"), stelle)
                    if bereich == "automatik":
                        seite.keyboard.press("Escape")
                        expect(schwebend).to_be_focused()
                    elif bereich == "meldungen":
                        seite.locator("h1").first.click()  # daneben getippt
                    elif bereich == "info":
                        schwebend.click()
                    if bereich:
                        expect(karte).to_have_count(0)
                        expect(schwebend).to_have_attribute("aria-expanded", "false")
        startend.locator("#laufkreis").click()
        startend.locator("#laufkarte").get_by_role("button", name="Abruf abbrechen").click()  # wirkt auch außerhalb von Essen
        expect(startend.locator("#laufkarte")).to_contain_text("Wird abgebrochen …")
        expect(startend.locator("#laufkreis")).to_have_text("…")
        weiter.set()
        for seite in seiten:  # ohne die Bestellansicht: Das Ende kommt von selbst an
            expect(seite.locator("#laufkreis")).to_be_hidden(timeout=15000)
            expect(seite.locator("#laufkarte")).to_have_count(0)
        seiten[1].evaluate("location.hash = '#/woche'")
        expect(seiten[1].locator("#abrufen")).to_be_enabled()
        expect(seiten[1].locator(".laufkreis:visible")).to_have_count(0)

    def test_kreis_nennt_bestellung_und_abbruch_ausserhalb_von_essen(self):
        self.kinder_anlegen()
        seite = self.seite("handy")
        weiter = self.bestellung_haengt(seite)
        seite.evaluate("document.getElementById('fenster').close()")
        kreis = seite.locator("#laufkreis")
        seite.evaluate("location.hash = '#/automatik'")
        expect(kreis).to_have_text("1/4")
        expect(kreis).to_have_accessible_name("Bestellung läuft, 1 von 4")
        kreis.click()
        # Ohne auf die Antwort zu warten: Sie kommt erst nach dem laufenden Klick.
        seite.evaluate("document.querySelector('#laufkarte .lauf > button').click()")
        expect(kreis).to_have_accessible_name("Bestellung läuft, Wird abgebrochen …")
        seite.route("**/api/bestellungen", lambda route: route.abort())
        expect(kreis).to_have_text("?")  # nie ein alter Fortschritt als aktueller
        expect(kreis).to_have_accessible_name("Bestellung läuft, Keine Verbindung")
        seite.unroute("**/api/bestellungen")
        weiter.set()
        expect(seite.locator("#kurzmeldung")).to_contain_text("Abgebrochen: 1 Essen bestellt, 3 nicht bestellt", timeout=15000)
        expect(kreis).to_be_hidden()
        expect(seite.locator("#laufkarte")).to_have_count(0)

    def test_tastaturfokus_bleibt_wenn_der_vorgang_hinter_der_karte_endet(self):
        # Zweiter Review von homebase PR #104: Der Fokus auf „Abbrechen“ fiel mit der Karte auf die Seite zurück.
        self.kinder_anlegen()
        seite = self.seite("pc")
        weiter = self.bestellung_haengt(seite)
        seite.evaluate("document.getElementById('fenster').close()")
        seite.evaluate("location.hash = '#/automatik'")
        kreis, knopf = seite.locator("#laufkreis"), seite.locator("#laufkarte-bestellung .lauf > button")
        expect(kreis).to_be_visible()  # erscheint erst mit dem nächsten Bild nach dem Wechsel und nimmt vorher keinen Fokus an
        expect(kreis).to_have_text("1/4")
        kreis.focus()
        seite.keyboard.press("Enter")
        seite.keyboard.press("Tab")
        expect(knopf).to_be_focused()
        gesendet = []
        seite.on("request", lambda r: gesendet.append(r.url) if r.url.endswith("/bestellen/abbrechen") else None)
        seite.keyboard.press("Enter")
        expect(knopf).to_have_text("Wird abgebrochen …")
        seite.keyboard.press("Enter")  # schon unterwegs: kein zweiter Wunsch
        expect(knopf).to_be_focused()
        weiter.set()
        expect(seite.locator("#laufkarte")).to_have_count(0, timeout=15000)
        expect(seite.locator('nav [aria-current="page"]')).to_be_focused()
        self.assertEqual(len(gesendet), 1)

    def test_tastaturfokus_geht_zum_rest_der_karte_zum_kreis_und_zum_abrufknopf(self):
        self.kinder_anlegen()
        seite = self.seite("handy")
        expect(seite.locator("#abrufen")).to_be_visible()
        jetzt = []

        def stand(*ids):
            jetzt[:] = [{"id": k, "aktion": "bestellen", "kinder": [], "von": None, "bis": None, "bearbeitet": 0, "abgeschlossen": 0, "gesamt": 3} for k in ids]
            seite.evaluate("(laufend) => bestellungenUebernehmen({laufend, fertig: []})", jetzt)
        seite.route("**/api/bestellungen", lambda route: route.fulfill(json={"laufend": jetzt, "fertig": []}))
        karte, schwebend, navigation = seite.locator("#laufkarte"), seite.locator("#laufkreis"), seite.locator('nav [aria-current="page"]')
        seite.evaluate("location.hash = '#/automatik'")
        expect(seite.locator("#abrufen")).to_have_count(0)
        stand("a", "b")
        schwebend.click()
        karte.locator("[data-lauf=a] > button").focus()
        stand("b")  # nur eine von zwei Zeilen endet: Die Karte bleibt offen
        expect(karte).to_be_focused()
        seite.keyboard.press("Escape")
        expect(schwebend).to_be_focused()
        stand()
        expect(navigation).to_be_focused()
        stand("a")
        schwebend.click()
        seite.locator("h1").first.click()  # daneben getippt: Der Fokus gehört nicht mehr der Karte und bleibt, wo er ist
        stand()
        expect(navigation).not_to_be_focused()
        seite.evaluate("location.hash = '#/woche'")
        seite.evaluate("scrollTo(0, 0)")
        expect(seite.locator("#abrufen")).to_be_visible()
        stand("a")
        abbrechen = seite.locator("#bestellung-laeuft .lauf > button")
        abbrechen.focus()
        stand()
        expect(seite.locator("#abrufen")).to_be_focused()
        # Review PR #72: Die Leiste ist inzwischen weggescrollt, die Seite springt nicht zu ihr zurück.
        stand("a")
        abbrechen.focus()
        seite.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
        self.kreis_frei(seite)
        stelle = seite.evaluate("scrollY")
        self.assertGreater(stelle, 300)
        stand()
        expect(navigation).to_be_focused()
        self.assertGreater(seite.evaluate("scrollY"), stelle / 2)  # nur die Leiste oben fällt weg
        # Und zurück nach oben: Der Fokus geht vom schwebenden Kreis auf die Leiste und mit ihrem Ende auf den Abrufknopf.
        stand("a")
        schwebend.focus()
        seite.evaluate("scrollTo(0, 0)")
        expect(seite.locator("#bestellung-laeuft")).to_be_focused()
        stand()
        expect(seite.locator("#abrufen")).to_be_focused()

    def test_karte_bleibt_am_kreis_und_schliesst_mit_ihm(self):
        # Rückmeldung des Nutzers vom 28.12.2026: Beim Scrollen darf der Stand weder oben hängen bleiben noch springen. Oben in Essen genügt die Leiste.
        self.kinder_anlegen()
        weiter, erreicht = self.abruf_haengt(bei=1)
        self.assertEqual(self.dienst.abruf_starten("2026-12-07")[0], 202)
        self.assertTrue(erreicht.wait(15))
        seite = self.seite("handy")
        leiste, karte, kreis = seite.locator("#abruf-laeuft"), seite.locator("#laufkarte"), seite.locator("#laufkreis")
        bild = "() => new Promise((fertig) => requestAnimationFrame(() => requestAnimationFrame(fertig)))"
        expect(leiste).to_be_visible()
        seite.evaluate("scrollTo(0, 0)")
        expect(kreis).to_be_hidden()
        oben = leiste.bounding_box()["y"]
        seite.evaluate("scrollTo(0, 30)")
        seite.evaluate(bild)
        self.assertAlmostEqual(leiste.bounding_box()["y"], oben - 30, delta=1)  # sie scrollt mit der Seite
        seite.evaluate("scrollTo(0, 400)")
        self.kreis_frei(seite)
        kreis.click()
        expect(kreis).to_have_attribute("aria-expanded", "true")
        ort = karte.bounding_box()["y"]
        seite.evaluate("scrollTo(0, 440)")
        seite.evaluate(bild)
        self.assertEqual(karte.bounding_box()["y"], ort)
        seite.keyboard.press("Escape")
        expect(karte).to_have_count(0)
        expect(kreis).to_be_focused()
        self.assertEqual(seite.evaluate("scrollY"), 440)
        kreis.click()
        seite.evaluate("scrollTo(0, 0)")
        expect(karte).to_have_count(0)
        expect(leiste).to_be_focused()
        weiter.set()
        browserlauf_abwarten(self.dienst)

    def test_karte_auf_niedrigem_bildschirm_mit_erreichbarem_abbrechen(self):
        # Review PR #74: Die unteren Leisten schieben den Kreis fast an den oberen Rand, über ihm blieb kein Platz für die Karte.
        self.kinder_anlegen()
        weiter, erreicht = self.abruf_haengt(bei=1)
        self.assertEqual(self.dienst.abruf_starten("2026-12-07")[0], 202)
        self.assertTrue(erreicht.wait(15))
        seite = self.seite("handy")
        karte, kreis = seite.locator("#laufkarte"), seite.locator("#laufkreis")
        expect(seite.locator("#abruf-laeuft")).to_be_visible()
        for hoehe, drunter in ((200, True), (667, False)):
            with self.subTest(hoehe=hoehe):
                seite.set_viewport_size({"width": 375, "height": hoehe})
                seite.evaluate("scrollTo(0, 400)")
                self.kreis_frei(seite)
                kreis.click()
                expect(karte).to_be_visible()
                self.assertEqual(karte.bounding_box()["y"] > kreis.bounding_box()["y"], drunter)
                karte.get_by_role("button", name="Abbrechen").click(trial=True, timeout=5000)
                seite.keyboard.press("Escape")
                expect(karte).to_have_count(0)
        weiter.set()
        browserlauf_abwarten(self.dienst)

    def test_tastaturfokus_am_ende_eines_abrufs_nur_auf_sichtbarem(self):
        # Review PR #72: Der Fokus stand auf der weggescrollten Leiste und ging mit dem Ende des Abrufs auf den ebenso unsichtbaren Abrufknopf.
        self.kinder_anlegen()
        self.dienst.abruf_pause = 0
        seite = self.seite("handy")
        for weggescrollt in (True, False):
            with self.subTest(weggescrollt=weggescrollt):
                weiter, erreicht = self.abruf_haengt(bei=1)
                self.assertEqual(self.dienst.abruf_starten("2026-12-07")[0], 202)
                self.assertTrue(erreicht.wait(15))
                seite.evaluate("statusLaden()")
                expect(seite.locator("#abruf-laeuft")).to_be_visible()
                seite.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
                self.kreis_frei(seite)
                seite.locator("#laufkreis").focus()
                seite.evaluate("scrollTo(0, 0)")
                expect(seite.locator("#abruf-laeuft")).to_be_focused()
                if weggescrollt:
                    seite.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
                    self.kreis_frei(seite)
                stelle = seite.evaluate("scrollY")
                weiter.set()
                expect(seite.locator("#abruf-laeuft")).to_be_hidden(timeout=15000)
                expect(seite.locator('nav [aria-current="page"]' if weggescrollt else "#abrufen")).to_be_focused()
                self.assertGreaterEqual(seite.evaluate("scrollY"), stelle / 2)
                browserlauf_abwarten(self.dienst)

    def test_status_folgt_dem_abruf_auch_ausserhalb_von_essen_nach_jeder_woche(self):
        self.kinder_anlegen()
        weiter, erreicht = self.abruf_haengt(bei=(2, 5))
        seite = self.seite("pc")
        seite.locator("#abrufen-alle").click()
        self.assertTrue(erreicht.wait(15))
        expect(seite.locator("#abruf-laeuft")).to_contain_text("Kind 1 von 2, Woche 2 von 12")
        seite.evaluate("location.hash = '#/automatik'")
        expect(seite.locator("#laufkreis")).to_have_text("1/24")
        with seite.expect_response(lambda r: r.url.endswith("/api/status") and r.ok and r.json()["abruf"]["fortschritt"]["woche_nr"] == 5, timeout=15000):
            gescheitert = []  # Review PR #72: Ein einzelner Fehler lässt den Stand nicht bis zur nächsten Woche veraltet stehen
            seite.route("**/api/status", lambda route: (gescheitert.append(1), route.abort()) if not gescheitert else route.continue_())
            weiter.set()
        self.assertEqual(gescheitert, [1])

    def abrufende_trotz_haengendem_abgleich(self, bereich, adresse):
        """Review PR #72: Der Abgleich nach einer gelesenen Woche antwortet nicht, der Dienst ist längst fertig."""
        self.kinder_anlegen()
        weiter, erreicht = self.abruf_haengt(bei=(1, 3))
        seite = self.seite("pc")
        seite.locator("#abrufen-alle").click()
        self.assertTrue(erreicht.wait(15))
        expect(seite.locator("#abruf-laeuft")).to_contain_text("Woche 1 von 12")
        seite.evaluate("(ort) => { location.hash = '#/' + ort; }", bereich)
        gehalten = []
        with seite.expect_request(adresse, timeout=15000):
            seite.route(adresse, lambda route: gehalten.append(route))
            weiter.set()
        stand = seite.locator("#abruf-laeuft [data-lauf-zahl]" if bereich == "woche" else "#laufkreis")
        expect(stand).to_have_text("Kind 1 von 2, Woche 3 von 12" if bereich == "woche" else "2/24")
        weiter.set()
        expect(seite.locator("#laufkreis")).to_be_hidden(timeout=10000)
        expect(seite.locator("#abruf-laeuft")).to_be_hidden()
        self.assertTrue(gehalten)
        if bereich == "woche":
            expect(seite.locator("#abrufen")).to_be_enabled()

    def test_abrufende_ausserhalb_von_essen_trotz_haengender_statusantwort(self):
        self.abrufende_trotz_haengendem_abgleich("automatik", "**/api/status")

    def test_abrufende_in_essen_trotz_haengender_uebersicht(self):
        self.abrufende_trotz_haengendem_abgleich("woche", "**/api/uebersicht*")

    def test_gelesene_wochen_erscheinen_auch_bei_langsamer_uebersicht_waehrend_des_abrufs(self):
        # Review PR #72: Jede Nachfrage meldet eine neue Woche, und die Übersicht antwortet erst zwei Nachfragen später.
        self.kinder_anlegen()
        naechste, echt = threading.Semaphore(0), self.anbieter.lesen
        self.addCleanup(naechste.release, 100)

        def lesen(konten, geheim_, wochen, *angaben, fortschritt=None, abbruch=None, **zusatz):
            ergebnis = {k.kind: {"wochen": {}} for k in konten}
            for kind_nr, konto in enumerate(konten, 1):
                for woche_nr, w in enumerate(wochen, 1):
                    fortschritt(kind_nr, len(konten), woche_nr, len(wochen))
                    naechste.acquire(timeout=25)
                    ergebnis[konto.kind]["wochen"].update(echt([konto], geheim_, [w], **zusatz)[konto.kind]["wochen"])
            return ergebnis
        patcher = patch.object(mensamax, "lesen", lesen)
        patcher.start()
        self.addCleanup(patcher.stop)
        seite = self.seite("pc")
        name = seite.locator('[data-quadrat^="anna|"][title*="unbekannt"]').first.get_attribute("data-quadrat")
        quadrat = seite.locator(f'[data-quadrat="{name}"]')
        vorher = quadrat.get_attribute("title")
        nachfragen, wartend = [], []

        def nachfrage(route):
            if route.request.method == "GET":
                nachfragen.append(1)
                naechste.release()
                while wartend and wartend[0][0] <= len(nachfragen) - 2:
                    wartend.pop(0)[1].continue_()
            route.continue_()
        seite.route("**/api/abruf", nachfrage)
        seite.route("**/api/uebersicht*", lambda route: wartend.append((len(nachfragen), route)))
        seite.locator("#abrufen-alle").click()
        expect(quadrat).not_to_have_attribute("title", vorher, timeout=20000)
        self.assertEqual(self.dienst.abruf_status()[1]["zustand"], "laeuft")
        seite.unroute("**/api/uebersicht*")
        naechste.release(100)
        expect(seite.locator("#laufkreis")).to_be_hidden(timeout=15000)

    def test_ende_der_bestellung_wird_nicht_von_einem_vorgemerkten_zwischenstand_verdraengt(self):
        # Review PR #72: Der vorgemerkte Zwischenstand startete nach dem Ende noch eine Abfrage und entwertete damit die Abschlussantwort.
        self.kinder_anlegen()
        laufend = []

        def stand(abgeschlossen):
            laufend[:] = [] if abgeschlossen is None else [{"id": "a", "aktion": "bestellen", "automatik": False, "abbruch": False, "kinder": ["anna"], "von": "2026-12-07",
                                                            "bis": "2026-12-09", "bearbeitet": abgeschlossen, "abgeschlossen": abgeschlossen, "gesamt": 3}]
        patcher = patch.object(self.dienst, "bestellungen", lambda: {"laufend": [dict(b) for b in laufend], "fertig": []})
        patcher.start()
        self.addCleanup(patcher.stop)
        stand(0)
        seite = self.seite("pc")
        zahl, leiste = seite.locator("#bestellung-laeuft [data-lauf-zahl]"), seite.locator("#bestellung-laeuft")
        expect(zahl).to_have_text("0 von 3 bearbeitet")
        name = seite.locator('[data-quadrat^="anna|"][title*="unbekannt"]').first.get_attribute("data-quadrat")
        quadrat = seite.locator(f'[data-quadrat="{name}"]')
        gehalten = []

        def warten_auf(zahl, runden=500):
            while len(gehalten) < zahl and runden:
                seite.wait_for_timeout(20)
                runden -= 1
            return len(gehalten)
        seite.route("**/api/uebersicht*", lambda route: gehalten.append(route))
        stand(1)
        self.assertEqual(warten_auf(1), 1)
        stand(2)
        expect(zahl).to_have_text("2 von 3 bearbeitet")
        stand(None)
        expect(leiste).to_be_hidden()
        self.assertEqual(warten_auf(2), 2)  # der Abschluss wartet nicht auf die erste Antwort
        daten = gehalten[1].fetch().json()
        next(t for t in next(k for k in daten["kinder"] if k["id"] == "anna")["tage"] if t["datum"] == name.split("|")[1])["status"] = "bestellt"
        gehalten[0].continue_()
        warten_auf(3, 40)  # so lange hätte der vorgemerkte Zwischenstand Zeit für seine Abfrage
        gehalten[1].fulfill(json=daten)
        expect(quadrat).to_have_attribute("title", re.compile("Bestellt"))

    def test_kreis_stellt_angehaltenes_vor_laufendes_und_wartendes(self):
        self.kinder_anlegen()
        seite = self.seite("handy")
        expect(seite.locator("#abrufen")).to_be_visible()
        ergebnis = seite.evaluate("""() => {
            const b = (id, mehr) => ({id, aktion: "bestellen", kinder: [], von: null, bis: null, bearbeitet: 0, abgeschlossen: 0, gesamt: 3, ...mehr});
            const stand = (laufend, abruf) => { laufkreisStand(laufend, abruf); const k = document.querySelector("#laufkreis");
              return [k.textContent, k.getAttribute("aria-label")]; };
            const abruf = {nr: 1, zustand: "laeuft", fortschritt: null};
            return [stand([b("a", {wartet: true})], abruf), stand([b("a", {bearbeitet: 1}), b("b", {wartet: true})], abruf), stand([b("a", {wartet: true, angehalten: "Grund"}), b("b", {wartet: true})], null),
              stand([b("a", {aktion: "beides", bearbeitet: 3})], null), stand([b("a", {gesamt: 160, bearbeitet: 40})], null)];
        }""")
        self.assertEqual(ergebnis, [["…", "Abruf läuft, Wird gestartet …, 1 weiterer Vorgang"], ["1/3", "Bestellung läuft, 1 von 3, 2 weitere Vorgänge"],
                                    ["!", "Bestellung angehalten, Bitte prüfen, 1 weiterer Vorgang"], ["3/3", "Ab- und Bestellung läuft, Wird geprüft …"],
                                    ["25 %", "Bestellung läuft, 40 von 160"]])

    def test_ende_des_abrufs_aus_der_statusabfrage_behaelt_den_fokus(self):
        self.kinder_anlegen()
        weiter, erreicht = self.abruf_haengt(bei=1)
        self.assertEqual(self.dienst.abruf_starten("2026-12-07")[0], 202)
        self.assertTrue(erreicht.wait(15))
        seite = self.seite("pc")
        seite.route("**/api/abruf", lambda route: route.abort())  # die eigene Nachfrage erfährt nichts, nur die regelmäßige Statusabfrage
        seite.locator("#abruf-abbrechen").focus()
        weiter.set()
        browserlauf_abwarten(self.dienst)
        while self.dienst.abruf_status()[1]["zustand"] == "laeuft":
            seite.wait_for_timeout(20)
        seite.evaluate("statusLaden()")
        expect(seite.locator("#abruf-laeuft")).to_be_hidden()
        expect(seite.locator("#abrufen")).to_be_focused()

    def test_abruf_ohne_verbindung_gilt_nicht_als_gescheitert_und_ein_abgelehnter_abbruch_steht_da(self):
        self.kinder_anlegen()
        weiter, erreicht = self.abruf_haengt(bei=1)
        seite = self.seite("pc")
        seite.locator("#abrufen").click()
        self.assertTrue(erreicht.wait(15))
        leiste = seite.locator("#abruf-laeuft")
        expect(leiste).to_contain_text("Kind 1 von 2, Woche 1 von 1")
        seite.route("**/api/abruf/abbrechen", lambda route: route.fulfill(status=409, content_type="application/json", body=json.dumps({"fehler": "Gerade nicht möglich."})))
        leiste.get_by_role("button", name="Abruf abbrechen").click()
        expect(leiste.get_by_role("alert")).to_have_text("Gerade nicht möglich.")
        expect(leiste.get_by_role("button", name="Abruf abbrechen")).to_be_enabled()
        seite.route("**/api/abruf", lambda route: route.abort())
        expect(leiste).to_contain_text("Gerade keine Verbindung, der Stand ist unbekannt")
        expect(seite.locator("#abrufen")).to_be_disabled()
        weiter.set()
        seite.unroute("**/api/abruf")
        expect(leiste).to_be_hidden(timeout=15000)
        expect(seite.locator("#abrufstand")).to_contain_text("abgerufen für die Woche ab 07.12.2026")

    def test_abruf_bleibt_ab_dem_klick_bis_zur_startantwort_gesperrt(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        gehalten = []
        seite.route("**/api/abruf", lambda route: gehalten.append(route) if route.request.method == "POST" else route.continue_())
        seite.locator("#abrufen-alle").click()
        seite.wait_for_function("() => zustand.abrufLokal === true")
        while not gehalten:
            seite.wait_for_timeout(20)  # die Startantwort wird zurückgehalten
        # Eine Statusabfrage mit dem bisherigen Stand und ein Neuaufbau der Ansicht geben die Knöpfe nicht frei.
        seite.evaluate("statusLaden().then(() => neuLaden())")
        seite.wait_for_function("() => zustand.laedt !== true")
        expect(seite.locator("#abrufen")).to_be_disabled()
        expect(seite.locator("#abrufen-alle")).to_be_disabled()
        gehalten[0].fulfill(status=409, content_type="application/json", body=json.dumps({"fehler": "Es läuft schon ein Abruf."}))  # abgelehnt: die Sperre löst sich
        expect(seite.locator("#abrufstand")).to_contain_text("Es läuft schon ein Abruf.")
        expect(seite.locator("#abrufen")).to_be_enabled()
        expect(seite.locator("#abrufen-alle")).to_be_enabled()
        self.assertFalse(seite.evaluate("zustand.abrufLokal"))
        # Review PR #39: Auch die nächste (regelmäßige) Statusabfrage und ein Neuaufbau der Ansicht lassen den Grund stehen.
        seite.evaluate("statusLaden().then(() => neuLaden())")
        seite.wait_for_function("() => zustand.laedt !== true")
        self.assertIn("Es läuft schon ein Abruf.", seite.locator("#abrufstand").text_content())
        # Erst ein neuer Start ersetzt ihn.
        seite.unroute("**/api/abruf")
        seite.locator("#abrufen-alle").click()
        expect(seite.locator("#abrufstand")).not_to_contain_text("Es läuft schon ein Abruf.")

    def test_wochenwahl_der_kinder_gibt_zustand_und_verfuegbarkeit_aus(self):
        self.kinder_anlegen()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG + timedelta(days=7 * i) for i in range(1, 4)])
        seite = self.seite("pc")
        knopf = seite.get_by_role("button", name="Ben: Tage der KW 51 wählen oder abwählen")
        self.assertEqual(knopf.get_attribute("aria-pressed"), "false")
        knopf.click()
        self.assertEqual(knopf.get_attribute("aria-pressed"), "true")  # alle fünf Tage gewählt
        seite.locator('[data-quadrat="ben|2026-12-16"]').click()  # ein Tag wieder ab: Teilauswahl
        self.assertEqual(knopf.get_attribute("aria-pressed"), "mixed")
        seite.locator('[data-quadrat="ben|2026-12-16"]').click()
        self.assertEqual(knopf.get_attribute("aria-pressed"), "true")  # folgt auch den einzelnen Quadraten
        knopf.click()
        self.assertEqual(knopf.get_attribute("aria-pressed"), "false")
        # Eine Woche ohne wählbaren Tag (MensaMax zeigt sie nicht): gesperrt, nicht nur ohne Wirkung.
        seite.evaluate("async () => { zustand.status.abrufbar_bis = '2026-12-07'; await neuLaden(); }")  # MensaMax zeigt weiter entfernte Wochen noch nicht
        ungelesen = seite.locator('[data-woche="2027-02-15"][data-kind="ben"]')
        self.assertEqual(ungelesen.get_attribute("aria-disabled"), "true")
        self.assertEqual(ungelesen.get_attribute("aria-pressed"), "false")

    def test_wochenwahl_der_kinder_ist_bei_unbekanntem_stand_gesperrt_und_danach_wieder_frei(self):
        self.kinder_anlegen()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG + timedelta(days=7 * i) for i in range(1, 4)])
        seite = self.seite("pc")
        knopf = seite.get_by_role("button", name="Ben: Tage der KW 51 wählen oder abwählen")
        self.assertEqual(knopf.get_attribute("aria-disabled"), "false")
        seite.evaluate("zeilenUnbekannt()")  # Abfrage nach dem Laden fehlgeschlagen
        self.assertEqual(knopf.get_attribute("aria-disabled"), "true")
        self.assertEqual(knopf.get_attribute("aria-pressed"), "false")
        seite.evaluate("() => { zustand.unbekannt = false; auswahlAktualisieren(); }")  # gültiger Stand ist wieder da
        self.assertEqual(knopf.get_attribute("aria-disabled"), "false")

    def test_lange_tafel_zeigt_nur_gut_eine_woche_und_scrollt_fuer_sich(self):
        self.kinder_anlegen()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG + timedelta(days=7 * i) for i in range(1, 4)])
        seite = self.seite("pc")
        self.eigener_zeitraum(seite, "2026-12-07", "2026-12-28")
        hoehe = seite.locator(".tafel-rahmen.lang").evaluate("(r) => [r.clientHeight, r.scrollHeight]")
        self.assertLessEqual(hoehe[0], 30 * 16 + 2)  # etwa eine Woche samt Kopf, die Übersicht darunter rückt nach oben
        self.assertGreater(hoehe[1], hoehe[0] + 200)  # der Rest läuft in der Tafel selbst
        self.assertGreater(hoehe[0], 300)

    def test_kopfzeile_der_langen_tafel_bleibt_beim_scrollen_ueber_den_kaestchen(self):
        self.kinder_anlegen()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG + timedelta(days=7 * i) for i in range(1, 4)])
        seite = self.seite("pc")
        self.eigener_zeitraum(seite, "2026-12-07", "2026-12-28")
        rahmen = seite.locator(".tafel-rahmen.lang")
        for oben in (250, 500):
            rahmen.evaluate(f"(r) => {{ r.scrollTop = {oben}; }}")
            # An jedem Punkt der Kopfzeile liegt die Kopfzeile selbst, nie ein Kästchen einer weggescrollten Zeile.
            gedeckt = rahmen.evaluate("""(r) => {
                const kopf = r.querySelector("thead"), fehler = [];
                for (const th of kopf.querySelectorAll("th")) {  // die Zellen kleben oben; der Kopf selbst scrollt mit
                    const k = th.getBoundingClientRect();
                    for (const [fx, fy] of [[0.1, 0.1], [0.1, 0.5], [0.1, 0.9], [0.5, 0.2], [0.5, 0.9], [0.9, 0.5]]) {
                        const treffer = document.elementFromPoint(k.left + k.width * fx, k.top + k.height * fy);
                        if (!treffer || !th.contains(treffer)) fehler.push([Math.round(k.left + k.width * fx), Math.round(k.top + k.height * fy), treffer && treffer.tagName]);
                    }
                }
                return fehler;
            }""")
            self.assertEqual(gedeckt, [], f"scrollTop {oben}")

    def test_kalender_sperrt_tage_hinter_zwoelf_wochen_und_vor_heute_und_nimmt_ein_frueheres_ende_als_beginn(self):
        self.kinder_anlegen()
        seite = self.seite("handy")
        filter_aufklappen(seite)
        seite.locator("#eigener-zeitraum").click()
        self.assertTrue(seite.locator('[data-kal="2026-12-02"]').is_disabled())  # vergangene Tage sind gesperrt (heute ist der 03.12.)
        self.assertTrue(seite.locator("#kal-uebernehmen").is_disabled())  # ohne Beginn und Ende nichts zu übernehmen
        seite.locator('[data-kal="2026-12-07"]').click()
        expect(seite.locator(".kal-status")).to_contain_text("Jetzt das Ende wählen")
        for _ in range(2):
            seite.get_by_role("button", name="Späterer Monat").click()
        self.assertFalse(seite.locator('[data-kal="2027-02-28"]').is_disabled())  # letzter Tag der zwölften Woche
        self.assertTrue(seite.locator('[data-kal="2027-03-01"]').is_disabled())  # danach: zu lang, wird nie gekürzt
        for _ in range(2):
            seite.get_by_role("button", name="Früherer Monat").click()
        seite.locator('[data-kal="2026-12-04"]').click()  # ein früherer Tag wird zum neuen Beginn: das Ende liegt nie davor
        expect(seite.locator(".kal-status")).to_contain_text("04.12.")
        self.assertTrue(seite.locator("#kal-uebernehmen").is_disabled())
        seite.locator('[data-kal="2026-12-08"]').click()
        seite.locator("#kal-uebernehmen").click()
        self.assertEqual(seite.evaluate("zustand.eigen"), {"von": "2026-12-04", "bis": "2026-12-08"})
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)  # der Kalender wählt nichts aus, er stellt nur den Zeitraum ein

    def test_statuszeilen_werden_auch_bei_offenem_kalender_aktualisiert(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator("#eigener-zeitraum").click()
        seite.locator('[data-kal="2026-12-07"]').focus()
        status = seite.locator('[data-zeile="anna|2026-12-07"] .status')
        self.assertEqual(status.text_content(), "Nicht bestellt")
        self.dienst.jetzt_fest = JETZT.replace(day=7, hour=12)  # Stand ist nun zu alt: „Stand unbekannt“
        seite.evaluate("statusZeilenAktualisieren()")
        seite.locator(".zelle .status", has_text="Stand unbekannt").first.wait_for()
        self.assertEqual(status.text_content(), "Stand unbekannt")
        self.assertTrue(seite.evaluate("document.activeElement.dataset.kal === '2026-12-07'"))  # Fokus und Kalender bleiben

    def test_darstellung_bleibt_ueber_neustart_mit_anderem_port(self):
        seite = self.seite("handy")
        seite.locator("#darstellung").select_option("dunkel")
        for _ in range(50):
            if self.dienst.speicher.darstellung_laden() == "dunkel":
                break
            seite.wait_for_timeout(50)
        self.assertEqual(self.dienst.speicher.darstellung_laden(), "dunkel")
        http2, app2, _ = server.starten(self.dienst)  # anderer Port, anderer Browserspeicher
        self.addCleanup(http2.server_close)
        self.addCleanup(http2.shutdown)
        kontext = self.browser.new_context()
        self.addCleanup(kontext.close)
        seite2 = kontext.new_page()
        seite2.goto(app2.startadresse())
        for _ in range(50):
            if seite2.evaluate("document.documentElement.dataset.theme") == "dark":
                break
            seite2.wait_for_timeout(50)
        self.assertEqual(seite2.evaluate("document.documentElement.dataset.theme"), "dark")

    def test_ladefehler_der_automatik_wird_angezeigt_ohne_formular(self):
        seite = self.seite("handy")
        seite.route("**/api/automatik", lambda route: route.fulfill(status=500, body="{}", content_type="application/json"))
        seite.get_by_role("link", name="Automatik").click()
        seite.get_by_text("konnte nicht geladen werden").wait_for()
        self.assertEqual(seite.locator("#auto-speichern").count(), 0)
        self.assertEqual(seite.get_by_text("Die Automatik ist aus").count(), 0)

    def test_abruf_wird_auf_abrufbare_wochen_begrenzt_und_angezeigt(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        anfragen = []
        seite.on("request", lambda a: anfragen.append(a.post_data) if a.url.endswith("/api/abruf") and a.method == "POST" else None)
        self.assertEqual(seite.evaluate("zustand.status.abrufbar_bis"), "2027-02-22")  # letzte abrufbare Woche laut Dienst (zwölf Wochen nach der laufenden)
        seite.evaluate("zustand.von = '2027-02-22'")  # ab hier nur noch 1 von 12 Wochen abrufbar (das Fenster beginnt in der angezeigten Woche)
        seite.locator("#abrufen-alle").click()
        seite.get_by_text("nur 1 von 12 angezeigten Wochen").first.wait_for()
        self.assertTrue(anfragen and json.loads(anfragen[0])["wochen"] == 1)
        for _ in range(200):  # der Hintergrundabruf arbeitet noch mit der Datenbank: erst danach aufräumen
            if self.dienst.abruf_status()[1].get("zustand") != "laeuft":
                break
            seite.wait_for_timeout(50)

    def test_aktionsleiste_bleibt_in_einer_woche_ohne_kita_tage_gleich_hoch(self):
        # Bastian: Die Leiste sprang in der Woche ohne Kita-Tage, weil die zweite Zeile fehlte.
        self.kinder_anlegen()
        seite = self.seite("pc")
        hoehe = seite.locator(".auswahlleiste").bounding_box()["height"]

        def ohne_kita_tage(route):
            daten = route.fetch().json()
            for kind in daten["kinder"]:
                for t in kind["tage"]:
                    if t["datum"] >= "2026-12-14":
                        t["gewaehlt"], t["status"] = False, "kein_angebot"
            route.fulfill(status=200, body=json.dumps(daten), content_type="application/json")

        seite.route("**/api/uebersicht*", ohne_kita_tage)
        seite.get_by_role("button", name="Eine Woche weiter").click()
        seite.locator('[data-montag="2026-12-14"][aria-current="true"]').wait_for()
        expect(seite.locator("#auswahlsumme")).to_have_text("Kein Kita-Tag")
        self.assertAlmostEqual(seite.locator(".auswahlleiste").bounding_box()["height"], hoehe, delta=1)

    def test_abruf_liest_standardmaessig_nur_den_angezeigten_zeitraum(self):
        # Bastian: MensaMax auch für kleine Zeiträume abrufen; alle zwölf Wochen weiter über „12 Wochen abrufen“.
        self.kinder_anlegen()
        seite = self.seite("pc")
        anfragen = []
        seite.on("request", lambda a: anfragen.append(json.loads(a.post_data)) if a.url.endswith("/api/abruf") and a.method == "POST" else None)

        def ruhe():
            for _ in range(200):  # der Hintergrundabruf arbeitet noch mit der Datenbank: erst danach weiter
                if self.dienst.abruf_status()[1].get("zustand") != "laeuft":
                    break
                seite.wait_for_timeout(50)

        seite.locator("#abrufen").click()
        seite.wait_for_function("() => !document.querySelector('#abrufen').disabled")
        ruhe()
        self.assertEqual((anfragen[0]["datum"], anfragen[0]["wochen"]), ("2026-12-07", 1))  # eine Woche angezeigt, eine Woche gelesen
        seite.get_by_role("radio", name="4 Wochen", exact=True).check()
        seite.locator('tr.wochenzeile[data-woche="2026-12-21"]').wait_for()
        seite.locator("#abrufen").click()
        seite.wait_for_function("() => !document.querySelector('#abrufen').disabled")
        ruhe()
        self.assertEqual((anfragen[1]["datum"], anfragen[1]["wochen"]), ("2026-12-07", 4))
        seite.locator("#abrufen-alle").click()
        seite.wait_for_function("() => !document.querySelector('#abrufen-alle').disabled")
        ruhe()
        self.assertEqual(anfragen[2]["wochen"], 12)

    def test_zum_inhalt_springen_behaelt_die_ansicht(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.get_by_role("link", name="Automatik").click()
        seite.locator("#auto-speichern").wait_for()
        seite.locator(".skip").focus()
        seite.keyboard.press("Enter")
        self.assertEqual(seite.evaluate("location.hash"), "#/automatik")
        self.assertTrue(seite.evaluate("document.activeElement.id === 'inhalt'"))
        self.assertEqual(seite.locator("#auto-speichern").count(), 1)

    def test_ladefehler_der_uebersicht_macht_zeilen_unbekannt_und_haelt_den_fokus(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator("#eigener-zeitraum").click()
        seite.locator('[data-kal="2026-12-07"]').focus()
        status = seite.locator('[data-zeile="anna|2026-12-07"] .status')
        self.assertEqual(status.text_content(), "Nicht bestellt")
        seite.route("**/api/uebersicht*", lambda route: route.fulfill(status=500, body="{}", content_type="application/json"))
        seite.evaluate("statusZeilenAktualisieren()")
        seite.locator(".zelle .status", has_text="Stand unbekannt").first.wait_for()
        self.assertEqual(status.text_content(), "Stand unbekannt")
        self.assertTrue(seite.evaluate("document.activeElement.dataset.kal === '2026-12-07'"))

    def test_aktualisierung_ersetzt_auch_den_preis(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        zeile = seite.locator('[data-zeile="anna|2026-12-07"]')
        self.assertIn("€", zeile.locator(".preis").text_content())

        def anderer_preis(route):
            daten = route.fetch().json()
            for kind in daten["kinder"]:
                for t in kind["tage"]:
                    if t["datum"] == "2026-12-07":
                        t["gericht"], t["preis_cent"] = "Neues Gericht", 460
            route.fulfill(status=200, body=json.dumps(daten), content_type="application/json")

        seite.route("**/api/uebersicht*", anderer_preis)
        seite.evaluate("statusZeilenAktualisieren()")
        zeile.get_by_text("4,60 €").wait_for()
        self.assertEqual(seite.locator('[data-gerichte="2026-12-07"]').text_content(), "Neues Gericht · 4,60 €")  # Fassung fürs Handy
        self.assertEqual(zeile.locator(".gericht").text_content(), "Neues Gericht")
        self.assertEqual(zeile.locator(".preis").text_content(), " · 4,60 €")

    def test_anderes_gericht_nur_eines_kindes_blendet_die_angaben_je_kind_ein(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        zeile = seite.locator('[data-zeile="anna|2026-12-07"]')
        ben = seite.locator('[data-zeile="ben|2026-12-07"]')
        alt, alt_preis = ben.locator(".gericht").text_content(), ben.locator(".preis").text_content()
        self.assertTrue(seite.evaluate("document.querySelector('[data-zeile=\"anna|2026-12-07\"]').closest('tr').classList.contains('gleich')"))

        def anderes_gericht(route):
            daten = route.fetch().json()
            for kind in daten["kinder"]:
                for t in kind["tage"]:
                    if kind["id"] == "anna" and t["datum"] == "2026-12-07":
                        t["gericht"], t["preis_cent"] = "Neues Gericht", 460
            route.fulfill(status=200, body=json.dumps(daten), content_type="application/json")

        seite.route("**/api/uebersicht*", anderes_gericht)
        seite.evaluate("statusZeilenAktualisieren()")
        zeile.locator(".gericht", has_text="Neues Gericht").wait_for(state="visible")
        self.assertTrue(ben.locator(".gericht").is_visible())
        self.assertEqual(ben.locator(".gericht").text_content(), alt)  # Ben behält sein Gericht und seinen Preis
        self.assertEqual(ben.locator(".preis").text_content(), alt_preis)
        self.assertEqual(zeile.locator(".preis").text_content(), " · 4,60 €")
        self.assertEqual(seite.locator('[data-zeile="anna|2026-12-07"]').locator("xpath=ancestor::tr//span[contains(@class,'gericht-zeile')]").count(), 0)

    def test_ladefehler_in_den_meldungen_wird_nicht_als_leer_angezeigt(self):
        seite = self.seite("handy")
        seite.route("**/api/protokoll", lambda route: route.fulfill(status=500, body="{}", content_type="application/json"))
        seite.get_by_role("link", name="Meldungen").click()
        seite.get_by_text("Die letzten Abrufe konnten nicht geladen werden").wait_for()
        self.assertEqual(seite.get_by_text("Noch keine Abrufe").count(), 0)
        seite.unroute("**/api/protokoll")
        seite.route("**/api/status", lambda route: route.fulfill(status=500, body="{}", content_type="application/json"))
        seite.get_by_role("button", name="Erneut laden").click()
        seite.get_by_text("Die Meldungen konnten nicht geladen werden").wait_for()
        self.assertEqual(seite.get_by_text("Keine offenen Meldungen").count(), 0)

    def test_abrufbare_wochen_zaehlen_kalendertage_beim_sommerzeitwechsel(self):
        self.kinder_anlegen()
        kontext = self.browser.new_context(viewport=BREITEN["pc"], timezone_id="Europe/Berlin")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.set_default_timeout(8000)
        anfragen = []
        seite.on("request", lambda a: anfragen.append(a.post_data) if a.url.endswith("/api/abruf") and a.method == "POST" else None)
        seite.route("**/api/abruf", lambda route: route.fulfill(status=200, body=json.dumps({"zustand": "fertig", "text": "ok"}),
                                                                content_type="application/json"))
        seite.goto(self.app.startadresse())
        seite.locator("#abrufen").wait_for()
        seite.evaluate("zustand.status.jetzt = '2026-03-23T08:00:00'; zustand.status.abrufbar_bis = '2026-03-30'; zustand.von = '2026-03-23'; zustand.wochen = 2")  # „heute“ liegt in der Woche vor dem Wechsel
        with seite.expect_request(lambda a: a.url.endswith("/api/abruf") and a.method == "POST") as gesendet:
            seite.evaluate("abrufen(true)")  # das ganze Fenster der Übersicht (hier zwei Wochen)
        self.assertEqual(json.loads(gesendet.value.post_data)["wochen"], 2)

    def test_guthabenstand_gehoert_zum_betrag_nicht_zu_den_sichtbaren_wochen(self):
        seite = self.seite("pc")
        kind = "{guthaben_cent: 1234, guthaben_abgerufen: '2026-12-03T07:00', tage: []}"
        text = seite.evaluate(f"guthabenText({kind}) + ' ' + guthabenStand({kind})")  # der Stand steht im Tooltip des Betrags
        self.assertIn("12,34 €", text)
        self.assertIn("Stand", text)
        self.assertNotIn("noch nicht abgerufen", text)

    def test_ladefehler_der_kinderliste_sieht_nicht_wie_die_einrichtung_aus(self):
        self.kinder_anlegen()
        seite = self.seite("handy")
        seite.route("**/api/kinder", lambda route: route.fulfill(status=500, body="{}", content_type="application/json"))
        self.kinder_oeffnen(seite)
        seite.get_by_text("Die Kinder konnten nicht geladen werden").wait_for()
        self.assertEqual(seite.get_by_text("Hier trägst du für jedes Kind").count(), 0)
        self.assertEqual(seite.locator("#kinder-neu-laden").count(), 1)

    def test_auswahl_verfaellt_beim_entfernen_des_kindes(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[data-zeile="anna|2026-12-07"] input[type=checkbox]').check()
        seite.locator('[data-zeile="ben|2026-12-07"] input[type=checkbox]').check()
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 2)
        self.kinder_oeffnen(seite)
        seite.get_by_role("button", name="Entfernen").first.click()
        seite.locator("dialog button.gefahr").click()
        seite.get_by_role("heading", name="Anna", exact=True).wait_for(state="detached")
        self.assertEqual(seite.evaluate("[...zustand.auswahl]"), ["ben|2026-12-07"])

    def test_abgelehnter_abruf_aktualisiert_die_zeilen_sofort(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        status = seite.locator('[data-zeile="anna|2026-12-07"] .status')
        self.assertEqual(status.text_content(), "Nicht bestellt")
        with patch.object(abruf, "playwright_pruefen", side_effect=abruf.AbrufFehler("Browser fehlt.")):
            seite.locator("#abrufen").click()
            seite.locator(".zelle .status", has_text="Stand unbekannt").first.wait_for()
        self.assertEqual(status.text_content(), "Stand unbekannt")

    def test_statusfehler_laesst_beim_ansichtswechsel_keine_alten_zeilen_aufleben(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[data-zeile="anna|2026-12-07"] .status').wait_for()
        seite.route("**/api/status", lambda route: route.fulfill(status=500, body="{}", content_type="application/json"))
        seite.evaluate("statusLaden()")
        seite.get_by_text("kann den Stand gerade nicht laden").wait_for()
        seite.get_by_role("link", name="Meldungen").click()
        seite.get_by_role("link", name="Essen").click()
        expect(seite.locator('[data-zeile="anna|2026-12-07"] .status')).to_have_text("Stand unbekannt")  # wartet, bis die Ansicht neu gezeichnet ist (die alte Zeile kann kurz noch stehen)

    def test_kalender_behaelt_beginn_und_ende_beim_blaettern_und_uebernimmt_nichts_ohne_ende(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator("#eigener-zeitraum").click()
        seite.locator('[data-kal="2026-12-10"]').click()
        seite.get_by_role("button", name="Späterer Monat").click()
        seite.get_by_role("button", name="Früherer Monat").click()
        self.assertEqual(seite.locator('[data-kal="2026-12-10"]').get_attribute("aria-pressed"), "true")  # der Beginn bleibt gewählt
        self.assertTrue(seite.locator("#kal-uebernehmen").is_disabled())
        seite.get_by_role("button", name="Abbrechen").click()
        self.assertEqual(seite.evaluate("zustand.eigen"), None)  # Abbrechen ändert nichts
        self.assertEqual(seite.locator('[data-zeile="anna|2026-12-07"]').count(), 1)

    def test_auswahl_verfaellt_bei_geaendertem_konto_auch_aus_einem_anderen_fenster(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[data-zeile="anna|2026-12-07"] input[type=checkbox]').check()
        status, _ = self.aendern({"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                                "benutzer": "anna-neu", "kennwort": "neues-kennwort"})  # Konto im zweiten Fenster gewechselt
        self.assertEqual(status, 200)
        seite.locator("#aktion").click()
        seite.get_by_text("Auswahl verworfen").wait_for()
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abgelehnter_abruf_mit_statusfehler_zeigt_unbekannt(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        status = seite.locator('[data-zeile="anna|2026-12-07"] .status')
        self.assertEqual(status.text_content(), "Nicht bestellt")
        seite.route("**/api/abruf", lambda route: route.fulfill(status=409, body=json.dumps({"fehler": "Nein."}), content_type="application/json"))
        seite.route("**/api/status", lambda route: route.fulfill(status=500, body="{}", content_type="application/json"))
        seite.locator("#abrufen").click()
        seite.locator(".zelle .status", has_text="Stand unbekannt").first.wait_for()
        self.assertEqual(status.text_content(), "Stand unbekannt")
        self.assertEqual(seite.evaluate("getComputedStyle(document.querySelector('.zelle .status')).opacity"), "1")

    def test_essensstand_wird_beim_schliessen_der_vorschau_aktualisiert(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        status = seite.locator('[data-zeile="anna|2026-12-07"] .status')
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator("#aktion").click()
        seite.get_by_role("button", name="1 Essen bestellen").wait_for()
        self.dienst.jetzt_fest = JETZT.replace(day=7, hour=12)  # der Abrufstand läuft ab, während der Dialog offen ist
        seite.get_by_role("button", name="Abbrechen").click()
        seite.locator(".zelle .status", has_text="Stand unbekannt").first.wait_for()
        self.assertEqual(status.text_content(), "Stand unbekannt")

    def test_spaete_alte_antwort_ueberschreibt_keinen_neueren_stand(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        status = seite.locator('[data-zeile="anna|2026-12-07"] .status')
        self.assertEqual(status.text_content(), "Nicht bestellt")
        gehalten = []

        def halten(route):
            if not gehalten:
                gehalten.append((route, route.fetch()))  # alte Antwort zurückhalten
            else:
                route.continue_()

        seite.route("**/api/uebersicht*", halten)
        seite.evaluate("(() => { window.erste = statusZeilenAktualisieren(); })()")
        for _ in range(100):
            if gehalten:
                break
            seite.wait_for_timeout(50)
        self.assertTrue(gehalten)
        self.dienst.jetzt_fest = JETZT.replace(day=7, hour=12)  # neuerer Stand: „Stand unbekannt“
        seite.evaluate("statusZeilenAktualisieren()")
        seite.locator(".zelle .status", has_text="Stand unbekannt").first.wait_for()
        route, antwort = gehalten[0]
        route.fulfill(response=antwort)
        seite.evaluate("window.erste")
        self.assertEqual(status.text_content(), "Stand unbekannt")
        seite.unroute_all(behavior="ignoreErrors")

    def test_neues_kind_erscheint_nach_der_automatischen_aktualisierung(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[data-zeile="anna|2026-12-07"]').wait_for()
        self.dienst.kind_speichern({"kind": "carla", "name": "Carla", "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                    "benutzer": "carla-test", "kennwort": "kennwort-carla"})
        self.assertFalse(seite.evaluate("statusZeilenAktualisieren()"))

    def test_spaetes_bestellergebnis_zerstoert_kein_offenes_formular(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator("#aktion").click()
        gehalten = []

        def halten(route):
            gehalten.append((route, route.fetch()))

        seite.route("**/api/bestellen", halten)
        seite.get_by_role("button", name="1 Essen bestellen").click()
        for _ in range(100):
            if gehalten:
                break
            seite.wait_for_timeout(50)
        self.assertTrue(gehalten)
        seite.get_by_role("button", name="Fenster schließen").click()
        self.kinder_oeffnen(seite)
        seite.locator("#kind-neu").click()
        seite.locator('input[name="name"]').fill("Entwurf")
        route, antwort = gehalten[0]
        route.fulfill(response=antwort)
        seite.wait_for_function("() => meldungenOffen().length === 1")
        self.assertEqual(seite.locator('input[name="name"]').input_value(), "Entwurf")
        seite.get_by_role("button", name="Abbrechen", exact=True).click()  # erst nach dem Formular erscheint die Meldung
        seite.locator("#kurzmeldung").get_by_role("button", name="Ansehen").click()
        seite.get_by_text("Von MensaMax bestätigt").wait_for()
        seite.unroute_all(behavior="ignoreErrors")

    def test_kalender_hat_pfeiltasten_durch_die_tage_und_blaettert_mit(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator("#eigener-zeitraum").click()
        seite.locator('[data-kal="2026-12-31"]').focus()
        seite.keyboard.press("ArrowDown")  # eine Woche weiter: Januar, der Kalender blättert mit
        expect(seite.locator('[data-kal="2027-01-07"]')).to_be_focused()
        seite.keyboard.press("ArrowLeft")
        expect(seite.locator('[data-kal="2027-01-06"]')).to_be_focused()

    def test_essenswahl_hat_eine_antippflaeche_von_mindestens_44_px(self):
        self.kinder_anlegen()
        seite = self.seite("handy")
        box = seite.locator('[data-zeile="anna|2026-12-07"] .tag-wahl').bounding_box()
        self.assertGreaterEqual(box["height"], 44)
        seite.locator('[data-zeile="anna|2026-12-07"] .tag-wahl').click()  # ein Tipp irgendwo auf das Feld wählt den Tag
        self.assertTrue(seite.locator('[id="w-anna|2026-12-07"]').is_checked())

    def test_wochenwechsel_rechnet_mit_kalenderdaten_in_jeder_zeitzone(self):
        self.kinder_anlegen()
        kontext = self.browser.new_context(viewport=BREITEN["pc"], timezone_id="Pacific/Auckland")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.set_default_timeout(8000)
        seite.goto(self.app.startadresse())
        seite.locator("#abrufen").wait_for()
        seite.evaluate("zustand.von = '2026-11-30'")
        seite.evaluate("wocheSetzen(isoPlus(zustand.von, 7))")
        seite.evaluate("neuLaden()")  # den Neuaufbau abwarten, sonst überschreibt er das nächste Datum
        self.assertEqual(seite.evaluate("zustand.von"), "2026-12-07")
        seite.evaluate("wocheSetzen(isoPlus(zustand.von, -7))")
        seite.evaluate("neuLaden()")
        self.assertEqual(seite.evaluate("zustand.von"), "2026-11-30")

    def test_konto_wechsel_zwischen_uebersicht_und_vorschau_wird_vom_dienst_abgelehnt(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        wechsel = []

        def alte_uebersicht_dann_wechsel(route):
            antwort = route.fetch()  # die Übersicht kennt noch das alte Konto ...
            if not wechsel:
                wechsel.append(self.aendern({"kind": "anna", "name": "Anna", "projekt": "Testprojekt",
                                                           "einrichtung": "KitaSonne", "benutzer": "anna-neu", "kennwort": "neues-kennwort"}))
            route.fulfill(response=antwort)  # ... danach wechselt das Konto in einem anderen Fenster

        seite.route("**/api/uebersicht*", alte_uebersicht_dann_wechsel)
        seite.locator("#aktion").click()
        seite.get_by_text("Konto eines gewählten Kindes wurde geändert").wait_for()
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
        self.assertEqual(self.anbieter.gesendet, [])
        seite.unroute_all(behavior="ignoreErrors")

    def test_unklarer_ausgang_wird_nachgelesen_nie_als_nichts_gesendet(self):
        self.kinder_anlegen()
        seite = self.seite("handy")

        def antwort_geht_verloren(route):
            route.fetch()  # der Server führt den Auftrag aus ...
            route.fulfill(status=500, body="{}", content_type="application/json")  # ... die Antwort kommt nie an

        seite.route("**/api/bestellen", antwort_geht_verloren)
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator("#aktion").click()
        seite.get_by_role("button", name="1 Essen bestellen").click()
        seite.get_by_text("Von MensaMax bestätigt").wait_for(timeout=15000)  # über den Auftragsstatus nachgelesen
        self.assertEqual(seite.get_by_text("Nichts gesendet").count(), 0)
        self.assertEqual([(k, t.isoformat()) for k, t, _ in self.anbieter.gesendet], [("anna", "2026-12-07")])  # genau einmal gesendet

    def test_abgebrochene_antwort_nach_den_headern_wird_als_unklar_nachgelesen(self):
        self.kinder_anlegen()
        seite = self.seite("handy")
        anfragen = []
        seite.on("request", lambda a: anfragen.append((a.method, a.url.split("/api/")[-1])) if "/api/" in a.url else None)

        def abgeschnitten(route):
            route.fetch()  # der Server führt den Auftrag aus ...
            route.fulfill(status=200, body='{"gebucht": [', content_type="application/json")  # ... der Inhalt kommt abgeschnitten an

        seite.route("**/api/bestellen", abgeschnitten)
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator("#aktion").click()
        seite.get_by_role("button", name="1 Essen bestellen").click()
        seite.get_by_text("Von MensaMax bestätigt").wait_for(timeout=15000)
        self.assertEqual([a for a in anfragen if a == ("POST", "bestellen")], [("POST", "bestellen")])
        self.assertTrue(any(m == "GET" and u.startswith("auftrag/auftrag-") for m, u in anfragen))
        self.assertEqual(len(self.anbieter.gesendet), 1)

    def test_nie_angekommener_auftrag_wird_als_nicht_gesendet_gemeldet_und_nicht_elfmal_abgefragt(self):
        self.kinder_anlegen()
        seite = self.seite("handy")
        anfragen = []
        seite.on("request", lambda a: anfragen.append(a.url.split("/api/")[-1]) if "/api/auftrag/" in a.url else None)
        seite.route("**/api/bestellen", lambda route: route.abort())  # der POST erreicht den Dienst nie
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator("#aktion").click()
        seite.get_by_role("button", name="1 Essen bestellen").click()
        seite.get_by_text("bei LunchLoop nicht angekommen").wait_for(timeout=15000)
        self.assertEqual(seite.get_by_text("Nicht erneut bestellen").count(), 0)
        self.assertEqual(len(anfragen), 1)
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertTrue(seite.locator('[id="w-anna|2026-12-07"]').is_checked())  # die Auswahl bleibt für einen neuen Versuch

    def test_hinweis_bei_geschlossenem_dialog_nennt_den_unklaren_ausgang_nicht_fertig(self):
        self.kinder_anlegen()
        seite = self.seite("handy")
        seite.route("**/api/bestellen", lambda route: route.fulfill(status=500, body="{}", content_type="application/json"))
        seite.route("**/api/auftrag/*", lambda route: route.abort())  # auch das Nachfragen kommt nicht durch
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator("#aktion").click()
        seite.get_by_role("button", name="1 Essen bestellen").click()
        seite.get_by_text("Ausgang unklar").first.wait_for()
        seite.evaluate("document.querySelector('#fenster').close()")
        seite.evaluate("ergebnisAnzeigen({marke: -1}, () => {}, 'Der Ausgang einer Bestellung ist unklar.')")
        expect(seite.locator("#kurzmeldung")).to_contain_text("unklar")
        self.assertNotIn("fertig", seite.evaluate("meldungenOffen().map((m) => m.text).join()"))
        seite.unroute_all(behavior="ignoreErrors")

    def test_uebersprungene_tage_stehen_im_automatikverlauf(self):
        self.kinder_anlegen()
        self.dienst.speicher.bestellanfrage_speichern("auto-2026-12-07-1", {
            "simulation": False, "aktion": "bestellen", "gebucht": [], "nicht_gebucht": [], "unklar": [], "summe_cent": 0,
            "uebersprungen": [{"kind": "anna", "name": "Anna", "datum": "2026-12-08", "titel": "Di 08.12.", "grund": "schon bestellt"}],
            "lauf_fertig": True}, JETZT)
        seite = self.seite("pc")
        seite.goto(self.app.startadresse() + "#/automatik")
        seite.get_by_text("Übersprungen (nichts gesendet)").wait_for()
        self.assertIn("schon bestellt", seite.locator("main").inner_text())

    def test_verspaetete_vorschau_ersetzt_kein_geoeffnetes_kinderformular(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        freigeben = []
        seite.route("**/api/vorschau", lambda route: freigeben.append(route))  # die Antwort wird zurückgehalten
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator("#aktion").click()
        self.kinder_oeffnen(seite)
        seite.get_by_role("button", name="Kind hinzufügen").click()
        seite.get_by_label("Name des Kindes").fill("Entwurf")
        while not freigeben:
            seite.wait_for_timeout(50)
        for route in freigeben:
            route.continue_()
        seite.wait_for_timeout(500)  # kein Ereignis, auf das sich warten ließe: es darf gerade nichts passieren
        self.assertEqual(seite.get_by_label("Name des Kindes").input_value(), "Entwurf")
        seite.unroute_all(behavior="ignoreErrors")

    def test_verspaetete_statusantwort_ueberschreibt_keinen_neueren_fehler(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        wartend = []
        seite.route("**/api/status", lambda route: wartend.append(route))
        seite.evaluate("() => { window.erste = statusLaden(); }")
        seite.evaluate("() => { window.zweite = statusLaden(); }")
        while len(wartend) < 2:
            seite.wait_for_timeout(50)
        wartend[1].fulfill(status=500, body="{}", content_type="application/json")  # die jüngere Abfrage scheitert ...
        self.assertFalse(seite.evaluate("() => window.zweite"))
        wartend[0].continue_()  # ... danach trifft die ältere, erfolgreiche Antwort ein
        self.assertFalse(seite.evaluate("() => window.erste"))
        self.assertTrue(seite.evaluate("document.body.classList.contains('ohneverbindung')"))
        seite.unroute_all(behavior="ignoreErrors")

    def test_trotzdem_abbestellen_nach_nein_auf_die_fristmeldung(self):
        # aus homebase (56c8ef7..00299cb): MensaMax fragt nach Ablauf der Bestellfrist, LunchLoop sagt „Nein“; danach warnt die Vorschau
        # und sendet erst nach „Trotzdem abbestellen“ die Freigabe für genau diesen Tag.
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", MONTAG)}
        self.anbieter.frist_meldung = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("handy")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        self.aktion_waehlen(seite, "abbestellen")
        seite.locator("#aktion").click()
        self.assertEqual(seite.locator("#frist-warnung").count(), 0)  # noch nichts bekannt: keine Warnung
        seite.get_by_role("button", name="1 Essen abbestellen").click()
        seite.get_by_text("Bestellfrist in MensaMax abgelaufen", exact=False).wait_for()
        self.assertEqual((self.anbieter.trotz, self.anbieter.bestellt), ([[]], {("anna", MONTAG), ("ben", MONTAG)}))
        # Neuer Abruf eine Minute später (erst er belegt den gesendeten Tag wieder)
        spaeter = JETZT + timedelta(minutes=1)
        self.dienst.jetzt_fest = spaeter
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), spaeter, None, [mensamax.montag(date(2026, 11, 30)), MONTAG])
        seite.reload()
        self.zur_woche(seite)
        seite.locator('[id="w-anna|2026-12-07"]').check()
        self.aktion_waehlen(seite, "abbestellen")
        seite.locator("#aktion").click()
        warnung = seite.locator("#frist-warnung")
        warnung.wait_for()
        self.assertIn("kein erneutes Bestellen", warnung.inner_text())
        self.kein_seitwaerts_scrollen(seite)
        with seite.expect_request(lambda a: a.url.endswith("/api/bestellen")) as anfrage:
            seite.get_by_role("button", name="1 Essen trotzdem abbestellen").click()
        self.assertEqual(anfrage.value.post_data_json["trotz_frist"], ["2026-12-07"])
        seite.get_by_text("Abbestellung von MensaMax bestätigt").wait_for()
        self.assertEqual((self.anbieter.trotz[-1], self.anbieter.bestellt), ([MONTAG], {("ben", MONTAG)}))

    def test_gescheiterte_abbestellung_heisst_nicht_nicht_gebucht(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.anbieter.ablehnen = {("anna", MONTAG)}  # MensaMax führt die Abbestellung nicht aus
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        self.aktion_waehlen(seite, "abbestellen")
        seite.locator("#aktion").click()
        seite.get_by_role("button", name="1 Essen abbestellen").click()
        seite.get_by_text("Abbestellung nicht bestätigt").wait_for()
        self.assertEqual(seite.get_by_text("Nicht gebucht", exact=True).count(), 0)
        self.assertNotIn("null", seite.locator("#fenster").inner_text())  # Bens Screenshot 16.12.: leere Listen erschienen als „null“
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG)})

    def test_zwei_verspaetete_ergebnisse_bleiben_beide_ueber_ansehen_erreichbar(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        gehalten = []
        seite.route("**/api/bestellen", lambda route: gehalten.append(route))
        for kind in ("anna", "ben"):
            seite.locator(f'[id="w-{kind}|2026-12-07"]').check()
            seite.locator("#aktion").click()
            seite.get_by_role("button", name="1 Essen bestellen").click()
            while len(gehalten) < (2 if kind == "ben" else 1):
                seite.wait_for_timeout(50)
            seite.evaluate("() => document.querySelector('#fenster').close()")
            if kind == "anna":
                seite.locator('[id="w-anna|2026-12-07"]').uncheck()
        for route in gehalten:
            route.continue_()
        seite.wait_for_function("() => meldungenOffen().length === 2")
        expect(seite.locator(".kurzkarte")).to_have_count(1)  # immer nur eine kurze Meldung
        seite.get_by_role("link", name="Meldungen").click()
        expect(seite.locator("#neue-ergebnisse").get_by_role("button", name="Ansehen")).to_have_count(2)
        seite.unroute_all(behavior="ignoreErrors")

    def test_automatik_speichern_sperrt_das_formular_bis_zur_antwort(self):
        seite = self.seite("pc")
        seite.get_by_role("link", name="Automatik").click()
        gehalten = []
        seite.route("**/api/automatik", lambda route: gehalten.append(route) if route.request.method == "PUT" else route.continue_())
        seite.locator("#auto-preis").fill("4.50")
        seite.locator("#auto-ein").check()
        seite.locator("#auto-speichern").click()
        while not gehalten:
            seite.wait_for_timeout(50)
        self.assertTrue(seite.locator("#auto-speichern").is_disabled())
        self.assertTrue(seite.locator("#auto-ein").is_disabled())  # kein zweites, überholtes Speichern möglich
        gehalten[0].continue_()
        seite.get_by_text("Gespeichert.").wait_for()
        self.assertFalse(seite.locator("#auto-ein").is_disabled())
        seite.unroute_all(behavior="ignoreErrors")

    def test_abrufstand_folgt_dem_dienst_auch_ohne_eigenen_abruf(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator("#abrufen").wait_for()
        zustand_abruf = {"wert": {"zustand": "laeuft"}}

        def status_mit_abruf(route):
            antwort = route.fetch()
            inhalt = antwort.json()
            inhalt["abruf"] = zustand_abruf["wert"]
            route.fulfill(response=antwort, json=inhalt)

        seite.route("**/api/status", status_mit_abruf)
        seite.evaluate("() => statusLaden()")
        self.assertIn("gelesen", seite.locator("#abrufstand").inner_text())
        zustand_abruf["wert"] = {"zustand": "fertig", "text": "Abruf fertig: 2 Wochen."}  # ein anderes Fenster hat den Abruf beendet
        seite.evaluate("() => statusLaden()")
        self.assertEqual(seite.locator("#abrufstand").inner_text(), "Abruf fertig: 2 Wochen.")
        seite.unroute_all(behavior="ignoreErrors")

    def test_automatik_speichern_bleibt_auch_nach_einem_ansichtswechsel_gesperrt(self):
        seite = self.seite("pc")
        seite.get_by_role("link", name="Automatik").click()
        gehalten = []
        seite.route("**/api/automatik", lambda route: gehalten.append(route) if route.request.method == "PUT" else route.continue_())
        seite.locator("#auto-preis").fill("4.50")
        seite.locator("#auto-ein").check()
        seite.locator("#auto-speichern").click()
        while not gehalten:
            seite.wait_for_timeout(50)
        self.kinder_oeffnen(seite)
        seite.get_by_role("link", name="Automatik").click()
        seite.locator("#auto-speichern").wait_for()
        self.assertTrue(seite.locator("#auto-speichern").is_disabled())  # das ältere Speichern läuft noch: kein zweites möglich
        gehalten[0].continue_()
        seite.wait_for_function("() => !document.querySelector('#auto-speichern').disabled")
        self.assertTrue(self.dienst.automatik.ein)
        seite.unroute_all(behavior="ignoreErrors")

    def test_spaete_kontoantwort_schliesst_keinen_neu_geoeffneten_dialog(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.kinder_oeffnen(seite)
        gehalten = []
        seite.route("**/api/kinder", lambda route: gehalten.append(route) if route.request.method == "PUT" else route.continue_())
        seite.get_by_role("button", name="Ändern").first.click()
        seite.get_by_role("button", name="Speichern").click()
        while not gehalten:
            seite.wait_for_timeout(50)
        seite.evaluate("() => document.querySelector('#fenster').close()")
        seite.locator("#kind-neu").click()
        seite.get_by_label("Name des Kindes").fill("Entwurf")
        gehalten[0].continue_()
        seite.wait_for_function("() => true")
        seite.get_by_role("heading", name="Kinder und MensaMax-Konten").wait_for()
        self.assertTrue(seite.evaluate("() => document.querySelector('#fenster').open"))
        self.assertEqual(seite.get_by_label("Name des Kindes").input_value(), "Entwurf")
        seite.unroute_all(behavior="ignoreErrors")

    def test_zeitraum_chips_zeigen_mehrere_wochen_und_blaettern_um_die_laenge(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.assertEqual(seite.evaluate("zustand.spanne"), 1)  # voreingestellt: eine Woche
        self.assertEqual(seite.locator("#filter-wahl").count(), 0)  # es gibt keine Anzeigefilter (Bastian)
        seite.get_by_role("radio", name="2 Wochen", exact=True).check()
        seite.locator("tr.wochenzeile").first.wait_for()
        self.assertEqual(seite.locator("tr.wochenzeile").count(), 2)
        self.assertEqual(seite.evaluate("[zustand.von, zustand.spanne]"), ["2026-12-07", 2])
        seite.get_by_role("button", name="2 Wochen weiter").click()
        seite.locator('tr.wochenzeile[data-woche="2026-12-21"]').wait_for()
        self.assertEqual(seite.evaluate("zustand.von"), "2026-12-21")  # um die Länge des Zeitraums, nicht um eine Woche
        seite.get_by_role("button", name="2 Wochen zurück").click()
        seite.locator('tr.wochenzeile[data-woche="2026-12-07"]').wait_for()
        seite.get_by_role("button", name="Heute").click()
        seite.locator('tr.wochenzeile[data-woche="2026-11-30"]').wait_for()
        self.assertEqual(seite.evaluate("zustand.spanne"), 2)  # „Heute“ behält den Zeitraum
        seite.get_by_role("radio", name="12 Wochen").check()
        seite.locator("[data-montag].zeigt").nth(11).wait_for()
        self.assertEqual(seite.locator("[data-montag]").count(), 12)  # die Übersicht liest alle zwölf Wochen
        self.assertEqual(seite.locator("[data-montag].zeigt").count(), 12)
        seite.get_by_role("radio", name="1 Woche").check()
        seite.locator("tr.wochenzeile").first.wait_for(state="detached")
        self.assertEqual(seite.locator("[data-montag].zeigt").count(), 1)

    def test_kinderwahl_begrenzt_auswahl_und_alle_knoepfe_auf_die_gewaehlten_kinder(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.offene_waehlen(seite)
        self.assertIn("ben|2026-12-07", seite.evaluate("[...zustand.auswahl]"))
        seite.locator('[data-kind-chip="ben"]').uncheck()
        auswahl = seite.evaluate("[...zustand.auswahl]")
        self.assertTrue(auswahl)
        self.assertTrue(all(a.startswith("anna|") for a in auswahl))  # ein abgewähltes Kind verliert seine Auswahl
        self.assertEqual(seite.locator('[data-zeile^="ben|"] input').count(), 0)  # und seine Zellen lassen sich nicht ankreuzen
        self.assertTrue(seite.locator('[data-kind-chip="anna"]').is_disabled())  # mindestens ein Kind bleibt gewählt
        self.auswahl_aufheben(seite)
        expect(seite.locator(".auswahl-stand")).not_to_contain_text("Gewählt")  # die Ansicht ist neu aufgebaut
        seite.locator("#aktion").click()  # ohne Auswahl: die offenen Tage der gewählten Kinder
        seite.locator("#bestaetigen").wait_for()
        text = seite.locator("dialog[open]").text_content()
        self.assertIn("Anna", text)
        self.assertNotIn("Ben", text)
        expect(seite.locator('#fenster [data-tag^="anna|"]')).to_have_count(5)
        self.assertEqual(self.anbieter.gesendet, [])
        seite.get_by_role("button", name="Abbrechen").click()
        seite.locator('[data-kind-chip="ben"]').check()
        self.assertEqual(seite.locator('[data-zeile^="ben|"] input').count() > 0, True)

    def test_kaesten_fuer_tag_woche_spalte_und_alle_waehlen_und_zeigen_teilauswahl(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.get_by_role("radio", name="2 Wochen", exact=True).check()
        seite.locator("tr.wochenzeile").first.wait_for()
        tag = seite.get_by_label("Mo., 07.12.: alle Kinder wählen")
        tag.check()
        self.assertEqual(sorted(seite.evaluate("[...zustand.auswahl]")), ["anna|2026-12-07", "ben|2026-12-07"])
        seite.locator('[id="w-ben|2026-12-07"]').uncheck()
        self.assertTrue(tag.evaluate("e => e.indeterminate"))  # nur einige gewählt
        self.assertFalse(tag.is_checked())
        tag.check()  # ein Klick auf die Teilauswahl wählt den ganzen Tag
        self.assertEqual(sorted(seite.evaluate("[...zustand.auswahl]")), ["anna|2026-12-07", "ben|2026-12-07"])
        tag.uncheck()
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
        seite.get_by_label("KW 50: alle Tage wählen").check()
        woche = seite.evaluate("[...zustand.auswahl]")
        self.assertEqual(len(woche), 10)  # fünf Tage, zwei Kinder, auch der bestellte Tag (zum Abbestellen)
        self.assertTrue(all("2026-12-07" <= a.split("|")[1] <= "2026-12-13" for a in woche))
        self.auswahl_aufheben(seite)
        expect(seite.locator(".auswahl-stand")).not_to_contain_text("Gewählt")  # die Ansicht ist neu aufgebaut
        seite.get_by_label("Alle angezeigten Tage wählen").check()
        wählbar = seite.evaluate("[...document.querySelectorAll('#wochenkarte [data-zeile]')].filter(z => z.querySelector('input')).map(z => z.dataset.zeile).sort()")
        self.assertEqual(sorted(seite.evaluate("[...zustand.auswahl]")), wählbar)  # nur Zellen mit Kästchen (nicht „Stand unbekannt“)
        seite.get_by_label("Alle angezeigten Tage wählen").uncheck()
        seite.get_by_label("Ben: alle Tage wählen").check()
        self.assertTrue(all(a.startswith("ben|") for a in seite.evaluate("[...zustand.auswahl]")))
        self.assertTrue(seite.evaluate("zustand.auswahl.size") > 0)

    def test_abgewaehlter_wochentag_bleibt_aus_den_sammelknoepfen(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[data-wochentag="mi"]').uncheck()
        self.assertEqual(seite.locator('[data-zeile="anna|2026-12-09"]').count(), 0)  # Mittwoch ist ausgeblendet
        self.offene_waehlen(seite)
        auswahl = seite.evaluate("[...zustand.auswahl]")
        self.assertIn("anna|2026-12-08", auswahl)
        self.assertNotIn("anna|2026-12-09", auswahl)
        self.auswahl_aufheben(seite)
        expect(seite.locator(".auswahl-stand")).not_to_contain_text("Gewählt")  # die Ansicht ist neu aufgebaut
        seite.locator("#aktion").click()  # ohne Auswahl: gilt auch hier nur für die angezeigten Wochentage
        seite.locator("#bestaetigen").wait_for()
        expect(seite.locator('#fenster [data-tag$="|2026-12-09"]')).to_have_count(0)
        expect(seite.locator("#fenster [data-tag]")).to_have_count(8)

    def test_entferntes_kind_laesst_das_verbleibende_kind_gewaehlt(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[data-kind-chip="ben"]').uncheck()
        self.dienst.kind_entfernen("anna")  # in einem anderen Fenster entfernt: nur Ben bleibt, er war abgewählt
        seite.evaluate("neuLaden()")
        seite.locator('[id="w-ben|2026-12-07"]').wait_for()  # Bens Zellen lassen sich wieder ankreuzen
        self.assertFalse(seite.locator("#aktion").is_disabled())
        self.assertEqual(seite.evaluate("zustand.kinderAus.size"), 0)

    def test_abruf_in_gemischtem_zeitraum_beginnt_in_der_laufenden_woche(self):
        self.kinder_anlegen()
        seite = self.seite("pc", woche=None)
        anfragen = []
        seite.on("request", lambda a: anfragen.append(a.post_data) if a.url.endswith("/api/abruf") and a.method == "POST" else None)
        seite.get_by_role("button", name="Eine Woche zurück").click()
        seite.locator('tr.wochenzeile, [data-montag="2026-11-23"]').first.wait_for()
        seite.get_by_role("radio", name="2 Wochen", exact=True).check()
        seite.locator('tr.wochenzeile[data-woche="2026-11-30"]').wait_for()
        self.assertEqual(seite.evaluate("zustand.von"), "2026-11-23")  # der Zeitraum beginnt in der vergangenen Woche
        seite.locator("#abrufen-alle").click()
        seite.locator("#abrufstand").get_by_text("nur 11 von 12 angezeigten Wochen").first.wait_for()
        self.assertEqual(len(anfragen), 1)
        eingabe = json.loads(anfragen[0])
        self.assertEqual((eingabe["datum"], eingabe["wochen"]), ("2026-11-30", 11))  # ab der laufenden Woche, nicht der vergangenen (sonst HTTP 400)
        for _ in range(200):
            if self.dienst.abruf_status()[1].get("zustand") != "laeuft":
                break
            seite.wait_for_timeout(50)

    def test_abruf_sendet_nie_null_oder_negative_wochen(self):
        self.kinder_anlegen()
        seite = self.seite("pc", woche=None)
        anfragen = []
        seite.on("request", lambda a: anfragen.append(a.post_data) if a.url.endswith("/api/abruf") and a.method == "POST" else None)
        for von, spanne in (("2026-06-01", 12), ("2026-10-26", 4)):  # Zeiträume, die ganz vor der laufenden Woche enden
            seite.evaluate(f"zustand.spanne = {spanne}; zustand.von = '{von}'; zustand.fensterVon = null; zustand.wochen = fensterWochen(); neuLaden()")
            seite.locator("#abrufen").wait_for()
            seite.wait_for_function(f"() => zustand.laedt !== true && zustand.von === '{von}' && !!document.querySelector('#wochenkarte')")
            seite.locator("#abrufen").click()
            expect(seite.locator("#abrufstand")).to_contain_text("außerhalb der abrufbaren Wochen")
            self.assertFalse(seite.locator("#abrufen").is_disabled())
        self.assertEqual(anfragen, [])  # der Dienst wird nicht mit einer unmöglichen Anfrage belästigt

    def test_aktionen_warten_bis_der_neue_zeitraum_geladen_ist(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        anfragen = []
        seite.on("request", lambda r: anfragen.append(r.url) if "/api/vorschau" in r.url else None)
        freigeben = []
        seite.route("**/api/uebersicht*", lambda route: freigeben.append(route))  # die Antwort für den neuen Zeitraum hängt
        seite.get_by_role("radio", name="2 Wochen", exact=True).check()
        self.assertTrue(seite.locator("#aktion").is_disabled())  # nichts aus der alten Beschriftung bestellen
        self.assertEqual(seite.locator("#alle-offenen").count(), 0)
        self.assertTrue(seite.get_by_label("Alle angezeigten Tage wählen").is_disabled())
        seite.evaluate("gruppeUmschalten(() => true)")
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
        seite.evaluate("aktionStarten('bestellen')")  # auch ein direkter Aufruf wählt nichts aus dem alten Stand
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
        self.assertEqual(anfragen, [])
        for route in freigeben:
            route.continue_()
        seite.unroute("**/api/uebersicht*")
        seite.locator("tr.wochenzeile").first.wait_for()
        self.assertFalse(seite.locator("#aktion").is_disabled())
        self.assertIn("10 bestellen und 10 nach dem Lesen bestellen", seite.locator("#aktion").get_attribute("aria-label"))  # die zweite Woche ist noch nicht gelesen
        seite.locator("#aktion").click()
        expect(seite.locator(".v-abwahl:checked")).to_have_count(20)  # nach dem Laden gilt die Beschriftung wieder
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)

    def test_lokales_neuzeichnen_behaelt_den_unbekannten_stand(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.evaluate("zeilenUnbekannt()")  # der Abgleich ist fehlgeschlagen, es gibt keinen Verbindungsbanner
        self.assertFalse(seite.evaluate("document.body.classList.contains('ohneverbindung')"))
        seite.locator('[data-wochentag="fr"]').uncheck()  # lokales Neuzeichnen aus dem alten Stand
        self.assertEqual(seite.locator("[data-zeile] .status", has_text="Nicht bestellt").count(), 0)
        self.assertGreater(seite.locator("[data-zeile] .status", has_text="Stand unbekannt").count(), 0)
        self.assertTrue(seite.locator("#aktion").is_disabled())
        seite.evaluate("statusZeilenAktualisieren()")  # ein erfolgreicher Abruf stellt den Stand wieder her
        expect(seite.locator("[data-zeile] .status", has_text="Nicht bestellt").first).to_be_visible()

    def test_sammelauswahl_ist_ohne_gueltigen_stand_gesperrt(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.get_by_role("radio", name="2 Wochen", exact=True).check()
        seite.locator("tr.wochenzeile").first.wait_for()
        seite.evaluate("zeilenUnbekannt()")  # der Abgleich ist fehlgeschlagen (zum Beispiel HTTP 503)
        self.assertTrue(seite.get_by_label("Alle angezeigten Tage wählen").is_disabled())
        seite.evaluate("gruppeUmschalten(() => true)")  # auch ein direkter Aufruf wählt nichts aus dem alten Stand
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
        seite.evaluate("statusZeilenAktualisieren()")  # ein erfolgreicher Abgleich gibt die Sammelauswahl wieder frei
        expect(seite.get_by_label("Alle angezeigten Tage wählen")).to_be_enabled()
        self.offene_waehlen(seite)
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 10)

    def test_abgelaufene_frist_nimmt_auch_ausgeblendete_tage_aus_der_auswahl(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.get_by_role("radio", name="2 Wochen", exact=True).check()
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator('[id="w-ben|2026-12-08"]').check()
        seite.locator('[data-wochentag="mo"]').uncheck()  # Montag ausgeblendet, die Wahl bleibt
        self.assertEqual(sorted(seite.evaluate("[...zustand.auswahl]")), ["anna|2026-12-07", "ben|2026-12-08"])
        self.dienst.einstellungen_speichern({"bestellen_tage_vorher": 4, "bestellen_bis": "06:00"})  # Montag 07.12. ist jetzt gesperrt
        seite.evaluate("statusZeilenAktualisieren()")
        expect(seite.locator("#aktion")).to_have_attribute("aria-label", re.compile(r"^1 bestellen"))
        self.assertEqual(seite.evaluate("[...zustand.auswahl]"), ["ben|2026-12-08"])  # Annas gesperrter, ausgeblendeter Montag zählt nicht mehr

    def test_sammelknoepfe_warten_auch_bei_woche_weiter_bis_zum_laden(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        halten = []
        seite.route("**/api/uebersicht*", lambda route: halten.append(route))
        seite.get_by_role("button", name="Eine Woche weiter").click()
        self.assertTrue(seite.get_by_label("Alle angezeigten Tage wählen").is_disabled())
        seite.evaluate("gruppeUmschalten(() => true)")
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)  # keine zehn Essen aus der alten Woche in der neuen
        for route in halten:
            route.continue_()
        seite.unroute("**/api/uebersicht*")
        seite.wait_for_function("() => zustand.laedt !== true && zustand.von === '2026-12-14'")
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)

    def test_abrufknoepfe_warten_beim_blaettern_bis_der_zeitraum_geladen_ist(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        anfragen, halten = [], []
        seite.on("request", lambda a: anfragen.append(a.post_data) if a.url.endswith("/api/abruf") and a.method == "POST" else None)
        seite.route("**/api/uebersicht*", lambda route: halten.append(route))
        seite.get_by_role("button", name="Eine Woche weiter").click()
        # Die Ansicht zeigt noch die alte Woche: die Abrufknöpfe sind gesperrt und ein Aufruf liest nichts.
        expect(seite.locator("#abrufen")).to_be_disabled()
        expect(seite.locator("#abrufen-alle")).to_be_disabled()
        seite.evaluate("abrufen()")
        seite.evaluate("abrufen(true)")
        seite.wait_for_timeout(300)  # es gibt kein Ereignis für „es passiert nichts“
        self.assertEqual(anfragen, [])
        for route in halten:
            route.continue_()
        seite.unroute("**/api/uebersicht*")
        seite.wait_for_function("() => zustand.laedt !== true && zustand.von === '2026-12-14'")
        expect(seite.locator("#abrufen")).to_be_enabled()
        expect(seite.locator("#abrufen-alle")).to_be_enabled()

    def test_nicht_waehlbare_knoepfe_der_uebersicht_sind_nicht_in_der_tab_reihenfolge(self):
        self.kinder_anlegen()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG + timedelta(days=7)])
        seite = self.seite("pc")
        seite.evaluate("async () => { zustand.status.abrufbar_bis = '2026-12-07'; await neuLaden(); }")  # MensaMax zeigt weiter entfernte Wochen noch nicht
        tabindex = "(k) => k.map((x) => [x.getAttribute('aria-disabled'), x.tabIndex])"
        for auswahl in ("button.sq", "button.wochenwahl"):
            zustaende = seite.locator(auswahl).evaluate_all(tabindex)
            self.assertIn(["true", -1], zustaende, auswahl)  # gesperrt (z. B. noch nicht gelesene Wochen) und nicht anspringbar
            self.assertIn(["false", 0], zustaende, auswahl)
            self.assertNotIn(["true", 0], zustaende, auswahl)
            self.assertNotIn(["false", -1], zustaende, auswahl)
        seite.evaluate("zeilenUnbekannt()")  # ohne gültigen Stand ist nichts wählbar
        for auswahl in ("button.sq:not(.kein)", "button.wochenwahl"):
            self.assertTrue(seite.locator(auswahl).evaluate_all("(k) => k.every((x) => x.tabIndex === -1 && x.getAttribute('aria-disabled') === 'true')"), auswahl)
        seite.evaluate("() => { zustand.unbekannt = false; neuLaden(); }")
        seite.locator('button.sq[aria-disabled="false"]').first.wait_for()
        self.assertIn(["false", 0], seite.locator("button.sq").evaluate_all(tabindex))  # mit gültigem Stand wieder anspringbar

    def test_tag_mit_gewaehltem_alternativmenue_zaehlt_ohne_auswahl_als_offen(self):
        self.anbieter.zeilen = {"Vegetarische Alternative": ("Gemüsebratling", 360), "Allergikeressen": ("Seelachs", 420)}
        self.anbieter.ohne_standard = {MONTAG}
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[data-menue-wahl="anna|2026-12-07"]').click()
        self.menue_uebernehmen(seite, "Allergikeressen")
        seite.locator('[id="w-anna|2026-12-07"]').uncheck()  # Menü bleibt gewählt, der Tag ist nicht angekreuzt
        for tag in ("di", "mi", "do", "fr"):
            seite.locator(f'[data-wochentag="{tag}"]').uncheck()  # nur der Montag bleibt sichtbar
        zahl_preis = lambda: re.search(r"(\d+) .*?· ([\d,]+ €)", seite.locator("#aktion").text_content()).groups()
        ohne_auswahl = zahl_preis()
        self.assertEqual(seite.evaluate("[...zustand.auswahl]"), [])
        self.assertFalse(seite.locator("#aktion").is_disabled())  # der offene Tag zählt auch ohne Haken
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").wait_for()
        ohne_vorschau = seite.locator("dialog[open]").text_content()
        seite.get_by_role("button", name="Abbrechen").click()
        self.offene_waehlen(seite)
        self.assertEqual(seite.evaluate("[...zustand.auswahl]"), ["anna|2026-12-07"])
        self.assertEqual(zahl_preis(), ohne_auswahl)  # gleiche Zahl und gleicher Preis
        self.assertEqual(ohne_auswahl, ("1", "4,20 €"))
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").wait_for()
        self.assertEqual(seite.locator("dialog[open]").text_content(), ohne_vorschau)  # gleiche Vorschau mit Menü und Preis
        expect(seite.locator("dialog .v-hinweise")).to_contain_text("Anna Mo 7.: Allergikeressen · Seelachs")
        self.assertIn("4,20", ohne_vorschau)

    def menues_bestellen(self):
        """Anna: Mo+Di Standardmenü, Mo in drei Wochen Vegetarisch; Ben: Mo Allergikeressen (alles in Wochen, die gelesen sind)."""
        self.anbieter.zeilen = {"Allergikeressen": ("Seelachs", 420), "Vegetarische Alternative": ("Gemüsebratling", 360)}
        self.anbieter.bestellt = {("anna", MONTAG), ("anna", MONTAG + timedelta(days=1)), ("ben", MONTAG), ("anna", MONTAG + timedelta(days=14))}
        self.anbieter.bestellt_menue = {("ben", MONTAG): "Allergikeressen", ("anna", MONTAG + timedelta(days=14)): "Vegetarische Alternative"}
        self.kinder_anlegen()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG + timedelta(days=7 * i) for i in range(1, 4)])

    def test_geaendertes_gericht_macht_die_zelle_nicht_hoeher(self):
        """Wechselt ein Kind das Menü eines Tages, zeigt die Zelle sein abweichendes Gericht mit Preis: Gericht und Preis belegen keine zusätzliche Zeile (die Menüwahl rutscht nicht in eine dritte Zeile)."""
        self.anbieter.zeilen = {"Allergikeressen": ("Seelachs", 420)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        zelle = seite.locator('[data-zeile="anna|2026-12-08"]')
        seite.locator('[data-menue-wahl="anna|2026-12-08"]').click()
        self.menue_uebernehmen(seite, "Allergikeressen")
        zelle.locator(".gericht", has_text="Seelachs").wait_for(state="visible")
        hoehe = lambda sel: seite.locator(sel).bounding_box()["height"]
        self.assertLess(hoehe('[data-zeile="anna|2026-12-08"]') - hoehe('[data-zeile="anna|2026-12-09"]'), 8, "das abweichende Gericht belegt keine zusätzliche Zeile in der Zelle")
        zeilen = seite.evaluate("""() => [...document.querySelectorAll('.tafel tbody tr:not(.wochenzeile)')].map((tr) => tr.getBoundingClientRect().height)""")
        self.assertLess(max(zeilen) - min(zeilen), 32, "die geänderte Zeile ist nicht deutlich höher als die übrigen")

    def test_uebersicht_zeigt_zwoelf_wochen_mit_menuekuerzeln_und_legende(self):
        self.menues_bestellen()
        for breite in BREITEN:
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                self.assertEqual(seite.locator(".wochenbloecke [data-montag]").count(), 12)  # zwölf Wochen ab der laufenden Woche
                self.assertEqual(seite.locator('[data-quadrat="anna|2026-12-07"]').text_content().strip(), "K")
                self.assertEqual(seite.locator('[data-quadrat="ben|2026-12-07"]').text_content().strip(), "Al")
                self.assertEqual(seite.locator('[data-quadrat="anna|2026-12-21"]').text_content().strip(), "V")
                self.assertIn("Allergikeressen", seite.locator('[data-quadrat="ben|2026-12-07"]').get_attribute("title"))  # Name im Tooltip, nie nur das Kürzel
                legende = seite.locator(".ueberblick .legende").inner_text()
                for text in ("Bestellt: Tagesessen Kita", "Bestellt: Allergikeressen", "Bestellt: Vegetarische Alternative", "Nicht bestellt", "Stand unbekannt", "Kein Kita-Tag"):
                    self.assertIn(text, legende)
                self.kein_seitwaerts_scrollen(seite)

    def test_wochenblock_nennt_je_kind_tag_und_menue_fuer_screenreader(self):
        # Review PR #19: Das Menü darf nicht nur im title eines nicht fokussierbaren Quadrats stehen.
        self.menues_bestellen()  # Anna Mo + Di Tagesessen Kita, Ben Mo Allergikeressen
        seite = self.seite("pc")
        name = seite.locator('[data-montag="2026-12-07"]').get_attribute("aria-label")
        self.assertIn("Anna: Bestellt 2 (Montag Tagesessen Kita, Dienstag Tagesessen Kita)", name)
        self.assertIn("Ben: Bestellt 1 (Montag Allergikeressen)", name)
        # Ein geänderter Stand führt die Zuordnung mit: Ben bestellt am Dienstag ein anderes, schon bekanntes Menü.
        self.anbieter.bestellt.add(("ben", MONTAG + timedelta(days=1)))
        self.anbieter.bestellt_menue[("ben", MONTAG + timedelta(days=1))] = "Vegetarische Alternative"
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG])
        seite.evaluate("neuLaden()")
        seite.wait_for_function("() => document.querySelector('[data-montag=\"2026-12-07\"]').getAttribute('aria-label').includes('Ben: Bestellt 2')")
        name = seite.locator('[data-montag="2026-12-07"]').get_attribute("aria-label")
        self.assertIn("Ben: Bestellt 2 (Montag Allergikeressen, Dienstag Vegetarische Alternative)", name)

    def test_legende_nennt_auch_menues_bestellter_tage_vor_heute(self):
        # Review PR #19: Die Wochenblöcke zeichnen bestellte Tage vor heute (30.11., heute ist der 03.12.); die Legende muss ihr Menü nennen.
        self.anbieter.zeilen["Allergikeressen"] = ("Gemüsepfanne", 380)
        self.anbieter.bestellt.add(("anna", date(2026, 11, 30)))
        self.anbieter.bestellt_menue[("anna", date(2026, 11, 30))] = "Allergikeressen"
        self.kinder_anlegen()
        seite = self.seite("pc", woche=None)
        self.assertEqual(seite.locator('[data-quadrat="anna|2026-11-30"]').text_content().strip(), "Al")  # das Kürzel ist gezeichnet …
        seite.locator('[data-menue-legende="Allergikeressen"]').wait_for()  # … und steht in der Legende

    def test_neues_bestelltes_menue_baut_die_ansicht_fuer_die_legende_neu_auf(self):
        self.menues_bestellen()
        seite = self.seite("pc")
        self.assertEqual(seite.locator("[data-menue-legende]").count(), 3)
        self.anbieter.bestellt.add(("anna", MONTAG + timedelta(days=3)))
        self.anbieter.bestellt_menue[("anna", MONTAG + timedelta(days=3))] = "Allergikeressen"
        self.anbieter.zeilen["Glutenfreies Menü"] = ("Reispfanne", 400)
        self.anbieter.bestellt.add(("ben", MONTAG + timedelta(days=4)))
        self.anbieter.bestellt_menue[("ben", MONTAG + timedelta(days=4))] = "Glutenfreies Menü"
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG])
        self.assertFalse(seite.evaluate("statusZeilenAktualisieren()"))  # ein neues Menü braucht einen Legendeneintrag: die Ansicht wird neu aufgebaut
        seite.evaluate("neuLaden()")
        seite.locator('[data-menue-legende="Glutenfreies Menü"]').wait_for()
        self.assertEqual(seite.locator('[data-quadrat="ben|2026-12-11"]').text_content().strip(), "G")

    def test_zwoelf_wochen_waehlen_nur_gelesene_wochen_und_nennen_den_rest_unbekannt(self):
        self.kinder_anlegen()  # gelesen sind nur die Wochen ab 30.11. und 07.12.
        seite = self.seite("pc", woche=None)
        seite.get_by_role("radio", name="12 Wochen", exact=True).check()
        seite.locator("tr.wochenzeile").first.wait_for()
        self.assertEqual(seite.locator(".aufgaben:visible").count(), 0)  # ungelesene, aber lesbare Wochen sind keine Aufgabe: sie werden beim Bestellen gelesen
        self.offene_waehlen(seite)
        gewaehlt = seite.evaluate("[...zustand.auswahl]")
        self.assertTrue(gewaehlt)
        self.assertTrue(all(tag <= "2026-12-11" for tag in (g.split("|")[1] for g in gewaehlt)))  # ungelesene Wochen wählt „offene“ nie
        self.assertEqual(seite.locator('[data-quadrat="anna|2027-01-18"]').get_attribute("title").split(": ")[1], "Stand unbekannt")
        seite.get_by_label("Alle angezeigten Tage wählen").check()  # alle Tage wählen, auch die noch nicht gelesenen
        gewaehlt = seite.evaluate("[...zustand.auswahl]")
        self.assertIn("anna|2027-01-18", gewaehlt)
        self.assertIn("anna|2026-12-07", gewaehlt)

    def test_aufgabe_stand_unbekannt_zaehlt_nur_den_angezeigten_zeitraum_und_abrufbare_wochen(self):
        self.kinder_anlegen()
        seite = self.seite("pc")  # Woche 07.12.: gelesen
        self.assertEqual(seite.locator(".aufgaben:visible").count(), 0)  # ungelesene Wochen weiter vorn sind keine Aufgabe dieser Ansicht
        seite.get_by_role("button", name="Eine Woche weiter").click()
        seite.locator('[data-montag="2026-12-14"][aria-current="true"]').wait_for()
        self.assertEqual(seite.locator(".aufgaben:visible").count(), 0)  # die angezeigte, ungelesene Woche ist lesbar: keine Aufgabe, der Stand wird beim Bestellen gelesen
        seite.evaluate("zustand.status.abrufbar_bis = '2026-12-07'; neuLaden()")  # hinter der Grenze von MensaMax: nur ein Hinweis ohne „Jetzt nachsehen“
        seite.locator('[data-montag="2026-12-14"][aria-current="true"]').wait_for()
        expect(seite.locator(".aufgaben")).to_contain_text("10 Tage noch nicht bestellbar")  # Bastian: die Karte soll auch in weiter entfernten Wochen erscheinen
        expect(seite.locator(".aufgaben")).to_contain_text("bestellbar ab")
        self.assertEqual(seite.locator(".aufgaben").get_by_role("button", name="Jetzt nachsehen").count(), 0)

    def test_vom_portal_nicht_angebotene_woche_ist_keine_aufgabe_ein_abruffehler_schon(self):
        # Review PR #19: Meldet das Portal eine Woche als nicht verfügbar, bleibt der Stand unbekannt, aber „Jetzt nachsehen“ wäre vergeblich.
        self.kinder_anlegen()
        woche = MONTAG + timedelta(days=7)
        self.anbieter.lesen_fehler = speicher.PORTAL_WOCHE_FEHLT
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [woche])
        seite = self.seite("pc")  # Woche 07.12.
        seite.get_by_role("button", name="Eine Woche weiter").click()
        seite.locator('[data-montag="2026-12-14"][aria-current="true"]').wait_for()
        expect(seite.locator(".aufgaben")).to_contain_text("noch nicht bestellbar")  # nur ein Hinweis …
        self.assertEqual(seite.locator(".aufgaben").get_by_role("button", name="Jetzt nachsehen").count(), 0)  # … ohne vergebliches „Jetzt nachsehen“
        self.assertEqual(seite.locator('[data-quadrat="anna|2026-12-14"]').get_attribute("title").split(": ")[1], "Noch nicht bestellbar")  # … der Tag ist nicht unbekannt, sondern nicht bestellbar
        self.assertEqual(seite.locator('[id="w-anna|2026-12-14"]').count(), 0)  # … und die Tage lassen sich nicht wählen: ein Lesen bliebe vergeblich
        self.anbieter.lesen_fehler = "MensaMax nicht eindeutig erreichbar."  # ein gewöhnlicher Abruffehler ist dagegen wieder lesbar: kein Hinweis, die Tage sind wählbar
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [woche])
        seite.evaluate("neuLaden()")
        seite.locator('[id="w-anna|2026-12-14"]').wait_for()
        self.assertEqual(seite.locator(".aufgaben:visible").count(), 0)

    def test_meldung_des_kerns_und_erkennung_der_nicht_angebotenen_woche_stimmen_ueberein(self):
        import inspect
        self.assertIn(speicher.PORTAL_WOCHE_FEHLT, inspect.getsource(mensamax))

    def test_aufgabe_stand_unbekannt_zaehlt_nur_tage_im_eigenen_zeitraum(self):
        # Review PR #19: Bei einem eigenen Zeitraum zählen die Grenzen des Zeitraums, nicht die ganzen Wochen.
        self.kinder_anlegen()
        seite = self.seite("pc", woche=MONTAG + timedelta(days=7))  # Woche 14.12.: nicht gelesen, alle Tage „Stand unbekannt“
        seite.evaluate("async () => { zustand.status.abrufbar_bis = '2026-12-07'; await neuLaden(); }")  # MensaMax zeigt weiter entfernte Wochen noch nicht
        expect(seite.locator(".aufgaben .aufgabe-text").first).to_contain_text("10 Tage noch nicht bestellbar")  # die ganze Woche
        self.eigener_zeitraum(seite, "2026-12-16", "2026-12-16")  # nur der Mittwoch
        seite.evaluate("async () => { zustand.status.abrufbar_bis = '2026-12-07'; await neuLaden(); }")
        expect(seite.locator(".aufgaben .aufgabe-text").first).to_contain_text("2 Tage noch nicht bestellbar")  # Anna und Ben, nur am Mittwoch

    # --- Ungelesene Tage direkt bestellen: erst lesen, dann bestellen (Weg 2) ------------------------------------------------------------

    def ungelesene_woche(self):
        """Öffnet die Woche ab 14.12.: Sie ist noch nicht gelesen, alle Tage stehen auf „Stand unbekannt“, MensaMax zeigt sie aber."""
        self.kinder_anlegen()
        seite = self.seite("pc", woche=MONTAG + timedelta(days=7))
        seite.locator('[id="w-anna|2026-12-14"]').wait_for()
        return seite

    def test_ungelesene_tage_sind_waehlbar_und_zaehlen_als_dritte_zahl_je_kind(self):
        seite = self.ungelesene_woche()
        self.assertEqual(seite.locator(".aufgaben:visible").count(), 0)  # keine Aufgabe „Jetzt nachsehen“: gelesen wird beim Bestellen
        expect(seite.locator("#aktion .lang")).to_have_text("10 offene bestellen …")
        self.assertIn("10 nach dem Lesen bestellen", seite.locator("#aktion").get_attribute("aria-label"))
        kind = seite.locator("#auswahlsumme .je-kind").first
        self.assertEqual(kind.get_attribute("title"), "Anna: 0 zu bestellen, 0 abzubestellen, 5 nach dem Lesen zu bestellen")
        self.assertIn("5 ?", kind.inner_text())
        seite.locator('[id="w-anna|2026-12-14"]').check()
        seite.get_by_text("Gewählt 1").wait_for()
        expect(seite.locator("#aktion .lang")).to_have_text("1 bestellen …")
        self.assertEqual(seite.locator("#auswahlsumme .je-kind").first.get_attribute("title"), "Anna: 0 zu bestellen, 0 abzubestellen, 1 nach dem Lesen zu bestellen")
        self.assertIn("1 nach dem Lesen bestellen", seite.locator("#aktion").get_attribute("aria-label"))
        # Mit gelesenen und ungelesenen Tagen steht „sicher + nach dem Lesen“ im Knopf, Preise erst nach dem Lesen.
        seite = self.seite("pc")  # Woche 07.12. (gelesen) und 14.12. (ungelesen)
        seite.get_by_role("radio", name="2 Wochen", exact=True).check()
        seite.locator('[id="w-anna|2026-12-14"]').wait_for()
        expect(seite.locator("#aktion .lang")).to_have_text("10 + 10 offene bestellen …")
        self.assertIn("10 bestellen und 10 nach dem Lesen bestellen", seite.locator("#aktion").get_attribute("aria-label"))
        self.assertIn("5 / 0 / 5 ?", seite.locator("#auswahlsumme .je-kind").first.inner_text())

    def test_ungelesener_gewaehlter_tag_ausserhalb_des_geladenen_fensters_bleibt_bestellbar(self):
        seite = self.ungelesene_woche()
        seite.locator('[id="w-anna|2026-12-14"]').check()
        seite.evaluate("wocheSetzen('2027-03-01')")  # weit weg: der gewählte Tag liegt nicht mehr im geladenen Zwölf-Wochen-Fenster
        seite.wait_for_function("() => zustand.von === '2027-03-01' && zustand.laedt !== true")
        self.assertIsNone(seite.evaluate("tagZu('anna|2026-12-14')"))
        expect(seite.locator("#aktion")).to_be_enabled()  # ohne die Merkung wäre „Bestellen“ gesperrt
        self.assertIn("1 nach dem Lesen bestellen", seite.locator("#aktion").get_attribute("aria-label"))
        seite.locator("#aktion").click()
        seite.locator('#wochen-lesen [data-tag="anna|2026-12-14"]').wait_for()  # die Vorschau nennt den Tag zum Lesen und Bestellen
        self.assertEqual(self.anbieter.gesendet, [])
        seite.locator("#bestaetigen").click()  # und nach dem Lesen wird er auch wirklich bestellt, obwohl er außerhalb des geladenen Fensters liegt
        seite.get_by_role("heading", name="Ergebnis").wait_for()
        self.assertEqual([(k, d.isoformat()) for k, d, a_ in self.anbieter.gesendet], [("anna", "2026-12-14")])

    def test_ausserhalb_des_fensters_gelesener_tag_der_schon_bestellt_ist_nennt_den_grund(self):
        self.anbieter.bestellt = {("anna", MONTAG + timedelta(days=7))}  # erst das Lesen zeigt es
        seite = self.ungelesene_woche()
        seite.locator('[id="w-anna|2026-12-14"]').check()
        seite.locator('[id="w-anna|2026-12-15"]').check()
        seite.evaluate("wocheSetzen('2027-03-01')")  # beide Tage liegen nun außerhalb des geladenen Zwölf-Wochen-Fensters
        seite.wait_for_function("() => zustand.von === '2027-03-01' && zustand.laedt !== true")
        self.assertIsNone(seite.evaluate("tagZu('anna|2026-12-14')"))
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").click()
        seite.get_by_role("heading", name="Ergebnis").wait_for()
        self.assertEqual([(k, d.isoformat()) for k, d, a_ in self.anbieter.gesendet], [("anna", "2026-12-15")])
        expect(seite.locator("#fenster")).to_contain_text("Anna, Mo., 14.12.: Schon bestellt – nichts gesendet")  # nicht „MensaMax zeigt den Tag nicht“

    def test_abbestellen_und_beides_nehmen_nie_ungelesene_tage(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.get_by_role("radio", name="2 Wochen", exact=True).check()
        seite.locator('[id="w-anna|2026-12-14"]').wait_for()
        for schluessel in ("anna|2026-12-07", "ben|2026-12-08", "anna|2026-12-14"):
            seite.locator(f'[id="w-{schluessel}"]').check()
        seite.get_by_text("Gewählt 3").wait_for()
        self.assertIn("ohne 1 ungelesene", seite.locator("#modus-beides").get_attribute("aria-label"))
        self.aktion_waehlen(seite, "beides")
        seite.locator("#aktion").click()
        seite.locator("#vorschau-abbestellen").wait_for()
        self.assertEqual(seite.locator("#wochen-lesen").count(), 0)  # der ungelesene Tag steht in keinem Teil
        self.assertNotIn("14.12.", seite.locator("#fenster").inner_text())

    def test_ungelesene_tage_werden_in_einem_durchgang_gelesen_und_bestellt(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.get_by_role("radio", name="2 Wochen", exact=True).check()
        seite.locator('[id="w-anna|2026-12-14"]').wait_for()
        for schluessel in ("anna|2026-12-08", "anna|2026-12-14", "ben|2026-12-14"):
            seite.locator(f'[id="w-{schluessel}"]').check()
        seite.locator("#aktion").click()
        seite.locator("#lesen-hinweis").wait_for()
        expect(seite.locator("#lesen-hinweis")).to_contain_text("1 Essen zuletzt gelesen zu 3,80 €. 2 Tage werden beim Bestellen gelesen und gleich bestellt")
        # Review PR #39: Im gemischten Auftrag gilt auch für den bekannten Tag der Preis beim Klick; das steht vor dem Bestätigen da.
        expect(seite.locator("#lesen-hinweis")).to_contain_text("Bei dieser Auswahl gilt für alle Tage der Preis, den MensaMax beim Klick zeigt, auch wenn er höher oder unbekannt ist.")
        expect(seite.locator("#vorschau-sicher")).to_have_text("Sicher (1 Tag)")
        expect(seite.locator("#vorschau-lesen")).to_have_text("Lesen und gleich bestellen (2 Tage)")
        expect(seite.locator("#wochen-lesen")).to_contain_text("Preis laut MensaMax")
        expect(seite.locator("#bestaetigen")).to_have_text("1 bestellen + 2 lesen und bestellen")
        self.assertEqual(self.anbieter.gesendet, [])  # die Vorschau sendet nichts
        gelesen = len(self.anbieter.lesen_aufrufe)  # die Vorschau liest nichts
        seite.locator("#bestaetigen").click()
        seite.get_by_role("heading", name="Ergebnis").wait_for()
        self.assertEqual(sorted((k, d.isoformat()) for k, d, a in self.anbieter.gesendet), [("anna", "2026-12-08"), ("anna", "2026-12-14"), ("ben", "2026-12-14")])
        self.assertTrue(all(a == "bestellen" for _, _, a in self.anbieter.gesendet))
        self.assertEqual(len(self.anbieter.lesen_aufrufe), gelesen)  # kein eigener Lesedurchgang: gelesen wird beim Klicken (Entscheidung vom 21.12.2026)
        self.assertEqual(len(self.anbieter.aufrufe), 1)
        expect(seite.locator("#preis-hinweis")).to_have_count(0)  # gleiche Preise: kein Hinweis
        expect(seite.locator("#fenster")).to_contain_text("Von MensaMax bestätigt")
        expect(seite.locator("#fenster")).to_contain_text("Summe: 11,40 €")
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)

    def test_gelesener_tag_der_schon_bestellt_ist_wird_nicht_bestellt_und_im_ergebnis_genannt(self):
        self.anbieter.bestellt = {("anna", MONTAG + timedelta(days=7))}  # erst das Lesen zeigt es
        seite = self.ungelesene_woche()
        seite.locator('[id="w-anna|2026-12-14"]').check()
        seite.locator('[id="w-anna|2026-12-15"]').check()
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").click()
        seite.get_by_role("heading", name="Ergebnis").wait_for()
        self.assertEqual([(k, d.isoformat()) for k, d, a in self.anbieter.gesendet], [("anna", "2026-12-15")])  # der bestellte Tag wird nie erneut gesendet
        expect(seite.locator("#fenster")).to_contain_text("Nicht bestellt")
        expect(seite.locator("#fenster")).to_contain_text("Anna, Mo., 14.12.: Schon bestellt – nichts gesendet")

    def test_ist_beim_durchgang_nichts_zu_bestellen_wird_nichts_gesendet(self):
        seite = self.ungelesene_woche()
        self.anbieter.bestellt = {("anna", MONTAG + timedelta(days=7)), ("anna", MONTAG + timedelta(days=8))}
        seite.locator('[id="w-anna|2026-12-14"]').check()
        seite.locator('[id="w-anna|2026-12-15"]').check()
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").click()
        seite.locator("#lesen-nichts").wait_for()
        expect(seite.locator("#fenster")).to_contain_text("Es wurde nichts gesendet. Den Grund je Tag nennt die Liste.")
        expect(seite.locator("#fenster")).to_contain_text("Anna, Mo., 14.12.: Schon bestellt – nichts gesendet")
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)

    def test_sicherer_und_ungelesener_tag_schon_bestellt_stehen_beide_mit_grund_im_ergebnis(self):
        # Review PR #39 (P2): Ist auch der sichere Tag inzwischen bestellt, verschwindet er nicht aus dem Ergebnis.
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.get_by_role("radio", name="2 Wochen", exact=True).check()
        seite.locator('[id="w-anna|2026-12-14"]').wait_for()
        for schluessel in ("anna|2026-12-08", "anna|2026-12-14"):
            seite.locator(f'[id="w-{schluessel}"]').check()
        seite.locator("#aktion").click()
        seite.locator("#lesen-hinweis").wait_for()
        self.anbieter.bestellt = {("anna", DIENSTAG), ("anna", MONTAG + timedelta(days=7))}  # inzwischen anderswo bestellt
        seite.locator("#bestaetigen").click()
        seite.locator("#lesen-nichts").wait_for()
        expect(seite.locator("#fenster")).to_contain_text("Anna, Di., 08.12.: Schon bestellt – nichts gesendet")
        expect(seite.locator("#fenster")).to_contain_text("Anna, Mo., 14.12.: Schon bestellt – nichts gesendet")
        self.assertNotIn("MensaMax zeigt den Tag nicht", seite.locator("#fenster").inner_text())
        self.assertEqual(self.anbieter.gesendet, [])

    def test_ergebnis_nennt_den_preis_je_tag_und_die_bekannte_summe(self):
        # Review PR #39: Bei einem bekannten und einem unbekannten Preis bleiben Einzelpreis und bekannter Betrag sichtbar.
        self.anbieter.preise[MONTAG + timedelta(days=8)] = None
        seite = self.ungelesene_woche()
        seite.locator('[id="w-anna|2026-12-14"]').check()
        seite.locator('[id="w-anna|2026-12-15"]').check()
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").click()
        seite.get_by_role("heading", name="Ergebnis").wait_for()
        fenster = seite.locator("#fenster")
        expect(fenster).to_contain_text("14. Dezember: 3,80 €")
        expect(fenster).to_contain_text("15. Dezember: Bestellt, der Preis war in MensaMax nicht erkennbar")
        expect(fenster).to_contain_text("Summe: 3,80 € bekannt, 1 Preis offen")
        expect(seite.locator("#preis-hinweis")).to_contain_text("Bei 1 Essen")
        # Erneut geöffnet über „Meldungen“ → „Ansehen“: dieselben Preisangaben (Review PR #39).
        seite.get_by_role("button", name="Schließen", exact=True).click()
        seite.get_by_role("link", name="Meldungen").click()
        seite.locator("#auftraege").get_by_role("button", name="Ansehen").first.click()
        seite.get_by_role("heading", name="Ergebnis").wait_for()
        expect(fenster).to_contain_text("14. Dezember: 3,80 €")
        expect(fenster).to_contain_text("15. Dezember: Bestellt, der Preis war in MensaMax nicht erkennbar")
        expect(seite.locator("#preis-hinweis")).to_contain_text("Bei 1 Essen")

    def test_tage_hinter_der_grenze_von_mensamax_heissen_noch_nicht_bestellbar_nicht_unbekannt(self):
        seite = self.ungelesene_woche()
        seite.evaluate("async () => { zustand.status.abrufbar_bis = '2026-12-07'; await neuLaden(); }")  # MensaMax zeigt die Woche ab 14.12. noch nicht
        zeile = seite.locator('[data-zeile="anna|2026-12-14"]')
        expect(zeile.locator(".status")).to_have_text("Noch nicht bestellbar")
        self.assertEqual(seite.locator('[id="w-anna|2026-12-14"]').count(), 0)  # nicht ankreuzbar
        self.assertEqual(seite.locator('[data-quadrat="anna|2026-12-14"]').get_attribute("title").split(": ")[1], "Noch nicht bestellbar")
        self.assertNotIn("Stand unbekannt", seite.locator('[data-montag="2026-12-14"]').get_attribute("aria-label"))
        self.assertIn("Noch nicht bestellbar 5", seite.locator('[data-montag="2026-12-14"]').get_attribute("aria-label"))
        expect(seite.locator(".legende")).to_contain_text("Noch nicht bestellbar")
        expect(seite.locator("#auswahlsumme")).to_have_text("Noch nicht bestellbar")  # nicht „Kein Angebot“, nicht „unbekannt“
        expect(seite.locator("#aktion")).to_be_disabled()

    def test_abgelehnter_abruf_laesst_rest_der_vorschau_editierbar(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.get_by_role("radio", name="2 Wochen", exact=True).check()
        for tag in ("anna|2026-12-14", "ben|2026-12-07", "anna|2026-12-08"):
            seite.locator(f'[id="w-{tag}"]').check()
        seite.locator("#aktion").click()
        seite.locator('[data-tag="anna|2026-12-08"] .v-abwahl').uncheck()
        expect(seite.locator("#bestaetigen")).to_have_text("1 bestellen + 1 lesen und bestellen")
        abgelehnt = []
        def einmal_ablehnen(route):  # der Dienst konnte nicht lesen (ein anderer Abruf läuft): nichts gelesen, nichts gesendet
            if abgelehnt:
                return route.continue_()
            abgelehnt.append(route.request.post_data_json)
            route.fulfill(status=409, json={"fehler": "Ein anderer MensaMax-Abruf läuft gerade. Es wurde nichts gesendet. Bitte kurz warten."})
        seite.route("**/api/bestellen", einmal_ablehnen)
        seite.locator("#bestaetigen").click()
        expect(seite.locator("#fenster")).to_contain_text("Ein anderer MensaMax-Abruf läuft gerade.")
        self.assertEqual(abgelehnt[0]["lesen"], [{"kind": "anna", "datum": "2026-12-14"}])
        self.assertEqual([t["datum"] for t in abgelehnt[0]["tage"]], ["2026-12-07"])
        expect(seite.locator("#wochen-lesen .v-abwahl")).to_be_enabled()
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 2)
        seite.locator("#wochen-lesen .v-abwahl").uncheck()
        expect(seite.locator("#bestaetigen")).to_have_text("1 Essen bestellen (3,80 €)")
        seite.locator("#bestaetigen").click()
        seite.get_by_text("Von MensaMax bestätigt").wait_for()
        self.assertEqual(self.anbieter.bestellt, {("ben", MONTAG)})
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)

    def test_unbekannte_seite_sendet_nichts_und_meldet_keinen_erfolg(self):
        seite = self.ungelesene_woche()
        self.anbieter.seitenfehler = "Unbekannter Seitenaufbau."
        seite.locator('[id="w-anna|2026-12-14"]').check()
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").click()
        seite.get_by_role("heading", name="Ergebnis").wait_for()
        expect(seite.locator("#fenster")).to_contain_text("Unbekannter Seitenaufbau.")
        expect(seite.locator("#fenster")).not_to_contain_text("Von MensaMax bestätigt")
        self.assertEqual(self.anbieter.gesendet, [])

    def test_schliessen_des_fensters_waehrend_des_durchgangs_bricht_nichts_ab(self):
        # Entscheidung des Nutzers vom 20.12.2026: Der Auftrag läuft zu Ende, das Ergebnis kommt als Hinweis.
        seite = self.ungelesene_woche()
        begonnen, weiter = threading.Event(), threading.Event()
        def klick_haelt(kind, tag):  # der Klick im Dienst hängt, bis der Test ihn freigibt
            begonnen.set()
            weiter.wait(10)
        self.anbieter.beim_klick = klick_haelt
        abbrueche = []
        seite.on("request", lambda r: abbrueche.append(r.url) if r.url.endswith("/api/bestellen/abbrechen") else None)
        seite.locator('[id="w-anna|2026-12-14"]').check()
        seite.locator("#aktion").click()
        try:
            seite.locator("#bestaetigen").click()
            self.assertTrue(begonnen.wait(10))
            seite.evaluate("document.getElementById('fenster').close()")  # Kreuz und Escape schließen das Fenster
        finally:
            weiter.set()
        seite.locator(".kurzkarte").wait_for(timeout=15000)
        self.assertEqual(abbrueche, [])
        self.assertEqual([(k, t) for k, t, _ in self.anbieter.gesendet], [("anna", date(2026, 12, 14))])
        self.assertFalse(seite.evaluate("document.getElementById('fenster').open"))  # kein Fenster öffnet sich von selbst

    def test_abgelehnter_auftrag_nach_geschlossenem_fenster_kommt_als_hinweis(self):
        # Review PR #38 (Codex, Runde 4): Schließen bricht nichts ab; auch eine Ablehnung darf dann nicht ohne Meldung verschwinden.
        seite = self.ungelesene_woche()
        gehalten = []
        seite.route("**/api/bestellen", lambda route: gehalten.append(route))
        seite.locator('[id="w-anna|2026-12-14"]').check()
        seite.locator("#aktion").click()
        with seite.expect_request(lambda r: r.url.endswith("/api/bestellen")):
            seite.locator("#bestaetigen").click()
        seite.wait_for_function("() => zustand.leseAuftraege.size === 1")
        self.assertEqual(len(gehalten), 1)
        seite.evaluate("document.getElementById('fenster').close()")
        gehalten[0].fulfill(status=409, json={"fehler": "Ein anderer MensaMax-Abruf läuft gerade. Es wurde nichts gesendet. Bitte kurz warten."})
        hinweis = seite.locator("#kurzmeldung")
        expect(hinweis).to_contain_text("Eine Bestellung wurde nicht gesendet.")
        self.assertFalse(seite.evaluate("document.getElementById('fenster').open"))
        hinweis.get_by_role("button", name="Ansehen").click()
        expect(seite.locator("#fenster")).to_contain_text("Ein anderer MensaMax-Abruf läuft gerade.")
        self.assertEqual(self.anbieter.gesendet, [])

    def test_statusabfrage_ersetzt_den_hinweis_nicht(self):
        # Review PR #38 (Runde 7), im Durchgang: Der Dienst hält denselben Ausgang noch vor; die nächste Statusabfrage darf den Hinweis
        # mit „Ansehen“ nicht verdoppeln oder ersetzen.
        seite = self.ungelesene_woche()
        gehalten = []
        seite.route("**/api/bestellen", lambda route: gehalten.append(route))
        seite.locator('[id="w-anna|2026-12-14"]').check()
        seite.locator("#aktion").click()
        with seite.expect_request(lambda r: r.url.endswith("/api/bestellen")):
            seite.locator("#bestaetigen").click()
        seite.wait_for_function("() => zustand.leseAuftraege.size === 1")
        seite.evaluate("document.getElementById('fenster').close()")
        fehler = "Ein anderer MensaMax-Abruf läuft gerade. Es wurde nichts gesendet. Bitte kurz warten."
        kennung = gehalten[0].request.post_data_json["anfrage_id"]
        self.dienst.abschluss_merken(kennung, HTTPStatus.CONFLICT, {"fehler": fehler})  # wie der Dienst
        gehalten[0].fulfill(status=409, json={"fehler": fehler})
        hinweis = seite.locator("#kurzmeldung")
        expect(hinweis).to_contain_text("Eine Bestellung wurde nicht gesendet.")
        seite.wait_for_function("() => !zustand.wartet.size")
        seite.evaluate("statusLaden()")  # die Seite wartet nicht mehr auf den Auftrag; der Dienst hält ihn noch vor
        expect(hinweis).to_contain_text("Eine Bestellung wurde nicht gesendet.")
        self.assertEqual(seite.evaluate("meldungenOffen().length"), 1)
        with seite.expect_response(lambda r: r.url.endswith("/api/abschluesse/quittieren")):  # erst nach dem Anzeigen
            hinweis.get_by_role("button", name="Ansehen").click()
        expect(seite.locator("#fenster")).to_contain_text("Ein anderer MensaMax-Abruf läuft gerade.")
        self.assertEqual(seite.locator("#abschluss-text").count(), 0)  # der eigene Hinweis dieser Seite, nicht der allgemeine
        self.assertEqual(self.dienst.abschluesse(), [])
        self.assertEqual(self.anbieter.gesendet, [])

    def test_doppelklick_auf_bestellen_bricht_die_bestellung_nicht_ab(self):
        # Review homebase PR #105: „Bestellung abbrechen“ erschien am PC unter dem Mauszeiger, der zweite Klick brach die Bestellung ab.
        self.kinder_anlegen()
        for breite, tag in (("pc", "2026-12-07"), ("handy", "2026-12-08")):
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                abbrueche, gehalten = [], []
                seite.route("**/api/bestellen/abbrechen", lambda route: (abbrueche.append(1), route.continue_()))
                seite.route("**/api/bestellen", lambda route: gehalten.append(route))
                seite.locator(f'[id="w-anna|{tag}"]').check()
                seite.locator("#aktion").click()
                expect(seite.locator("#bestaetigen")).to_be_enabled()
                seite.locator("#bestaetigen").dblclick()
                stopp = seite.get_by_role("button", name="Bestellung abbrechen")
                expect(stopp).to_be_enabled()  # danach lässt sich bewusst abbrechen
                if breite == "pc":  # am Handy stehen die Knöpfe untereinander, dort schützt allein die kurze Sperre
                    self.assertLess(stopp.bounding_box()["x"], seite.locator("#bestaetigen").bounding_box()["x"])
                self.assertEqual((len(gehalten), abbrueche), (1, []))
                gehalten[0].continue_()
                seite.get_by_role("heading", name="Ergebnis").wait_for()
        self.assertEqual([a for _, _, a in self.anbieter.gesendet], ["bestellen", "bestellen"])

    def test_bestellung_abbrechen_vor_dem_ersten_klick_sendet_nichts(self):
        seite = self.ungelesene_woche()
        begonnen, weiter = threading.Event(), threading.Event()
        echt = abruf.playwright_pruefen
        def start_haelt():  # der Dienst hängt vor dem Start des Browsers, bis der Test ihn freigibt
            begonnen.set()
            weiter.wait(10)
            return echt()
        seite.locator('[id="w-anna|2026-12-14"]').check()
        seite.locator("#aktion").click()
        with patch.object(abruf, "playwright_pruefen", start_haelt):
            seite.locator("#bestaetigen").click()
            self.assertTrue(begonnen.wait(10))
            knopf = seite.get_by_role("button", name="Bestellung abbrechen")
            expect(knopf).to_be_visible()
            expect(seite.locator(".v-aktionen").get_by_role("button", name="Abbrechen", exact=True)).to_be_hidden()
            expect(seite.get_by_role("button", name="Fenster schließen")).to_be_visible()  # „Bestellung abbrechen“ schließt nicht
            with seite.expect_response(lambda r: r.url.endswith("/api/bestellen/abbrechen")):
                knopf.click()
            weiter.set()
            seite.locator("#abbruch-nichts").wait_for(timeout=15000)
        expect(seite.get_by_role("heading", name="Bestellung abgebrochen")).to_be_visible()
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertTrue(seite.evaluate("zustand.auswahl.has('anna|2026-12-14')"))  # die Auswahl bleibt

    def abbrechen_im_haengenden_klick(self, seite, weiter, waehrenddessen=None):
        """Review PR #38 (Runde 10): Der Dienst bestätigt einen Abbruch erst nach dem gerade laufenden Klick. Deshalb erst warten, bis
        der Abbruch vorgemerkt ist, dann den hängenden Klick freigeben und die Antwort abwarten."""
        vorgemerkt, echt = threading.Event(), self.dienst._stoppen

        def stoppen(kennungen):
            getroffen = echt(kennungen)
            vorgemerkt.set()
            return getroffen

        with patch.object(self.dienst, "_stoppen", side_effect=stoppen), \
                seite.expect_response(lambda r: r.url.endswith("/api/bestellen/abbrechen")):
            seite.get_by_role("button", name="Bestellung abbrechen").click()
            self.assertTrue(vorgemerkt.wait(15))
            if waehrenddessen:
                waehrenddessen()
            weiter.set()

    def test_bestellung_abbrechen_behaelt_gesendetes_und_zeigt_den_bericht(self):
        self.kinder_anlegen()
        weiter, erster = threading.Event(), threading.Event()
        def beim_klick(kind, tag):  # der erste Klick hängt, bis der Test die Bestellung abgebrochen hat
            if not self.anbieter.gesendet:
                erster.set()
                weiter.wait(15)
        self.anbieter.beim_klick = beim_klick
        seite = self.seite("pc")
        for kind in ("anna", "ben"):
            for tag in ("2026-12-07", "2026-12-08"):
                seite.locator(f'[id="w-{kind}|{tag}"]').check()
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").click()
        try:
            self.assertTrue(erster.wait(15))
            self.abbrechen_im_haengenden_klick(seite, weiter, lambda: expect(
                seite.get_by_role("button", name="Wird abgebrochen …")).to_be_disabled())
        finally:
            weiter.set()
        seite.get_by_role("heading", name="Ergebnis").wait_for(timeout=15000)
        expect(seite.locator("#ergebnis-stopp")).to_contain_text("Die Bestellung wurde abgebrochen: Danach wurde nichts mehr gesendet.")
        expect(seite.locator("#fenster")).to_contain_text("Auf Wunsch abgebrochen – nicht gesendet.")
        self.assertEqual(len(self.anbieter.gesendet), 1)
        expect(seite.get_by_role("button", name="Bestellung abbrechen")).to_have_count(0)

    def bestellung_haengt(self, seite, kinder=("anna", "ben")):
        """Bestellt Montag und Dienstag; der erste Klick hängt, bis der Test ihn freigibt. Rückgabe: Ereignis zum Freigeben."""
        weiter, erster = threading.Event(), threading.Event()

        def beim_klick(kind, tag):
            if not self.anbieter.gesendet:
                erster.set()
                weiter.wait(20)
        self.addCleanup(weiter.set)
        self.anbieter.beim_klick = beim_klick
        for kind in kinder:
            for tag in ("2026-12-07", "2026-12-08"):
                seite.locator(f'[id="w-{kind}|{tag}"]').check()
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").click()
        self.assertTrue(erster.wait(15))
        return weiter

    def test_fortschritt_steht_nach_dem_schliessen_ueber_der_ansicht_und_jede_seite_kann_abbrechen(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        weiter = self.bestellung_haengt(seite)
        seite.evaluate("document.getElementById('fenster').close()")
        for ansicht in (seite, self.seite("handy")):  # dieselbe Seite und ein neu geöffnetes App-Fenster
            leiste = ansicht.locator("#bestellung-laeuft")
            expect(leiste).to_contain_text("Bestellung läuft")
            expect(leiste).to_contain_text("1 von 4 bearbeitet")
            zelle = ansicht.locator('[data-zeile="anna|2026-12-08"]')
            expect(zelle).to_have_attribute("data-status", "wird_bestellt")
            expect(zelle.locator("input")).to_have_count(0)  # nicht noch einmal wählbar
            expect(ansicht.locator('[data-quadrat="ben|2026-12-07"]')).to_have_attribute("aria-label", re.compile("Wird bestellt .nicht wählbar"))
            expect(ansicht.locator(".aufgaben")).not_to_contain_text("Stand unbekannt")
            self.assertEqual(ansicht.evaluate("meldungenOffen().length"), 0)
        expect(ansicht.locator("#banner")).to_be_hidden()  # Review homebase PR #89: kein „noch nicht von Mensahaus bestätigt“ neben dem Fortschritt
        vorgemerkt, echt = threading.Event(), self.dienst._stoppen

        def stoppen(kennungen):
            getroffen = echt(kennungen)
            vorgemerkt.set()
            return getroffen
        with patch.object(self.dienst, "_stoppen", side_effect=stoppen):
            leiste.get_by_role("button", name="Abbrechen").click()  # das andere Fenster bricht ab
            self.assertTrue(vorgemerkt.wait(15))
        expect(leiste.get_by_role("button", name="Wird abgebrochen …")).to_be_disabled()
        weiter.set()
        seite.wait_for_function("() => meldungenOffen().length === 1", timeout=15000)
        for ansicht in (seite, leiste.page):
            expect(ansicht.locator("#bestellung-laeuft")).to_be_hidden(timeout=15000)
            expect(ansicht.locator('[data-zeile="anna|2026-12-07"]')).to_have_attribute("data-status", "bestellt")
            expect(ansicht.locator('[data-zeile="anna|2026-12-08"]')).to_have_attribute("data-status", "nicht_bestellt")
        self.assertEqual(len(self.anbieter.gesendet), 1)
        self.assertEqual(leiste.page.evaluate("meldungenOffen().map((m) => m.text)"), ["Abgebrochen: 1 Essen bestellt, 3 nicht bestellt"])
        seite.get_by_role("link", name="Meldungen").click()  # die kurze Meldung kann schon weg sein, hier steht sie weiter
        expect(seite.locator("#meldungszahl")).to_have_text("1")
        seite.locator("#neue-ergebnisse").get_by_role("button", name="Ansehen").click()
        expect(seite.locator("#ergebnis-stopp")).to_contain_text("Danach wurde nichts mehr gesendet.")
        leiste.page.evaluate("statusLaden()")
        self.assertEqual(leiste.page.evaluate("meldungenOffen()"), [])  # schon auf der anderen Seite angesehen

    def test_ergebnis_einer_bestellung_erscheint_nach_geschlossener_app_beim_naechsten_oeffnen(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        weiter = self.bestellung_haengt(seite, ("anna",))
        seite.close()
        weiter.set()
        for _ in range(100):  # ohne Seite gibt es kein Ereignis im Browser, auf das gewartet werden kann
            if self.dienst.bestellungen()["fertig"]:
                break
            threading.Event().wait(0.1)
        neu = self.seite("handy")
        hinweis = neu.locator("#kurzmeldung")
        expect(hinweis).to_contain_text("2 Essen bestellt")
        expect(neu.locator("#bestellung-laeuft")).to_be_hidden()
        with neu.expect_response(lambda r: r.url.endswith("/api/abschluesse/quittieren")):
            hinweis.get_by_role("button", name="Ansehen").click()
        expect(neu.locator("#fenster")).to_contain_text("Von MensaMax bestätigt")
        self.assertEqual(self.dienst.bestellungen(), {"laufend": [], "fertig": []})
        neu.evaluate("statusLaden()")
        self.assertEqual(neu.evaluate("meldungenOffen()"), [])
        self.assertEqual(len(self.anbieter.gesendet), 2)

    def test_kurze_meldung_verschwindet_von_selbst_und_bleibt_unter_meldungen(self):
        # Rückmeldung des Nutzers vom 27.12.2026: Meldungen sollen nichts überlagern, bis man sie wegklickt.
        self.kinder_anlegen()
        self.anbieter.ablehnen = {("ben", MONTAG)}
        for nr, (kind, tag) in enumerate([("anna", MONTAG), ("ben", MONTAG)]):
            anfrage = f"auftrag-{nr}-ohne-seite"
            tage = [{"kind": kind, "datum": tag.isoformat()}]
            konten = {kind: konto_stand(self.dienst.speicher.mensamax_kennzeichen(), [kind])}
            v = self.dienst.vorschau({"aktion": "bestellen", "tage": tage, "konten": konten})[1]
            preise = [{"kind": k["kind"], "datum": t["datum"], "preis_cent": t["preis_cent"]} for k in v["kinder"] for t in k["tage"]]
            status, daten = self.dienst.bestellen({"anfrage_id": anfrage, "aktion": "bestellen", "tage": tage, "bestaetigt": {
                "aktion": "bestellen", "tage": tage, "summe_cent": v["summe_cent"], "konto_stand": v["konto_stand"], "preise": preise}})
            self.dienst.abschluss_merken(anfrage, status, daten)
        seite = self.seite("handy", woche=None)
        karte = seite.locator(".kurzkarte")
        expect(karte).to_contain_text("1 Essen bestellt")
        seite.wait_for_function("""() => document.querySelector('.kurzkarte').getBoundingClientRect().bottom < document.querySelector('.navigation').getBoundingClientRect().top""")  # verdeckt keine Leiste
        self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth - innerWidth"), 0)
        expect(karte).to_contain_text("1 Essen nicht bestellt", timeout=9000)  # die nächste folgt von selbst
        expect(karte).to_have_class(re.compile("problem"))
        seite.keyboard.press("Escape")
        expect(karte).to_have_count(0)
        expect(seite.locator("#meldungszahl")).to_have_text("2")  # verschwunden heißt nicht gelesen
        self.assertEqual(len(self.dienst.bestellungen()["fertig"]), 2)
        seite.reload()
        seite.wait_for_function("() => window.meldungenOffen?.().length === 2")
        expect(karte).to_have_count(0)  # nach dem Neuladen nicht noch einmal
        seite.get_by_role("link", name="Meldungen").click()
        expect(seite.locator("#auftraege")).to_be_visible()
        self.assertNotIn("null", seite.locator("main").inner_text())
        seite.locator("#neue-ergebnisse .schlecht").get_by_role("button", name="Ansehen").click()
        expect(seite.locator("#fenster")).to_contain_text("Nicht gebucht")
        expect(seite.locator("#meldungszahl")).to_have_text("1")
        self.assertEqual([f["id"] for f in self.dienst.bestellungen()["fertig"]], ["auftrag-0-ohne-seite"])
        # Review PR #75: Auch unter „Letzte Bestellungen“ angesehen heißt überall angesehen.
        seite.keyboard.press("Escape")
        for zeile in seite.locator("#auftraege").get_by_role("button", name="Ansehen").all():
            zeile.click()
            seite.get_by_role("heading", name="Ergebnis").wait_for()
            seite.keyboard.press("Escape")
        expect(seite.locator("#meldungszahl")).to_be_hidden()
        self.assertEqual(self.dienst.bestellungen()["fertig"], [])

    def test_meldungen_zeigt_beim_oeffnen_was_seit_dem_letzten_abgleich_fertig_wurde(self):
        # Viertes Review PR #75: Bis zum nächsten Abgleich stand dort „Keine offenen Meldungen“, und „Ansehen“ unter „Letzte Bestellungen“ bestätigte nichts.
        self.kinder_anlegen()
        seite = self.seite("pc", woche=None)
        tage = [{"kind": "anna", "datum": MONTAG.isoformat()}]
        konten = {"anna": konto_stand(self.dienst.speicher.mensamax_kennzeichen(), ["anna"])}
        v = self.dienst.vorschau({"aktion": "bestellen", "tage": tage, "konten": konten})[1]
        preise = [{"kind": k["kind"], "datum": t["datum"], "preis_cent": t["preis_cent"]} for k in v["kinder"] for t in k["tage"]]
        status, daten = self.dienst.bestellen({"anfrage_id": "auftrag-dazwischen", "aktion": "bestellen", "tage": tage, "bestaetigt": {
            "aktion": "bestellen", "tage": tage, "summe_cent": v["summe_cent"], "konto_stand": v["konto_stand"], "preise": preise}})
        self.dienst.abschluss_merken("auftrag-dazwischen", status, daten)
        self.assertEqual(seite.evaluate("meldungenOffen()"), [])  # der nächste Abgleich steht noch aus
        seite.get_by_role("link", name="Meldungen").click()
        expect(seite.locator("#auftraege")).to_be_visible()
        expect(seite.locator("#neue-ergebnisse")).to_contain_text("1 Essen bestellt")
        expect(seite.locator("#keine-meldungen")).to_be_hidden()
        with seite.expect_response(lambda r: r.url.endswith("/api/abschluesse/quittieren")):
            seite.locator("#auftraege").get_by_role("button", name="Ansehen").click()
        expect(seite.locator("#fenster")).to_contain_text("Von MensaMax bestätigt")
        self.assertEqual(self.dienst.bestellungen()["fertig"], [])
        seite.evaluate("statusLaden()")
        self.assertEqual(seite.evaluate("meldungenOffen()"), [])

    def test_kombinierter_auftrag_aus_der_historie_gilt_als_angesehen(self):
        # Fünftes Review PR #75: „Letzte Bestellungen“ nennt beide Teile einzeln, die Meldung trägt die gemeinsame Kennung und blieb deshalb ungelesen.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        for aktion in ("Bestellung", "Abbestellung"):
            with self.subTest(aktion=aktion):
                alt = self.seite("pc")
                begonnen, weiter = threading.Event(), threading.Event()
                self.addCleanup(weiter.set)
                self.anbieter.beim_klick = lambda kind, tag, b=begonnen, w=weiter: (b.set(), w.wait(20))
                for kind in ("anna", "ben"):  # im zweiten Durchgang umgekehrt: Ben ist bestellt, Anna offen
                    alt.locator(f'[id="w-{kind}|2026-12-07"]').check()
                self.aktion_waehlen(alt, "beides")
                alt.locator("#aktion").click()
                alt.locator("#fenster").get_by_role("button", name=re.compile(r"^1 Essen bestellen und 1 abbestellen")).click()
                self.assertTrue(begonnen.wait(15))
                alt.close()
                weiter.set()
                seite = self.seite("pc", woche=None)
                seite.wait_for_function("() => meldungenOffen().length === 1", timeout=15000)
                seite.get_by_role("link", name="Meldungen").click()
                seite.locator("#auftraege tr").filter(has=seite.get_by_text(aktion, exact=True)).first.get_by_role("button", name="Ansehen").click()
                expect(seite.locator("#fenster h3")).to_have_text(["Abbestellen", "Bestellen"])  # das ganze Ergebnis
                expect(seite.locator("#meldungszahl")).to_be_hidden()
                seite.close()
        self.assertEqual(self.dienst.bestellungen()["fertig"], [])

    def test_changelog_zeigt_beim_laden_den_neuen_reiter_statt_des_alten_inhalts(self):
        # Review PR #2: Bis zur Antwort blieb „Fristen“ ausgewählt und bearbeitbar.
        seite = self.seite("handy", woche=None)
        seite.get_by_role("link", name="Einstellungen").click()
        expect(seite.get_by_role("button", name="Fristen speichern")).to_be_visible()
        wartend = {}
        seite.route("**/api/changelog", lambda route: wartend.update(route=route))
        seite.get_by_role("link", name="Changelog", exact=True).click()
        self.warten_auf(seite, wartend, 1)
        expect(seite.get_by_role("status").filter(has_text="Changelog wird geladen")).to_be_visible()
        expect(seite.get_by_role("link", name="Changelog", exact=True)).to_have_attribute("aria-current", "page")
        expect(seite.get_by_role("button", name="Fristen speichern")).to_have_count(0)
        wartend["route"].continue_()
        expect(seite.get_by_role("heading", name="Version 0.1.0")).to_be_visible()
        expect(seite.get_by_text("Changelog wird geladen")).to_have_count(0)

    def test_verspaetetes_erneut_laden_ueberschreibt_den_gewechselten_reiter_nicht(self):
        # Review PR #2: „Erneut laden“ lief an der Reihenfolge des Routers vorbei, die späte Antwort ersetzte den inzwischen gewählten Reiter.
        seite = self.seite("pc", woche=None)
        for reiter, pfad in (("Changelog", "changelog"), ("Fristen", "einstellungen")):
            with self.subTest(reiter=reiter):
                wartend = {}
                seite.route(f"**/api/{pfad}", lambda route: route.fulfill(status=500, json={"fehler": "Erfundener Fehler"}))
                seite.get_by_role("link", name="Einstellungen").click()
                seite.get_by_role("link", name=reiter, exact=True).click()
                expect(seite.get_by_text("Erfundener Fehler")).to_be_visible()
                seite.unroute(f"**/api/{pfad}")
                seite.route(f"**/api/{pfad}", lambda route: wartend.update(route=route))
                seite.get_by_role("button", name="Erneut laden").click()
                self.warten_auf(seite, wartend, 1)
                seite.get_by_role("link", name="MensaMax Infos").click()
                seite.wait_for_timeout(200)  # ohne die Korrektur steht der neue Reiter hier schon, erst danach kommt die Antwort
                with seite.expect_response(f"**/api/{pfad}"):
                    wartend["route"].continue_()
                seite.wait_for_timeout(200)  # die Antwort ist verarbeitet; neuLaden() hier würde den Fehler verdecken
                expect(seite.get_by_role("link", name="MensaMax Infos")).to_have_attribute("aria-current", "page")
                expect(seite.get_by_role("heading", name="Kontakt")).to_be_visible()
                seite.unroute(f"**/api/{pfad}")

    def test_fokus_kehrt_nach_dem_ergebnis_in_die_meldungsliste_zurueck(self):
        # Fünftes Review PR #75: Die Bestätigung entfernt den bedienten Eintrag, danach begann die Tab-Reihenfolge wieder bei „Zum Inhalt“.
        self.kinder_anlegen()
        seite = self.seite("pc", woche=None)
        expect(seite.locator("#darstellung option")).to_have_count(3)  # Start fertig: Sonst baut er die Ansicht nach dem Klick noch einmal auf, und der Fokus ist weg
        seite.get_by_role("link", name="Meldungen").click()
        expect(seite.locator("#keine-meldungen")).to_be_visible()
        seite.evaluate("""['a', 'b', 'c'].forEach((id, i) => ergebnisAnzeigen({marke: -1, id}, () => fensterOeffnen(`Fenster ${id}`), {text: `Ergebnis ${id}`, zeit: `2026-12-07T08:0${9 - i}:00+01:00`}))""")
        fokus = "document.activeElement.closest('[data-auftrag]')?.dataset.auftrag || document.activeElement.id"
        for auftrag, danach in (("b", "c"), ("c", "a"), ("a", "inhalt")):  # der nächste, nach dem letzten der davor, bei leerer Liste der Inhalt
            seite.locator(f'[data-auftrag="{auftrag}"] button').focus()
            seite.keyboard.press("Enter")
            expect(seite.get_by_role("heading", name=f"Fenster {auftrag}")).to_be_visible()
            expect(seite.locator(f'[data-auftrag="{auftrag}"]')).to_have_count(0)
            seite.keyboard.press("Escape")
            expect(seite.locator("#fenster")).to_be_hidden()
            seite.wait_for_function(f"(soll) => ({fokus}) === soll", arg=danach)

    def test_von_zwei_ergebnissen_kurz_nacheinander_zeigt_sich_das_zuletzt_gewaehlte(self):
        # Sechstes Review PR #75: Kam die Antwort des ersten zuerst, öffnete und bestätigte sie den ersten Auftrag, der zuletzt gewählte blieb zu.
        self.kinder_anlegen()
        zahlen = {"aktion": "bestellen", "gebucht": 1, "nicht_gebucht": 0, "unklar": 0, "stand_unbekannt": 0, "uebersprungen": 0}
        fertig = [{"id": f"auftrag-{nr}-ohne-seite", "zeit": f"2026-12-07T08:0{nr}:00+01:00", "beides": False, "teile": [zahlen], "abgebrochen": False, "stopp": None} for nr in range(2)]
        ergebnis = {"aktion": "bestellen", "gebucht": [], "nicht_gebucht": [], "unklar": [], "stand_unbekannt": [], "uebersprungen": [], "summe_cent": 0}
        for erste_zuerst in (True, False):
            with self.subTest(erste_zuerst=erste_zuerst), patch.object(self.dienst, "bestellungen", lambda: {"laufend": [], "fertig": fertig}):
                seite = self.seite("pc", woche=None)
                seite.wait_for_function("() => meldungenOffen().length === 2")
                wartend, quittiert = {}, []
                seite.route("**/api/auftrag/*", lambda route: wartend.update({route.request.url.rsplit("/", 1)[1]: route}))
                seite.on("request", lambda a: quittiert.append(a.post_data_json["anfrage_id"]) if a.url.endswith("/abschluesse/quittieren") else None)
                seite.evaluate("""['auftrag-0-ohne-seite', 'auftrag-1-ohne-seite'].forEach((id) => { meldungenOffen().find((m) => m.id === id).oeffnen(); })""")
                self.warten_auf(seite, wartend, 2)
                for nr in ((0, 1) if erste_zuerst else (1, 0)):
                    grund = [{"name": "Anna", "datum": "2026-12-07", "grund": f"Auftrag {nr}"}]
                    with seite.expect_response(lambda r, n=nr: f"/api/auftrag/auftrag-{n}" in r.url):
                        wartend[f"auftrag-{nr}-ohne-seite"].fulfill(json={"status": "fertig", "ergebnis": {**ergebnis, "nicht_gebucht": grund}})
                expect(seite.locator("#fenster")).to_contain_text("Auftrag 1")
                self.assertEqual(seite.evaluate("meldungenOffen().map((m) => m.id)"), ["auftrag-0-ohne-seite"])
                self.assertEqual(quittiert, ["auftrag-1-ohne-seite"])
                seite.keyboard.press("Escape")
                expect(seite.locator(".kurzkarte")).to_have_count(1)  # das andere kündigt sich wieder an
                seite.unroute_all(behavior="ignoreErrors")
                seite.close()

    def test_meldung_folgt_der_klaerung_eines_unklaren_tages(self):
        # Review PR #75: Text und Ergebnis der Meldung gelten auch dann noch, wenn ein späterer Abruf den Tag bestätigt; sie erscheint nicht noch einmal.
        self.kinder_anlegen()
        self.anbieter.nach_senden_defekt = {("anna", MONTAG)}
        seite = self.seite("handy")
        weiter = self.bestellung_haengt(seite, ("anna",))  # Montag und Dienstag; diese Seite bekommt die Antwort selbst
        seite.locator("#fenster").evaluate("(f) => f.close()")
        weiter.set()
        texte = "meldungenOffen().map((m) => [m.text, m.problem])"
        seite.wait_for_function("() => meldungenOffen().length === 1", timeout=15000)
        self.assertEqual(seite.evaluate(texte), [["1 Essen bestellt, 1 unklar, bitte prüfen", True]])
        seite.keyboard.press("Escape")
        expect(seite.locator(".kurzkarte")).to_have_count(0)
        self.anbieter.nach_senden_defekt = set()
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), self.dienst.jetzt() + timedelta(minutes=5), None, [MONTAG])
        self.dienst.buchungen_klaeren()  # wie nach jedem Abruf der App
        seite.evaluate("statusLaden()")
        self.assertEqual(seite.evaluate(texte), [["2 Essen bestellt", False]])
        expect(seite.locator(".kurzkarte")).to_have_count(0)
        seite.evaluate("meldungenOffen()[0].oeffnen()")
        expect(seite.locator("#fenster")).to_contain_text("Von MensaMax bestätigt")
        expect(seite.locator("#fenster")).not_to_contain_text("Unklar")

    def test_kurze_meldung_wartet_auf_leser_und_fasst_viele_zusammen(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.evaluate("ergebnisAnzeigen({marke: -1, id: 'a'}, () => {}, '1 Essen bestellt')")
        karte = seite.locator(".kurzkarte")
        karte.get_by_role("button", name="Ansehen").focus()
        seite.wait_for_timeout(6800)  # länger als ihre Dauer: Dass nichts geschieht, meldet kein Ereignis
        expect(karte).to_have_count(1)
        seite.evaluate("document.activeElement.blur()")
        expect(karte).to_have_count(0, timeout=8000)
        seite.evaluate("fensterOeffnen('Formular', el('p', {}, 'Eingabe'))")
        seite.evaluate("['b', 'c', 'd'].forEach((id) => ergebnisAnzeigen({marke: -1, id}, () => {}, '1 Essen bestellt'))")
        expect(karte).to_have_count(0)  # unter einem Fenster ungesehen
        seite.evaluate("document.getElementById('fenster').close()")
        expect(karte).to_contain_text("3 neue Meldungen")
        karte.get_by_role("button", name="Ansehen").click()
        expect(seite.locator("#neue-ergebnisse .meldung")).to_have_count(4)

    def test_mehrere_ergebnisse_einer_antwort_erscheinen_als_eine_kurze_meldung(self):
        # Drittes Review PR #75: Beim Öffnen der App erschienen drei wartende Ergebnisse nacheinander einzeln.
        self.kinder_anlegen()
        zahlen = {"aktion": "bestellen", "gebucht": 1, "nicht_gebucht": 0, "unklar": 0, "stand_unbekannt": 0, "uebersprungen": 0}
        fertig = [{"id": f"auftrag-{nr}-ohne-seite", "zeit": f"2026-12-07T08:0{nr}:00+01:00", "beides": False, "teile": [zahlen], "abgebrochen": False, "stopp": None} for nr in range(3)]
        with patch.object(self.dienst, "bestellungen", lambda: {"laufend": [], "fertig": fertig}):
            seite = self.seite("handy", woche=None)
            expect(seite.locator(".kurztext")).to_have_text("3 neue Meldungen")

    def test_ansehen_eines_anderen_ergebnisses_haelt_die_kurze_meldung_nur_an(self):
        # Drittes Review PR #75: „Ansehen“ bei Auftrag B nahm auch die Karte von Auftrag A weg, und sie kam nicht wieder.
        seite = self.seite("pc", woche=None)
        seite.evaluate("['a', 'b'].forEach((id) => ergebnisAnzeigen({marke: -1, id}, () => fensterOeffnen(`Fenster ${id}`), `Ergebnis ${id}`))")
        text = seite.locator(".kurztext")
        expect(text).to_have_text("Ergebnis a")
        seite.evaluate("meldungenOffen().find((m) => m.id === 'b').oeffnen()")
        expect(seite.get_by_role("heading", name="Fenster b")).to_be_visible()
        seite.wait_for_timeout(6800)  # länger als ihre Dauer: Dass nichts geschieht, meldet kein Ereignis
        seite.evaluate("document.getElementById('fenster').close()")
        expect(text).to_have_text("Ergebnis a")
        expect(text).to_have_count(0, timeout=9000)  # danach läuft ihre Zeit weiter
        self.assertEqual(seite.evaluate("meldungenOffen().map((m) => m.id)"), ["a"])
        # Aus einer Sammelmeldung verschwindet nur das angesehene Ergebnis.
        seite.evaluate("['c', 'd', 'e'].forEach((id) => ergebnisAnzeigen({marke: -1, id}, () => fensterOeffnen(`Fenster ${id}`), `Ergebnis ${id}`))")
        expect(text).to_have_text("3 neue Meldungen")
        seite.evaluate("meldungenOffen().find((m) => m.id === 'd').oeffnen()")
        expect(text).to_have_text("2 neue Meldungen")

    def test_nicht_geladenes_ergebnis_bleibt_als_meldung(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.evaluate("ergebnisAnzeigen({marke: -1, id: 'auftrag-weg'}, async () => { fensterOeffnen('Ergebnis nicht geladen'); return false; }, '1 Essen bestellt')")
        seite.locator(".kurzkarte").get_by_role("button", name="Ansehen").click()
        expect(seite.get_by_role("heading", name="Ergebnis nicht geladen")).to_be_visible()
        seite.evaluate("document.getElementById('fenster').close()")
        expect(seite.locator(".kurzkarte")).to_contain_text("1 Essen bestellt")

    def meldungen_nach_durchgang(self, bestellt):
        """Bestellt zwei ungelesene Tage, bei denen MensaMax erst beim Lesen zeigt, dass `bestellt` davon schon bestellt sind; das Fenster ist inzwischen zu."""
        self.anbieter.bestellt = {("anna", MONTAG + timedelta(days=7 + n)) for n in range(bestellt)}
        seite = self.ungelesene_woche()
        begonnen, weiter, echt = threading.Event(), threading.Event(), abruf.playwright_pruefen
        self.addCleanup(weiter.set)

        def haengt(*angaben):
            begonnen.set()
            weiter.wait(20)
            return echt(*angaben)
        seite.evaluate("""() => { window.gesehen = []; new MutationObserver((l) => l.forEach((x) => x.addedNodes.forEach((n) => gesehen.push(n.querySelector('.kurztext').textContent))))
            .observe(document.getElementById('kurzmeldung'), {childList: true}); }""")
        for tag in ("2026-12-14", "2026-12-15"):
            seite.locator(f'[id="w-anna|{tag}"]').check()
        seite.locator("#aktion").click()
        with patch.object(abruf, "playwright_pruefen", haengt):
            seite.locator("#bestaetigen").click()
            self.assertTrue(begonnen.wait(15))
            seite.evaluate("document.getElementById('fenster').close()")
            weiter.set()
            seite.wait_for_function("() => zustand.wartet.size === 0 && meldungenOffen().length === 1", timeout=15000)
        seite.evaluate("statusLaden()")
        return seite.evaluate("[gesehen, meldungenOffen().map((m) => [m.text, m.problem])]")

    def test_meldung_zaehlt_schon_bestellte_tage_als_uebersprungen(self):
        # Review PR #75: Für einen Moment hieß ein bereits bestelltes Essen „nicht bestellt“, bis der Stand des Dienstes kam.
        text = "1 Essen bestellt, 1 übersprungen"
        self.assertEqual(self.meldungen_nach_durchgang(1), [[text], [[text, False]]])

    def test_meldung_wenn_alle_tage_schon_bestellt_waren(self):
        text = "2 Essen übersprungen"
        self.assertEqual(self.meldungen_nach_durchgang(2), [[text], [[text, False]]])

    def test_lange_kurze_meldung_bleibt_im_niedrigen_fenster_erreichbar(self):
        # Review PR #75: Bei 200 % Schrift und 300 px Höhe lag „Ansehen“ über dem oberen Rand.
        seite = self.seite("handy", woche=None)
        seite.set_viewport_size({"width": 390, "height": 300})
        seite.evaluate("document.documentElement.style.setProperty('font-size', '200%', 'important')")
        seite.evaluate("""ergebnisAnzeigen({marke: -1, id: 'lang'}, () => fensterOeffnen('Ergebnis'), ergebnisMeldung([
          {aktion: 'abbestellen', gebucht: 12, nicht_gebucht: 3, unklar: 2}, {aktion: 'bestellen', gebucht: 14, nicht_gebucht: 5, unklar: 1, uebersprungen: 4}]))""")
        karte = seite.locator(".kurzkarte")
        karte.get_by_role("button", name="Ansehen").focus()  # hält sie offen
        seite.wait_for_function("""() => { const k = document.querySelector('.kurzkarte'), r = k.getBoundingClientRect(); return !k.getAnimations().length && r.top >= 0 && r.bottom <= innerHeight; }""")
        text, knopf = seite.evaluate("""() => { const k = document.querySelector('.kurzkarte'), t = k.querySelector('.kurztext'), b = k.querySelector('button'), r = (e) => e.getBoundingClientRect();
          k.scrollTop = 0; const oben = r(t).top >= r(k).top; k.scrollTop = k.scrollHeight; const u = r(b); return [oben, b.contains(document.elementFromPoint(u.x + u.width / 2, u.y + u.height / 2))]; }""")
        self.assertEqual((text, knopf), (True, True))
        self.assertTrue(karte.evaluate("(k) => { const r = k.getBoundingClientRect(); return k.scrollWidth <= k.clientWidth && r.left >= 0 && r.right <= innerWidth; }"))
        karte.get_by_role("button", name="Ansehen").click()
        expect(seite.locator("#fenster")).to_be_visible()

    def test_sichtbare_kurze_meldung_aendert_sich_ohne_den_fokus_zu_verlieren(self):
        # Zweites Review PR #75: Klärte ein Abruf den unklaren Tag, verschwand die Karte unter dem Fokus und kam nicht wieder.
        seite = self.seite("pc", woche=None)
        melden = "(m) => ergebnisAnzeigen({marke: -1, id: m.id, offen: m.offen}, () => {}, m)"
        karte, auf_ansehen = seite.locator(".kurzkarte"), "document.activeElement.matches('.kurzkarte button')"
        seite.evaluate(melden, {"id": "auftrag-a", "text": "Der Ausgang einer Bestellung ist unklar.", "problem": True, "offen": True})
        karte.get_by_role("button", name="Ansehen").focus()
        for text, problem in (("1 Essen unklar, bitte prüfen", True), ("1 Essen bestellt", False)):
            seite.evaluate(melden, {"id": "auftrag-a", "text": text, "problem": problem})
            expect(karte).to_have_count(1)
            expect(karte.locator(".kurztext")).to_have_text(text)
            self.assertEqual(karte.evaluate("(k) => k.classList.contains('problem')"), problem)
            self.assertTrue(seite.evaluate(auf_ansehen))
        seite.keyboard.press("Escape")
        expect(karte).to_have_count(0)
        # Zusammengefasste Meldungen: Wird eine anderswo angesehen, zählt die Karte nur weiter.
        seite.evaluate("fensterOeffnen('Formular')")
        for kennung in ("auftrag-b", "auftrag-c", "auftrag-d"):
            seite.evaluate(melden, {"id": kennung, "text": f"Ergebnis {kennung}", "vomDienst": "fertig"})
        seite.evaluate("document.getElementById('fenster').close()")
        expect(karte).to_contain_text("3 neue Meldungen")
        karte.get_by_role("button", name="Ansehen").focus()
        for uebrig, text in ((("c", "d"), "2 neue Meldungen"), (("d",), "Ergebnis auftrag-d")):
            seite.evaluate("(ids) => import('/bestellung/meldung.js').then((m) => m.mitDienstAbgleichen('fertig', ids.map((id) => ({id: 'auftrag-' + id}))))", list(uebrig))
            expect(karte.locator(".kurztext")).to_have_text(text)
            self.assertTrue(seite.evaluate(auf_ansehen))

    def test_spaetes_ergebnis_ersetzt_kein_anderes_fenster(self):
        # Zweites Review PR #75: „LunchLoop beenden?“ wurde beim Eintreffen der Antwort zu „Ergebnis“.
        self.kinder_anlegen()
        seite = self.seite("pc")
        weiter = self.bestellung_haengt(seite, ("anna",))
        seite.close()
        weiter.set()
        seite = self.seite("pc")
        seite.locator(".kurzkarte").wait_for(timeout=15000)
        seite.get_by_role("link", name="Meldungen").click()
        gehalten = []
        seite.route("**/api/auftrag/*", lambda route: gehalten.append(route))
        with seite.expect_request("**/api/auftrag/*"):
            seite.locator("#auftraege").get_by_role("button", name="Ansehen").first.click()
        seite.locator("#beenden").click()
        frage = seite.get_by_role("heading", name="LunchLoop beenden?")
        frage.wait_for()
        with seite.expect_response("**/api/auftrag/*"):
            gehalten[0].continue_()
        seite.evaluate("statusLaden()")
        expect(frage).to_be_visible()
        self.assertEqual(len(self.dienst.bestellungen()["fertig"]), 1)  # nicht gezeigt, also nicht bestätigt
        seite.unroute_all(behavior="ignoreErrors")
        seite.keyboard.press("Escape")
        seite.locator(".kurzkarte").get_by_role("button", name="Ansehen").click()  # kommt danach wieder
        seite.get_by_role("heading", name="Ergebnis").wait_for()
        expect(seite.locator("#meldungszahl")).to_be_hidden()

    def test_neue_meldung_laesst_den_tastaturfokus_in_der_liste(self):
        # Review PR #75: Jede Änderung baute die Liste neu und warf den Fokus auf die Seite zurück.
        seite = self.seite("pc", woche=None)
        melden = "(m) => ergebnisAnzeigen({marke: -1, id: m.id}, () => {}, m)"
        seite.evaluate(melden, {"id": "auftrag-a", "text": "1 Essen unklar, bitte prüfen", "problem": True, "zeit": "2026-12-07T06:00:00+01:00"})
        seite.get_by_role("link", name="Meldungen").click()
        eintrag = seite.locator('#neue-ergebnisse [data-auftrag="auftrag-a"]')
        eintrag.get_by_role("button", name="Ansehen").focus()
        fokus = "document.activeElement.closest('[data-auftrag]')?.dataset.auftrag"
        seite.evaluate(melden, {"id": "auftrag-b", "text": "2 Essen bestellt", "zeit": "2026-12-07T07:00:00+01:00"})
        self.assertEqual(seite.locator("#neue-ergebnisse > *").evaluate_all("(l) => l.map((e) => e.dataset.auftrag)"), ["auftrag-b", "auftrag-a"])
        self.assertEqual(seite.evaluate(fokus), "auftrag-a")
        seite.evaluate(melden, {"id": "auftrag-a", "text": "1 Essen bestellt", "zeit": "2026-12-07T06:00:00+01:00"})  # inzwischen geklärt
        expect(eintrag).to_contain_text("1 Essen bestellt")
        self.assertEqual(seite.evaluate(fokus), "auftrag-a")

    def test_text_der_meldung_nennt_das_ergebnis(self):
        seite = self.seite("pc", woche=None)
        text = lambda teile, mehr={}: list(seite.evaluate("([t, m]) => ergebnisMeldung(t, m)", [teile, mehr]).values())  # noqa: E731
        ab, be = {"aktion": "abbestellen", "gebucht": 2}, {"aktion": "bestellen", "gebucht": 4}
        self.assertEqual(text([be]), ["4 Essen bestellt", False])
        self.assertEqual(text([ab, {**be, "nicht_gebucht": 1}]), ["2 Essen abbestellt, 4 Essen bestellt, 1 nicht bestellt", True])
        self.assertEqual(text([{"aktion": "bestellen", "unklar": 1, "stand_unbekannt": 1}]), ["2 Essen unklar, bitte prüfen", True])
        self.assertEqual(text([{**ab, "nicht_gebucht": 1}], {"stopp": "Grund"}), ["2 Essen abbestellt, 1 nicht abbestellt, nichts bestellt", True])
        self.assertEqual(text([{**be, "nicht_gebucht": 3}], {"abgebrochen": True, "stopp": "Grund"}), ["Abgebrochen: 4 Essen bestellt, 3 nicht bestellt", False])

    def test_getrennte_verbindung_waehrend_der_bestellung_heisst_nicht_unklar(self):
        self.kinder_anlegen()
        seite = self.seite("handy")
        seite.evaluate("""() => { const echt = window.fetch;  // nur die Antwort auf die Bestellung geht verloren, der Dienst arbeitet weiter
            window.fetch = (ziel, ...rest) => { const r = echt(ziel, ...rest); return String(ziel).endsWith("api/bestellen") ? new Promise((_, weg) => setTimeout(() => weg(new TypeError("weg")), 800)) : r; }; }""")
        weiter = self.bestellung_haengt(seite, ("anna",))
        expect(seite.get_by_role("heading", name="Bestellung noch nicht fertig")).to_be_visible()
        expect(seite.get_by_text("Ausgang unklar")).to_have_count(0)
        weiter.set()
        expect(seite.locator("#fenster")).to_contain_text("Von MensaMax bestätigt", timeout=15000)
        self.assertEqual(seite.evaluate("meldungenOffen()"), [])
        self.assertEqual(len(self.anbieter.gesendet), 2)

    def test_auswahl_kehrt_zurueck_wenn_der_auftrag_nichts_gesendet_hat(self):
        # Review PR #64, Runde 1: Beim Schließen während des Auftrags gingen die Häkchen verloren, auch wenn danach nichts gesendet wurde.
        self.kinder_anlegen()
        seite = self.seite("pc")
        begonnen, weiter, echt = threading.Event(), threading.Event(), abruf.playwright_pruefen
        self.addCleanup(weiter.set)

        def haengt(*angaben):  # vor dem ersten Klick
            begonnen.set()
            weiter.wait(20)
            return echt(*angaben)
        for kind in ("anna", "ben"):
            seite.locator(f'[id="w-{kind}|2026-12-07"]').check()
        seite.locator("#aktion").click()
        with patch.object(abruf, "playwright_pruefen", haengt):
            seite.locator("#bestaetigen").click()
            self.assertTrue(begonnen.wait(15))
            seite.evaluate("document.getElementById('fenster').close()")
            expect(seite.locator('[data-zeile="anna|2026-12-07"]')).to_have_attribute("data-status", "wird_bestellt")
            self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)  # während der Arbeit zählt kein Tag als gewählt
            seite.locator('[id="w-anna|2026-12-08"]').check()  # andere Tage bleiben wählbar
            seite.locator("#bestellung-laeuft").get_by_role("button", name="Abbrechen").click()
            seite.wait_for_function("() => zustand.bestellungen.laufend[0]?.abbruch")
            weiter.set()
            expect(seite.locator("#kurzmeldung")).to_contain_text("Eine Bestellung wurde abgebrochen.", timeout=15000)
        for zelle in ("anna|2026-12-07", "ben|2026-12-07", "anna|2026-12-08"):
            expect(seite.locator(f'[id="w-{zelle}"]')).to_be_checked()
        self.assertEqual(self.anbieter.gesendet, [])

    def test_bestaetigte_tage_sind_auf_einer_anderen_seite_nicht_mehr_gewaehlt(self):
        # Aus dem Häkchen zum Bestellen darf nach der Bestätigung nie eines zum Abbestellen werden.
        self.kinder_anlegen()
        andere = self.seite("pc")
        for zelle in ("anna|2026-12-07", "anna|2026-12-09"):
            andere.locator(f'[id="w-{zelle}"]').check()
        weiter = self.bestellung_haengt(self.seite("pc"))
        andere.evaluate("statusLaden().then(() => statusZeilenAktualisieren())")
        expect(andere.locator('[data-zeile="anna|2026-12-07"]')).to_have_attribute("data-status", "wird_bestellt")
        weiter.set()
        expect(andere.locator("#bestellung-laeuft")).to_be_hidden(timeout=15000)
        expect(andere.locator('[data-zeile="anna|2026-12-07"]')).to_have_attribute("data-status", "bestellt")
        self.assertEqual(andere.evaluate("[...zustand.auswahl]"), ["anna|2026-12-09"])

    def test_haekchen_kippt_nie_in_die_gegenaktion(self):
        # Review PR #64, Runde 2: Die Seite hat den Auftrag eines anderen Geräts gar nicht gesehen, oder dessen Ausgang war zuerst unklar.
        self.anbieter.bestellt.add(("ben", MONTAG))
        self.kinder_anlegen()
        abgleichen = "statusZeilenAktualisieren()"
        for unklar in (False, True):
            with self.subTest(unklar=unklar):
                self.anbieter.bestellt = {("ben", MONTAG)}
                abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG])
                seite = self.seite("pc")
                for zelle in ("anna|2026-12-07", "ben|2026-12-07", "anna|2026-12-09"):
                    seite.locator(f'[id="w-{zelle}"]').check()
                if unklar:
                    with self.dienst.auftrag_laufend("auftrag-anzeige-1", [("anna", MONTAG)]), \
                            self.dienst.auftrag_laufend("auftrag-anzeige-2", [("ben", MONTAG)], "abbestellen"):
                        seite.evaluate(abgleichen)
                        self.assertEqual(seite.evaluate("[...zustand.auswahl]"), ["anna|2026-12-09"])
                    echt = self.dienst.uebersicht

                    def ohne_stand(*angaben, **weitere):
                        daten = echt(*angaben, **weitere)
                        for kind in daten["kinder"]:
                            for tag in kind["tage"]:
                                if tag["datum"] == "2026-12-07":
                                    tag["status"] = "unbekannt"
                        return daten
                    with patch.object(self.dienst, "uebersicht", ohne_stand):
                        seite.evaluate(abgleichen)
                        expect(seite.locator('[data-zeile="anna|2026-12-07"]')).to_have_attribute("data-status", "unbekannt")
                        self.assertNotIn("ben|2026-12-07", seite.evaluate("[...zustand.auswahl]"))  # ein ungelesener Tag würde bestellt
                self.anbieter.bestellt = {("anna", MONTAG)}
                abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG])
                seite.evaluate(abgleichen)
                expect(seite.locator('[data-zeile="anna|2026-12-07"]')).to_have_attribute("data-status", "bestellt")
                expect(seite.locator('[data-zeile="ben|2026-12-07"]')).to_have_attribute("data-status", "nicht_bestellt")
                self.assertEqual(seite.evaluate("[...zustand.auswahl]"), ["anna|2026-12-09"])

    def test_ruhendes_haekchen_gilt_nicht_fuer_ein_neues_konto(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        for zelle in ("anna|2026-12-07", "ben|2026-12-07"):
            seite.locator(f'[id="w-{zelle}"]').check()
        seite.evaluate("location.hash = '#/automatik'")
        expect(seite.locator('[data-zeile]')).to_have_count(0)
        self.aendern({"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "anna-neu", "kennwort": "kennwort-neu"})
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG])
        with self.dienst.auftrag_laufend("auftrag-anzeige-1", [("anna", MONTAG), ("ben", MONTAG)]):
            seite.evaluate("location.hash = '#/woche'")
            expect(seite.locator('[data-zeile="anna|2026-12-07"]')).to_have_attribute("data-status", "wird_bestellt")
        seite.evaluate("statusZeilenAktualisieren()")
        expect(seite.locator('[data-zeile="anna|2026-12-07"]')).to_have_attribute("data-status", "nicht_bestellt")
        self.assertEqual(seite.evaluate("[...zustand.auswahl]"), ["ben|2026-12-07"])

    def test_nachgeladene_woche_holt_kein_haekchen_auf_einen_tag_in_arbeit(self):
        # Beobachtung aus dem Review von PR #64, Runde 3: Mit eingereihten Bestellungen lädt eine fertige Bestellung Wochen nach, in denen die nächste noch arbeitet.
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        with self.dienst.auftrag_laufend("auftrag-anzeige-1", [("anna", MONTAG)]):
            seite.evaluate("statusZeilenAktualisieren()")
            seite.evaluate("tageNachladen(['2026-12-07'])")
            self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
        seite.evaluate("tageNachladen(['2026-12-07'])")
        self.assertEqual(seite.evaluate("[...zustand.auswahl]"), ["anna|2026-12-07"])  # der Auftrag hat dort nichts erreicht

    def test_gescheitertes_abbrechen_bleibt_in_der_leiste_stehen(self):
        self.kinder_anlegen()
        seite = self.seite("handy")
        weiter = self.bestellung_haengt(seite)
        seite.evaluate("document.getElementById('fenster').close()")
        leiste = seite.locator("#bestellung-laeuft")
        seite.route("**/api/bestellen/abbrechen", lambda route: route.fulfill(status=500, body='{"fehler": "Abbrechen ging nicht."}', content_type="application/json"))
        leiste.get_by_role("button", name="Abbrechen").click()
        expect(leiste.get_by_role("alert")).to_have_text("Abbrechen ging nicht.")
        for _ in range(2):  # zwei weitere Abfragen des Dienstes
            with seite.expect_response(lambda r: r.url.endswith("/api/bestellungen")):
                pass
        expect(leiste.get_by_role("alert")).to_have_text("Abbrechen ging nicht.")
        expect(leiste).to_contain_text("1 von 4 bearbeitet")
        seite.unroute("**/api/bestellen/abbrechen")
        leiste.get_by_role("button", name="Abbrechen").click()
        expect(leiste.get_by_role("button", name="Wird abgebrochen …")).to_be_disabled()
        expect(leiste.locator(".lauf-fehler")).to_be_hidden()
        weiter.set()
        expect(leiste).to_be_hidden(timeout=15000)

    def erster_lauf_haengt(self):
        """Der erste Browserlauf hängt vor dem Klick (ohne Schreibsperre), damit weitere Bestellungen eingereiht werden können. Rückgabe: Freigabe."""
        weiter, begonnen, echt = threading.Event(), threading.Event(), self.dienst.buchen_fn or self.anbieter
        self.addCleanup(weiter.set)

        def buchen(*angaben, **weitere):
            if not begonnen.is_set():
                begonnen.set()
                weiter.wait(30)
            return echt(*angaben, **weitere)
        self.dienst.buchen_fn = buchen
        self.begonnen = begonnen
        return weiter

    def absenden(self, seite, *zellen):
        for zelle in zellen:
            seite.locator(f'[id="w-{zelle}"]').check()
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").wait_for()

    def test_weitere_bestellung_wird_eingereiht_und_startet_von_selbst(self):
        self.kinder_anlegen()
        weiter = self.erster_lauf_haengt()
        seite = self.seite("pc")
        self.absenden(seite, "anna|2026-12-07", "ben|2026-12-07")
        expect(seite.locator("#eingereiht")).to_be_hidden()  # noch läuft nichts
        seite.locator("#bestaetigen").click()
        self.assertTrue(self.begonnen.wait(15))
        expect(seite.locator("#eingereiht")).to_be_hidden()  # die erste wartet auf nichts
        seite.evaluate("document.getElementById('fenster').close()")
        leiste = seite.locator("#bestellung-laeuft .lauf")
        expect(leiste).to_have_count(1)
        self.absenden(seite, "anna|2026-12-08")
        expect(seite.locator("#eingereiht")).to_contain_text("Diese wird eingereiht und startet danach von selbst.")
        guthaben = {k["id"]: k["guthaben_cent"] for k in self.dienst.uebersicht(MONTAG)["kinder"]}["anna"]
        danach = f"{(guthaben - 2 * 380) / 100:.2f}".replace(".", ",")  # die laufende Bestellung von Anna zählt schon mit
        expect(seite.locator('[data-konto="anna"]')).to_contain_text("danach ca. " + danach)
        seite.locator("#bestaetigen").click()
        expect(seite.locator("#bestaetigen")).to_have_text("Eingereiht")
        expect(seite.locator("#eingereiht")).to_contain_text("Das Fenster kann geschlossen werden.")
        expect(leiste.nth(1)).to_contain_text("Bestellung wartet")
        expect(leiste.nth(1)).to_contain_text("1 Tag, startet danach")
        expect(leiste.nth(1).locator("progress")).to_be_hidden()
        seite.evaluate("document.getElementById('fenster').close()")
        expect(seite.locator('[data-zeile="anna|2026-12-08"]')).to_have_attribute("data-status", "wird_bestellt")
        weiter.set()
        expect(seite.locator("#bestellung-laeuft")).to_be_hidden(timeout=20000)
        for zelle in ("anna|2026-12-07", "ben|2026-12-07", "anna|2026-12-08"):
            expect(seite.locator(f'[data-zeile="{zelle}"]')).to_have_attribute("data-status", "bestellt")
        self.assertEqual([k for k, _, _ in self.anbieter.gesendet], ["anna", "ben", "anna"])

    def test_guthaben_der_vorschau_stimmt_auch_wenn_die_laufende_bestellung_endet(self):
        # Review PR #65, Runde 1: Danach zählte die fertige Bestellung gar nicht mehr, das Guthaben war aber noch das alte.
        self.kinder_anlegen()
        weiter = self.erster_lauf_haengt()
        seite = self.seite("pc")
        self.absenden(seite, "anna|2026-12-07")
        seite.locator("#bestaetigen").click()
        self.assertTrue(self.begonnen.wait(15))
        seite.evaluate("document.getElementById('fenster').close()")
        expect(seite.locator("#bestellung-laeuft .lauf")).to_have_count(1)
        self.absenden(seite, "anna|2026-12-08")
        konto = seite.locator('[data-konto="anna"]')
        expect(konto).to_contain_text("danach ca.")
        vorher = konto.locator("[data-betrag]").last.inner_text()
        weiter.set()
        expect(seite.locator("#bestellung-laeuft .lauf")).to_have_count(0, timeout=20000)
        haken = seite.get_by_role("checkbox", name="Anna Di., 08.12. · bestellen")
        haken.uncheck()
        expect(konto).to_have_count(0)
        haken.check()
        expect(konto.locator("[data-betrag]").last).to_have_text(vorher)

    def test_wartende_bestellung_laesst_sich_in_der_leiste_abbrechen(self):
        self.kinder_anlegen()
        weiter = self.erster_lauf_haengt()
        seite = self.seite("handy")
        for zelle in ("anna|2026-12-07", "ben|2026-12-08"):
            self.absenden(seite, zelle)
            seite.locator("#bestaetigen").click()
            self.assertTrue(self.begonnen.wait(15))
            seite.evaluate("document.getElementById('fenster').close()")
            seite.locator(f'[data-zeile="{zelle}"][data-status="wird_bestellt"]').wait_for(state="attached")
        zeilen = seite.locator("#bestellung-laeuft .lauf")
        expect(zeilen).to_have_count(2)
        self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth - innerWidth"), 0)
        expect(zeilen.nth(1)).to_contain_text("Ben · Di., 08.12.")  # Review PR #65, Runde 5: Wartende waren nicht zu unterscheiden
        seite.get_by_role("button", name="Abbrechen: Ben · Di., 08.12.").click()
        expect(zeilen).to_have_count(1)  # die wartende ist weg, die erste läuft weiter
        expect(zeilen).to_contain_text("Bestellung läuft")
        expect(seite.locator("#kurzmeldung")).to_contain_text("Eine Bestellung wurde abgebrochen.")
        expect(seite.locator('[id="w-ben|2026-12-08"]')).to_be_checked()  # nichts gesendet: die Auswahl bleibt
        weiter.set()
        expect(seite.locator("#bestellung-laeuft")).to_be_hidden(timeout=20000)
        self.assertEqual([k for k, _, _ in self.anbieter.gesendet], ["anna"])

    def test_nach_unklarer_bestellung_startet_die_wartende_erst_mit_fortsetzen(self):
        self.kinder_anlegen()
        self.anbieter.nach_senden_defekt = {("anna", MONTAG)}
        weiter = self.erster_lauf_haengt()
        seite = self.seite("handy")
        for zelle in ("anna|2026-12-07", "ben|2026-12-08"):
            self.absenden(seite, zelle)
            seite.locator("#bestaetigen").click()
            self.assertTrue(self.begonnen.wait(15))
            seite.evaluate("document.getElementById('fenster').close()")
            seite.locator(f'[data-zeile="{zelle}"][data-status="wird_bestellt"]').wait_for(state="attached")
        weiter.set()
        zeile = seite.locator("#bestellung-laeuft .lauf")
        expect(zeile.get_by_role("button", name="Fortsetzen")).to_be_visible(timeout=20000)
        expect(zeile).to_have_count(1)
        expect(zeile).to_contain_text("angehalten")
        self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth - innerWidth"), 0)
        self.assertEqual([k for k, _, _ in self.anbieter.gesendet], ["anna"])
        self.absenden(seite, "ben|2026-12-09")  # Review PR #65, Runde 1: Bei angehaltener Reihe verspricht das Fenster keinen Start
        expect(seite.locator("#eingereiht")).to_contain_text("startet aber nicht von selbst")
        seite.locator("#bestaetigen").click()
        expect(seite.locator("#bestaetigen")).to_have_text("Eingereiht")
        expect(seite.locator("#eingereiht")).to_contain_text("Eingereiht, startet aber nicht von selbst")
        seite.evaluate("document.getElementById('fenster').close()")
        self.absenden(seite, "ben|2026-12-10")
        seite.locator("#bestaetigen").click()
        expect(seite.locator("#bestaetigen")).to_have_text("Eingereiht")
        seite.evaluate("document.getElementById('fenster').close()")
        self.absenden(seite, "ben|2026-12-11")  # Review PR #65, Runde 4: Bei voller Reihe verspricht das Fenster kein Einreihen
        expect(seite.locator("#eingereiht")).to_contain_text("Eine weitere geht erst, wenn eine davon startet oder abgebrochen wird. Die Reihe ist angehalten.")
        expect(seite.locator("#eingereiht")).not_to_contain_text("wird eingereiht")
        seite.evaluate("document.getElementById('fenster').close()")
        klick = threading.Event()
        self.addCleanup(klick.set)
        self.anbieter.beim_klick = lambda kind, tag: klick.wait(20)
        zeile.get_by_role("button", name="Fortsetzen").first.press("Enter")
        expect(zeile.first.get_by_role("button", name="Abbrechen")).to_be_focused()  # Review PR #65, Runde 5: Der Fokus ging verloren
        klick.set()
        expect(seite.locator("#bestellung-laeuft")).to_be_hidden(timeout=20000)
        self.assertEqual([k for k, _, _ in self.anbieter.gesendet], ["anna", "ben", "ben", "ben"])

    def test_wartende_bestellung_mit_ungelesenen_tagen_sperrt_den_abruf_nicht(self):
        # Review PR #65, Runde 3: Bei angehaltener Reihe blieb „Abrufen“ ohne Erklärung gesperrt, bis jemand fortsetzte.
        seite = self.ungelesene_woche()
        weiter = self.erster_lauf_haengt()
        with self.dienst.auftrag_laufend("auto-2026-12-07", [("anna", MONTAG)]):  # darauf wartet die Bestellung zuerst
            seite.locator('[id="w-anna|2026-12-14"]').check()
            seite.locator("#aktion").click()
            seite.locator("#bestaetigen").click()
            expect(seite.locator("#bestellung-laeuft")).to_contain_text("Bestellung wartet")
            expect(seite.locator("#eingereiht")).to_contain_text("Startet von selbst")
            expect(seite.get_by_text("MensaMax wird je Woche gelesen")).to_be_hidden()  # Review PR #65, Runde 5: Beides stand untereinander
            seite.evaluate("document.getElementById('fenster').close()")
            expect(seite.locator("#abrufen")).to_be_enabled()
        self.assertTrue(self.begonnen.wait(15))  # jetzt liest sie selbst
        expect(seite.locator("#abrufen")).to_be_disabled()
        weiter.set()
        expect(seite.locator("#bestellung-laeuft")).to_be_hidden(timeout=20000)
        expect(seite.locator("#abrufen")).to_be_enabled()

    def test_fenster_einer_fertigen_bestellung_kuendigt_kein_einreihen_an(self):
        # Review PR #65, Runde 5: Bis zum Ergebnis stand dort „Diese wird eingereiht und startet danach von selbst.“
        seite = self.ungelesene_woche()
        weiter = self.erster_lauf_haengt()
        seite.locator('[id="w-anna|2026-12-14"]').check()
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").click()
        self.assertTrue(self.begonnen.wait(15))
        expect(seite.locator("#bestellung-laeuft .lauf")).to_have_count(1)
        for weg in ("**/api/status*", "**/api/bestellungen"):  # Das Ergebnis braucht noch den Status, die Leiste kennt das Ende noch nicht
            seite.route(weg, lambda route: None)
        weiter.set()
        seite.wait_for_function("() => zustand.leseAuftraege.size === 0 && zustand.bestellungen.laufend.length === 1")
        self.assertTrue(seite.locator("#eingereiht").is_hidden(), seite.locator("#eingereiht").text_content())
        seite.unroute_all()  # gibt die gehaltenen Anfragen frei
        expect(seite.locator("#bestellung-laeuft")).to_be_hidden(timeout=20000)

    def test_abgebrochene_kombination_mit_unklarem_tag_nennt_ihn_auch_auf_einer_anderen_seite(self):
        self.anbieter.bestellt.add(("anna", MONTAG))
        self.anbieter.nach_senden_defekt = {("anna", MONTAG)}
        self.kinder_anlegen()
        begonnen, weiter = threading.Event(), threading.Event()
        self.addCleanup(weiter.set)

        def beim_klick(kind, tag):
            begonnen.set()
            weiter.wait(20)
        self.anbieter.beim_klick = beim_klick
        seite = self.seite("pc")
        for zelle in ("anna|2026-12-07", "ben|2026-12-08"):
            seite.locator(f'[id="w-{zelle}"]').check()
        self.aktion_waehlen(seite, "beides")
        seite.locator("#aktion").click()
        seite.get_by_role("button", name=re.compile("^1 Essen bestellen und 1 abbestellen")).click()
        self.assertTrue(begonnen.wait(15))
        seite.close()
        andere = self.seite("pc")
        andere.locator("#bestellung-laeuft").get_by_role("button", name="Abbrechen").click()
        andere.wait_for_function("() => zustand.bestellungen.laufend[0]?.abbruch")
        weiter.set()
        andere.locator("#kurzmeldung").get_by_role("button", name="Ansehen").click(timeout=15000)
        expect(andere.locator("#ergebnis-stopp")).to_contain_text("bitte in MensaMax prüfen und nicht erneut bestellen")
        self.assertEqual(len(self.anbieter.gesendet), 1)

    def test_abbruch_mit_unklarem_tag_fordert_zur_pruefung_auf(self):
        # Review PR #38: Ein gesendeter Tag mit unklarem Ausgang gilt nie als „nicht gesendet“.
        self.kinder_anlegen()
        weiter, erster = threading.Event(), threading.Event()
        def beim_klick(kind, tag):
            if not self.anbieter.gesendet:
                erster.set()
                weiter.wait(15)
        self.anbieter.beim_klick = beim_klick
        self.anbieter.nach_senden_defekt = {("anna", MONTAG)}  # nach dem ersten Klick ist die Woche nicht lesbar: Ausgang unklar
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator('[id="w-ben|2026-12-08"]').check()
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").click()
        try:
            self.assertTrue(erster.wait(15))
            self.abbrechen_im_haengenden_klick(seite, weiter)
        finally:
            weiter.set()
        stopp = seite.locator("#ergebnis-stopp")
        stopp.wait_for(timeout=15000)
        expect(stopp).to_contain_text("Danach wurde nichts mehr gesendet.")
        expect(stopp).to_contain_text("Tage unter „Unklar“ wurden schon gesendet")
        expect(seite.locator("#fenster")).to_contain_text("Unklar")
        self.assertEqual(len(self.anbieter.gesendet), 1)

    def test_ausgang_nach_geschlossenem_app_fenster_erscheint_beim_naechsten_oeffnen(self):
        # Review PR #38: Das ganze App-Fenster wird geschlossen, bevor etwas gesendet ist; der Dienst hält den Ausgang vor.
        seite = self.ungelesene_woche()
        begonnen, weiter = threading.Event(), threading.Event()
        echt = abruf.playwright_pruefen
        def start_haelt():  # der Dienst hängt vor dem Start des Browsers
            begonnen.set()
            weiter.wait(10)
            return echt()
        seite.locator('[id="w-anna|2026-12-14"]').check()
        seite.locator("#aktion").click()
        with patch.object(abruf, "playwright_pruefen", start_haelt):
            seite.locator("#bestaetigen").click()
            self.assertTrue(begonnen.wait(10))
            kennung = next(iter(self.dienst._laufend))
            seite.close()  # App-Fenster zu: niemand empfängt die Antwort
            self.assertEqual(self.dienst.bestellung_abbrechen(kennung)[1], {"abgebrochen": True})  # etwa aus einem zweiten Fenster
            weiter.set()
            for _ in range(100):  # der Dienst arbeitet ohne Seite weiter; es gibt kein Ereignis im Browser, auf das gewartet werden kann
                if self.dienst.abschluesse():
                    break
                threading.Event().wait(0.1)
        self.assertEqual(self.anbieter.gesendet, [])
        neu = self.seite("pc", woche=None)
        hinweis = neu.locator("#kurzmeldung")
        expect(hinweis).to_contain_text("Eine Bestellung wurde nicht gesendet.")
        with neu.expect_response(lambda r: r.url.endswith("/api/abschluesse/quittieren")):
            hinweis.get_by_role("button", name="Ansehen").click()
        expect(neu.locator("#abschluss-text")).to_contain_text("Es wurde nichts gesendet.")
        self.assertEqual(self.dienst.abschluesse(), [])  # gezeigt: erscheint beim nächsten Öffnen nicht noch einmal

    def test_ausgang_wird_erst_nach_dem_zeigen_quittiert(self):
        # Review PR #38 (Runde 6): Die Antwort ist da, das Fenster lädt aber noch Status und Übersicht. Wird das App-Fenster jetzt
        # geschlossen, muss die Meldung beim nächsten Öffnen erscheinen.
        seite = self.ungelesene_woche()
        seite.locator('[id="w-anna|2026-12-14"]').check()
        seite.locator("#aktion").click()
        # Im Durchgang (PR #39) liest jede Woche erst beim Senden; eine Seitenpause nach der Vorschau lehnt ab: nichts gesendet, Meldung im Fenster
        self.dienst.speicher.seitencheck_setzen("Seite geändert: Aktion Bestellen fehlt.", JETZT)
        gehalten = []
        with seite.expect_response(lambda r: r.url.endswith("/api/bestellen")) as antwort:
            # Vor dem Klick sperren: Die Ablehnung kommt sofort, danach wäre der Abruf manchmal schon durch.
            seite.route("**/api/status*", lambda route: gehalten.append(route))  # die Abrufe nach der Antwort hängen
            seite.locator("#bestaetigen").click()
        self.assertEqual(antwort.value.status, 409)
        seite.wait_for_function("() => zustand.leseAuftraege.size === 0")
        self.assertEqual(len(self.dienst.abschluesse()), 1)
        seite.close()  # App-Fenster zu, bevor die Meldung gezeigt wurde
        self.assertEqual(len(self.dienst.abschluesse()), 1)
        neu = self.seite("pc", woche=None)
        expect(neu.locator("#kurzmeldung")).to_contain_text("Eine Bestellung wurde nicht gesendet.")
        self.assertEqual(self.anbieter.gesendet, [])

    def test_bestellung_abbrechen_bei_beides_sendet_das_bestellen_nie(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        weiter, erster = threading.Event(), threading.Event()
        def beim_klick(kind, tag):
            erster.set()
            weiter.wait(15)
        self.anbieter.beim_klick = beim_klick
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator('[id="w-ben|2026-12-07"]').check()
        self.aktion_waehlen(seite, "beides")
        seite.locator("#aktion").click()
        seite.get_by_role("button", name=re.compile(r"^1 Essen bestellen und 1 abbestellen")).click()
        try:
            self.assertTrue(erster.wait(15))
            self.abbrechen_im_haengenden_klick(seite, weiter)
        finally:
            weiter.set()
        seite.locator("#ergebnis-stopp").wait_for(timeout=15000)
        expect(seite.locator("#ergebnis-stopp")).to_have_text("Auf Wunsch abgebrochen: Das Bestellen wurde nicht gesendet.")
        self.assertEqual([a for _, _, a in self.anbieter.gesendet], ["abbestellen"])

    def test_abweichender_preis_wird_bestellt_und_im_ergebnis_genannt(self):
        # Entscheidung des Nutzers vom 21.12.2026: „Preisabweichungen etc. sind akzeptabel, weise nur danach darauf hin.“
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.get_by_role("radio", name="2 Wochen", exact=True).check()
        seite.locator('[id="w-anna|2026-12-14"]').wait_for()
        seite.locator('[id="w-anna|2026-12-08"]').check()
        seite.locator('[id="w-anna|2026-12-14"]').check()
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").wait_for()
        expect(seite.locator("#lesen-hinweis")).to_contain_text("1 Essen zuletzt gelesen zu 3,80 €.")
        expect(seite.locator("#lesen-hinweis")).to_contain_text("gilt für alle Tage der Preis, den MensaMax beim Klick zeigt, auch wenn er höher oder unbekannt ist")
        self.anbieter.preise[MONTAG + timedelta(days=1)] = 400  # nach der Vorschau ändert MensaMax den Preis des sicheren Tages
        seite.locator("#bestaetigen").click()
        seite.get_by_role("heading", name="Ergebnis").wait_for()
        self.assertEqual(sorted((k, d.isoformat()) for k, d, _ in self.anbieter.gesendet), [("anna", "2026-12-08"), ("anna", "2026-12-14")])
        expect(seite.locator("#preis-hinweis")).to_contain_text("Bei 1 Essen weicht der Preis von der Vorschau ab")
        expect(seite.locator("#fenster")).to_contain_text("Anna, Dienstag, 8. Dezember: Bestellt zu 4,00 € statt 3,80 € laut Vorschau.")
        expect(seite.locator("#fenster")).to_contain_text("Summe: 7,80 €")

    def test_ein_in_der_vorschau_ausgeschlossener_tag_wird_im_durchgang_nie_mitbestellt(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.get_by_role("radio", name="2 Wochen", exact=True).check()
        seite.locator('[id="w-anna|2026-12-14"]').wait_for()
        def vorschau_aendern(route):
            antwort = route.fetch()
            daten = antwort.json()
            for k in daten["kinder"]:  # die Vorschau nimmt den gelesenen Tag nicht auf (etwa wegen eines fehlenden Preises)
                for t in k["tage"]:
                    if t["datum"] == "2026-12-08":
                        t["art"] = "pruefen"
            route.fulfill(response=antwort, json=daten)
        seite.route("**/api/vorschau", vorschau_aendern)
        seite.locator('[id="w-anna|2026-12-08"]').check()
        seite.locator('[id="w-anna|2026-12-14"]').check()
        seite.locator("#aktion").click()
        with seite.expect_request(lambda r: r.url.endswith("/api/bestellen")) as anfrage:
            seite.locator("#bestaetigen").click()
        self.assertNotIn("tage", anfrage.value.post_data_json)  # nur bestätigte Tage gehen an den Dienst
        seite.get_by_role("heading", name="Ergebnis").wait_for()
        self.assertEqual([(k, d.isoformat()) for k, d, _ in self.anbieter.gesendet], [("anna", "2026-12-14")])

    def test_eigener_zeitraum_blendet_tage_ausserhalb_aus_und_blaettern_beendet_ihn(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.eigener_zeitraum(seite, "2026-12-09", "2026-12-15")
        self.assertEqual(seite.locator("#eigener-zeitraum").get_attribute("aria-pressed"), "true")
        expect(seite.locator("#eigener-zeitraum")).to_contain_text("09.12.–15.12.")
        expect(seite.locator(".wochenwahl-mitte")).to_contain_text("09.12. bis 15.12.")
        self.assertEqual(seite.locator('[data-zeile="anna|2026-12-07"]').count(), 0)  # Montag und Dienstag liegen vor dem Beginn
        self.assertEqual(seite.locator('[data-zeile="anna|2026-12-09"]').count(), 1)
        self.assertEqual(seite.locator('[data-zeile="anna|2026-12-15"]').count(), 1)
        self.assertEqual(seite.locator('[data-zeile="anna|2026-12-16"]').count(), 0)  # und nach dem Ende
        self.assertEqual(seite.locator('#zeitraum-wahl input[name="spanne"]:checked').count(), 0)  # keine Voreinstellung ist angehakt
        self.offene_waehlen(seite)
        seite.get_by_text("Gewählt 6").wait_for()  # Mi, Do, Fr je zwei Kinder; die Woche ab 14.12. ist nicht gelesen und wird nicht gewählt
        seite.get_by_role("button", name="2 Wochen weiter").click()  # Blättern geht um die Länge (2 Wochen) und verlässt den eigenen Zeitraum
        seite.wait_for_function("() => zustand.eigen === null && zustand.laedt !== true")
        self.assertEqual(seite.evaluate("zustand.spanne"), 2)

    def test_automatik_erlaubt_bis_zwoelf_wochen_im_voraus(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.get_by_role("link", name="Automatik").click()
        seite.locator("#auto-wochen").wait_for()
        self.assertEqual(seite.locator("#auto-wochen").get_attribute("max"), "12")
        expect(seite.get_by_text("Wochen im Voraus (1 bis 12)")).to_be_visible()
        seite.locator("#auto-wochen").fill("12")
        seite.locator("#auto-speichern").click()
        for _ in range(100):
            if self.dienst.automatik_als_json()["wochen_voraus"] == 12:
                break
            seite.wait_for_timeout(50)
        self.assertEqual(self.dienst.automatik_als_json()["wochen_voraus"], 12)

    def test_kalender_pfeiltaste_auf_gesperrten_tag_behaelt_den_fokus(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator("#eigener-zeitraum").click()
        seite.locator('[data-kal="2026-12-03"]').focus()  # heute (03.12.): davor ist alles gesperrt
        seite.keyboard.press("ArrowUp")  # 26.11. liegt im Vormonat und ist gesperrt
        expect(seite.locator('[data-kal="2026-12-03"]')).to_be_focused()
        seite.keyboard.press("ArrowLeft")
        expect(seite.locator('[data-kal="2026-12-03"]')).to_be_focused()
        seite.keyboard.press("ArrowRight")  # weitere Pfeiltasten wirken weiter
        expect(seite.locator('[data-kal="2026-12-04"]')).to_be_focused()

    def test_kalender_tage_haben_44_px_beruehrungsflaeche(self):
        self.kinder_anlegen()
        for breite in BREITEN:
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                filter_aufklappen(seite)
                seite.locator("#eigener-zeitraum").click()
                kleine = seite.evaluate("""() => [...document.querySelectorAll('#kalender [data-kal]:not(:disabled), #kalender .kal-leiste button, #kalender .f-fuss button')]
                    .map((e) => { const r = e.getBoundingClientRect(), touch = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--touch')); return e.classList.contains('knopf') ? [r.width, Math.max(r.height, touch)] : [r.width, r.height]; })
                    .filter(([w, h]) => w < 43.5 || h < 43.5).length""")  # Knöpfe vergrößern ihre Fläche über ::before
                self.assertEqual(kleine, 0)
                self.kein_seitwaerts_scrollen(seite)

    def test_kalender_passt_bei_320_px_ohne_seitliches_scrollen_und_mit_44_px_tagen(self):
        # Review PR #19: Das Monatsraster schob bei 320 px die letzte Spalte aus dem Dialog.
        self.kinder_anlegen()
        kontext = self.browser.new_context(viewport={"width": 320, "height": 640})
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.set_default_timeout(8000)
        seite.goto(self.app.startadresse())
        filter_aufklappen(seite)
        seite.locator("#eigener-zeitraum").click()
        seite.locator("#kalender [data-kal]").first.wait_for()
        mass = seite.evaluate("""() => { const d = document.querySelector('#kalender'), r = d.getBoundingClientRect();
            const tage = [...d.querySelectorAll('[data-kal]')].map((e) => e.getBoundingClientRect());
            return {client: d.clientWidth, scroll: d.scrollWidth, links: r.left, rechts: r.right, schmal: Math.min(...tage.map((x) => x.width)),
                    kleinste_hoehe: Math.min(...tage.map((x) => x.height)), links_tag: Math.min(...tage.map((x) => x.left)),
                    rechts_tag: Math.max(...tage.map((x) => x.right)), seite: document.documentElement.scrollWidth}; }""")
        self.assertLessEqual(mass["scroll"], mass["client"], mass)  # der Dialog scrollt nicht seitwärts
        self.assertLessEqual(mass["seite"], 320, mass)
        self.assertGreaterEqual(mass["links"], 0, mass)
        self.assertLessEqual(mass["rechts"], 320, mass)
        self.assertGreaterEqual(mass["links_tag"], mass["links"], mass)  # jede Spalte liegt sichtbar im Dialog, auch der Sonntag
        self.assertLessEqual(mass["rechts_tag"], mass["rechts"], mass)
        self.assertGreaterEqual(mass["schmal"], 43.5, mass)  # 44-px-Ziele bleiben erhalten
        self.assertGreaterEqual(mass["kleinste_hoehe"], 43.5, mass)

    def test_abruf_startet_nicht_wenn_nur_vergangene_wochen_sichtbar_sind(self):
        self.kinder_anlegen()
        seite = self.seite("pc", woche=None)
        anfragen = []
        seite.on("request", lambda a: anfragen.append(a.post_data) if a.url.endswith("/api/abruf") and a.method == "POST" else None)
        seite.get_by_role("button", name="Eine Woche zurück").click()
        seite.wait_for_function("() => zustand.laedt !== true && zustand.von === '2026-11-23'")
        seite.locator("#abrufen").click()
        expect(seite.locator("#abrufstand")).to_contain_text("außerhalb der abrufbaren Wochen")
        self.assertEqual(anfragen, [])  # das vierwöchige Datenfenster allein löst keinen Abruf aus

    def test_eigener_zeitraum_gilt_fuer_die_aktive_kinderwahl(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[data-kind-chip]').nth(1).uncheck()  # Ben ist unter „Bestellen für“ abgewählt
        self.eigener_zeitraum(seite, "2026-12-07", "2026-12-08")
        self.offene_waehlen(seite)
        seite.get_by_text("Gewählt 2").wait_for()  # nur Anna
        self.assertEqual(seite.evaluate("zustand.kinderAus.has('ben')"), True)  # Ben bleibt abgewählt
        self.assertEqual(sorted(seite.evaluate("[...zustand.auswahl]")), ["anna|2026-12-07", "anna|2026-12-08"])

    def test_tastaturfokus_bleibt_beim_zeitraumwechsel_in_der_zeitraumwahl(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('#zeitraum-wahl input[value="1"]').focus()
        seite.keyboard.press("ArrowRight")
        seite.locator("tr.wochenzeile").first.wait_for()
        self.assertEqual(seite.evaluate("zustand.spanne"), 2)
        expect(seite.locator('#zeitraum-wahl input[value="2"]')).to_be_focused()  # nach dem Neuaufbau am gewählten Chip
        seite.keyboard.press("ArrowRight")  # die nächste Pfeiltaste wirkt weiter
        expect(seite.locator('#zeitraum-wahl input[value="4"]')).to_be_focused()
        self.assertEqual(seite.evaluate("zustand.spanne"), 4)

    def test_wochenzeile_zaehlt_nur_mit_gueltigem_stand_und_folgt_dem_abruf(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.get_by_role("radio", name="2 Wochen", exact=True).check()
        zaehlung = seite.locator('[data-zaehlung="2026-12-07"]')
        expect(zaehlung).to_contain_text("10 offen")
        self.anbieter.bestellt = {("anna", MONTAG)}
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [mensamax.montag(date(2026, 11, 30)), MONTAG])
        seite.evaluate("statusZeilenAktualisieren()")
        expect(zaehlung).to_contain_text("9 offen · 1 bestellt")  # folgt dem neuen Stand
        seite.evaluate("zeilenUnbekannt()")
        expect(zaehlung).to_have_text("· Stand unbekannt")  # nie alte Zahlen ohne gültigen Stand
        self.assertNotIn("offen", zaehlung.text_content())

    def test_gemischter_grosser_zeitraum_behaelt_die_andere_aktion(self):
        self.kinder_anlegen()
        ausnahme = ("anna", MONTAG)
        alle = {(kind, MONTAG + timedelta(days=7 * w + t)) for kind in ("anna", "ben") for w in range(8) for t in range(5)}
        for aktion in ("bestellen", "abbestellen"):
            with self.subTest(aktion=aktion):
                self.anbieter.bestellt = {ausnahme} if aktion == "bestellen" else alle - {ausnahme}
                abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG + timedelta(days=7 * i) for i in range(8)])
                seite = self.seite("pc")
                seite.get_by_role("radio", name="8 Wochen", exact=True).check()
                expect(seite.locator("tr.wochenzeile")).to_have_count(8)
                self.aktion_waehlen(seite, "beides")
                seite.locator("#aktion").click()
                expect(seite.locator("#bestaetigen")).to_be_enabled()
                seite.get_by_role("checkbox", name=f"KW 50 · {aktion}").uncheck()
                seite.get_by_role("button", name="Abbrechen", exact=True).click()
                expect(seite.locator("#abwahl-frage")).to_contain_text("9 Tage wirklich abwählen?")
                seite.get_by_role("button", name="Abwahl übernehmen").click()
                erwartet = {f"{kind}|{tag}" for kind, tag in alle if tag >= MONTAG + timedelta(days=7)} | {"anna|2026-12-07"}
                self.assertEqual(set(seite.evaluate("[...zustand.auswahl]")), erwartet)
                self.assertEqual(seite.evaluate("zustand.aktionEff"), "beides")
                self.assertFalse(self.anbieter.gesendet)

    def test_mehr_als_200_tage_ueber_wochen_verkleinern(self):
        self.kinder_anlegen()
        for kind in ("caro", "dani"):
            self.dienst.kind_speichern({"kind": kind, "name": kind.title(), "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                        "benutzer": f"{kind}-test", "kennwort": f"kennwort-{kind}"})
        abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), JETZT, None, [MONTAG + timedelta(days=7 * i) for i in range(12)])
        seite = self.seite("pc")
        seite.get_by_role("radio", name="12 Wochen", exact=True).check()
        seite.locator("tr.wochenzeile").first.wait_for()
        seite.locator("#aktion").click()  # alle offenen ohne manuelle Häkchen
        expect(seite.locator("dialog[open] .v-abwahl")).to_have_count(240)
        expect(seite.locator("#bestaetigen")).to_have_count(0)
        seite.get_by_role("button", name="Schließen", exact=True).click()
        expect(seite.locator("dialog[open]")).to_have_count(0)
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
        self.offene_waehlen(seite)
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 240)
        seite.get_by_role("radio", name="1 Woche", exact=True).check()
        seite.locator("#aktion").click()
        expect(seite.locator("#fenster")).to_contain_text("höchstens 200 je Auftrag")
        expect(seite.locator(".v-abwahl")).to_have_count(240)
        for kw in (51, 52):
            seite.get_by_role("checkbox", name=f"KW {kw} · bestellen").uncheck()
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 240)
        seite.get_by_role("button", name="Schließen", exact=True).click()
        expect(seite.locator("#abwahl-frage")).to_contain_text("40 Tage wirklich abwählen?")
        seite.get_by_role("button", name="Abwahl übernehmen").click()
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 200)
        seite.locator("#aktion").click()
        expect(seite.locator("#bestaetigen")).to_contain_text("200 Essen bestellen")
        expect(seite.locator(".v-abwahl")).to_have_count(200)
        for kasten in seite.locator("dialog[open] .v-woche input").all()[1:]:  # alle Wochen bis auf die erste
            kasten.uncheck()
        seite.get_by_role("button", name="Abbrechen", exact=True).click()
        seite.get_by_role("button", name="Abwahl übernehmen").click()
        seite.locator("#aktion").click()
        expect(seite.locator("#bestaetigen")).to_contain_text("20 Essen bestellen")
        self.assertFalse(self.anbieter.gesendet)

    def test_zu_grosse_auswahl_nennt_bestelltes_menue_und_bekanntes_gericht(self):
        # Review PR #58, Runde 2: Das Fenster zum Verkleinern behauptete für jeden Tag das Standardmenü und „Gericht nicht bekannt“.
        self.menues_bestellen()
        for aktion, tage, hinweise in (("abbestellen", ("anna|2026-12-07", "ben|2026-12-07"), ["Ben Mo 7.: Allergikeressen · Seelachs"]),
                                       ("bestellen", ("anna|2026-12-09", "ben|2026-12-08"), ["Anna Mi 9.: Allergikeressen · Seelachs"])):
            with self.subTest(aktion=aktion):
                seite = self.seite("pc")
                seite.route("**/api/vorschau", lambda route: route.fulfill(status=400, content_type="application/json", body='{"fehler": "zu viele", "max_essen": 1}'))
                if aktion == "bestellen":
                    seite.locator('[data-menue-wahl="anna|2026-12-09"]').click()
                    self.menue_uebernehmen(seite, "Allergikeressen")
                for schluessel in tage:
                    seite.locator(f'[id="w-{schluessel}"]').check()
                seite.locator("#aktion").click()
                teil = seite.locator("#wochen-kuerzen")
                expect(teil.locator(".v-hinweise li")).to_have_text(hinweise)
                teil.locator(".block-kopf").click()
                expect(teil.locator(".einzelheiten")).to_contain_text("Nudeln")
                expect(teil.locator(".einzelheiten")).to_contain_text("Seelachs")
                expect(teil).not_to_contain_text("Gericht nicht bekannt")
        self.assertEqual(self.anbieter.gesendet, [])

    def test_mehr_als_200_tage_werden_mit_klarer_meldung_abgelehnt(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        anfragen = []
        seite.on("request", lambda r: anfragen.append(r.url) if "/api/vorschau" in r.url else None)
        seite.evaluate("""() => { for (let i = 0; i < 201; i += 1) { const k = "anna|" + isoPlus("2027-01-01", i); zustand.auswahl.add(k); zustand.preise[k] = {preis: 380, status: "nicht_bestellt"}; } auswahlAktualisieren(); }""")
        seite.locator("#aktion").click()
        expect(seite.locator("dialog[open]")).to_contain_text("höchstens 200 je Auftrag")
        self.assertEqual(anfragen, [])  # der Dienst wird gar nicht erst gefragt
        self.assertEqual(self.anbieter.gesendet, [])
        seite.get_by_role("button", name="Schließen", exact=True).click()
        self.auswahl_aufheben(seite)
        expect(seite.locator(".auswahl-stand")).not_to_contain_text("Gewählt")
        seite.evaluate("""() => { wochenTage = (status) => status !== "nicht_bestellt" ? [] : Array.from({length: 201}, (_, i) => {
            const schluessel = "anna|" + isoPlus("2027-01-01", i);
            zustand.preise[schluessel] = {preis: 380, status};
            return {kind: zustand.kinder[0], schluessel};
        }); }""")
        seite.locator("#aktion").click()  # ohne Auswahl: auch der automatische Weg wählt nichts über der Grenze
        expect(seite.locator("dialog[open] .v-abwahl")).to_have_count(201)
        expect(seite.locator("dialog[open]")).to_contain_text("höchstens 200 je Auftrag")
        self.assertEqual(seite.evaluate("zustand.auswahl.size"), 0)
        self.assertEqual(anfragen, [])

    def test_gruppenkaesten_haben_eine_beruehrungsflaeche_von_44_pixeln(self):
        self.kinder_anlegen()
        seite = self.seite("handy")
        filter_aufklappen(seite)
        seite.get_by_role("radio", name="2 Wochen", exact=True).check()
        seite.locator("tr.wochenzeile").first.wait_for()
        for name in ("Alle angezeigten Tage wählen", "Ben: alle Tage wählen", "KW 50: alle Tage wählen", "Mo., 07.12.: alle Kinder wählen"):
            with self.subTest(name=name):
                flaeche = seite.get_by_label(name).evaluate("""e => { const l = e.closest('label'); const r = l.getBoundingClientRect();
                    const v = getComputedStyle(l, '::before'); const z = (seite) => parseFloat(v[seite]);
                    return [r.width - z('left') - z('right'), r.height - z('top') - z('bottom')]; }""")
                self.assertGreaterEqual(min(flaeche), 44, flaeche)
        seite.get_by_label("KW 50: alle Tage wählen").locator("xpath=..").click(position={"x": -6, "y": -6})  # neben dem sichtbaren Kästchen
        self.assertGreater(seite.evaluate("zustand.auswahl.size"), 0)

    def test_beruehrungsflaechen_der_gruppenkaesten_ueberlappen_nicht(self):
        self.kinder_anlegen()
        for breite in ("handy", "pc"):
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                filter_aufklappen(seite)
                seite.get_by_role("radio", name="2 Wochen", exact=True).check()
                seite.locator("tr.wochenzeile").first.wait_for()
                labels = seite.locator("#wochenkarte label.gruppenwahl:not(.leer)")
                anzahl = labels.count()
                self.assertGreater(anzahl, 5)
                boxen = seite.evaluate("""() => [...document.querySelectorAll('#wochenkarte label.gruppenwahl:not(.leer)')].map((l) => {
                    const r = l.getBoundingClientRect(), a = window.scrollY;
                    return {name: l.querySelector('input').getAttribute('aria-label'), x0: r.left - 12, y0: r.top - 12 + a, x1: r.right + 12, y1: r.bottom + 12 + a}; })""")
                for i, a in enumerate(boxen):
                    for b in boxen[i + 1:]:
                        breit = min(a["x1"], b["x1"]) - max(a["x0"], b["x0"])
                        hoch = min(a["y1"], b["y1"]) - max(a["y0"], b["y0"])
                        self.assertFalse(breit > 0.5 and hoch > 0.5, f'{a["name"]} überlappt {b["name"]}')
                # Ein Tipp an jeder Ecke und Kante der 44-Pixel-Fläche löst genau dieses Kästchen aus, nie das der Nachbarzeile.
                for i in range(anzahl):
                    labels.nth(i).scroll_into_view_if_needed()
                    falsch = labels.nth(i).evaluate("""(l) => {
                        const r = l.getBoundingClientRect(), x0 = r.left - 11, x1 = r.right + 11, y0 = r.top - 11, y1 = r.bottom + 11, xm = (x0 + x1) / 2, ym = (y0 + y1) / 2;
                        return [[x0, y0], [x1, y0], [x0, y1], [x1, y1], [xm, y0], [xm, y1], [x0, ym], [x1, ym]].filter(([x, y]) => {
                            if (y < 0 || y > innerHeight) return false;  // außerhalb des Bildschirms nicht prüfbar
                            const e = document.elementFromPoint(x, y);
                            const fremd = e && e.closest('label.gruppenwahl') && e.closest('label.gruppenwahl') !== l;  // das Kästchen einer Nachbarzeile
                            return !!fremd || !!(e && e.closest('td.zelle')); }).length; }""")
                    self.assertEqual(falsch, 0, f"Kästchen {i} verliert Treffer an Nachbarn")

    def test_eigener_zeitraum_behaelt_abgewaehlte_wochentage(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[data-wochentag="mo"]').uncheck()
        self.eigener_zeitraum(seite, "2026-12-07", "2026-12-11")
        self.assertEqual(seite.locator('[data-wochentag="mo"]').is_checked(), False)  # der Montag bleibt ausgeblendet
        self.offene_waehlen(seite)
        seite.get_by_text("Gewählt 8").wait_for()  # vier Tage × zwei Kinder, der ausgeblendete Montag kommt nicht dazu

    def test_abbestellergebnis_behauptet_nie_weiterhin_bestellt_ohne_nachweis(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        self.aktion_waehlen(seite, "abbestellen")
        seite.locator("#aktion").click()
        self.anbieter.bestellt = set()  # inzwischen direkt in MensaMax abbestellt: der Dienst findet den Zielzustand vor
        seite.get_by_role("button", name="1 Essen abbestellen").click()
        seite.get_by_text("Ergebnis", exact=True).wait_for()
        self.assertEqual(seite.get_by_text("weiterhin bestellt").count(), 0)

    def test_abbestellen_nimmt_nur_bestellte_tage_der_auswahl_mit(self):
        self.anbieter.bestellt = {("anna", MONTAG)}  # Ben hat nichts bestellt
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator('[id="w-ben|2026-12-07"]').check()
        self.aktion_waehlen(seite, "abbestellen")
        seite.locator("#aktion").click()
        expect(seite.locator("#fenster")).not_to_contain_text("Ben")  # Ben ist nicht bestellt: nicht Teil des Abbestellens
        seite.get_by_role("button", name="1 Essen abbestellen").click()
        seite.get_by_text("Von MensaMax bestätigt").wait_for()
        self.assertEqual(self.anbieter.bestellt, set())
        self.assertEqual(self.anbieter.gesendet, [("anna", MONTAG, "abbestellen")])  # nur Anna, Ben wurde nicht angefasst

    def test_abbestellen_ist_waehrend_der_pause_gesperrt(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.kinder_anlegen()
        self.dienst.speicher.seitencheck_setzen("Seite geändert: Aktion Bestellen fehlt.", JETZT)
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        self.aktion_waehlen(seite, "abbestellen")
        seite.locator("#aktion").click()
        self.assertTrue(seite.get_by_role("button", name="1 Essen abbestellen").is_disabled())

    def test_fehler_beim_speichern_der_darstellung_wird_gezeigt_und_zurueckgesetzt(self):
        seite = self.seite("pc")
        seite.route("**/api/darstellung", lambda route: route.fulfill(status=500, body="{}", content_type="application/json"))
        seite.locator("#darstellung").select_option("dunkel")
        seite.get_by_text("Darstellung konnte nicht gespeichert werden").wait_for()
        self.assertEqual(seite.locator("#darstellung").input_value(), "system")
        self.assertIsNone(seite.evaluate("document.documentElement.dataset.theme"))
        seite.unroute_all(behavior="ignoreErrors")

    def test_im_zweiten_fenster_entferntes_kind_blockiert_die_vorschau_nicht(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator('[id="w-ben|2026-12-07"]').check()
        self.dienst.kind_entfernen("ben")  # in einem anderen Fenster
        seite.evaluate("statusZeilenAktualisieren().then((unveraendert) => unveraendert || neuLaden())")  # wie die regelmäßige Aktualisierung
        seite.locator('[data-zeile="ben|2026-12-07"]').wait_for(state="detached")
        self.assertEqual(seite.evaluate("[...zustand.auswahl]"), ["anna|2026-12-07"])
        seite.locator("#aktion").click()
        seite.get_by_role("button", name="1 Essen bestellen").wait_for()

    def test_laufzeiten_erscheinen_in_berliner_zeit_in_jeder_browserzeitzone(self):
        kontext = self.browser.new_context(viewport=BREITEN["pc"], timezone_id="America/New_York")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(self.app.startadresse())
        self.assertIn("06:30", seite.evaluate("zeit('2026-12-07T06:30+01:00')"))

    def test_jedes_fenster_hat_einen_knopf_zum_schliessen_und_gleiche_abstaende(self):
        # Rückmeldung des Nutzers vom 27.12.2026: großer Abstand unter dem Titel, kleiner über den Knöpfen, Kreuz neben „Abbrechen“ überflüssig.
        self.kinder_anlegen()
        masse = """(f) => { const r = (e) => e.getBoundingClientRect(), k = f.querySelector('.kopf'), innen = parseFloat(getComputedStyle(f).paddingRight) + f.clientLeft;
          const kreuz = f.querySelector('.kopf .schliessen'), fuss = f.querySelector('.f-fuss'), knoepfe = fuss ? [...fuss.querySelectorAll('button')].filter((b) => r(b).width) : [];
          return {titelUeberstand: Math.round(r(k).height - parseFloat(getComputedStyle(k).paddingTop) - r(f.querySelector('h2')).height), titelUnten: Math.round(r(k.nextElementSibling).top - r(k).bottom),
            kreuz: r(kreuz).width > 0, kreuzRechts: Math.round(r(f).right - innen - r(kreuz.querySelector('svg')).right),
            fussOben: fuss && fuss.previousElementSibling ? Math.round(r(fuss).top + parseFloat(getComputedStyle(fuss).paddingTop) - r(fuss.previousElementSibling).bottom) : null,
            schliesstSichtbar: [...f.querySelectorAll('[data-schliesst]')].every((b) => r(b).top >= r(f).top && r(b).bottom <= r(f).bottom),
            knoepfe: knoepfe.map((b) => b.textContent), fussRechts: knoepfe.length ? Math.round(r(fuss).right - r(knoepfe.at(-1)).right) : 0,
            quer: f.scrollWidth - f.clientWidth}; }"""
        for breite in ("handy", "pc"):
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                self.kinder_oeffnen(seite)
                seite.evaluate("fensterOeffnen('Test', Object.assign(document.createElement('p'), {textContent: 'Text'}))")
                m = seite.locator("#fenster").evaluate(masse)
                self.assertTrue(m["kreuz"])  # ohne eigenen Knopf schließt das Kreuz
                self.assertEqual((m["titelUeberstand"], m["quer"]), (0, 0))
                self.assertLessEqual(abs(m["kreuzRechts"]), 2)  # bündig mit dem Inhalt
                abstand = m["titelUnten"]
                self.assertLessEqual(abstand, 16)
                seite.get_by_role("button", name="Fenster schließen").click()
                seite.locator("#kind-neu").click()
                m = seite.locator("#fenster").evaluate(masse)
                self.assertFalse(m["kreuz"])  # „Abbrechen“ steht unten
                self.assertEqual((m["titelUeberstand"], m["titelUnten"], m["quer"], m["fussRechts"]), (0, abstand, 0, 0))
                self.assertEqual(m["knoepfe"][0], "Abbrechen")
                self.assertTrue(m["schliesstSichtbar"])  # auch im langen Fenster ohne Scrollen (Review PR #73)
                seite.locator("#fenster").evaluate("(f) => f.scrollTo(0, f.scrollHeight)")
                m = seite.locator("#fenster").evaluate(masse)
                self.assertTrue(m["schliesstSichtbar"])
                self.assertGreaterEqual(m["fussOben"], abstand)  # am Ende des Inhalts

    def test_fehlermeldung_im_langen_fenster_steht_sichtbar_ueber_der_knopfreihe(self):
        # Zweites Review von PR #73: „Speichern“ ist immer erreichbar, die Meldung stand aber hinter oder unter der festen Knopfreihe.
        sichtbar = """([auswahl, text]) => { const f = document.querySelector('#fenster'), m = f.querySelector(auswahl), r = m?.getBoundingClientRect();
          return !!m && !m.hidden && m.textContent.includes(text) && r.height > 0 && r.top >= f.querySelector('.kopf').parentElement.getBoundingClientRect().top
            && r.bottom <= f.querySelector('.f-fuss').getBoundingClientRect().top + 1; }"""
        for breite in ("handy", "pc"):
            for ende in (False, True):
                with self.subTest(breite=breite, ende=ende):
                    seite = self.seite(breite)
                    self.kinder_oeffnen(seite)
                    seite.locator("#kind-neu").click()
                    for feld, wert in (("name", "Mila"), ("projekt", "P1"), ("einrichtung", "E1"), ("benutzer", "b1")):
                        seite.locator(f'#fenster input[name="{feld}"]').fill(wert)
                    scrollen = "(f, ende) => f.scrollTo(0, ende ? f.scrollHeight : 0)"
                    seite.locator("#fenster").evaluate(scrollen, ende)
                    seite.get_by_role("button", name="Speichern").click()  # das Kennwort fehlt: Der Dienst lehnt ab
                    seite.wait_for_function(sichtbar, arg=["p.meldung.schlecht", "ennwort"])
                    seite.locator("#fenster").evaluate(scrollen, False)
                    seite.locator('#fenster input[type="file"]').set_input_files({"name": "x.png", "mimeType": "image/png", "buffer": b"kein Bild"})
                    seite.wait_for_function(sichtbar, arg=[".foto-meldung.fehler", ""])

    def test_mit_tab_liegt_auch_bei_grosser_schrift_kein_feld_hinter_der_knopfreihe(self):
        # Codex-Review von homebase PR #105: Bei großer Schrift ist die Knopfreihe höher als eine feste Reserve.
        lage = """() => { const f = document.querySelector('#fenster'), e = document.activeElement, fuss = f.querySelector('.f-fuss');
          if (fuss.contains(e)) return 'fuss';
          const r = (e.closest('label') && e.offsetHeight < 2 ? e.closest('label') : e).getBoundingClientRect(), w = f.getBoundingClientRect();
          return r.bottom <= fuss.getBoundingClientRect().top + 1 || r.top < w.top ? 'frei' : (e.name || e.textContent || e.type) + ' ' + Math.round(r.bottom - fuss.getBoundingClientRect().top); }"""
        kontext = self.browser.new_context(viewport={"width": 390, "height": 560})
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(self.app.startadresse())
        self.kinder_oeffnen(seite)
        seite.evaluate("document.documentElement.style.setProperty('font-size', '200%', 'important')")
        seite.locator("#kind-neu").click()
        seite.wait_for_function("() => document.querySelector('#fenster').getAnimations().length === 0")
        self.assertGreater(seite.locator("#fenster .f-fuss").bounding_box()["height"], 80)
        for _ in range(60):
            seite.keyboard.press("Tab")
            stand = seite.evaluate(lage)
            if stand == "fuss":
                break
            self.assertEqual(stand, "frei")
        self.assertEqual(stand, "fuss")

    def test_knopfreihe_laeuft_in_sehr_niedrigen_fenstern_mit(self):
        # Codex-Review von PR #73: Bei 320 × 200 (starker Zoom) verdeckte sie die Erklärung der Rückfrage an jeder Scrollposition.
        self.kinder_anlegen()
        seite = self.seite("handy")
        self.kinder_oeffnen(seite)
        lage = """(f) => { const r = (e) => e.getBoundingClientRect(), text = f.querySelector('p'), fuss = f.querySelector('.f-fuss'), frei = [];
          for (let y = 0; y <= f.scrollHeight; y += 10) { f.scrollTo(0, y); frei.push(r(text).top >= r(f).top && r(text).bottom <= Math.min(r(f).bottom, getComputedStyle(fuss).position === 'sticky' ? r(fuss).top + 1 : Infinity)); }
          f.scrollTo(0, 0); return {lesbar: frei.includes(true), haftet: getComputedStyle(fuss).position === 'sticky'}; }"""
        seite.evaluate("import('/bestellung/vorschau.js').then((m) => { const f = fensterOeffnen('Test'); m.abwahlFragen(f, 2, () => {}); })")
        frage = seite.locator("#abwahl-frage")
        frage.wait_for()
        self.assertEqual(frage.evaluate(lage), {"lesbar": True, "haftet": True})
        for groesse, haftet in (((320, 200), False), ((375, 760), True)):  # auch nach dem Drehen oder Zoomen bei offenem Fenster
            seite.set_viewport_size({"width": groesse[0], "height": groesse[1]})
            seite.wait_for_function("(h) => (getComputedStyle(document.querySelector('#abwahl-frage .f-fuss')).position === 'sticky') === h", arg=haftet)
            self.assertTrue(frage.evaluate(lage)["lesbar"])
        seite.keyboard.press("Escape")
        seite.keyboard.press("Escape")
        seite.locator("#kind-neu").click()
        kreuz = seite.locator("#fenster").get_by_role("button", name="Fenster schließen", include_hidden=True)
        expect(kreuz).to_be_hidden()
        seite.set_viewport_size({"width": 320, "height": 110})  # „Abbrechen“ läuft mit und ist nicht zu sehen: das Kreuz schließt
        expect(kreuz).to_be_visible()

    def test_kalender_und_vorschau_bleiben_bei_grosser_schrift_im_niedrigen_fenster_bedienbar(self):
        # Codex-Review von homebase PR #105: Der Fuß des Kalenders war höher als das Fenster und verdeckte an jeder Scrollposition alle Tage.
        self.kinder_anlegen()
        kontext = self.browser.new_context(viewport={"width": 390, "height": 760})
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.set_default_timeout(8000)
        seite.goto(self.app.startadresse())
        self.offene_waehlen(seite)
        erreichbar = """([auswahl, ziele]) => { const f = document.querySelector(auswahl), alle = [...f.querySelectorAll(ziele)], frei = new Set();
          const rollen = [f, f.querySelector('.v-liste')].filter(Boolean);
          for (let y = 0; y <= Math.max(...rollen.map((r) => r.scrollHeight)); y += 20) {
            rollen.forEach((r) => { r.scrollTop = y; });
            for (const e of alle) { const r = e.getBoundingClientRect(), oben = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); if (oben && (e.contains(oben) || oben.contains(e) && oben.localName === 'label')) frei.add(e); }
          }
          rollen.forEach((r) => { r.scrollTop = 0; }); return [frei.size, alle.length]; }"""
        def eng(auswahl, fuss):
            seite.evaluate("document.documentElement.style.setProperty('font-size', '200%', 'important')")
            seite.set_viewport_size({"width": 390, "height": 300})
            seite.wait_for_function("(a) => document.getAnimations().length === 0 && document.querySelector(a)", arg=f"{auswahl} {fuss}.mitlaufend")
        def weit(auswahl):  # mit genug Platz haftet der Fuß wieder, das Kreuz entfällt
            seite.evaluate("document.documentElement.style.removeProperty('font-size')")
            seite.set_viewport_size({"width": 390, "height": 760})
            expect(seite.locator(auswahl).get_by_role("button", name="Fenster schließen", include_hidden=True)).to_be_hidden()

        with self.subTest(fenster="Vorschau"):
            seite.locator("#aktion").click()
            seite.locator("#fenster .v-abwahl").first.wait_for()
            eng("#fenster", ".v-aktionen")
            frei, alle = seite.evaluate(erreichbar, ["#fenster", ".v-liste input:not([hidden])"])
            self.assertEqual((frei, alle > 0), (alle, True))
            expect(seite.locator("#fenster").get_by_role("button", name="Fenster schließen")).to_be_visible()
            for knopf in seite.locator("#fenster .v-aktionen button").all():
                knopf.click(trial=True)
            weit("#fenster")
            seite.locator("#fenster").get_by_role("button", name="Abbrechen").click()
        with self.subTest(fenster="Kalender"):
            filter_aufklappen(seite)
            seite.locator("#eigener-zeitraum").click()
            seite.locator("#kalender [data-kal]").first.wait_for()
            eng("#kalender", ".kal-unten")
            frei, alle = seite.evaluate(erreichbar, ["#kalender", "[data-kal]:not(:disabled)"])
            self.assertEqual((frei, alle > 20), (alle, True))
            expect(seite.locator("#kalender").get_by_role("button", name="Fenster schließen")).to_be_visible()
            weit("#kalender")
            eng("#kalender", ".kal-unten")
            for tag in ("2026-12-08", "2026-12-16"):
                seite.locator(f'[data-kal="{tag}"]').click()
            seite.locator("#kal-uebernehmen").click()
            expect(seite.locator("#kalender")).to_be_hidden()
            self.assertEqual(seite.evaluate("[zustand.eigen.von, zustand.eigen.bis]"), ["2026-12-08", "2026-12-16"])
        self.assertEqual(self.anbieter.gesendet, [])

    def test_kennwort_wird_bei_jedem_schliessen_des_fensters_geleert(self):
        seite = self.seite("pc")
        for schliessen in (lambda: seite.keyboard.press("Escape"), lambda: seite.mouse.click(5, 5),
                           lambda: seite.get_by_role("button", name="Abbrechen").click()):
            self.kinder_oeffnen(seite)
            seite.locator("#kind-neu").click()
            seite.locator('input[name="kennwort"]').fill("erfundenes-kennwort")
            schliessen()
            seite.wait_for_function("() => !document.querySelector('#fenster').open && document.querySelector('#fenster input[name=kennwort]').value === ''")

    def test_alte_antwort_ueberschreibt_nach_dem_neuladen_nichts(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        status = seite.locator('[data-zeile="anna|2026-12-07"] .status')
        self.assertEqual(status.text_content(), "Nicht bestellt")
        gehalten = []

        def halten(route):
            if not gehalten:
                gehalten.append((route, route.fetch()))
            else:
                route.continue_()

        seite.route("**/api/uebersicht*", halten)
        seite.evaluate("(() => { window.erste = statusZeilenAktualisieren(); })()")
        for _ in range(100):
            if gehalten:
                break
            seite.wait_for_timeout(50)
        self.assertTrue(gehalten)
        self.dienst.jetzt_fest = JETZT.replace(day=7, hour=12)
        seite.evaluate("neuLaden()")
        seite.locator(".zelle .status", has_text="Stand unbekannt").first.wait_for()
        route, antwort = gehalten[0]
        route.fulfill(response=antwort)
        seite.evaluate("window.erste")
        self.assertEqual(seite.locator('[data-zeile="anna|2026-12-07"] .status').text_content(), "Stand unbekannt")
        seite.unroute_all(behavior="ignoreErrors")

    def test_entfernen_loescht_kein_inzwischen_gewechseltes_konto(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.kinder_oeffnen(seite)
        seite.get_by_role("button", name="Entfernen").first.click()
        self.aendern({"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne",
                                    "benutzer": "anna-ersatz", "kennwort": "ersatz"})  # in einem zweiten Fenster gewechselt
        seite.get_by_role("dialog").get_by_role("button", name="Entfernen").click()
        seite.get_by_text("inzwischen geändert").wait_for()
        self.assertEqual([k["benutzer"] for k in self.dienst.kinder_json() if k["id"] == "anna"], ["anna-ersatz"])

    def test_entfernen_trifft_kein_mit_denselben_daten_neu_angelegtes_konto(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.kinder_oeffnen(seite)
        seite.get_by_role("button", name="Entfernen").first.click()
        konto = {"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "anna-test", "kennwort": "neu"}
        self.dienst.kind_entfernen("anna")  # in einem zweiten Fenster gelöscht und mit denselben Daten neu angelegt
        self.dienst.kind_speichern({**konto, "neu": True})
        seite.get_by_role("dialog").get_by_role("button", name="Entfernen").click()
        seite.get_by_text("inzwischen geändert").wait_for()
        self.assertIn("anna", [k["id"] for k in self.dienst.kinder_json()])

    def test_statusfehler_verwirft_ausstehende_uebersichtsantworten(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        status = seite.locator('[data-zeile="anna|2026-12-07"] .status')
        self.assertEqual(status.text_content(), "Nicht bestellt")
        gehalten = []

        def halten(route):
            if not gehalten:
                gehalten.append((route, route.fetch()))
            else:
                route.continue_()

        seite.route("**/api/uebersicht*", halten)
        seite.evaluate("(() => { window.erste = statusZeilenAktualisieren(); })()")
        for _ in range(100):
            if gehalten:
                break
            seite.wait_for_timeout(50)
        self.assertTrue(gehalten)
        seite.route("**/api/status", lambda route: route.fulfill(status=500, body="{}", content_type="application/json"))
        seite.evaluate("statusLaden().then((ok) => { if (!ok) zeilenUnbekannt(); })")
        seite.locator(".zelle .status", has_text="Stand unbekannt").first.wait_for()
        route, antwort = gehalten[0]
        route.fulfill(response=antwort)
        seite.evaluate("window.erste")
        self.assertEqual(status.text_content(), "Stand unbekannt")
        seite.unroute_all(behavior="ignoreErrors")

    def test_erstes_kind_erscheint_in_der_geoeffneten_leeren_essensansicht(self):
        seite = self.seite("pc")
        seite.get_by_role("link", name="Essen").click()
        seite.get_by_text("Noch kein Kind angelegt").wait_for()
        self.kinder_anlegen()  # in einem zweiten Fenster
        seite.evaluate("fensterOeffnen('Test')")  # das Schließen eines Fensters gleicht den Stand ab (wie der Takt)
        seite.get_by_role("button", name="Fenster schließen").click()
        self.zur_woche(seite)
        seite.locator('[data-zeile="anna|2026-12-07"]').wait_for()
        self.assertEqual(seite.get_by_text("Noch kein Kind angelegt").count(), 0)

    def test_automatik_speichern_ueberschreibt_keine_inzwischen_gewaehlte_ansicht(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.get_by_role("link", name="Automatik").click()
        seite.locator("#auto-preis").fill("4.50")
        gehalten = []
        seite.route("**/api/automatik", lambda route: gehalten.append((route, route.fetch())) if route.request.method == "PUT" else route.continue_())
        seite.get_by_role("button", name="Speichern").click()
        for _ in range(100):
            if gehalten:
                break
            seite.wait_for_timeout(50)
        self.kinder_oeffnen(seite)
        seite.get_by_role("heading", name="Kinder und MensaMax-Konten").wait_for()
        route, antwort = gehalten[0]
        route.fulfill(response=antwort)
        seite.wait_for_timeout(500)
        self.assertEqual(seite.locator("#auto-preis").count(), 0)
        self.assertEqual(seite.get_by_role("heading", name="Kinder und MensaMax-Konten").count(), 1)
        seite.unroute_all(behavior="ignoreErrors")

    def test_namensaenderung_im_alten_formular_aktiviert_keinen_abgewaehlten_tag(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.kinder_oeffnen(seite)
        seite.get_by_role("button", name="Ändern").first.click()  # Fenster A mit dem alten Stand
        anna = {k["id"]: k for k in self.dienst.kinder_json()}["anna"]
        self.aendern({"kind": "anna", "name": "Anna", "projekt": anna["projekt"], "einrichtung": anna["einrichtung"],
                                    "benutzer": anna["benutzer"], "wochentage": ["di", "mi", "do", "fr"]})  # Fenster B wählt Montag ab
        seite.locator('dialog [name="name"]').fill("Anna B.")
        seite.get_by_role("button", name="Speichern").click()
        seite.get_by_role("heading", name="Anna B.").wait_for()
        anna = {k["id"]: k for k in self.dienst.kinder_json()}["anna"]
        self.assertEqual((anna["name"], anna["wochentage"]), ("Anna B.", ["di", "mi", "do", "fr"]))

    def test_in_anderem_fenster_abgewaehlter_tag_verschwindet_aus_der_offenen_ansicht(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[data-zeile="anna|2026-12-07"]').wait_for()
        anna = {k["id"]: k for k in self.dienst.kinder_json()}["anna"]
        self.aendern({"kind": "anna", "name": "Anna", "projekt": anna["projekt"], "einrichtung": anna["einrichtung"],
                                    "benutzer": anna["benutzer"], "wochentage": ["di", "mi", "do", "fr"]})
        self.assertFalse(seite.evaluate("statusLaden().then(() => statusZeilenAktualisieren())"))
        seite.evaluate("neuLaden()")
        seite.locator('[data-zeile="anna|2026-12-07"]').wait_for(state="detached")

    def test_gleichzeitige_wochentagsaenderungen_zweier_fenster_bleiben_beide_erhalten(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        self.kinder_oeffnen(seite)
        seite.get_by_role("button", name="Ändern").first.click()  # Fenster A mit dem alten Stand
        anna = {k["id"]: k for k in self.dienst.kinder_json()}["anna"]
        self.dienst.kind_speichern({"kind": "anna", "name": "Anna", "projekt": anna["projekt"], "einrichtung": anna["einrichtung"],
                                    "benutzer": anna["benutzer"], "zuordnung": anna["zuordnung"], "wochentage": ["di", "mi", "do", "fr"]})  # B: Montag aus
        seite.locator('dialog [name="tag-di"]').uncheck()  # A: Dienstag aus
        seite.get_by_role("button", name="Speichern").click()
        seite.get_by_role("heading", name="Anna").first.wait_for()
        for _ in range(100):
            if {k["id"]: k["wochentage"] for k in self.dienst.kinder_json()}["anna"] == ["mi", "do", "fr"]:
                break
            seite.wait_for_timeout(50)
        self.assertEqual({k["id"]: k["wochentage"] for k in self.dienst.kinder_json()}["anna"], ["mi", "do", "fr"])

    def test_nicht_mehr_waehlbarer_tag_verlaesst_die_auswahl(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        anna = {k["id"]: k for k in self.dienst.kinder_json()}["anna"]
        self.dienst.kind_speichern({"kind": "anna", "name": "Anna", "projekt": anna["projekt"], "einrichtung": anna["einrichtung"],
                                    "benutzer": anna["benutzer"], "zuordnung": anna["zuordnung"], "wochentage": ["di", "mi", "do", "fr"]})
        self.assertFalse(seite.evaluate("statusLaden().then(() => statusZeilenAktualisieren())"))
        self.assertNotIn("anna|2026-12-07", seite.evaluate("[...zustand.auswahl]"))

    def test_spaetes_bestellergebnis_loescht_keine_neue_markierung(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator("#aktion").click()
        gehalten = []
        seite.route("**/api/bestellen", lambda route: gehalten.append((route, route.fetch())))
        seite.get_by_role("button", name="1 Essen bestellen").click()
        for _ in range(100):
            if gehalten:
                break
            seite.wait_for_timeout(50)
        self.assertTrue(gehalten)
        seite.get_by_role("button", name="Fenster schließen").click()
        seite.locator('[id="w-ben|2026-12-08"]').check()  # später hinzugekommen, nie Teil des Auftrags
        route, antwort = gehalten[0]
        route.fulfill(response=antwort)
        seite.locator(".kurzkarte").wait_for()
        self.assertEqual(seite.evaluate("[...zustand.auswahl]"), ["ben|2026-12-08"])
        seite.unroute_all(behavior="ignoreErrors")

    def test_ohne_kind_fuehrt_die_startseite_zur_einrichtung(self):
        seite = self.seite("handy")
        seite.get_by_role("heading", name="Kinder und MensaMax-Konten").wait_for()

    def test_automatik_aus_veraltetem_fenster_wird_abgelehnt_und_aktueller_stand_gezeigt(self):
        seite = self.seite("pc")
        seite.get_by_role("link", name="Automatik").click()
        seite.locator("#auto-speichern").wait_for()
        # anderes Fenster: Ein, dann wieder Aus (gleicher Inhalt wie vorher, aber neuer Zähler)
        self.dienst.automatik_speichern({"ein": True, "preis_max_cent": 450, "wochen_voraus": 2})
        self.dienst.automatik_speichern({"ein": False})
        seite.locator("#auto-wochen").fill("3")
        seite.locator("#auto-speichern").click()
        seite.get_by_text("in einem anderen Fenster geändert").wait_for()
        self.assertNotEqual(self.dienst.automatik_als_json()["wochen_voraus"], 3)  # nichts Veraltetes gespeichert
        self.assertEqual(seite.locator("#auto-wochen").input_value(), str(self.dienst.automatik_als_json()["wochen_voraus"]))  # Ansicht zeigt den aktuellen Stand

    def test_kind_mit_nur_samstag_laesst_sich_umbenennen(self):
        self.dienst.kind_speichern({"kind": "anna", "name": "Anna", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "anna-test",
                                    "kennwort": "kennwort-anna", "wochentage": ["sa"]})
        seite = self.seite("pc")
        self.kinder_oeffnen(seite)
        seite.get_by_role("button", name="Ändern").first.click()
        self.assertTrue(seite.locator('[name="tag-sa"]').is_checked())
        seite.get_by_label("Name des Kindes").fill("Anni")
        seite.get_by_role("button", name="Speichern").click()
        seite.locator("#fenster").wait_for(state="hidden")
        kind = {k["id"]: k for k in self.dienst.kinder_json()}["anna"]
        self.assertEqual((kind["name"], kind["wochentage"]), ("Anni", ["sa"]))

    def test_ergebnis_einer_bestellung_ist_ueber_meldungen_wieder_erreichbar(self):
        self.kinder_anlegen()
        speicher = self.dienst.speicher
        kennung = "auftrag-meldung-01"
        speicher.buchung_planen(kennung, "bestellen", [("anna", "2026-12-08", 300)], JETZT, speicher.mensamax_kennzeichen())
        speicher.buchung_setzen(kennung, "anna", "2026-12-08", "nicht_gebucht", "Kein Angebot an diesem Tag.", JETZT)
        speicher.bestellanfrage_ersetzen(kennung, {"simulation": False, "aktion": "bestellen", "gebucht": [], "unklar": [], "summe_cent": 0,
                                                   "nicht_gebucht": [{"kind": "anna", "datum": "2026-12-08", "grund": "Kein Angebot an diesem Tag."}],
                                                   "lauf_fertig": True}, JETZT)
        seite = self.seite("pc")
        seite.get_by_role("link", name="Meldungen").click()
        seite.locator("#auftraege").get_by_role("button", name="Ansehen").click()
        seite.get_by_role("heading", name="Ergebnis").wait_for()
        self.assertIn("Kein Angebot an diesem Tag.", seite.locator("#fenster").inner_text())

    def test_darstellung_ist_waehrend_des_speicherns_gesperrt(self):
        seite = self.seite("pc")
        gehalten = []
        seite.route("**/api/darstellung", lambda route: gehalten.append(route) if route.request.method == "PUT" else route.continue_())
        seite.locator("#darstellung").select_option("dunkel")
        while not gehalten:
            seite.wait_for_timeout(50)
        self.assertTrue(seite.locator("#darstellung").is_disabled())
        gehalten[0].continue_()
        expect(seite.locator("#darstellung")).to_be_enabled(timeout=5000)
        seite.unroute_all(behavior="ignoreErrors")

    def test_erststart_hinweis_erscheint_und_verschwindet_nach_verstanden(self):
        self.dienst.speicher.meta_json_speichern("erststart", {})
        seite = self.seite("handy")
        seite.get_by_role("heading", name="Bevor es losgeht").wait_for()
        self.assertIn("keine Verantwortung", seite.locator("#fenster").inner_text())
        self.kein_seitwaerts_scrollen(seite)
        seite.locator("#erststart-ok").click()
        seite.locator("#fenster").wait_for(state="hidden")
        self.assertTrue(self.dienst.erststart_gelesen())
        seite.reload()
        seite.locator("#kind-neu, #abrufen").first.wait_for()
        self.assertFalse(seite.locator("#fenster").is_visible())

    def test_schliessen_ohne_verstanden_zeigt_den_hinweis_beim_naechsten_start_wieder(self):
        self.dienst.speicher.meta_json_speichern("erststart", {})
        seite = self.seite("pc")
        seite.get_by_role("heading", name="Bevor es losgeht").wait_for()
        seite.get_by_role("button", name="Fenster schließen").click()
        self.assertFalse(self.dienst.erststart_gelesen())

    def test_update_hinweis_zeigt_nur_den_link_zur_download_seite(self):
        adresse = "https://github.com/blorbeer-cmd/LunchLoop/releases/tag/v9.0.0"
        self.dienst.speicher.meta_json_speichern("update", {"geprueft": "2026-12-14T07:00:00", "version": "9.0.0", "adresse": adresse})
        seite = self.seite("pc")
        link = seite.get_by_role("link", name="Changelog und Download")
        link.wait_for()
        self.assertEqual(link.get_attribute("href"), adresse)
        self.assertIn("9.0.0", seite.locator("#update-hinweis").inner_text())

    def test_update_link_behaelt_den_tastaturfokus_bei_der_statusabfrage(self):
        adresse = "https://github.com/blorbeer-cmd/LunchLoop/releases/tag/v9.0.0"
        self.dienst.speicher.meta_json_speichern("update", {"geprueft": "2026-12-14T07:00:00", "version": "9.0.0", "adresse": adresse})
        seite = self.seite("pc")
        link = seite.get_by_role("link", name="Changelog und Download")
        link.focus()
        with seite.expect_response(lambda a: "/api/status" in a.url):
            seite.evaluate("statusLaden()")  # wie die regelmäßige Abfrage alle 30 Sekunden
        self.assertTrue(link.evaluate("el => el === document.activeElement"))


if __name__ == "__main__":
    unittest.main()
