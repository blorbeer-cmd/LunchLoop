# Neu für Arbeitspaket 4: Regeln des gemeinsamen Ordners static/bestellung/, abschaltbare Menüwahl und Planhinweis. Erfundene Daten.
"""Gemeinsame Bestelloberfläche: Grenzen des Ordners, Betrieb ohne Menüwahl (homebase) und Planhinweise der App."""

import json
import re
import time
import unittest
from datetime import date, timedelta
from pathlib import Path

from lunchloop.bestellkern import mensamax

from . import test_oberflaeche as rahmen
from .kern.hilfen import expect, sync_playwright
from .kern.test_buchen import DIENSTAG, MONTAG

STATISCH = Path(__file__).resolve().parent.parent / "lunchloop" / "static"
ORDNER = STATISCH / "bestellung"


def ohne_kommentare(text: str) -> str:
    return re.sub(r"(^|\s)//[^\n]*", r"\1", re.sub(r"/\*.*?\*/", "", text, flags=re.S))


def tage_spaeter(iso: str, tage: int) -> str:
    return (date.fromisoformat(iso) + timedelta(days=tage)).isoformat()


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
        tiefe, ende = 0, None
        for stelle, zeichen in enumerate(text):
            tiefe += {"{": 1, "}": -1}.get(zeichen, 0)
            if zeichen == "}" and tiefe == 0 and ende is None:
                ende = stelle + 1
        self.assertEqual(tiefe, 0)
        # Außerhalb stehen nur der Fortschrittskreis mit seiner Karte (Kern 1.21.0) und der Platz der kurzen Meldung (Kern 1.23.0): Sie gelten in jedem Bereich der App.
        aussen = re.sub(r"@media [^{]*\{((?:[^{}]*\{[^{}]*\})*)\s*\}", r"\1", text[ende:])
        for auswahl in re.findall(r"([^{}]+)\{", aussen):
            for teil in re.split(r",(?![^(]*\))", auswahl):
                with self.subTest(auswahl=teil.strip()):
                    self.assertRegex(teil.strip(), r"^(#laufkreis\b|#laufkarte\b|#kurzmeldung$|\.laufkreis\b|\.mit-laufkreis body$)")
        self.assertNotIn(":root", text)
        # Einzige eigene Farben: die wählbaren der Kinder (Kern 1.7.0). Gespeichert wird ihr Name, deshalb sehen sie in beiden Apps gleich aus.
        text, farben = re.subn(r"\.farbe-\w+ \{ --kind: #[0-9a-f]{6}; \}|(?<=\{ background: var\(--kind\); )color: #fff;", "", text)
        self.assertEqual(farben, 9)
        text = text.replace("var(--kind)", "")
        self.assertEqual(re.findall(r"^\s*--[\w-]+\s*:", text, flags=re.M), [])  # keine eigenen Gestaltungswerte
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,8}\b(?=[^{}]*[;}])|light-dark\(|\bhsl\(", text), [])
        self.assertEqual(set(re.findall(r"rgb\([^)]*\)", text)), {"rgb(0 0 0 / 0.18)"})  # neutraler Schatten des Aktionsmenüs und des Kreises
        liste = (ORDNER / "README.md").read_text(encoding="utf-8")
        genannt = set(re.findall(r"--[a-z][\w-]*", liste)) | {f"--space-{n}" for n in range(1, 6)}
        app = (STATISCH / "app.css").read_text(encoding="utf-8")
        # Die Höhen der schwebenden Kästen misst die Oberfläche selbst (heute.js); alles andere liefert die App.
        gemessen = set(re.findall(r'\["(--[\w-]+)", "\.', (ORDNER / "heute.js").read_text(encoding="utf-8")))
        self.assertEqual(gemessen, {"--leiste-hoehe", "--zeile-hoehe"})
        gemessen |= {"--unten", "--anteil"}  # laufkreis.js
        for variable in sorted(set(re.findall(r"var\((--[\w-]+)", text)) - gemessen):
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


def hinweise_einsetzen(route, hinweise):
    antwort = route.fetch()
    daten = antwort.json()
    for kind in daten.get("kinder", []):
        for tag in kind["tage"]:
            text = hinweise.get(f'{kind["id"]}|{tag["datum"]}')
            if text:
                tag["planhinweis"] = text
    route.fulfill(response=antwort, json=daten)


class NurWochenliste(Bestellansicht):
    """Ohne Detailtafel (detailtafel: false, für homebase): Zeitraum und Filter wie in der Tafel, darunter nur die Liste seiner Wochen zum Aufklappen."""

    ANGABEN = (("menuewahl: true, detailtafel: true", "menuewahl: false, detailtafel: false"),)

    def zur_woche(self, seite, *_):  # bei der Vorgabe von vier Wochen bleiben
        seite.locator(".wochenliste").wait_for()

    def liste(self, breite="handy", aendern=None):
        def antworten(route):
            antwort = route.fetch()
            daten = antwort.json()
            aendern({k["id"]: {t["datum"]: t for t in k["tage"]} for k in daten["kinder"]})
            route.fulfill(response=antwort, json=daten)
        return self.seite(breite, self.ANGABEN, (lambda k: k.route("**/api/uebersicht*", antworten)) if aendern else None)

    def test_woche_klappt_gerichte_preise_und_hinweise_auf(self):
        self.kinder_anlegen()
        stand = {"gericht": "Reis"}

        def aendern(kinder):
            kinder["ben"]["2026-12-08"]["gericht"] = stand["gericht"]
            kinder["anna"]["2026-12-09"]["planhinweis"] = "Abholung klären"
            for tage in kinder.values():
                tage["2026-12-10"]["frist_bestellen_vorbei"] = True
                tage["2026-12-11"].update(gewaehlt=False, planhinweis="Schließtag", gericht="", preis_cent=None)
            kinder["ben"]["2026-12-12"].update(gewaehlt=False, planhinweis="Sommerfest")
        seite = self.liste(aendern=aendern)
        expect(seite.locator("table.tafel, .gruppenkasten, #abrufen-alle")).to_have_count(0)
        kopf, tag = seite.locator('[data-montag="2026-12-07"]'), lambda d: seite.locator(f'[data-einzelheit="2026-12-{d}"]')
        expect(kopf).to_have_attribute("aria-expanded", "false")
        expect(seite.locator("[data-einzelheit]")).to_have_count(0)
        seite.evaluate("window.blenden = 0; document.addEventListener('transitionrun', (e) => { if (e.target.matches('.einzelheiten')) window.blenden += 1; })")
        kopf.click()
        expect(kopf).to_have_attribute("aria-expanded", "true")
        expect(seite.locator("[data-einzelheit]")).to_have_count(6)  # nur diese Woche, samstags nur wegen des Hinweises
        self.assertEqual(tag("07").locator("div > span").all_text_contents(), ["Nudeln", "3,80 €"])  # für beide gleich: einmal
        self.assertEqual(tag("08").locator("div > span").all_text_contents(), ["Anna: Nudeln", "3,80 €", "Ben: Reis", "3,80 €"])
        self.assertEqual(tag("09").locator(".einzel-hinweis").all_text_contents(), ["Anna: Abholung klären"])
        self.assertEqual(tag("10").locator(".einzel-hinweis").all_text_contents(), ["Frist vorbei"])
        self.assertEqual(tag("11").locator("div > span").all_text_contents(), ["Kein Kita-Tag", "Schließtag"])
        self.assertEqual(tag("12").locator(".einzel-hinweis").all_text_contents(), ["Ben: Sommerfest"])
        stand["gericht"] = "Suppe"
        self.assertTrue(seite.evaluate("statusZeilenAktualisieren()"))  # an Ort und Stelle, ohne Neuaufbau
        expect(tag("08")).to_contain_text("Ben: Suppe")
        seite.evaluate("neuLaden()")
        expect(tag("08")).to_contain_text("Ben: Suppe")  # bleibt nach dem Neuaufbau offen
        seite.evaluate("new Promise((f) => requestAnimationFrame(() => requestAnimationFrame(f)))")
        self.assertEqual(seite.evaluate("window.blenden"), 1)  # nur das Antippen blendet ein, das Aktualisieren bewegt nichts
        seite.evaluate("zeilenUnbekannt()")
        expect(tag("10").locator(".einzel-hinweis")).to_have_count(0)  # ohne gültigen Stand keine Aussage über Fristen
        expect(tag("07")).to_contain_text("Nudeln")
        kopf.press("Enter")
        expect(kopf).to_have_attribute("aria-expanded", "false")
        expect(seite.locator("[data-einzelheit]")).to_have_count(0)

    def test_legende_folgt_einem_auftrag_der_bei_offener_ansicht_beginnt(self):
        self.kinder_anlegen()
        seite = self.liste("handy")
        legende = seite.locator(".legende")
        expect(legende).to_contain_text("Nicht bestellt")
        self.assertNotIn("Wird bestellt", legende.inner_text())
        with self.dienst.auftrag_laufend("auftrag-anzeige-1", [("anna", MONTAG)]):
            seite.evaluate("statusZeilenAktualisieren()")
            expect(seite.locator('[data-quadrat="anna|2026-12-07"]')).to_have_class("sq wird_bestellt starr")
            self.assertIn("Wird bestellt", legende.inner_text())
            self.assertNotIn("Wird abbestellt", legende.inner_text())
        seite.evaluate("statusZeilenAktualisieren()")
        self.assertNotIn("Wird bestellt", legende.inner_text())

    def test_laufende_bestellung_als_flache_zeile_mit_eigener_marke(self):
        self.anbieter.bestellt.add(("ben", DIENSTAG))
        self.kinder_anlegen()
        tage = [("anna", MONTAG), ("anna", DIENSTAG)]
        with self.dienst.auftrag_laufend("auftrag-anzeige-1", tage), self.dienst.auftrag_laufend("auto-2026-12-07-1", [("ben", MONTAG)]), \
                self.dienst.auftrag_laufend("auftrag-anzeige-2", [("ben", DIENSTAG)], "abbestellen"):
            for breite in ("handy", "pc"):
                with self.subTest(breite=breite):
                    seite = self.liste(breite)
                    zeilen = seite.locator("#bestellung-laeuft .lauf")
                    expect(zeilen).to_have_count(3)
                    expect(zeilen.nth(0)).to_contain_text("0 von 2 bearbeitet")
                    expect(zeilen.nth(1)).to_contain_text("Automatische Bestellung läuft")
                    expect(zeilen.nth(1).get_by_role("button")).to_have_count(0)  # sie wird unter „Automatik“ gesteuert
                    expect(zeilen.nth(2)).to_contain_text("Abbestellung läuft")
                    expect(seite.locator('[data-quadrat="anna|2026-12-07"]')).to_have_class("sq wird_bestellt starr")
                    expect(seite.locator('[data-quadrat="ben|2026-12-08"]')).to_have_class("sq wird_abbestellt starr")
                    expect(seite.locator(".legende")).to_contain_text("Wird abbestellt")
                    seite.locator('[data-montag="2026-12-07"]').click()
                    expect(seite.locator('[data-einzelheit="2026-12-08"] .einzel-hinweis')).to_have_text(["Anna: Wird bestellt", "Ben: Wird abbestellt"])
                    self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth - innerWidth"), 0)
                    self.assertGreaterEqual(zeilen.nth(0).get_by_role("button").bounding_box()["height"], 36)
        expect(seite.locator("#bestellung-laeuft")).to_be_hidden(timeout=15000)  # fragt von selbst nach
        expect(seite.locator('[data-quadrat="ben|2026-12-08"]')).to_have_class("sq bestellt")

    MONTAGE = "[...document.querySelectorAll('[data-montag]')].map((b) => b.dataset.montag)"

    def test_leiste_nimmt_ohne_haken_die_offenen_tage_des_zeitraums(self):
        self.anbieter.bestellt.add(("anna", MONTAG))
        self.kinder_anlegen()
        seite = self.liste()
        seite.locator("#filter-umschalten").click()
        self.assertEqual(seite.evaluate(self.MONTAGE), ["2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21"])
        seite.locator('#zeitraum-wahl input[value="2"]').check()
        expect(seite.locator("[data-montag]")).to_have_count(2)
        seite.locator('[data-wochentag="fr"]').uncheck()
        seite.locator('[data-kind-chip="ben"]').uncheck()
        aus = "[...document.querySelectorAll('.sq.aus')].map((q) => q.dataset.quadrat)"
        blass = seite.evaluate(aus)
        self.assertEqual({s for s in blass if s.startswith("anna")}, {"anna|2026-12-04", "anna|2026-12-11"})
        self.assertEqual(len([s for s in blass if s.startswith("ben")]), 10)
        expect(seite.locator('[data-quadrat="anna|2026-12-11"]')).to_have_attribute("aria-disabled", "true")
        # Ohne Haken: Anna Do 3.12. und Di bis Do der nächsten Woche; der bestellte Montag und alles Ausgeblendete nicht.
        expect(seite.locator("#auswahlzahl")).to_contain_text("2 Wochen, KW 49–50")
        expect(seite.locator("#aktion .kurz")).to_contain_text("4 bestellen")
        expect(seite.locator("[data-quadrat].gewaehlt")).to_have_count(0)
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").click()
        expect(seite.locator("#fenster")).to_contain_text("Von MensaMax bestätigt")
        self.assertEqual({(k, d.isoformat()) for k, d, *_ in self.anbieter.bestellt}, {("anna", f"2026-12-{t}") for t in ("03", "07", "08", "09", "10")})

    def test_angehakte_tage_gehen_vor(self):
        self.kinder_anlegen()
        seite = self.liste()
        seite.locator('button.wochenwahl[data-kind="ben"][data-woche="2026-12-07"]').click()
        expect(seite.locator("#auswahlzahl")).to_have_text("5")
        seite.locator('[data-quadrat="ben|2026-12-08"]').click()
        seite.locator("#filter-umschalten").click()
        seite.locator('[data-wochentag="mo"]').uncheck()
        montag = seite.locator('[data-quadrat="ben|2026-12-07"]')
        expect(montag).to_have_attribute("aria-disabled", "false")  # ein gewählter Tag bleibt abwählbar
        expect(montag).to_have_attribute("aria-pressed", "true")
        seite.locator('#zeitraum-wahl input[value="1"]').check()
        expect(seite.locator("[data-montag]")).to_have_count(1)
        expect(seite.locator("#auswahlzahl")).to_have_text("4 (4)")  # die Auswahl bleibt und wird genannt
        seite.locator("#aktion").click()
        seite.locator("#bestaetigen").click()
        expect(seite.locator("#fenster")).to_contain_text("Von MensaMax bestätigt")
        self.assertEqual({(k, d.isoformat()) for k, d, *_ in self.anbieter.bestellt}, {("ben", f"2026-12-{t}") for t in ("07", "09", "10", "11")})

    def test_abruf_liest_die_gezeigten_wochen(self):
        self.kinder_anlegen()
        gesendet = []
        seite = self.seite("handy", self.ANGABEN, lambda k: k.route("**/api/abruf", lambda r: (gesendet.append(r.request.post_data_json), r.fulfill(status=409, json={"fehler": "Gerade nicht."}))
                                                                    if r.request.method == "POST" else r.fallback()))
        seite.locator("#abrufen").click()
        expect(seite.locator("#abrufstand")).to_have_text("Gerade nicht.")
        expect(seite.locator("#stand-kurz")).to_be_hidden()  # am Handy steht die Ablehnung ausgeschrieben da
        self.assertGreater(seite.locator("#abrufstand").bounding_box()["height"], 10)
        self.assertEqual(gesendet, [{"datum": "2026-11-30", "wochen": 4}])

    def test_kopfzeile_am_handy_zeigt_den_stand_kurz_und_fehler_ganz(self):
        self.kinder_anlegen()
        ganz = "MensaMax um 06:56 Uhr abgerufen für 4 Wochen ab 30.11.2026 (Kinder: 2)."
        fertig = {"zustand": "fertig", "text": ganz, "beendet": "2026-12-02T06:56:10+01:00"}
        for breite, groesse in (("handy", None), ("handy", (320, 700)), ("pc", None)):
            with self.subTest(breite=breite, groesse=groesse):
                seite = self.liste(breite)
                if groesse:
                    seite.set_viewport_size({"width": groesse[0], "height": groesse[1]})
                kurz, stand, kopf = seite.locator("#stand-kurz"), seite.locator("#abrufstand"), seite.locator(".seitenkopf")
                heute = seite.evaluate("zustand.status.jetzt.slice(0, 10)")
                montage = seite.evaluate(self.MONTAGE)
                fertig["wochen"] = montage
                hoehe = lambda ort: ort.bounding_box()["height"]  # noqa: E731
                zeigen = lambda abruf: seite.evaluate("(a) => { zustand.status.abruf = a; abrufstandZeigen(a); }", abruf)  # noqa: E731
                zeigen({**fertig, "beendet": f"{heute}T06:56:10+01:00"})
                expect(stand).to_have_text(ganz)
                if breite == "pc":
                    expect(kurz).to_be_hidden()
                    self.assertGreater(hoehe(stand), 10)
                    continue
                expect(kurz).to_have_text("Stand 06:56")
                self.assertLessEqual(hoehe(kopf), 48)  # eine Zeile
                self.assertLessEqual(hoehe(stand), 1)
                self.assertGreaterEqual(hoehe(kurz), 44)
                kurz.click()
                expect(kurz).to_have_attribute("aria-expanded", "true")
                self.assertGreater(hoehe(stand), 10)
                self.assertGreaterEqual(stand.bounding_box()["y"], kurz.bounding_box()["y"] + 44)
                kurz.click()
                self.assertLessEqual(hoehe(stand), 1)
                zeigen({**fertig, "beendet": "2026-11-20T23:30:00+00:00"})  # in Berlin schon der 21.
                expect(kurz).to_have_text("Stand 21.11., 00:30")
                zeigen({"zustand": "laeuft"})
                expect(kurz).to_have_text("Wird gelesen …")
                for abruf in ({"zustand": "fehler", "text": "Abruf um 07:10 Uhr mit Problemen (Stand unbekannt).", "beendet": fertig["beendet"]},
                              {"zustand": "abgebrochen", "text": "Abruf abgebrochen.", "beendet": fertig["beendet"]}, {"zustand": "leer"}, {"zustand": "fertig", "text": ganz},
                              {**fertig, "wochen": montage[:1]}, {**fertig, "wochen": montage[1:]}, {**fertig, "kind": "anna"}):
                    zeigen(abruf)
                    expect(kurz).to_be_hidden()
                    self.assertGreater(hoehe(stand), 10)  # ohne Antippen lesbar
                self.assertTrue(seite.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                # Weitergeblättert: Die neu gezeigte Woche hat dieser Abruf nicht gelesen (Review PR #54).
                self.assertEqual(len(montage), 4)
                zeigen(fertig)
                expect(kurz).to_be_visible()
                seite.evaluate("() => { zustand.von = isoPlus(zustand.von, 7); abrufstandZeigen(zustand.status.abruf); }")
                expect(kurz).to_be_hidden()

    def test_kalender_springt_zu_einer_woche_und_heute_zurueck(self):
        self.kinder_anlegen()
        for breite in rahmen.BREITEN:
            with self.subTest(breite=breite):
                seite = self.liste(breite)
                offen = seite.locator("#filter-umschalten")
                if offen.is_visible():
                    offen.click()
                seite.locator("#eigener-zeitraum").click()
                seite.locator('[data-kal="2027-01-13"]').click()  # ein Tag genügt für seine Woche
                expect(seite.locator("#kal-uebernehmen")).to_have_text("KW 2 zeigen")
                seite.locator("#kal-uebernehmen").click()
                expect(seite.locator("[data-montag]")).to_have_count(1)
                self.assertEqual(seite.evaluate(self.MONTAGE), ["2027-01-11"])
                expect(seite.locator("#filter-umschalten" if offen.is_visible() else "#eigener-zeitraum")).to_be_focused()
                seite.get_by_role("button", name="Eine Woche weiter").click()
                expect(seite.locator('[data-montag="2027-01-18"]')).to_be_visible()
                if offen.is_visible():
                    expect(offen).to_have_attribute("aria-expanded", "false")  # der Sprung gibt den Blick auf die Woche frei
                    offen.click()
                seite.locator("#eigener-zeitraum").click()  # Beginn und Ende: Tage davor und danach sind blass
                for tag in ("2027-01-06", "2027-01-12"):
                    seite.locator(f'[data-kal="{tag}"]').click()
                seite.locator("#kal-uebernehmen").click()
                expect(seite.locator("[data-montag]")).to_have_count(2)
                expect(seite.locator('[data-quadrat="anna|2027-01-05"]')).to_have_class(re.compile(r"\baus\b"))
                expect(seite.locator('[data-quadrat="anna|2027-01-06"]')).not_to_have_class(re.compile(r"\baus\b"))
                expect(seite.locator(".heute-knopf")).to_have_count(0)
                heute = seite.locator("#heute-sprung")  # die aktuelle Woche steht nicht in der Liste
                expect(heute).to_have_class(re.compile("nach-oben"))
                heute.click()
                expect(seite.locator('[data-montag="2026-11-30"]')).to_be_focused()
                expect(heute).to_be_hidden()

    def test_heute_erscheint_nur_ohne_sicht_auf_die_aktuelle_woche(self):
        self.kinder_anlegen()
        for breite in rahmen.BREITEN:
            with self.subTest(breite=breite):
                seite = self.liste(breite)
                seite.emulate_media(reduced_motion="reduce")
                # Am Handy so hoch, dass die erste Woche auch mit breiter Schrift (höhere Leiste) über der Leiste beginnt.
                seite.set_viewport_size({"width": rahmen.BREITEN[breite]["width"], "height": 640 if breite == "handy" else 500})
                heute, erste = seite.locator("#heute-sprung"), seite.locator("[data-montag]").first
                seite.evaluate("spanneSetzen(12)")
                expect(seite.locator("[data-montag]")).to_have_count(12)
                expect(heute).to_be_hidden()
                hoehe = seite.evaluate("document.documentElement.scrollHeight")
                seite.evaluate("scrollTo(0, document.body.scrollHeight)")
                expect(heute).to_be_visible()
                self.assertEqual(seite.evaluate("document.documentElement.scrollHeight"), hoehe)  # sein Erscheinen verschiebt nichts
                self.assertLessEqual(heute.bounding_box()["y"] + heute.bounding_box()["height"], seite.locator(".auswahlleiste").bounding_box()["y"])
                seite.locator("#aktion-menue").click()
                expect(heute).to_be_hidden()  # macht dem Menü der Leiste Platz
                seite.locator("#aktion-menue").click()
                heute.click()
                expect(heute).to_be_hidden()
                expect(erste).to_be_in_viewport()
                expect(erste).to_be_focused()
                expect(seite.locator("[data-montag]")).to_have_count(12)  # nur gescrollt, der Zeitraum bleibt

    def test_heute_erscheint_wenn_die_leiste_die_woche_verdeckt(self):
        self.kinder_anlegen()
        seite = self.liste()
        seite.emulate_media(reduced_motion="reduce")
        seite.evaluate("zustand.von = '2026-11-02'; spanneSetzen(8)")
        woche, heute, leiste = seite.locator('[data-montag="2026-11-30"]'), seite.locator("#heute-sprung"), seite.locator(".auswahlleiste")
        expect(seite.locator("[data-montag]")).to_have_count(8)
        unter_der_leiste = "(b) => { const l = document.querySelector('.auswahlleiste').getBoundingClientRect().top; scrollBy(0, b.closest('.wochenblock').getBoundingClientRect().top - l - 2); }"
        woche.evaluate(unter_der_leiste)
        self.assertGreater(woche.bounding_box()["y"], leiste.bounding_box()["y"])  # im Fenster, aber hinter der Leiste
        self.assertLess(woche.bounding_box()["y"], seite.viewport_size["height"])
        expect(heute).to_be_visible()
        expect(heute).not_to_have_class(re.compile("nach-oben"))
        seite.evaluate("scrollTo(0, document.body.scrollHeight)")  # in einem Schritt daran vorbei
        expect(heute).to_have_class(re.compile("nach-oben"))
        heute.click()
        expect(woche).to_be_focused()
        expect(heute).to_be_hidden()

    def test_heute_verdeckt_das_ende_der_legende_nicht(self):
        self.kinder_anlegen()
        seite = self.liste()
        seite.evaluate("zustand.von = '2027-01-11'; spanneSetzen(1)")
        expect(seite.locator("#heute-sprung")).to_be_visible()
        for breite, hoehe in ((320, 568), (390, 800), (820, 900), (1280, 800)):
            with self.subTest(breite=breite):
                seite.set_viewport_size({"width": breite, "height": hoehe})
                seite.evaluate("scrollTo(0, document.body.scrollHeight)")
                letzter = seite.locator(".legenden-punkt").last.bounding_box()
                self.assertLessEqual(letzter["y"] + letzter["height"], seite.locator("#heute-sprung").bounding_box()["y"])

    def test_aeltere_browser_ohne_check_visibility(self):
        """iOS vor 17.4 kennt Element.checkVisibility() nicht: „Heute“, Filterfeld und Kalendersprung gehen trotzdem."""
        self.kinder_anlegen()
        seite = self.seite("handy", self.ANGABEN, lambda k: k.add_init_script("delete Element.prototype.checkVisibility"))
        seite.locator("#filter-umschalten").click()
        seite.locator("#eigener-zeitraum").click()
        seite.locator('[data-kal="2027-01-13"]').click()
        seite.locator("#kal-uebernehmen").click()
        expect(seite.locator('[data-montag="2027-01-11"]')).to_be_visible()
        seite.locator("#heute-sprung").click()
        expect(seite.locator('[data-montag="2026-11-30"]')).to_be_focused()

    def test_filterfeld_liegt_ueber_dem_inhalt(self):
        self.kinder_anlegen()
        seite = self.liste()
        for breite, hoehe in ((320, 568), (390, 800)):
            with self.subTest(breite=breite):
                seite.set_viewport_size({"width": breite, "height": hoehe})
                seite.evaluate("scrollTo(0, 0)")
                knopf, feld, woche = seite.locator("#filter-umschalten"), seite.locator("#filterfeld"), seite.locator("[data-montag]").first
                vorher = woche.bounding_box()
                knopf.click()
                expect(feld).to_be_visible()
                self.assertEqual(woche.bounding_box(), vorher)  # nichts verschiebt sich
                seite.locator('#zeitraum-wahl input[value="1"]').check()
                expect(seite.locator("[data-montag]")).to_have_count(1)
                expect(feld).to_be_visible()  # mehrere Angaben nacheinander wählbar
                lage = "['.wochenblock', '.legende'].map((x) => document.querySelector(x).getBoundingClientRect().top + scrollY)"
                offen = seite.evaluate(lage)
                knopf.click()
                expect(feld).to_be_hidden()
                self.assertEqual(seite.evaluate(lage), offen)  # auch bei einer einzigen Woche nicht
                knopf.click()
                seite.evaluate("scrollTo(0, document.body.scrollHeight)")
                unten = feld.bounding_box()
                self.assertLessEqual(unten["y"] + unten["height"], seite.locator(".navigation").bounding_box()["y"])  # ganz erreichbar, über der Aktionsleiste
                seite.locator('#zeitraum-wahl input[value="4"]').check()
                expect(seite.locator("[data-montag]")).to_have_count(4)
                seite.locator("#eigener-zeitraum").click()
                seite.keyboard.press("Escape")  # schließt nur den Kalender
                expect(seite.locator("#kalender")).to_be_hidden()
                expect(feld).to_be_visible()
                seite.locator("#eigener-zeitraum").press("Escape")
                expect(feld).to_be_hidden()
                expect(knopf).to_be_focused()
                knopf.click()
                seite.set_viewport_size({"width": breite, "height": 400})  # auch niedrig (quer, große Schrift) bleibt oben ein Streifen frei
                oben = feld.bounding_box()["y"]
                self.assertGreaterEqual(oben, 43.5)
                seite.mouse.click(breite / 2, 20)  # daneben tippen
                expect(feld).to_be_hidden()
                seite.set_viewport_size({"width": breite, "height": hoehe})
                knopf.click()
                seite.locator('[data-wochentag="fr"]').focus()
                seite.keyboard.press("Tab")
                expect(feld).to_be_hidden()  # der Fokus liegt nie verdeckt unter dem Feld
                expect(knopf).to_have_attribute("aria-expanded", "false")

    def test_zeitraum_und_leiste_schweben_unten_als_zwei_flache_kaesten(self):
        self.kinder_anlegen()
        seite = self.liste()
        seite.locator("#filter-umschalten").click()
        seite.locator('#zeitraum-wahl input[value="12"]').check()
        expect(seite.locator("[data-montag]")).to_have_count(12)
        punkt = "getComputedStyle(document.querySelector('#filter-umschalten'), '::after').content"
        self.assertEqual(seite.evaluate(punkt), "none")
        seite.locator('[data-wochentag="fr"]').uncheck()
        self.assertEqual(seite.evaluate(punkt), '""')  # etwas ist ausgeblendet
        seite.locator("#filter-umschalten").click()
        for breite in (320, 390):
            with self.subTest(breite=breite):
                seite.set_viewport_size({"width": breite, "height": 700})
                self.assertTrue(seite.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                seite.evaluate("scrollTo(0, 900)")
                # Entscheidungen des Nutzers vom 26.12.2026: in Daumennähe statt oben, auch mitten in der Liste; ganz unten der Zeitraum, knapp darüber die Auswahl.
                zeile, leiste = seite.locator("#wochenkarte").bounding_box(), seite.locator(".auswahlleiste").bounding_box()
                self.assertAlmostEqual(zeile["y"] - leiste["y"] - leiste["height"], 4, delta=1)
                self.assertEqual((zeile["x"], zeile["width"]), (leiste["x"], leiste["width"]))
                self.assertAlmostEqual(seite.locator(".navigation").bounding_box()["y"] - zeile["y"] - zeile["height"], 8, delta=1)
                self.assertEqual(seite.evaluate("['.woche.karte', '.auswahlleiste'].map((k) => getComputedStyle(document.querySelector(k)).borderRadius)"), ["14px", "14px"])
                self.assertEqual(seite.evaluate("getComputedStyle(document.querySelector('.auswahlleiste')).borderColor"), seite.evaluate("getComputedStyle(document.querySelector('.woche.karte')).borderColor"))  # beide Kästen im selben Rahmen
                self.assertLessEqual(zeile["height"], 50)
                self.assertLessEqual(seite.locator("#auswahlzahl").bounding_box()["width"], 1)  # der Zeitraum steht in der Zeile darunter, dem Vorleser sagt ihn die Leiste weiter
                expect(seite.locator("#auswahlsumme")).to_contain_text("A ")
                expect(seite.locator(".gesperrt-zahl")).to_be_hidden()
        self.assertLessEqual(seite.locator(".auswahlleiste").bounding_box()["height"], 52)
        # Weiterblättern mitten in der Liste: Der neue Zeitraum beginnt oben mit seiner ersten Woche.
        seite.get_by_role("button", name="12 Wochen weiter").click()
        erste = seite.locator('[data-montag="2027-02-22"]')
        expect(erste).to_be_in_viewport()
        kopf = seite.locator(".leiste").bounding_box()
        self.assertGreaterEqual(erste.bounding_box()["y"], kopf["y"] + kopf["height"])
        # Am Ende der Liste liegt nichts unter den Kästen.
        seite.evaluate("scrollTo(0, document.body.scrollHeight)")
        ende = seite.locator(".ueberblick").bounding_box()
        self.assertLessEqual(ende["y"] + ende["height"], seite.locator(".auswahlleiste").bounding_box()["y"])

    def test_grosse_schrift_die_kaesten_verdecken_weder_den_fokus_noch_das_listenende(self):
        # Review PR #66 (Runde 2): Mit eigener Textzeile in der Leiste galten feste Maße ohne die Zeile mit dem Zeitraum, die jetzt auch unten steht.
        self.kinder_anlegen()
        seite = self.liste()
        for hoehe in (667, 844):
            with self.subTest(hoehe=hoehe):
                seite.set_viewport_size({"width": 375, "height": hoehe})
                seite.evaluate("async () => { const w = document.documentElement.style; w.fontSize = '32px'; w.setProperty('--touch', '36px'); await neuLaden(); scrollTo(0, 0); }")  # 36 px wie homebase
                for kind in ("anna", "ben"):
                    woche = seite.locator(f'button.wochenwahl[data-kind="{kind}"][data-woche="2026-12-07"]')
                    if woche.get_attribute("aria-pressed") != "true":
                        woche.click()
                expect(seite.locator(".auswahlleiste.zweizeilig")).to_have_count(1)
                seite.locator('[data-montag="2026-11-30"]').focus()
                verdeckt, besucht = [], 0
                for _ in range(80):
                    seite.keyboard.press("Tab")
                    feld = seite.evaluate("""() => { const f = document.activeElement; if (!f.closest(".wochenliste")) return null; const r = f.getBoundingClientRect();
                        return [f.dataset.quadrat || f.className, r.top + r.height / 2 >= document.querySelector(".auswahlleiste").getBoundingClientRect().top]; }""")
                    if feld is None:
                        break
                    besucht += 1
                    if feld[1]:
                        verdeckt.append(feld[0])
                self.assertGreater(besucht, 30)
                self.assertEqual(verdeckt, [])
                seite.evaluate("scrollTo({top: document.documentElement.scrollHeight, behavior: 'instant'})")
                self.assertLessEqual(seite.evaluate("document.querySelector('.legende').getBoundingClientRect().bottom - document.querySelector('.auswahlleiste').getBoundingClientRect().top"), 0)

    def test_zeitraumzeile_nennt_die_zahl_der_wochen(self):
        # Wunsch des Nutzers vom 24.12.2026: am Handy ohne Antippen sehen, wie viele Wochen gezeigt werden.
        self.kinder_anlegen()
        seite = self.liste()
        zahl = seite.locator(".wochenzahl")
        for breite in (320, 390):
            seite.set_viewport_size({"width": breite, "height": 700})
            for wochen in (12, 4):
                with self.subTest(breite=breite, wochen=wochen):
                    seite.locator("#filter-umschalten").click()
                    seite.locator(f'#zeitraum-wahl input[value="{wochen}"]').check()
                    seite.locator("#filter-umschalten").click()
                    expect(zahl).to_be_visible()
                    expect(zahl).to_have_text(f" · {wochen} Wochen")
                    zeile = seite.locator("#wochenkarte").bounding_box()
                    self.assertLessEqual(zeile["height"], 48)  # die Zeile bleibt flach
                    innen, mitte = zahl.bounding_box(), seite.locator(".wochenwahl-mitte").bounding_box()
                    self.assertGreaterEqual(innen["x"], mitte["x"])
                    self.assertLessEqual(innen["x"] + innen["width"], mitte["x"] + mitte["width"])
        seite.set_viewport_size({"width": 1200, "height": 800})  # am PC steht die Wahl offen daneben
        expect(zahl).to_be_hidden()

    def test_niedriges_fenster_filterfeld_und_aktionsmenue_ganz_erreichbar(self):
        # Review PR #55: Wischen im Filterfeld bewegte die Seite nicht weiter, und die stehende Zeile verdeckte das Aktionsmenü.
        self.anbieter.bestellt.add(("anna", MONTAG + rahmen.timedelta(days=7)))
        self.kinder_anlegen()
        seite = self.liste()
        seite.set_viewport_size({"width": 320, "height": 400})
        seite.locator("#filter-umschalten").click()
        feld = seite.locator("#filterfeld")
        kasten = feld.bounding_box()
        seite.mouse.move(kasten["x"] + 40, kasten["y"] + 40)
        for _ in range(6):
            seite.mouse.wheel(0, 200)
            seite.wait_for_timeout(120)  # ein neuer Zug: Erst nach einer Pause geht das Scrollen vom Feld auf die Seite über
        tag, leiste = seite.locator('.chip:has([data-wochentag="fr"])').bounding_box(), seite.locator(".navigation").bounding_box()
        self.assertLessEqual(tag["y"] + tag["height"], leiste["y"])
        self.assertGreaterEqual(feld.bounding_box()["y"], 0)  # öffnet nach oben und bleibt im Bild
        self.assertLessEqual(feld.bounding_box()["y"] + feld.bounding_box()["height"], seite.locator(".auswahlleiste").bounding_box()["y"])  # über beiden Kästen: Die Zahlen der Auswahl bleiben sichtbar
        seite.keyboard.press("Escape")
        seite.set_viewport_size({"width": 320, "height": 340})
        seite.evaluate("scrollTo(0, 500)")
        seite.locator("#aktion-menue").click()
        seite.wait_for_function("() => document.getAnimations().length === 0")
        kopf, menue, knopf = (seite.locator(wo).bounding_box() for wo in (".leiste", "#aktionsmenue", "#aktion-menue"))
        self.assertGreaterEqual(menue["y"], kopf["y"] + kopf["height"])  # beginnt unter der Kopfzeile und endet über seinem Knopf; mit breiter Schrift steht der in der zweiten Zeile der Leiste
        self.assertLessEqual(menue["y"] + menue["height"], knopf["y"])
        letzter = seite.locator("#aktionsmenue button").last
        letzter.scroll_into_view_if_needed()
        kasten = letzter.bounding_box()
        self.assertTrue(seite.evaluate("([x, y]) => !!document.elementFromPoint(x, y).closest('#aktionsmenue')", [kasten["x"] + 30, kasten["y"] + kasten["height"] / 2]))

    def test_aktionsmenue_bleibt_im_sehr_niedrigen_fenster_bedienbar(self):
        # Review PR #67 (Runde 1): Bei 320 × 256 px (stark vergrößerte Seite) schrumpfte das Menü auf einen Streifen von 10 px.
        # Runde 2: Mit „Pfeil runter“ lag der gewählte Eintrag bei 320 × 340 px und 200 % ganz außerhalb des Menüs.
        self.anbieter.bestellt.add(("anna", MONTAG))  # damit sind alle drei Aktionen wählbar
        self.kinder_anlegen()
        seite = self.liste()
        for breite, hoehe, schrift in ((320, 256, 100), (320, 300, 100), (320, 340, 200), (390, 400, 200)):
            with self.subTest(breite=breite, hoehe=hoehe, schrift=schrift):
                seite.set_viewport_size({"width": breite, "height": hoehe})
                seite.evaluate("""async (s) => { document.documentElement.style.fontSize = `${s}%`; await neuLaden();
                    const b = document.querySelector(".bestellung").style, hoehe = (w) => `${document.querySelector(w).offsetHeight}px`;
                    b.setProperty("--leiste-unten", hoehe(".navigation")); b.setProperty("--leiste-oben", hoehe(".leiste")); }""", schrift)  # gemessen wie in homebase
                seite.locator("#aktion-menue").press("Enter")  # per Tastatur: Bei 320 px und 200 % ragt der Knopf mit breiter Schrift seitlich hinaus
                seite.wait_for_function("() => document.getAnimations().length === 0")
                frei = seite.evaluate("""() => { const [k, m, n] = [".leiste", "#aktionsmenue", ".navigation"].map((w) => document.querySelector(w).getBoundingClientRect());
                    return [m.top - k.bottom, n.top - m.bottom, m.height]; }""")
                self.assertGreaterEqual(min(frei[:2]), -1, frei)  # zwischen Kopfzeile und Navigation
                self.assertGreaterEqual(frei[2], 80, frei)
                expect(seite.locator("#aktionsmenue button:enabled")).to_have_count(3)
                gewaehlt = []
                for _ in range(3):
                    eintrag = seite.locator("#aktionsmenue button:focus")
                    gewaehlt.append(eintrag.get_attribute("id"))
                    getroffen = eintrag.evaluate("(e) => { const r = e.getBoundingClientRect(); let n = 0; for (let y = Math.ceil(r.top); y < r.bottom; y++) n += e.contains(document.elementFromPoint((Math.max(r.left, 0) + Math.min(r.right, innerWidth)) / 2, y)); return n; }")
                    self.assertGreaterEqual(getroffen, 30, eintrag.inner_text())
                    seite.keyboard.press("ArrowDown")
                self.assertEqual(len(set(gewaehlt)), 3, gewaehlt)
                seite.keyboard.press("Escape")
                expect(seite.locator("#aktionsmenue")).to_be_hidden()

    def test_heute_erscheint_sobald_die_kopfzeile_die_woche_verdeckt(self):
        self.kinder_anlegen()
        seite = self.liste()
        block, zeile = seite.locator('.wochenblock:has([data-montag="2026-11-30"])'), seite.locator("#wochenkarte")
        rest = """([b, frei]) => { const z = document.querySelector(".leiste").getBoundingClientRect().bottom + 4; scrollBy(0, b.getBoundingClientRect().bottom - z - frei); }"""
        seite.evaluate("scrollTo(0, 60)")
        seite.evaluate(rest, [block.element_handle(), 60])
        expect(seite.locator("#heute-sprung")).to_be_hidden()
        seite.evaluate(rest, [block.element_handle(), 20])
        expect(seite.locator("#heute-sprung")).to_be_visible()
        expect(zeile).to_be_in_viewport()

    def test_liste_geht_mit_der_neuen_woche_mit(self):
        self.kinder_anlegen()
        seite = self.liste()
        self.dienst._jetzt_fn = lambda: rahmen.JETZT + rahmen.timedelta(days=4)  # der Montag darauf, die Seite blieb offen (Küchentablet)
        self.assertFalse(seite.evaluate("statusLaden().then(statusZeilenAktualisieren)"))  # passt nicht mehr: die Ansicht wird neu aufgebaut
        seite.evaluate("neuLaden()")
        erste = seite.locator("[data-montag]").first
        expect(erste).to_have_attribute("data-montag", "2026-12-07")
        expect(seite.locator(".sq-tag.heute")).to_have_text("Mo7")
        seite.get_by_role("button", name="4 Wochen zurück").click()  # selbst zurückgeblättert: bleibt dort
        expect(erste).to_have_attribute("data-montag", "2026-11-09")
        seite.evaluate("neuLaden()")
        expect(erste).to_have_attribute("data-montag", "2026-11-09")

    def test_bedienbar_auf_jeder_breite(self):
        self.anbieter.bestellt.add(("anna", MONTAG))
        self.kinder_anlegen()
        seite = self.liste(aendern=lambda kinder: kinder["ben"]["2026-12-08"].update(gericht="Vollkornnudeln mit Tomatensoße, dazu gemischter Salat und Obst der Saison"))
        seite.locator('[data-montag="2026-12-07"]').click()
        seite.locator('[data-quadrat="anna|2026-12-08"]').click()
        for breite in (320, 390, 820, 1280):
            with self.subTest(breite=breite):
                seite.set_viewport_size({"width": breite, "height": 760})
                self.assertTrue(seite.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                self.assertEqual(seite.evaluate(HandyKompakt.UEBERLAUF), [])
                self.assertGreaterEqual(seite.locator('[data-montag="2026-12-07"]').bounding_box()["height"], 44)
                for ziel in ("0", "600", "document.body.scrollHeight"):  # die Leiste bleibt beim Scrollen im Bild, das Menü öffnet nach oben
                    seite.evaluate(f"scrollTo(0, {ziel})")
                    leiste = seite.locator(".auswahlleiste").bounding_box()
                    self.assertGreater(leiste["y"], 0)
                    self.assertLessEqual(leiste["y"] + leiste["height"], 760)
                ende = seite.locator(".ueberblick").bounding_box()
                self.assertLessEqual(ende["y"] + ende["height"], leiste["y"] + 1)
                seite.locator("#aktion-menue").click()
                seite.evaluate("Promise.all(document.getAnimations().map((a) => a.finished))")
                menue = seite.locator("#aktionsmenue").bounding_box()
                self.assertGreaterEqual(menue["y"], 0)
                self.assertLessEqual(menue["y"] + menue["height"], leiste["y"])
                seite.locator("#aktion-menue").click()

    def test_guthaben_je_kind_folgt_dem_stand(self):
        self.kinder_anlegen()
        seite = self.liste()
        expect(seite.locator(".guthabenzeile")).to_have_text("GuthabenAnna 23,50 €Ben 23,50 €")
        self.assertTrue(seite.evaluate("statusZeilenAktualisieren()"))
        expect(seite.locator(".guthabenzeile")).to_have_text("GuthabenAnna 23,50 €Ben 23,50 €")

    def test_menuewahl_braucht_die_detailtafel(self):
        self.kinder_anlegen()
        seite = self.liste("pc")
        fehler = seite.evaluate("""async () => {
            const {verbinden, app} = await import("/bestellung/zustand.js");
            try { verbinden({...app, menuewahl: true}); return ""; } catch (e) { return e.message; }
        }""")
        self.assertIn("Menüwahl", fehler)


class Wischen(Bestellansicht):
    """Zeitraum mit dem Finger blättern (wischen.js), mit echten Berührungen des Browsers: touch-action und abgebrochene Gesten wirken wie am Handy."""

    ANGABEN, zur_woche, liste = NurWochenliste.ANGABEN, NurWochenliste.zur_woche, NurWochenliste.liste

    def finger(self, seite):
        kanal = seite.context.new_cdp_session(seite)
        kanal.send("Emulation.setTouchEmulationEnabled", {"enabled": True})

        def wischen(ort, dx, dy=0, loslassen=True, x=None):
            b = seite.locator(ort).first.bounding_box()
            x0, y0 = (b["x"] + b["width"] / 2 if x is None else x), b["y"] + min(b["height"] / 2, 150)
            kanal.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x0, "y": y0}]})
            for n in range(1, 9):
                seite.wait_for_timeout(16)  # Abstand zweier Bilder: Tempo und Richtung wie bei einem Finger
                kanal.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x0 + dx * n / 8, "y": y0 + dy * n / 8}]})
            if loslassen:
                self.loslassen()
        self.loslassen = lambda art="touchEnd": kanal.send("Input.dispatchTouchEvent", {"type": art, "touchPoints": []})
        return wischen

    def ruhe(self, seite):
        seite.wait_for_function("() => document.getAnimations().length === 0")

    def gezogen(self, seite, dx, ort=".wochenliste"):
        """Wartet, bis der Finger angekommen ist: Der Inhalt ist dann im selben Anteil gedreht, wie der Finger über die Breite gezogen hat."""
        seite.wait_for_function("""([ort, dx]) => { const f = document.querySelector(ort), w = /rotateY\\((-?[\\d.]+)deg/.exec(f.style.transform);
          return w && Math.abs(w[1] / 90 * (f.offsetWidth + 12) - dx) < 0.5; }""", arg=[ort, dx])

    def lage(self, seite, ort=".wochenliste"):
        return seite.locator(ort).evaluate("(f) => [f.style.transform, f.style.opacity, f.getAnimations().length]")

    def test_links_blaettert_weiter_rechts_zurueck_und_die_auswahl_bleibt(self):
        self.kinder_anlegen()
        seite = self.liste()
        wischen, erste = self.finger(seite), seite.locator("[data-montag]").first
        start = erste.get_attribute("data-montag")
        seite.locator('[data-quadrat="anna|2026-12-07"]').click()
        expect(seite.locator("#auswahlzahl")).to_have_text("1")
        wischen('[data-quadrat="ben|2026-12-08"]', -150)  # beginnt auf einem wählbaren Tag: wählt ihn nicht
        expect(erste).to_have_attribute("data-montag", tage_spaeter(start, 28))
        self.assertLessEqual(seite.evaluate("Math.max(...document.getAnimations().map((a) => a.effect.getTiming().duration))"), 500)  # DESIGN.md, Bewegungen
        self.ruhe(seite)
        self.assertEqual(self.lage(seite), ["", "", 0])
        self.assertEqual(seite.evaluate("document.documentElement.scrollWidth"), 375)
        wischen(".wochenwahl-mitte", 150)
        expect(erste).to_have_attribute("data-montag", start)
        self.ruhe(seite)
        expect(seite.locator("#auswahlzahl")).to_have_text("1")
        expect(seite.locator('[data-quadrat="anna|2026-12-07"]')).to_have_attribute("aria-pressed", "true")
        wischen(".wochenliste", 150)  # auch vor die aktuelle Woche, wie der Pfeil
        expect(erste).to_have_attribute("data-montag", tage_spaeter(start, -28))

    def test_inhalt_folgt_dem_finger_und_federt_zurueck(self):
        self.kinder_anlegen()
        seite = self.liste()
        wischen, erste = self.finger(seite), seite.locator("[data-montag]").first
        start = erste.get_attribute("data-montag")
        seite.evaluate("() => { window.geladen = 0; const alt = fetch; window.fetch = (...a) => { if (String(a[0]).includes('uebersicht')) window.geladen += 1; return alt(...a); }; }")
        wischen(".wochenliste", -30, loslassen=False)
        self.gezogen(seite, -30)
        self.assertEqual(seite.evaluate("document.documentElement.scrollWidth"), 375)
        seite.wait_for_timeout(100)  # langsam: kein Schwung
        self.loslassen("touchCancel")
        self.ruhe(seite)
        self.assertEqual(self.lage(seite), ["", "", 0])
        for ort, dx, dy, x in ((".wochenliste", -40, -160, None), (".wochenliste", 150, 0, 8), (".auswahlleiste", -150, 0, None)):  # senkrecht, vom Bildschirmrand, auf der Aktionsleiste
            with self.subTest(ort=ort, dx=dx, dy=dy):
                wischen(ort, dx, dy, x=x)
                self.ruhe(seite)
                self.assertEqual(self.lage(seite), ["", "", 0])
        expect(erste).to_have_attribute("data-montag", start)
        self.assertEqual(seite.evaluate("window.geladen"), 0)

    def test_schnell_nacheinander_wischen_verliert_keinen_schritt(self):
        # Review PR #60: Die zweite Geste brach das Einrasten ab, der erste Schritt verfiel.
        self.kinder_anlegen()
        for dx, wochen in ((-150, 56), (-20, 28)):  # ein zweiter Wischer, ein kurzer Ruck
            with self.subTest(dx=dx):
                seite = self.liste()
                wischen, erste = self.finger(seite), seite.locator("[data-montag]").first
                start = erste.get_attribute("data-montag")
                seite.evaluate("""() => { const alt = Element.prototype.animate; Element.prototype.animate = function (s, o) { return alt.call(this, s, o?.duration === 320 ? {...o, duration: 4000} : o); }; }""")  # die zweite Geste beginnt sicher mitten im Einrasten
                wischen(".wochenliste", -150)
                seite.wait_for_function("() => document.querySelector('.wochenliste').getAnimations().length > 0")
                wischen(".wochenwahl-mitte", dx)
                expect(erste).to_have_attribute("data-montag", tage_spaeter(start, wochen))
                self.ruhe(seite)
                self.assertEqual(self.lage(seite), ["", "", 0])
                expect(seite.locator(".nachbar")).to_have_count(0)
                seite.context.close()

    def test_ausfall_macht_auch_den_nachbarn_unbekannt(self):
        # Review PR #60: Der Nachbar behielt beim Verbindungsausfall die alten Status, auch während der neue Zeitraum lädt.
        self.kinder_anlegen()
        for beim_laden in (False, True):
            with self.subTest(beim_laden=beim_laden):
                seite, wartend = self.liste(), []
                wischen = self.finger(seite)
                if beim_laden:
                    seite.route("**/api/uebersicht*", lambda r: wartend.append(r))
                wischen(".wochenliste", -150, loslassen=beim_laden)
                nachbar = seite.locator(".nachbar")
                expect(nachbar.locator(".sq").first).to_be_attached()
                if beim_laden:
                    self.angehalten(seite, wartend)
                seite.route("**/api/status*", lambda r: r.abort())
                seite.evaluate("""async () => { const {ansichtAbgleichen} = await import('/bestellung/index.js'); await ansichtAbgleichen(await statusLaden()); }""")
                expect(nachbar).to_have_text("Stand unbekannt")
                if beim_laden:
                    seite.unroute("**/api/uebersicht*")
                    for r in wartend:
                        r.abort()
                else:
                    self.loslassen("touchCancel")
                expect(nachbar).to_have_count(0)
                seite.context.close()

    def punkte(self, seite, *schritte):
        """Freie Folge von Berührungen, je Schritt (Art, Punkte der Finger)."""
        kanal = seite.context.new_cdp_session(seite)
        kanal.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})
        for art, *finger in schritte:
            kanal.send("Input.dispatchTouchEvent", {"type": art, "touchPoints": [{"x": x, "y": y, "id": n} for n, (x, y) in enumerate(finger)]})
            seite.wait_for_timeout(16)

    def test_bogen_nach_oben_und_zweiter_finger_blaettern_nicht(self):
        # Review PR #59: Beide Gesten beginnen seitlich und sprangen beim Loslassen um vier Wochen.
        self.kinder_anlegen()
        bogen = [("touchStart", (250, 560)), *(("touchMove", (250 - 8 * n, 560 - 3 * n)) for n in range(1, 4)),
                 *(("touchMove", (226 - 3.5 * n, 551 - 20 * n)) for n in range(1, 20)), ("touchEnd",)]
        zwei = [("touchStart", (120, 400)), *(("touchMove", (120 + 7 * n, 400)) for n in range(1, 4)), ("touchStart", (141, 400), (330, 500)),
                *(("touchMove", (141 + 11 * n, 400), (330 - 3 * n, 500)) for n in range(1, 12)), ("touchEnd",)]
        for name, schritte in (("bogen", bogen), ("zwei Finger", zwei)):
            with self.subTest(name):
                seite = self.liste()
                erste = seite.locator("[data-montag]").first
                start = erste.get_attribute("data-montag")
                seite.evaluate("() => { window.gezogen = false; new MutationObserver(() => { window.gezogen = true; }).observe(document.querySelector('.wochenliste'), {attributeFilter: ['style']}); }")
                self.punkte(seite, *schritte)
                self.ruhe(seite)
                self.assertTrue(seite.evaluate("window.gezogen"))  # die Geste hat wirklich als Wischen begonnen
                self.assertEqual(self.lage(seite), ["", "", 0])
                expect(erste).to_have_attribute("data-montag", start)
                self.assertFalse(seite.evaluate("async () => (await import('/bestellung/index.js')).zustand.laedt"))

    def test_vergroesserte_seite_verschiebt_der_finger_statt_zu_blaettern(self):
        # Review PR #59: Bei 200 % war die rechte Hälfte der Liste mit einem Finger nicht mehr erreichbar.
        self.kinder_anlegen()
        seite = self.liste()
        kanal, erste = seite.context.new_cdp_session(seite), seite.locator("[data-montag]").first
        start = erste.get_attribute("data-montag")
        kanal.send("Emulation.setDeviceMetricsOverride", {"width": 375, "height": 760, "deviceScaleFactor": 1, "mobile": True})
        kanal.send("Emulation.setPageScaleFactor", {"pageScaleFactor": 2})
        seite.wait_for_function("() => visualViewport.scale === 2 && document.documentElement.classList.contains('vergroessert')")
        zug = [("touchStart", (300, 400)), *(("touchMove", (300 - 22 * n, 400)) for n in range(1, 10)), ("touchEnd",)]
        self.punkte(seite, *zug)
        seite.wait_for_function("() => visualViewport.offsetLeft > 50")
        self.ruhe(seite)
        expect(erste).to_have_attribute("data-montag", start)
        kanal.send("Emulation.setPageScaleFactor", {"pageScaleFactor": 1})
        seite.wait_for_function("() => !document.documentElement.classList.contains('vergroessert')")
        self.punkte(seite, *zug)  # wieder in normaler Größe: blättert
        expect(erste).to_have_attribute("data-montag", tage_spaeter(start, 28))

    def angehalten(self, seite, wartend):
        """Wartet, bis genau eine Anfrage an die Übersicht angehalten ist."""
        bis = time.monotonic() + 8
        while not wartend and time.monotonic() < bis:
            seite.wait_for_timeout(16)
        self.assertEqual(len(wartend), 1)

    NACHBAR = """() => { const n = document.querySelector('.nachbar'), f = document.querySelector('.wochenliste'); if (!n) return null;
      return {abstand: Math.round(n.getBoundingClientRect().left - f.getBoundingClientRect().right), text: n.innerText, quadrate: n.querySelectorAll('.sq').length, inert: n.inert}; }"""

    def test_nachbar_kommt_beim_ziehen_mit_herein_und_stoert_den_abgleich_nicht(self):
        self.kinder_anlegen()
        seite = self.liste()
        wischen, erste = self.finger(seite), seite.locator("[data-montag]").first
        start = erste.get_attribute("data-montag")
        wochen = seite.locator("[data-montag]").count()
        wischen(".wochenliste", -150, loslassen=False)
        self.gezogen(seite, -150)
        nachbar = seite.evaluate(self.NACHBAR)
        self.assertTrue(nachbar["inert"])
        self.assertTrue(0 <= nachbar["abstand"] <= 16, nachbar)  # Kante an Kante auf dem Würfel
        self.assertIn("KW 53", nachbar["text"])  # der nächste Zeitraum steht schon da, ohne dass etwas geladen wird
        # Er ist nur ein Bild: Kennungen gibt es weiter nur einmal, und der Abgleich sieht keine Abweichung.
        self.assertEqual(seite.locator("[data-montag]").count(), wochen)
        self.assertEqual(seite.evaluate("(() => { const ids = [...document.querySelectorAll('[id]')].map((e) => e.id); return ids.length - new Set(ids).size; })()"), 0)
        self.assertTrue(seite.evaluate("statusZeilenAktualisieren()"))
        self.assertEqual(seite.evaluate("async () => (await import('/bestellung/index.js')).zustand.von"), start)
        # Baut ein Abgleich die Ansicht unter dem Finger neu auf, hängt der Nachbar gleich wieder daneben.
        seite.evaluate("neuLaden()")
        self.loslassen("touchCancel")
        self.ruhe(seite)
        expect(seite.locator(".nachbar")).to_have_count(0)
        expect(erste).to_have_attribute("data-montag", start)

    def test_gescrollte_liste_steht_nach_dem_blaettern_an_der_stelle_des_nachbarn(self):
        self.kinder_anlegen()
        seite = self.liste()
        wischen, erste = self.finger(seite), seite.locator("[data-montag]").first
        start = erste.get_attribute("data-montag")
        seite.evaluate("scrollTo(0, 420)")
        wischen(".wochenblock:nth-child(3)", -150, loslassen=False)
        self.gezogen(seite, -150)
        oben = seite.evaluate("""() => { const n = document.querySelector('.nachbar'), gedreht = n.style.transform;
          n.style.transform = '';  // Platz ohne die Drehung: dort steht er nach dem Einrasten
          try { return n.querySelector('.wochenblock').getBoundingClientRect().top; } finally { n.style.transform = gedreht; } }""")
        self.loslassen()
        expect(erste).to_have_attribute("data-montag", tage_spaeter(start, 28))
        self.ruhe(seite)
        self.assertAlmostEqual(seite.evaluate("document.querySelector('.wochenliste .wochenblock').getBoundingClientRect().top"), oben, delta=1)

    def test_nachbar_ausserhalb_des_geladenen_fensters_zeigt_erst_nach_der_antwort_einen_stand(self):
        self.kinder_anlegen()
        seite = self.liste()
        wischen, wartend, erste = self.finger(seite), [], seite.locator("[data-montag]").first
        start = erste.get_attribute("data-montag")
        seite.route("**/api/uebersicht*", lambda route: wartend.append(route))
        wischen(".wochenliste", 150, loslassen=False)
        expect(seite.locator(".nachbar")).to_have_text("02.11. bis 27.11. wird geladen …")
        self.angehalten(seite, wartend)
        self.assertEqual(seite.evaluate(self.NACHBAR)["quadrate"], 0)
        wartend.pop().continue_()
        expect(seite.locator(".nachbar .wochenblock")).to_have_count(4)
        self.loslassen()
        self.angehalten(seite, wartend)
        wartend.pop().continue_()
        expect(erste).to_have_attribute("data-montag", tage_spaeter(start, -28))
        expect(seite.locator(".nachbar")).to_have_count(0)

    def test_langsames_laden_laesst_den_nachbarn_stehen(self):
        self.kinder_anlegen()
        seite = self.liste()
        wischen, wartend, erste = self.finger(seite), [], seite.locator("[data-montag]").first
        start = erste.get_attribute("data-montag")
        seite.route("**/api/uebersicht*", lambda route: wartend.append(route))
        wischen(".wochenliste", -150)
        self.angehalten(seite, wartend)
        seite.wait_for_function("() => document.querySelector('#aktion').disabled && !document.querySelector('.nachbar').getAnimations().length")
        self.assertEqual(seite.evaluate("Math.round(document.querySelector('.nachbar').getBoundingClientRect().left)"), 16)  # eingerastet, wo gleich die Liste steht
        wischen(".wochenwahl-mitte", -150)  # solange geladen wird, blättert nichts doppelt
        self.assertEqual(len(wartend), 1)
        wartend.pop().continue_()
        expect(erste).to_have_attribute("data-montag", tage_spaeter(start, 28))
        expect(seite.locator(".nachbar")).to_have_count(0)

    def test_ladefehler_nennt_den_grund_und_nichts_bleibt_verschoben(self):
        self.kinder_anlegen()
        seite = self.liste()
        seite.route("**/api/uebersicht*", lambda route: route.abort())
        self.finger(seite)(".wochenliste", -150)
        expect(seite.get_by_role("button", name="Erneut laden")).to_be_visible()
        expect(seite.locator(".nachbar")).to_have_count(0)

    def test_bewegung_reduzieren_blendet_nur_ueber(self):
        self.kinder_anlegen()
        seite = self.liste()
        seite.emulate_media(reduced_motion="reduce")
        wischen, erste = self.finger(seite), seite.locator("[data-montag]").first
        start = erste.get_attribute("data-montag")
        seite.evaluate("""() => { window.schritte = []; const alt = Element.prototype.animate;
          Element.prototype.animate = function (...a) { window.schritte.push(JSON.stringify(a[0])); return alt.apply(this, a); }; }""")
        wischen(".wochenliste", -150, loslassen=False)
        self.assertEqual(self.lage(seite)[0], "")
        self.loslassen()
        expect(erste).to_have_attribute("data-montag", tage_spaeter(start, 28))
        self.assertNotIn("translate", " ".join(seite.evaluate("window.schritte")))


class WischenTafel(Bestellansicht):
    """Dasselbe mit Detailtafel (LunchLoop): Bewegt wird die Tafel, die Übersicht darunter bleibt stehen."""

    def test_tafel_blaettert_um_eine_woche(self):
        self.kinder_anlegen()
        seite = self.seite("handy")
        tag = seite.locator("[data-zeile]").first
        start = tag.get_attribute("data-zeile")
        seite.evaluate("scrollTo(0, 0)")
        seite.locator('input[id^="w-"]').first.check()
        Wischen.finger(self, seite)(".tafel-rahmen", -150, loslassen=False)
        expect(seite.locator(".nachbar .tafel-rahmen")).to_have_count(1)
        self.assertTrue(seite.evaluate("statusZeilenAktualisieren()"))
        self.loslassen()
        expect(tag).to_have_attribute("data-zeile", start.split("|")[0] + "|" + tage_spaeter(start.split("|")[1], 7))
        Wischen.ruhe(self, seite)
        self.assertEqual(Wischen.lage(self, seite, ".tafel-rahmen"), ["", "", 0])
        self.assertEqual(seite.evaluate("document.documentElement.scrollWidth"), 375)

    def test_hoeherer_nachbar_bleibt_in_der_karte(self):
        # Review PR #60: Am Donnerstag zeigt die laufende Woche zwei Tage, die nächste fünf; die Zeilen lagen über den Knöpfen darunter.
        self.kinder_anlegen()
        seite = self.seite("handy")
        seite.evaluate("scrollTo(0, 0)")
        Wischen.finger(self, seite)(".tafel-rahmen", -150, loslassen=False)
        expect(seite.locator(".nachbar .tafel-rahmen")).to_have_count(1)
        Wischen.gezogen(self, seite, -150, "#wochenkarte > .tafel-rahmen")
        seite.locator(".nachbar").evaluate("(n) => Object.assign(n.style, {minHeight: '3000px', transform: '', opacity: 1, pointerEvents: 'auto'})")
        frei = seite.evaluate("""() => { const k = document.querySelector('#wochenkarte').getBoundingClientRect(), n = document.querySelector('.nachbar');
          n.inert = false; scrollTo(0, k.bottom - innerHeight / 2);
          const u = document.querySelector('#wochenkarte').getBoundingClientRect().bottom, trifft = (y) => !!document.elementFromPoint(187, y)?.closest('.nachbar'); return [trifft(u - 30), trifft(u + 30)]; }""")
        self.assertEqual(frei, [True, False])
        self.loslassen("touchCancel")

    def test_zu_breite_tafel_scrollt_seitlich_statt_zu_blaettern(self):
        # Review PR #59: Mit vier Kindern war der Status des letzten Kindes quer am Handy nicht mehr erreichbar.
        self.kinder_anlegen()
        for kind in ("carla", "david"):
            self.dienst.kind_speichern({"kind": kind, "name": kind.title(), "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": f"{kind}-test", "kennwort": f"kennwort-{kind}"})
        rahmen.abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), rahmen.JETZT, None, [MONTAG])
        seite = self.seite("handy")
        seite.set_viewport_size({"width": 667, "height": 1400})  # hoch genug, dass die Tafel ganz zu sehen ist
        tafel, tag = seite.locator(".tafel-rahmen"), seite.locator("[data-zeile]").first
        expect(tafel).to_have_class(re.compile(r"\bbreit\b"))
        start = tag.get_attribute("data-zeile")
        seite.evaluate("scrollTo(0, 0)")
        wischen = Wischen.finger(self, seite)
        wischen(".tafel-rahmen", -150)
        seite.wait_for_function("() => document.querySelector('.tafel-rahmen').scrollLeft > 10")
        Wischen.ruhe(self, seite)
        expect(tag).to_have_attribute("data-zeile", start)
        seite.set_viewport_size({"width": 375, "height": 1400})  # passt wieder in den Rahmen: blättert
        expect(tafel).not_to_have_class(re.compile(r"\bbreit\b"))
        seite.evaluate("scrollTo(0, 0)")
        wischen(".tafel-rahmen", -150)
        expect(tag).to_have_attribute("data-zeile", start.split("|")[0] + "|" + tage_spaeter(start.split("|")[1], 7))


class Planhinweis(Bestellansicht):
    """Feld planhinweis je Tag: Der Dienst einer App liefert ihn mit der Übersicht (LunchLoop nicht, deshalb hier in die Antwort eingesetzt)."""

    def setUp(self):
        super().setUp()
        self.hinweise = {}

    def einsetzen(self, kontext):
        kontext.route("**/api/uebersicht*", lambda route: hinweise_einsetzen(route, self.hinweise))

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

    def test_gemeinsamer_schliesstag_zeigt_die_hinweise_und_bleibt_nicht_waehlbar(self):
        self.kinder_anlegen()
        for k in self.dienst.kinder_json():
            self.dienst.kind_speichern({"kind": k["id"], "name": k["name"], "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": k["benutzer"],
                                        "zuordnung": k["zuordnung"], "wochentage_aus": ["di"]})
        hinweise = {"anna|2026-12-08": "Keine Betreuung (Schließtag)", "ben|2026-12-08": "Keine Betreuung (Schließtag)"}
        for breite in rahmen.BREITEN:
            with self.subTest(breite=breite):
                self.hinweise = dict(hinweise)
                seite = self.seite(breite, vorbereiten=self.einsetzen)
                zeile = seite.locator("table.tafel tbody tr", has=seite.locator("[data-planhinweis]"))
                expect(zeile).to_have_count(1)
                for schluessel in hinweise:
                    expect(seite.locator(f'[data-planhinweis="{schluessel}"]')).to_be_visible()
                expect(zeile.locator("[data-zeile]")).to_have_count(0)
                expect(zeile.locator("input:enabled")).to_have_count(0)
                self.assertTrue(seite.evaluate("statusZeilenAktualisieren()"))  # kein ständiger Neuaufbau
                self.assertEqual(seite.evaluate("wochenTage('nicht_bestellt').filter((t) => t.schluessel.endsWith('2026-12-08')).length"), 0)
                self.hinweise = {}
                seite.evaluate("async () => { if (!await statusZeilenAktualisieren()) await neuLaden(); }")
                expect(seite.locator("[data-planhinweis]")).to_have_count(0)
                expect(zeile).to_have_count(0)


class Wochenende(Bestellansicht):
    """Betreuungstage am Samstag oder Sonntag gibt es in homebase (Review homebase PR #67); hier sind sie in die Antwort der Übersicht eingesetzt."""

    SAMSTAG = "2026-12-12"

    def setUp(self):
        super().setUp()
        self.wochenendtage = {self.SAMSTAG}

    def einsetzen(self, kontext):
        def antworten(route):
            antwort = route.fetch()
            daten = antwort.json()
            for kind in daten["kinder"]:
                for tag in kind["tage"]:
                    if kind["id"] == "anna" and tag["datum"] in self.wochenendtage:
                        tag.update(gewaehlt=True, status="nicht_bestellt", frist_bestellen_vorbei=False)
            route.fulfill(response=antwort, json=daten)
        kontext.route("**/api/uebersicht*", antworten)

    def test_uebersicht_zeigt_und_waehlt_den_betreuungstag_am_samstag(self):
        self.kinder_anlegen()
        gewaehlt = "[...document.querySelectorAll('[data-quadrat].gewaehlt')].map((q) => q.dataset.quadrat)"
        woche = [f"anna|2026-12-{tag:02d}" for tag in range(7, 13)]
        for breite in rahmen.BREITEN:
            with self.subTest(breite=breite):
                seite = self.seite(breite, vorbereiten=self.einsetzen)
                samstag = seite.locator(f'[data-quadrat="anna|{self.SAMSTAG}"]')
                expect(samstag).to_have_attribute("aria-disabled", "false")
                expect(seite.locator(f'[data-quadrat="ben|{self.SAMSTAG}"]')).to_have_attribute("aria-disabled", "true")  # Ben hat samstags keine Betreuung
                kopf = seite.locator('[data-montag="2026-12-07"]')
                expect(kopf).to_contain_text("12.12.")
                self.assertRegex(kopf.get_attribute("aria-label"), r"bis 12\.12\..*Anna: Nicht bestellt 6; Ben: Nicht bestellt 5")
                wahl = seite.locator('button.wochenwahl[data-kind="anna"][data-woche="2026-12-07"]')
                wahl.click()
                expect(wahl).to_have_attribute("aria-pressed", "true")
                self.assertEqual(seite.evaluate(gewaehlt), woche)
                samstag.click()
                expect(wahl).to_have_attribute("aria-pressed", "mixed")
                self.assertEqual(seite.evaluate(gewaehlt), woche[:-1])
                # Andere Wochen bleiben bei fünf Tagen, und der Sonntag erscheint nirgends.
                expect(seite.locator('[data-quadrat="anna|2026-12-19"], [data-quadrat="anna|2026-12-13"]')).to_have_count(0)

    def test_marke_der_auswahl_verdeckt_nie_das_kuerzel(self):
        # Review PR #50: In den schmalen Quadraten am PC lag die Marke über dem zweiten Buchstaben des Menükürzels.
        # Mit Wochenende sind die Quadrate am PC am schmalsten.
        self.anbieter.bestellt.add(("anna", MONTAG))
        self.kinder_anlegen()
        seite = self.seite("pc", vorbereiten=self.einsetzen)
        expect(seite.locator('.mit-wochenende [data-quadrat="anna|2026-12-07"]')).to_have_count(1)
        seite.locator('[data-quadrat="anna|2026-12-07"]').click()
        for breite in (320, 375, 820, 850, 1000, 1280, 1600):
            seite.set_viewport_size({"width": breite, "height": 800})
            abstand = seite.locator('[data-quadrat="anna|2026-12-07"]').evaluate("""(q) => { q.querySelector('.menue-kuerzel').textContent = 'Al';
                const text = q.querySelector('.menue-kuerzel').getBoundingClientRect(), marke = q.querySelector('.wahl-marke').getBoundingClientRect();
                return Math.max(text.top - marke.bottom, marke.left - text.right); }""")
            self.assertGreaterEqual(abstand, 0, breite)

    def test_abgleich_zieht_wochenendtage_ausserhalb_der_offenen_woche_nach(self):
        # Codex-Review PR #46: Der Samstag einer anderen Woche blieb bis zum Neuladen unsichtbar, die Wochenwahl wählte ihn aber schon mit.
        self.kinder_anlegen()
        seite = self.seite("pc", vorbereiten=self.einsetzen)
        abgleichen = "async () => (await import('/bestellung/index.js')).ansichtAbgleichen(true)"
        samstag, kopf = seite.locator('[data-quadrat="anna|2026-12-19"]'), seite.locator('[data-montag="2026-12-14"]')
        expect(kopf).to_contain_text("18.12.")
        expect(samstag).to_have_count(0)
        self.wochenendtage.add("2026-12-19")
        seite.evaluate(abgleichen)
        expect(kopf).to_contain_text("19.12.")
        samstag.click()
        expect(samstag).to_have_attribute("aria-pressed", "true")
        self.wochenendtage.remove("2026-12-19")
        seite.evaluate(abgleichen)
        expect(samstag).to_have_count(0)
        expect(kopf).to_contain_text("18.12.")
        self.assertFalse(seite.evaluate("async () => (await import('/bestellung/index.js')).zustand.auswahl.has('anna|2026-12-19')"))  # der entfallene Tag bleibt nicht unsichtbar gewählt

    def test_samstag_und_sonntag_bleiben_beim_umbruch_rechts_zusammen(self):
        # Review PR #46: Der Sonntag rutschte allein nach links unter den Montag.
        self.kinder_anlegen()
        self.wochenendtage.add("2026-12-13")
        for breite in (320, 375, 768, 1280):
            with self.subTest(breite=breite):
                kontext = self.browser.new_context(viewport={"width": breite, "height": 900})
                self.addCleanup(kontext.close)
                self.einsetzen(kontext)
                seite = kontext.new_page()
                seite.goto(self.app.startadresse())
                kasten = {}
                for kind in ("anna", "ben"):
                    for tag in (11, 12, 13):
                        quadrat = seite.locator(f'[data-quadrat="{kind}|2026-12-{tag}"]')
                        quadrat.wait_for()
                        kasten[tag] = quadrat.bounding_box()
                    freitag, samstag, sonntag = kasten[11], kasten[12], kasten[13]
                    self.assertAlmostEqual(samstag["y"], sonntag["y"], delta=0.5)
                    self.assertGreater(sonntag["x"], samstag["x"])
                    self.assertLess(sonntag["x"] - samstag["x"] - samstag["width"], 5)
                    if samstag["y"] > freitag["y"] + 1:  # zweite Reihe: bündig mit dem Freitag darüber
                        self.assertAlmostEqual(sonntag["x"] + sonntag["width"], freitag["x"] + freitag["width"], delta=1.5)
                    else:
                        self.assertGreater(samstag["x"], freitag["x"])
                    if breite <= 768:
                        self.assertGreaterEqual(min(samstag["width"], sonntag["width"], samstag["height"]), 43.9)
                self.assertEqual(seite.evaluate("[...document.querySelectorAll('.wochenblock')].filter((b) => b.scrollWidth > b.clientWidth + 1).length"), 0)

    def test_ohne_gueltigen_stand_bleibt_der_vorgelesene_zeitraum(self):
        # Review PR #46: Sichtbar blieb „07.12.–12.12.“, der Vorleser nannte nur noch den Freitag.
        self.kinder_anlegen()
        seite = self.seite("pc", vorbereiten=self.einsetzen)
        kopf = seite.locator('[data-montag="2026-12-07"]')
        expect(kopf).to_contain_text("12.12.")
        seite.evaluate("async () => (await import('/bestellung/index.js')).ansichtAbgleichen(false)")
        self.assertRegex(kopf.get_attribute("aria-label"), r"07\.12\. bis 12\.12\.: Stand unbekannt")
        self.assertRegex(seite.locator('[data-montag="2026-12-14"]').get_attribute("aria-label"), r"bis 18\.12\.: Stand unbekannt")

    def test_sechs_tage_passen_in_den_block(self):
        self.kinder_anlegen()
        for breite in (320, 375, 768, 1280):
            with self.subTest(breite=breite):
                kontext = self.browser.new_context(viewport={"width": breite, "height": 900})
                self.addCleanup(kontext.close)
                self.einsetzen(kontext)
                seite = kontext.new_page()
                seite.goto(self.app.startadresse())
                seite.locator(f'[data-quadrat="anna|{self.SAMSTAG}"]').wait_for()
                groesse = seite.evaluate("""() => [...document.querySelectorAll(".wochenblock:has(.mit-wochenende) [data-quadrat]")]
                    .map((q) => q.getBoundingClientRect()).reduce((k, r) => [Math.min(k[0], r.width), Math.min(k[1], r.height)], [999, 999])""")
                self.assertGreaterEqual(min(groesse), 43.9 if breite <= 768 else 13.9, groesse)
                self.assertEqual(seite.evaluate("[...document.querySelectorAll('.wochenblock')].filter((b) => b.scrollWidth > b.clientWidth + 1).length"), 0)
                self.assertTrue(seite.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))


class Einbindung(Bestellansicht):
    """Aufrufe, wie eine andere App sie nach README.md macht: Start ohne Status, Abgleich ohne eigene Sperre."""

    def setUp(self):
        super().setUp()
        self.angehalten = None  # Liste: Übersichtsabfragen warten, bis der Test sie freigibt
        self.hinweise = {}

    def einsetzen(self, kontext):
        def uebersicht(route):
            if self.angehalten is not None:
                self.angehalten.append(route)
                return
            hinweise_einsetzen(route, self.hinweise)
        kontext.route("**/api/uebersicht*", uebersicht)

    def angehaltene(self, seite):
        """Die nächste angehaltene Übersichtsabfrage (jede Runde zum Browser stellt inzwischen eingetroffene Abfragen zu)."""
        ende = time.monotonic() + 8
        while not self.angehalten and time.monotonic() < ende:
            seite.evaluate("new Promise(requestAnimationFrame)")
        return self.angehalten.pop(0)

    def abgleichen(self, seite, ok=True):
        seite.evaluate("async (ok) => (await import('/bestellung/index.js')).ansichtAbgleichen(ok)", ok)

    def test_erste_ansicht_ohne_status_laedt_ihn_selbst_oder_meldet_den_fehler(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        erste_ansicht = """async () => {
            const {ansicht, zustand} = await import("/bestellung/index.js");
            zustand.status = null; zustand.von = null;  // wie vor der ersten Statusabfrage
            document.querySelector("#inhalt").replaceChildren();
            await ansicht(document.querySelector("#inhalt"));
        }"""
        seite.evaluate(erste_ansicht)
        expect(seite.locator("#wochenkarte")).to_be_visible()
        seite.route("**/api/status", lambda route: route.abort())
        seite.evaluate(erste_ansicht)
        expect(seite.locator("#inhalt [role=alert]")).to_contain_text("Der Stand von LunchLoop konnte nicht geladen werden")
        expect(seite.locator("#wochenkarte")).to_have_count(0)
        seite.unroute("**/api/status")
        seite.evaluate("history.replaceState(null, '', '#/woche')")  # ohne „hashchange“: Erst der Klick lädt neu
        seite.get_by_role("button", name="Erneut laden").click()
        expect(seite.locator("#wochenkarte")).to_be_visible()

    def test_abgleich_laesst_die_tafel_unter_der_vorschau_stehen_und_der_fokus_kehrt_zurueck(self):
        self.kinder_anlegen()
        seite = self.seite("pc", vorbereiten=self.einsetzen)
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.evaluate("window.ausloeser = document.querySelector('#aktion')")
        seite.locator("#aktion").focus()
        seite.keyboard.press("Enter")
        expect(seite.locator("#bestaetigen")).to_be_visible()
        self.hinweise = {"ben|2026-12-07": "Abholung klären"}
        abfragen = []
        seite.on("request", lambda anfrage: abfragen.append(anfrage.url) if "/api/uebersicht" in anfrage.url else None)
        self.abgleichen(seite)
        self.assertEqual(abfragen, [])  # weder ein Vergleich noch ein Neuaufbau
        self.assertTrue(seite.evaluate("ausloeser.isConnected"))
        expect(seite.locator("[data-planhinweis]")).to_have_count(0)
        expect(seite.locator("#bestaetigen")).to_be_visible()
        seite.keyboard.press("Escape")
        expect(seite.locator("[data-planhinweis]")).to_have_text(["Abholung klären"])  # nach dem Schließen nachgeholt
        expect(seite.locator("#aktion")).to_be_focused()
        expect(seite.locator('[id="w-anna|2026-12-07"]')).to_be_checked()
        seite.keyboard.press("Enter")
        expect(seite.locator("#bestaetigen")).to_be_visible()
        self.abgleichen(seite, ok=False)  # ein fehlgeschlagener Abruf wirkt auch unter der Vorschau
        expect(seite.locator('[data-zeile="anna|2026-12-07"]')).to_contain_text("Stand unbekannt")
        expect(seite.locator("dialog[open]")).to_contain_text("Die Vorschau ist nicht mehr aktuell")
        self.assertEqual(self.anbieter.gesendet, [])

    def test_oeffnet_sich_ein_fenster_waehrend_der_abfrage_wird_der_neuaufbau_nachgeholt(self):
        self.kinder_anlegen()
        seite = self.seite("pc", vorbereiten=self.einsetzen)
        seite.locator('[data-wochentag="mo"]').uncheck()  # Cleo isst nur montags: Der Tafel fehlt keine Zeile, nur der Kopf des neuen Kindes
        seite.evaluate("window.karte = document.querySelector('#wochenkarte')")
        self.dienst.kind_speichern({"kind": "cleo", "name": "Cleo", "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": "cleo-test",
                                    "kennwort": "kennwort-cleo", "wochentage": ["mo"]})
        self.angehalten = []
        seite.evaluate("import('/bestellung/index.js').then((m) => { window.fertig = m.ansichtAbgleichen(true).then(() => 'fertig'); })")
        seite.evaluate("async () => (await import('/bestellung/index.js')).fensterOeffnen('Beispiel')")
        abfrage, self.angehalten = self.angehaltene(seite), None
        abfragen = []
        seite.on("request", lambda anfrage: abfragen.append(anfrage.url) if "/api/uebersicht" in anfrage.url else None)
        abfrage.continue_()
        self.assertEqual(seite.evaluate("fertig"), "fertig")
        seite.evaluate("fetch('/api/status').then((a) => a.json())")  # eine Runde zum Dienst: Ein Neuaufbau hätte jetzt begonnen
        self.assertEqual(abfragen, [])
        self.assertTrue(seite.evaluate("karte.isConnected"))
        seite.keyboard.press("Escape")
        expect(seite.locator('[data-guthaben="cleo"]')).to_be_visible()  # das neue Kind geht nicht verloren

    def test_oeffnet_sich_ein_fenster_waehrend_des_neuaufbaus_bleibt_die_tafel_stehen(self):
        self.anbieter.zeilen = {"Vegetarische Alternative": ("Gemüsebratling", 360)}
        self.kinder_anlegen()
        for fenster, ausloeser in (("fenster", "#aktion"), ("fenster", '[data-menue-wahl="anna|2026-12-07"]'), ("kalender", "#eigener-zeitraum")):
            with self.subTest(ausloeser=ausloeser):
                self.hinweise = {}
                seite = self.seite("pc", vorbereiten=self.einsetzen)
                seite.locator('[id="w-anna|2026-12-07"]').check()
                seite.evaluate("(auswahl) => { window.ausloeser = document.querySelector(auswahl); }", ausloeser)
                self.hinweise = {"ben|2026-12-07": "Abholung klären"}
                self.angehalten = []
                seite.evaluate("import('/bestellung/index.js').then((m) => { window.fertig = m.ansichtAbgleichen(true).then(() => 'fertig'); })")
                hinweise_einsetzen(self.angehaltene(seite), self.hinweise)  # der Vergleich findet eine Abweichung, der Neuaufbau fragt noch einmal
                neuaufbau = self.angehaltene(seite)
                self.angehalten = None
                seite.locator(ausloeser).focus()
                seite.keyboard.press("Enter")
                expect(seite.locator(f"#{fenster}[open]")).to_be_visible()
                hinweise_einsetzen(neuaufbau, self.hinweise)
                self.assertEqual(seite.evaluate("fertig"), "fertig")
                self.assertTrue(seite.evaluate("ausloeser.isConnected"))
                seite.keyboard.press("Escape")
                expect(seite.locator("[data-planhinweis]")).to_have_text(["Abholung klären"])
                expect(seite.locator(ausloeser)).to_be_focused()

    def test_jedes_bedienelement_behaelt_den_fokus_beim_neuaufbau(self):
        self.anbieter.zeilen = {"Vegetarische Alternative": ("Gemüsebratling", 360)}
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('#zeitraum-wahl input[value="2"]').check()
        seite.locator('[data-woche="2026-12-14"]').first.wait_for()
        seite.locator('[id="w-anna|2026-12-07"]').check()
        verwechselbar = seite.evaluate("""async () => {
            const {fokusMerken} = await import("/bestellung/fenster.js");
            return [...document.querySelectorAll("#inhalt :is(a, button, input, select, summary, [tabindex])")].filter((e) => !e.disabled && e.checkVisibility())
              .filter((e) => { const gemerkt = fokusMerken(e); return !gemerkt || document.querySelectorAll(gemerkt).length !== 1; }).map((e) => e.outerHTML.slice(0, 200));
        }""")
        self.assertEqual(verwechselbar, [])  # jedes Element lässt sich nach dem Neuaufbau eindeutig wiederfinden
        for auswahl in ('[data-menue-wahl="ben|2026-12-08"]', '[data-quadrat="ben|2026-12-08"]', '[data-montag="2026-12-07"]', '[data-kind-chip="ben"]',
                        '[name="spanne"][value="2"]', '[aria-label="2 Wochen weiter"]', "#eigener-zeitraum"):
            with self.subTest(auswahl=auswahl):
                element = seite.locator(auswahl)
                element.focus()
                element.evaluate("(e) => { window.vorher = e; }")
                seite.evaluate("neuLaden()")
                self.assertFalse(seite.evaluate("vorher.isConnected"))
                expect(element).to_be_focused()

    def test_fokus_kehrt_zum_ausloeser_zurueck_auch_wenn_die_tafel_ersetzt_wurde(self):
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.locator('[id="w-anna|2026-12-07"]').check()
        seite.locator("#aktion").focus()
        seite.keyboard.press("Enter")
        expect(seite.locator("#bestaetigen")).to_be_visible()
        seite.evaluate("neuLaden()")  # von der App ausdrücklich angefordert, etwa nach einer Bestellung
        seite.keyboard.press("Escape")
        expect(seite.locator("dialog[open]")).to_have_count(0)
        expect(seite.locator("#aktion")).to_be_focused()


if __name__ == "__main__":
    unittest.main()


class HandyKompakt(Bestellansicht):
    """Rückmeldung des Nutzers vom 23.12.2026: Filter zusammengeklappt, schwebende Aktionsleiste, Felder zum Antippen statt Kästchen."""

    def schmal(self, breite=320):
        seite = self.seite("handy")
        seite.set_viewport_size({"width": breite, "height": 640})
        return seite

    def test_filter_nennt_die_wahl_und_bleibt_beim_neuaufbau_offen(self):
        self.kinder_anlegen()
        seite = self.seite("handy")
        knopf, zwei_wochen = seite.locator("#filter-umschalten"), seite.get_by_role("radio", name="2 Wochen", exact=True)
        expect(knopf).to_have_text("1 Woche · Anna, Ben · Mo–Fr")
        expect(zwei_wochen).to_be_hidden()
        knopf.click()
        expect(knopf).to_have_attribute("aria-expanded", "true")
        zwei_wochen.check()
        expect(knopf).to_have_text("2 Wochen · Anna, Ben · Mo–Fr")
        self.assertLess(seite.locator(".filterzeile").bounding_box()["height"], 240)  # Zeitraum und Wochentage ohne Lücken untereinander
        expect(zwei_wochen).to_be_visible()  # die Tafel wurde neu aufgebaut, die Wahl bleibt offen
        seite.get_by_role("checkbox", name="Ben", exact=True).uncheck()
        seite.get_by_role("checkbox", name="Mi", exact=True).uncheck()
        expect(knopf).to_have_text("2 Wochen · Anna · Mo, Di, Do, Fr")
        knopf.click()
        expect(zwei_wochen).to_be_hidden()
        expect(seite.locator('[data-zeile="anna|2026-12-09"]')).to_have_count(0)  # zugeklappt gilt die Wahl weiter
        expect(self.seite("pc").locator("#filter-umschalten")).to_be_hidden()

    def test_aktionsleiste_schwebt_niedrig_ueber_der_navigation_und_verdeckt_das_ende_nicht(self):
        self.anbieter.bestellt.add(("anna", MONTAG))
        self.kinder_anlegen()
        for breite in (320, 375):
            with self.subTest(breite=breite):
                seite = self.schmal(breite)
                for tag in ("anna|2026-12-07", "ben|2026-12-07"):
                    seite.locator(f'[id="w-{tag}"]').check()
                for ziel in ("0", "document.body.scrollHeight"):
                    seite.evaluate(f"scrollTo(0, {ziel})")
                    leiste, navigation = seite.locator(".auswahlleiste").bounding_box(), seite.locator(".navigation").bounding_box()
                    self.assertLessEqual(leiste["height"], 76)
                    self.assertGreater(leiste["y"], 0)
                    self.assertLessEqual(leiste["y"] + leiste["height"], navigation["y"])
                ende = seite.locator(".ueberblick").bounding_box()
                self.assertLessEqual(ende["y"] + ende["height"], leiste["y"])
                seite.locator("#aktion-menue").click()
                seite.wait_for_function("() => document.getAnimations().length === 0")
                menue = seite.locator("#aktionsmenue").bounding_box()
                self.assertGreaterEqual(menue["y"], 0)
                self.assertLessEqual(menue["y"] + menue["height"], leiste["y"])
                self.assertTrue(seite.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def test_felder_sind_kompakt_und_nennen_stand_und_vorhaben(self):
        self.anbieter.bestellt.add(("anna", MONTAG))
        self.kinder_anlegen()
        seite = self.schmal()
        text = lambda tag: seite.locator(f'[data-zeile="{tag}"] .status').evaluate("(s) => getComputedStyle(s, '::after').content.replace(/[\"\u00ad]/g, '').replace(/^attr.*/, s.dataset.kurz)")
        self.assertEqual([text("anna|2026-12-07"), text("ben|2026-12-07")], ["bestellt", "offen"])
        for tag in ("anna|2026-12-07", "ben|2026-12-07"):
            feld = seite.locator(f'[data-zeile="{tag}"] .tag-wahl')
            box = feld.bounding_box()
            self.assertGreaterEqual(min(box["width"], box["height"]), 44)
            feld.click()
            expect(seite.locator(f'[id="w-{tag}"]')).to_be_checked()
        self.assertEqual([text("anna|2026-12-07"), text("ben|2026-12-07")], ["abbestellen", "bestellen"])
        seite.evaluate("zeilenUnbekannt()")
        expect(seite.locator('[data-zeile="ben|2026-12-08"] .status')).to_have_attribute("data-kurz", "unbekannt")
        for tag in ("anna|2026-12-07", "ben|2026-12-07"):  # auch gewählte Felder nennen dann den Stand und nicht mehr das Vorhaben
            self.assertEqual(text(tag), "unbekannt")
            expect(seite.locator(f'[id="w-{tag}"]')).to_be_checked()
            expect(seite.locator(f'[data-zeile="{tag}"] .status .symbol')).to_be_visible()
        expect(seite.locator('[data-zeile="ben|2026-12-08"] .status-text')).to_have_text("Stand unbekannt")

    def test_felder_bleiben_mit_vielen_kindern_breit_genug(self):
        kinder = [("anna", "Anna"), ("ben", "Ben"), ("cleo", "Cleo"), ("dario", "Dario"), ("emil", "Emil")]
        for anzahl in (3, 4, 5):
            for kind, name in kinder[:anzahl]:
                self.dienst.kind_speichern({"kind": kind, "name": name, "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": f"{kind}-test", "kennwort": f"kennwort-{kind}"})
            rahmen.abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), rahmen.JETZT, None, [MONTAG])
            for breite in (320, 390):
                with self.subTest(kinder=anzahl, breite=breite):
                    seite = self.schmal(breite)
                    self.assertTrue(seite.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                    for i, (kind, name) in enumerate(kinder[:anzahl]):
                        box = seite.locator(f'[data-zeile="{kind}|2026-12-07"] .tag-wahl').bounding_box()
                        self.assertGreaterEqual(min(box["width"], box["height"]), 44, kind)
                        kopf = seite.locator(".tafel thead th").nth(i + 1).bounding_box()
                        self.assertLessEqual(kopf["x"], box["x"] + 1)  # das Feld steht unter dem Namen seines Kinds
                        self.assertGreaterEqual(kopf["x"] + kopf["width"], box["x"] + box["width"] - 1)
                    tag = seite.locator('[id="w-anna|2026-12-07"]')
                    tag.check()
                    expect(tag).to_be_checked()

    def test_jede_beruehrungsflaeche_misst_mindestens_44_px(self):
        """Gemessen wird, was ein Finger trifft (auch vergrößerte Flächen und Beschriftungen). Der Wochenbuchstabe der Übersicht ist schmaler (DESIGN.md)."""
        self.anbieter.zeilen = {"Vegetarische Alternative": ("Gemüsebratling", 360)}  # mit Menü-Knopf in jedem Feld
        self.kinder_anlegen()
        rahmen.abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), rahmen.JETZT, None, [MONTAG + rahmen.timedelta(days=7)])
        zu_klein = """(bereich) => {
            const trifft = (e, x, y) => { const t = document.elementFromPoint(x, y); return !!t && (e.contains(t) || (!!t.closest("label") && t.closest("label") === e.closest("label"))); };
            const weit = (e, x, y, dx, dy) => { let n = 0; while (n < 44 && trifft(e, x + dx * (n + 1), y + dy * (n + 1))) n++; return n; };
            const klein = [];
            for (const e of document.querySelectorAll(".bestellung :is(button, input, a)")) {
                if (e.disabled || !e.closest(bereich) || e.matches("button.wochenwahl, .sq") || !e.checkVisibility({visibilityProperty: true})) continue;
                e.scrollIntoView({block: "center"});
                const r = e.getBoundingClientRect(), x = r.x + r.width / 2, y = r.y + r.height / 2;
                const breite = weit(e, x, y, -1, 0) + weit(e, x, y, 1, 0) + 1, hoehe = weit(e, x, y, 0, -1) + weit(e, x, y, 0, 1) + 1;
                if (Math.min(breite, hoehe) < 43) klein.push(`${e.getAttribute("aria-label") || e.id || e.textContent}: ${breite} × ${hoehe}`);  // 43: gezählt wird in ganzen Pixeln ab der Mitte
            }
            return klein;
        }"""
        for breite in (320, 390):
            with self.subTest(breite=breite):
                seite = self.schmal(breite)
                seite.locator('[id="w-anna|2026-12-07"]').check()
                self.zur_woche(seite, "2026-12-14")
                self.assertGreater(seite.locator("#inhalt .gruppenkasten").count(), 5)
                self.assertGreater(seite.locator(".menue-chip").count(), 5)
                self.assertIn("Menü", seite.locator(".menue-name").first.evaluate("(e) => getComputedStyle(e, '::before').content"))  # das Kürzel ist erklärt
                self.assertEqual(seite.evaluate(zu_klein, "#inhalt"), [])
                seite.locator("#filter-umschalten").click()
                self.assertEqual(seite.evaluate(zu_klein, "#filterfeld"), [])  # es liegt über dem übrigen Inhalt

    GEKUERZT = """() => [...document.querySelectorAll(".auswahl-text, .auswahl-text *, .gericht-zeile, .gericht-je-kind")]
        .filter((e) => e.checkVisibility() && !e.closest(".nur-vorleser, .zeitraum") && ((e.id !== "auswahlsumme" && e.scrollWidth > e.clientWidth + 1) || e.scrollHeight > e.clientHeight + 4) && getComputedStyle(e).overflow !== "visible")
        .map((e) => e.id || e.className)"""

    def mit_uebersicht(self, aendern):
        """Öffnet die Handyansicht mit einer veränderten Übersicht (erfundene Daten)."""
        def antworten(route):
            antwort = route.fetch()
            daten = antwort.json()
            aendern({k["id"]: {t["datum"]: t for t in k["tage"]} for k in daten["kinder"]})
            route.fulfill(response=antwort, body=json.dumps(daten))
        return self.seite("handy", vorbereiten=lambda kontext: kontext.route("**/api/uebersicht*", antworten))

    def test_leiste_nennt_alle_kinder_vollstaendig_und_verdeckt_das_ende_nicht(self):
        for kind, name in (("anna", "Anna"), ("anton", "Anton"), ("ben", "Ben"), ("cleo", "Cleo")):
            self.dienst.kind_speichern({"kind": kind, "name": name, "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": f"{kind}-test", "kennwort": f"kennwort-{kind}"})
        self.anbieter.bestellt.update({(kind, MONTAG + rahmen.timedelta(days=i)) for kind in ("anna", "anton", "ben", "cleo") for i in range(5)})
        rahmen.abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), rahmen.JETZT, None, [MONTAG, MONTAG + rahmen.timedelta(days=7)])
        for breite in (320, 390):
            with self.subTest(breite=breite):
                seite = self.schmal(breite)
                self.assertEqual(seite.evaluate(self.GEKUERZT), [])
                seite.evaluate("spanneSetzen(4)")
                seite.locator("tr.wochenzeile").nth(3).wait_for()
                seite.get_by_label("Alle angezeigten Tage wählen").check()
                seite.evaluate("aktionModusWaehlen('bestellen')")
                for name in ("Ann ", "Ant ", "B ", "C "):  # eindeutig auch bei gleichem Anfangsbuchstaben
                    expect(seite.locator(".name-kurz").get_by_text(name.strip(), exact=True)).to_be_visible()
                seite.wait_for_function("() => document.getAnimations().length === 0")
                self.assertEqual(seite.evaluate(self.GEKUERZT), [])
                seite.evaluate("scrollTo(0, document.body.scrollHeight)")
                ende, leiste = seite.locator(".ueberblick").bounding_box(), seite.locator(".auswahlleiste").bounding_box()
                self.assertLessEqual(ende["y"] + ende["height"], leiste["y"])
                self.assertLessEqual(leiste["height"], 132)

    def test_jedes_feld_nennt_sein_kind_auch_bei_langen_und_aehnlichen_namen(self):
        for kind, name in (("anna", "Anna-Lena"), ("marie", "Anna-Marie"), ("max", "Maximilian")):
            self.dienst.kind_speichern({"kind": kind, "name": name, "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": f"{kind}-test", "kennwort": f"kennwort-{kind}"})
        rahmen.abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), rahmen.JETZT, None, [MONTAG + rahmen.timedelta(days=7 * n) for n in range(4)])
        for breite in (320, 390):
            with self.subTest(breite=breite):
                seite = self.schmal(breite)
                seite.evaluate("spanneSetzen(4)")
                seite.locator("tr.wochenzeile").nth(3).wait_for()
                self.assertEqual(seite.locator(".kindname").evaluate_all("(k) => k.filter((e) => e.scrollWidth > e.clientWidth || getComputedStyle(e).textOverflow === 'ellipsis').map((e) => e.textContent)"), [])
                letzte = seite.locator("tr:has([data-zeile$='2026-12-30'])")
                letzte.scroll_into_view_if_needed()  # hier ist der Kopf mit den Namen längst aus dem Bild
                self.assertEqual(letzte.locator(".zellkind").evaluate_all("(z) => z.filter((e) => e.checkVisibility()).map((e) => e.textContent)"), ["AL", "AM", "M"])
                seite.locator('[id="w-anna|2026-12-07"]').check()
                # Das Kürzel verdeckt weder das Zeichen noch den Text des Felds und ragt nicht hinaus.
                self.assertEqual(seite.evaluate("""() => [...document.querySelectorAll(".zelle")].filter((z) => {
                    const k = z.querySelector(".zellkind").getBoundingClientRect(), s = z.querySelector(".status .symbol").getBoundingClientRect(), f = z.querySelector(".tag-wahl").getBoundingClientRect();
                    return k.right > f.right || (s.width && k.right > s.left && k.bottom > s.top + 1);
                }).map((z) => z.dataset.zeile)"""), [])
                self.assertTrue(seite.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    # Sichtbare Texte, die über ihr Feld (Knopf, Zelle, Titel, Leiste) oder den Bildschirm hinausragen oder von einem Rahmen abgeschnitten werden.
    UEBERLAUF = """() => {
        const funde = new Set(), lauf = document.createTreeWalker(document.querySelector("#inhalt"), NodeFilter.SHOW_TEXT);
        while (lauf.nextNode()) {
            const e = lauf.currentNode.parentElement;
            if (!lauf.currentNode.textContent.trim() || !e.checkVisibility({visibilityProperty: true}) || e.closest(".nur-vorlesen, .nur-vorleser, .zeitraum, .status-text, .chip-wort, dialog") || getComputedStyle(e).fontSize === "0px") continue;
            const bereich = document.createRange(); bereich.selectNodeContents(lauf.currentNode);
            const feld = (e.closest(".wochenwahl-mitte, button, label, th, td, .auswahl-text, .karte") || document.body).getBoundingClientRect();
            for (const r of bereich.getClientRects()) if (r.width && (r.left < feld.left - 1 || r.right > feld.right + 1 || r.top < feld.top - 3 || r.bottom > feld.bottom + 3 || r.right > innerWidth)) funde.add(lauf.currentNode.textContent.trim());
        }
        return [...funde];
    }"""

    def test_kein_text_ragt_ueber_sein_feld_hinaus(self):
        self.anbieter.zeilen = {"Vegetarische Alternative": ("Gemüsebratling", 360)}
        self.kinder_anlegen()
        rahmen.abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), rahmen.JETZT, None, [MONTAG + rahmen.timedelta(days=7)])
        for breite in (320, 375, 430):
            seite = self.schmal(breite)
            seite.locator("#filter-umschalten").click()
            for montag in ("2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21"):  # diese, nächste, übernächste Woche und KW 52 (nicht abgerufen)
                with self.subTest(breite=breite, montag=montag):
                    self.zur_woche(seite, montag)
                    self.assertEqual(seite.evaluate(self.UEBERLAUF), [])
            seite.evaluate("spanneSetzen(12)")
            seite.locator("tr.wochenzeile").nth(11).wait_for()
            self.assertEqual(seite.evaluate(self.UEBERLAUF), [], breite)

    def test_zugeklappter_filter_zeigt_die_ganze_wahl(self):
        for kind, name in (("anna", "Annabelle"), ("max", "Maximilian")):
            self.dienst.kind_speichern({"kind": kind, "name": name, "projekt": "Testprojekt", "einrichtung": "KitaSonne", "benutzer": f"{kind}-test", "kennwort": f"kennwort-{kind}"})
        rahmen.abruf.mensamax_abrufen(self.dienst.speicher, self.dienst.geheim(), rahmen.JETZT, None, [MONTAG])
        seite = self.schmal()
        knopf = seite.locator("#filter-umschalten")
        knopf.click()
        seite.get_by_role("checkbox", name="Mi", exact=True).uncheck()
        knopf.click()
        expect(knopf).to_have_text("1 Woche · Annabelle, Maximilian · Mo, Di, Do, Fr")
        self.assertTrue(knopf.locator(".filtertext").evaluate("(e) => e.scrollWidth <= e.clientWidth && e.scrollHeight <= e.clientHeight"))

    def test_nicht_bestellbarer_tag_nennt_am_handy_den_vollen_grund(self):
        self.kinder_anlegen()

        def sperren(kinder):
            kinder["anna"]["2026-12-08"]["status"] = "nicht_bestellbar"
        seite = self.mit_uebersicht(sperren)
        feld = seite.locator('[data-zeile="anna|2026-12-08"] .status')
        self.assertEqual(feld.get_attribute("data-kurz").replace("\u00ad", ""), "noch nicht bestellbar")
        for breite in (320, 375):
            seite.set_viewport_size({"width": breite, "height": 640})
            self.assertTrue(feld.evaluate("(e) => e.scrollWidth <= e.clientWidth && e.scrollHeight <= e.clientHeight"), breite)

    def test_frist_vorbei_steht_lesbar_im_feld(self):
        self.anbieter.bestellt.add(("ben", MONTAG))
        self.kinder_anlegen()

        def vorbei(kinder):
            kinder["anna"]["2026-12-07"]["frist_bestellen_vorbei"] = True
            kinder["ben"]["2026-12-07"]["frist_abbestellen_vorbei"] = True
        seite = self.mit_uebersicht(vorbei)
        for kind in ("anna", "ben"):
            frist = seite.locator(f'[data-zeile="{kind}|2026-12-07"] .frist')
            expect(frist).to_have_text("Frist vorbei")
            self.assertGreaterEqual(frist.evaluate("(e) => parseFloat(getComputedStyle(e).fontSize)"), 11)
            feld = seite.locator(f'[data-zeile="{kind}|2026-12-07"]').bounding_box()
            box = frist.bounding_box()
            self.assertTrue(box["x"] >= feld["x"] and box["x"] + box["width"] <= feld["x"] + feld["width"], (box, feld))

    def test_lange_gerichte_und_preise_werden_nie_gekuerzt(self):
        self.kinder_anlegen()

        def lang(kinder):
            for kind in ("anna", "ben"):
                kinder[kind]["2026-12-07"]["gericht"] = "Kartoffelgratin mit Brokkoli, dazu gemischter Salat und Obst"
            kinder["anna"]["2026-12-08"]["gericht"] = "Vollkornnudeln mit Tomatensoße, dazu Rohkost"
        seite = self.mit_uebersicht(lang)
        expect(seite.locator(".gericht-zeile").first).to_have_text("Kartoffelgratin mit Brokkoli, dazu gemischter Salat und Obst · 3,80 €")
        expect(seite.locator('[data-gerichte="2026-12-08"]')).to_have_text(re.compile(r"^A: Vollkornnudeln mit Tomatensoße, dazu Rohkost · 3,80 €\s+B: Nudeln · 3,80 €$"))
        self.assertEqual(seite.evaluate(self.GEKUERZT), [])
        self.assertTrue(seite.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def test_verschiedene_gerichte_stehen_unter_dem_datum(self):
        self.kinder_anlegen()

        def anderes(route):
            antwort = route.fetch()
            daten = antwort.json()
            next(t for t in daten["kinder"][1]["tage"] if t["datum"] == "2026-12-07")["gericht"] = "Reis"
            route.fulfill(response=antwort, body=json.dumps(daten))
        seite = self.seite("handy", vorbereiten=lambda kontext: kontext.route("**/api/uebersicht*", anderes))
        expect(seite.locator('[data-gerichte="2026-12-07"]')).to_be_visible()
        expect(seite.locator('[data-gerichte="2026-12-07"]')).to_have_text(re.compile(r"^A: Nudeln · 3,80 €\s+B: Reis · 3,80 €$"))
        expect(seite.locator('[data-gerichte="2026-12-08"]')).to_be_hidden()

    def test_heute_und_auswahl_bleiben_zusammen_erkennbar(self):
        # Rückmeldungen des Nutzers vom 23.12.2026: Beide waren Rahmen und lagen übereinander; eine Füllung verdeckte den Stand darunter.
        heute = rahmen.JETZT.date().isoformat()
        self.anbieter.bestellt.add(("anna", MONTAG))
        self.kinder_anlegen()
        seite = self.seite("handy")
        aussehen = """(q) => ({flaeche: getComputedStyle(q).backgroundColor, rahmen: getComputedStyle(q).boxShadow,
          marke: q.querySelector('.wahl-marke path')?.getAttribute('d') || '', inhalt: q.textContent + [...q.querySelectorAll(':scope > .symbol path')].map((p) => p.getAttribute('d'))})"""
        quadrat = lambda datum: seite.locator(f'[data-quadrat="anna|{datum}"]')  # noqa: E731
        tage = {"heute": heute, "offen": "2026-12-04", "bestellt": "2026-12-07", "unbekannt": "2026-12-15"}
        vorher = {name: quadrat(datum).evaluate(aussehen) for name, datum in tage.items()}
        for datum in tage.values():
            quadrat(datum).click()
        seite.evaluate("Promise.all(document.getAnimations().map((a) => a.finished))")
        nachher = {name: quadrat(datum).evaluate(aussehen) for name, datum in tage.items()}
        for name in tage:
            with self.subTest(tag=name):
                for teil in ("flaeche", "inhalt"):  # der Stand darunter bleibt
                    self.assertEqual(nachher[name][teil], vorher[name][teil], teil)
                self.assertNotEqual(nachher[name]["rahmen"], vorher[name]["rahmen"])
                self.assertEqual(vorher[name]["marke"], "")
        self.assertEqual(nachher["bestellt"]["inhalt"], "K")
        self.assertNotIn(nachher["offen"]["marke"], ("", nachher["bestellt"]["marke"]))  # Haken zum Bestellen, Kreuz zum Abbestellen
        self.assertNotEqual(nachher["unbekannt"]["inhalt"], "")
        expect(quadrat(heute)).to_have_attribute("aria-current", "date")
        expect(quadrat("2026-12-04")).not_to_have_attribute("aria-current", "date")
        expect(seite.locator(".legende")).to_contain_text("Zum Bestellen gewählt")
        expect(seite.locator(".legende")).to_contain_text("Zum Abbestellen gewählt")
        self.assertRegex(quadrat(tage["offen"]).get_attribute("title"), r"\(zum Bestellen gewählt\)$")
        self.assertRegex(quadrat(tage["bestellt"]).get_attribute("title"), r"\(zum Abbestellen gewählt\)$")
        # „Heute“ steht im Datum über den Quadraten: genau eines ist hervorgehoben, in derselben Spalte wie das Quadrat.
        datum = seite.locator(".sq-tag.heute")
        expect(datum).to_have_text("Do3")
        self.assertNotEqual(*[seite.locator(wahl).first.evaluate("(e) => getComputedStyle(e).backgroundColor") for wahl in (".sq-tag.heute", ".sq-tag:not(.heute)")])
        for breite in ({"width": 320, "height": 640}, {"width": 1280, "height": 800}):
            seite.set_viewport_size(breite)
            oben, unten = datum.bounding_box(), quadrat(heute).bounding_box()
            self.assertAlmostEqual(oben["x"], unten["x"], delta=1)
            self.assertAlmostEqual(oben["width"], unten["width"], delta=1)
            self.assertLessEqual(oben["y"] + oben["height"], unten["y"])

    def test_markierte_woche_laesst_die_farben_der_kinder_erkennbar(self):
        # Rückmeldung des Nutzers vom 23.12.2026: Die Füllung der Woche hatte dieselbe Farbe wie der Kreis des ersten Kindes.
        self.kinder_anlegen()
        seite = self.seite("handy")
        for schema in ("light", "dark"):
            seite.emulate_media(color_scheme=schema)
            farbe = lambda wahl: seite.locator(wahl).evaluate_all("(k) => k.map((e) => getComputedStyle(e).backgroundColor)")  # noqa: E731
            woche, kreise = farbe(".wochenblock.zeigt"), farbe(".wochenblock.zeigt .kuerzel")
            self.assertEqual((len(woche), len(kreise)), (1, 2))
            self.assertNotIn(woche[0], kreise, schema)
            stand = farbe(".legende .sq")
            self.assertEqual(len({*kreise, *woche}), 3)
            self.assertFalse({*kreise} & {*stand}, schema)  # auch nicht die Farben für „bestellt“ und „unbekannt“

    def test_hinweis_auf_fertigen_auftrag_liegt_ueber_dem_kopf_der_langen_tafel(self):
        # Review PR #50: Bei mehreren Wochen am PC überdeckte der stehende Tabellenkopf den Hinweis samt „Ansehen“.
        self.kinder_anlegen()
        seite = self.seite("pc")
        seite.get_by_role("radio", name="4 Wochen", exact=True).check()
        seite.locator(".tafel-rahmen.lang").wait_for()
        seite.evaluate("async () => { const m = await import('/bestellung/ergebnis.js'); m.ergebnisAnzeigen({marke: -1, id: 'x'}, () => {}); }")
        expect(seite.locator("#kurzmeldung")).to_be_visible()
        verdeckt = seite.evaluate("""() => { const e = [...document.querySelectorAll('#kurzmeldung button')].find((b) => b.textContent === 'Ansehen'), stellen = [];
            for (let y = 0; y <= 900; y += 10) { scrollTo(0, y); const r = e.getBoundingClientRect(); if (!e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))) stellen.push(y); }
            return [scrollY, stellen]; }""")
        self.assertGreater(verdeckt[0], 400)  # weit genug, dass der Tabellenkopf haftet
        self.assertEqual(verdeckt[1], [])

    def test_hinweis_auf_fertigen_auftrag_bleibt_beim_scrollen_sichtbar(self):
        # Review homebase PR #73: Die Leiste bestellt von jeder Stelle der Seite, der Hinweis stand aber nur ganz oben.
        self.kinder_anlegen()
        for breite in ("handy", "pc"):
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                seite.evaluate("""async () => { const m = await import('/bestellung/ergebnis.js'); scrollTo(0, 400); m.ergebnisAnzeigen({marke: -1, id: 'x'}, () => {}); }""")
                hinweis = seite.locator("#kurzmeldung")
                expect(hinweis).to_be_visible()
                self.assertGreater(seite.evaluate("scrollY"), 100)
                self.assertTrue(hinweis.get_by_role("button", name="Ansehen").evaluate(
                    "(e) => { const r = e.getBoundingClientRect(); return e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)); }"))
