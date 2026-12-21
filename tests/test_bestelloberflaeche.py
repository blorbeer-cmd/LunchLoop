# Neu für Arbeitspaket 4: Regeln des gemeinsamen Ordners static/bestellung/, abschaltbare Menüwahl und Planhinweis. Erfundene Daten.
"""Gemeinsame Bestelloberfläche: Grenzen des Ordners, Betrieb ohne Menüwahl (homebase) und Planhinweise der App."""

import json
import re
import unittest
from pathlib import Path

from lunchloop import mensamax

from . import test_oberflaeche as rahmen
from .kern.hilfen import expect, sync_playwright
from .kern.test_buchen import DIENSTAG, MONTAG

STATISCH = Path(__file__).resolve().parent.parent / "lunchloop" / "static"
ORDNER = STATISCH / "bestellung"


def ohne_kommentare(text: str) -> str:
    return re.sub(r"(^|\s)//[^\n]*", r"\1", re.sub(r"/\*.*?\*/", "", text, flags=re.S))


class Ordnergrenzen(unittest.TestCase):
    """Was homebase als byte-gleiche Kopie übernehmen soll, darf nichts von LunchLoop voraussetzen (README.md im Ordner)."""

    def test_module_importieren_nur_aus_dem_eigenen_ordner(self):
        module = sorted(ORDNER.glob("*.js"))
        self.assertGreater(len(module), 10)
        for datei in module:
            text = ohne_kommentare(datei.read_text(encoding="utf-8"))
            quellen = re.findall(r"""(?:\bfrom|\bimport)\s*\(?\s*["']([^"']+)["']""", text)
            for quelle in quellen:
                with self.subTest(datei=datei.name, quelle=quelle):
                    self.assertRegex(quelle, r"^\./[a-z]+\.js$")
                    self.assertTrue((ORDNER / quelle[2:]).is_file())

    def test_keine_texte_und_wege_von_lunchloop(self):
        for datei in sorted(ORDNER.glob("*.js")):
            text = ohne_kommentare(datei.read_text(encoding="utf-8"))
            for wort in ("LunchLoop", "homebase", "Kita-Tag", "Frist der Kita", "„Meldungen“", "„Kinder“", "#/", "fetch("):
                with self.subTest(datei=datei.name, wort=wort):
                    self.assertNotIn(wort, text)

    def test_gestaltung_gilt_nur_im_bestellbereich_und_nutzt_die_farben_der_app(self):
        text = re.sub(r"/\*.*?\*/", "", (ORDNER / "bestellung.css").read_text(encoding="utf-8"), flags=re.S).strip()
        self.assertTrue(text.startswith(":where(.bestellung) {"))
        tiefe = 0
        for stelle, zeichen in enumerate(text):
            tiefe += {"{": 1, "}": -1}.get(zeichen, 0)
            if zeichen == "}" and tiefe == 0:
                self.assertEqual(text[stelle + 1:].strip(), "", "Regel außerhalb des Bestellbereichs")
        self.assertEqual(tiefe, 0)
        self.assertNotIn(":root", text)
        self.assertEqual(re.findall(r"^\s*--[\w-]+\s*:", text, flags=re.M), [])  # keine eigenen Gestaltungswerte
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,8}\b(?=[^{}]*[;}])|light-dark\(|\bhsl\(", text), [])
        self.assertEqual(set(re.findall(r"rgb\([^)]*\)", text)), {"rgb(0 0 0 / 0.18)"})  # neutraler Schatten des Aktionsmenüs
        liste = (ORDNER / "README.md").read_text(encoding="utf-8")
        genannt = set(re.findall(r"--[a-z][\w-]*", liste)) | {f"--space-{n}" for n in range(1, 6)}
        app = (STATISCH / "app.css").read_text(encoding="utf-8")
        for variable in sorted(set(re.findall(r"var\((--[\w-]+)", text))):
            with self.subTest(variable=variable):
                self.assertIn(variable, genannt)  # die Liste für homebase bleibt vollständig
                self.assertRegex(app, re.escape(variable) + r"\s*:")


@unittest.skipIf(sync_playwright is None, "Playwright fehlt")
class Bestellansicht(unittest.TestCase):
    """Rahmen wie in test_oberflaeche (gleicher Simulator, gleiche Kinder). app_js: Ersetzungen (alt, neu) in app.js, also Angaben einer anderen App."""

    setUpClass = classmethod(rahmen.Oberflaeche.setUpClass.__func__)
    tearDownClass = classmethod(rahmen.Oberflaeche.tearDownClass.__func__)
    kinder_anlegen = rahmen.Oberflaeche.kinder_anlegen
    zur_woche = rahmen.Oberflaeche.zur_woche

    def setUp(self):
        rahmen.Oberflaeche.setUp(self)
        self.fehler = []
        self.addCleanup(lambda: self.assertEqual(self.fehler, []))  # kein Skriptfehler auf der Seite

    def seite(self, breite, app_js=(), vorbereiten=None):
        kontext = self.browser.new_context(viewport=rahmen.BREITEN[breite])
        self.addCleanup(kontext.close)

        def andere_app(route):
            antwort = route.fetch()
            text = antwort.text()
            for alt, neu in app_js:
                self.assertEqual(text.count(alt), 1, alt)
                text = text.replace(alt, neu)
            route.fulfill(response=antwort, body=text)
        if app_js:
            kontext.route("**/app.js", andere_app)
        if vorbereiten:
            vorbereiten(kontext)
        seite = kontext.new_page()
        seite.on("pageerror", lambda fehler: self.fehler.append(str(fehler)))
        seite.set_default_timeout(8000)
        seite.goto(self.app.startadresse())
        self.zur_woche(seite)
        return seite


class OhneMenuewahl(Bestellansicht):
    """Schalter menuewahl: false wie später in homebase; der Dienst lehnt ein Menü je Tag dann ebenfalls ab (MENUEWAHL = False)."""

    ANGABEN = (("menuewahl: true", "menuewahl: false"),)

    def setUp(self):
        super().setUp()
        self.dienst.MENUEWAHL = False
        self.anbieter.zeilen = {"Vegetarische Alternative": ("Gemüsebratling", 360), "Allergikeressen": ("Seelachs", 420)}

    def test_bestellt_das_standardmenue_und_zeigt_ein_anderes_nur_an(self):
        self.anbieter.bestellt.add(("anna", DIENSTAG))
        self.anbieter.bestellt_menue[("anna", DIENSTAG)] = "Allergikeressen"
        self.kinder_anlegen()
        for breite in rahmen.BREITEN:
            with self.subTest(breite=breite):
                seite = self.seite(breite, self.ANGABEN)
                expect(seite.locator('[data-zeile="anna|2026-12-07"]')).to_be_visible()
                expect(seite.locator("[data-menue-wahl]")).to_have_count(0)
                expect(seite.locator('[data-zeile="anna|2026-12-08"]')).to_contain_text("Menü: Allergikeressen")
                expect(seite.locator('[data-quadrat="anna|2026-12-08"]')).to_have_text("Al")
        gesendet = []
        seite.on("request", lambda anfrage: gesendet.append(anfrage.post_data) if anfrage.method == "POST" else None)
        for kind in ("anna", "ben"):
            seite.locator(f'[id="w-{kind}|2026-12-07"]').check()
        seite.locator("#aktion").click()
        expect(seite.locator("#bestaetigen")).to_contain_text("2 Essen bestellen")
        seite.locator("#bestaetigen").click()
        seite.get_by_text("Von MensaMax bestätigt").wait_for()
        self.assertEqual(self.anbieter.menue_gesendet, {("anna", MONTAG): mensamax.MENUE, ("ben", MONTAG): mensamax.MENUE})
        bestellung = [json.loads(p) for p in gesendet if p and "bestaetigt" in p]
        self.assertEqual(len(bestellung), 1)
        self.assertEqual([t for t in bestellung[0]["tage"] + bestellung[0]["bestaetigt"]["tage"] if "menue" in t], [])

    def test_ohne_standardmenue_bleibt_ein_tag_kein_angebot(self):
        self.anbieter.ohne_standard = {DIENSTAG}
        self.kinder_anlegen()
        seite = self.seite("pc", self.ANGABEN)
        for kind in ("anna", "ben"):
            zelle = seite.locator(f'[data-zeile="{kind}|2026-12-08"]')
            expect(zelle).to_contain_text("Kein Angebot")
            expect(zelle.locator("input")).to_have_count(0)
            expect(zelle.locator("[data-menue-wahl]")).to_have_count(0)


class AngabenDerApp(Bestellansicht):
    def test_eigene_woerter_und_unvollstaendige_angaben(self):
        self.kinder_anlegen()
        seite = self.seite("pc", (('tag: "Kita-Tag"', 'tag: "Betreuungstag"'), ('name: "LunchLoop"', 'name: "Beispielapp"')))
        expect(seite.locator('[data-quadrat="anna|2026-12-07"]')).to_be_visible()
        self.assertNotIn("Kita-Tag", seite.locator("#inhalt").inner_html())
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator("#aktion").click()
        expect(seite.locator("#bestaetigen")).to_have_attribute("title", "Beispielapp sendet nur die angehakten Aktionen und prüft das Ergebnis bei MensaMax.")
        self.assertNotIn("LunchLoop", seite.locator("dialog[open]").inner_html())
        fehler = seite.evaluate("""async () => {
            const {einrichten} = await import("/bestellung/index.js");
            try { einrichten({name: "Beispielapp", farbe: "rot"}); return ""; } catch (e) { return e.message; }
        }""")
        self.assertIn("fehlende Angaben [tag, ", fehler)
        self.assertIn("unbekannte Angaben [farbe]", fehler)


class Planhinweis(Bestellansicht):
    """Feld planhinweis je Tag: Der Dienst einer App liefert ihn mit der Übersicht (LunchLoop nicht, deshalb hier in die Antwort eingesetzt)."""

    def setUp(self):
        super().setUp()
        self.hinweise = {}

    def einsetzen(self, kontext):
        def uebersicht(route):
            antwort = route.fetch()
            daten = antwort.json()
            for kind in daten.get("kinder", []):
                for tag in kind["tage"]:
                    text = self.hinweise.get(f'{kind["id"]}|{tag["datum"]}')
                    if text:
                        tag["planhinweis"] = text
            route.fulfill(response=antwort, json=daten)
        kontext.route("**/api/uebersicht*", uebersicht)

    def test_hinweis_steht_als_text_beim_kind_und_aendert_nichts_am_bestellen(self):
        self.kinder_anlegen()
        self.hinweise = {"anna|2026-12-07": "Betreuungszeit geändert <b>prüfen</b>"}
        for breite in rahmen.BREITEN:
            with self.subTest(breite=breite):
                seite = self.seite(breite, vorbereiten=self.einsetzen)
                hinweis = seite.locator('[data-planhinweis="anna|2026-12-07"]')
                expect(hinweis).to_have_text("Betreuungszeit geändert <b>prüfen</b>")  # Text, nie HTML
                expect(hinweis).to_be_visible()
                expect(seite.locator("[data-planhinweis]")).to_have_count(1)  # nicht beim anderen Kind
                self.assertTrue(seite.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
        # Ein geänderter oder entfallener Hinweis erscheint beim nächsten Abgleich, die Auswahl bleibt.
        seite.locator('[id="w-anna|2026-12-07"]').check()
        self.hinweise = {"ben|2026-12-07": "Abholung klären"}
        seite.evaluate("async () => { if (!await statusZeilenAktualisieren()) await neuLaden(); }")
        expect(seite.locator("[data-planhinweis]")).to_have_text(["Abholung klären"])
        expect(seite.locator('[id="w-anna|2026-12-07"]')).to_be_checked()
        self.assertTrue(seite.evaluate("statusZeilenAktualisieren()"))  # unverändert: kein weiterer Neuaufbau
        seite.locator("#aktion").click()
        expect(seite.locator("#bestaetigen")).to_contain_text("1 Essen bestellen")
        self.assertEqual(self.anbieter.gesendet, [])

    def test_hinweis_in_einer_leeren_zelle_folgt_dem_abgleich(self):
        self.kinder_anlegen()
        zuordnung = next(k["zuordnung"] for k in self.dienst.kinder_json() if k["id"] == "ben")
        self.dienst.kind_speichern({"kind": "ben", "name": "Ben", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "ben-test",
                                    "zuordnung": zuordnung, "wochentage_aus": ["mo"]})
        self.hinweise = {"ben|2026-12-07": "Abholung klären"}
        seite = self.seite("pc", vorbereiten=self.einsetzen)
        hinweise = seite.locator("[data-planhinweis]")
        expect(seite.locator('[data-zeile="anna|2026-12-07"]')).to_be_visible()
        expect(seite.locator('[data-zeile="ben|2026-12-07"]')).to_have_count(0)  # montags nur Anna: bei Ben eine leere Zelle
        expect(hinweise).to_have_text(["Abholung klären"])
        self.assertTrue(seite.evaluate("statusZeilenAktualisieren()"))
        for neu in ("Oma holt ab", None, "Abholung klären"):  # geändert, entfernt, neu
            with self.subTest(neu=neu):
                self.hinweise = {"ben|2026-12-07": neu} if neu else {}
                seite.evaluate("async () => { if (!await statusZeilenAktualisieren()) await neuLaden(); }")
                expect(hinweise).to_have_text([neu] if neu else [])
        self.hinweise["ben|2026-12-12"] = "Samstag"  # Tag ohne Zeile in der Tafel: kein Hinweis und kein ständiger Neuaufbau
        self.assertTrue(seite.evaluate("statusZeilenAktualisieren()"))


if __name__ == "__main__":
    unittest.main()
