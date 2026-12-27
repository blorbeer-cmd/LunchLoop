# Bewegungen der Bestelloberfläche (static/bestellung/bewegung.js): Handy- und PC-Breite gegen den simulierten Anbieter. Erfundene Daten.
"""Bewegungen laufen nur nach einer Bedienhandlung, zeigen sofort den neuen Stand und entfallen bei „Bewegung reduzieren“."""

import re
import threading
import unittest

from .kern.hilfen import expect, sync_playwright
from . import test_oberflaeche

# Merkt sich jede Bewegung, die über Element.animate startet.
ZAEHLER = """() => { window.bewegungen = []; const alt = Element.prototype.animate;
  Element.prototype.animate = function (...a) { window.bewegungen.push(this.dataset.quadrat ? "quadrat" : this.className || this.localName); return alt.apply(this, a); }; }"""


@unittest.skipIf(sync_playwright is None, "Playwright fehlt")
class Bewegung(test_oberflaeche.Oberflaeche):
    """Nutzt nur den Aufbau (Dienst, Simulator, Browser) der Oberflächentests, nicht deren Tests."""

    def oeffnen(self, breite="pc", ruhig=False):
        self.kinder_anlegen()
        seite = self.seite(breite)
        if ruhig:
            seite.emulate_media(reduced_motion="reduce")
        seite.evaluate(ZAEHLER)
        return seite

    def fertig(self, seite):
        seite.wait_for_function("() => document.getAnimations().length === 0")

    def test_welle_und_zahlen_zeigen_sofort_den_neuen_stand(self):
        seite = self.oeffnen()
        woche = seite.locator('button.wochenwahl[data-kind="anna"][data-woche="2026-12-07"]')
        stand = seite.evaluate("""() => { document.querySelector('button.wochenwahl[data-kind="anna"][data-woche="2026-12-07"]').click();
          return [document.querySelector("#auswahlzahl").textContent, document.querySelectorAll('[data-quadrat^="anna|2026-12"].gewaehlt').length]; }""")
        self.assertRegex(stand[0], r"^\d+$")
        anzahl = int(stand[0])
        self.assertGreater(anzahl, 1)
        self.assertEqual(stand[1], anzahl)
        self.assertGreaterEqual(seite.evaluate("window.bewegungen.filter((b) => b === 'quadrat').length"), anzahl)
        # Ein Tag weniger: Die Zahl rollt, der Text nennt dabei nie einen Zwischenwert.
        waehrend = seite.evaluate("""() => { document.querySelector('[data-quadrat^="anna|2026-12"].gewaehlt').click();
          const z = document.querySelector("#auswahlzahl"); return [z.textContent, z.querySelectorAll(".rolle").length]; }""")
        self.assertEqual(waehrend, [str(anzahl - 1), 1])
        self.fertig(seite)
        self.assertEqual(seite.evaluate("document.querySelector('#auswahlzahl').children.length"), 0)  # danach wieder reiner Text
        expect(woche).to_have_attribute("aria-pressed", "mixed")

    def test_vorleser_hoert_waehrend_des_rollens_nur_den_neuen_wert(self):
        # Alte Ziffern dürfen auch nicht über CSS-Inhalt in die Vorleseansicht geraten (Review PR #45).
        seite = self.oeffnen()
        seite.evaluate("""() => { const alt = Element.prototype.animate; Element.prototype.animate = function (...a) { const l = alt.apply(this, a);
          if (this.classList.contains("rolle")) { l.pause(); l.currentTime = 150; } return l; }; }""")
        seite.locator('button.wochenwahl[data-kind="anna"][data-woche="2026-12-07"]').click()
        zahl = seite.locator("#auswahlzahl")
        expect(zahl).to_have_text("5")
        for anzahl, ziel in ((4, '[data-quadrat^="anna|2026-12-07"]'), (9, 'button.wochenwahl[data-kind="ben"][data-woche="2026-12-07"]')):
            seite.locator(ziel).first.click()
            expect(zahl).to_have_text(str(anzahl))
            self.assertEqual(zahl.locator(".rolle").count(), 1)
            self.assertEqual(seite.locator(".auswahl-stand").aria_snapshot(), f'- status "{anzahl} gewählt":\n  - text: Gewählt\n  - strong: "{anzahl}"')
            self.assertGreater(seite.locator("#aktion .rolle").count(), 0)
            self.assertRegex(seite.locator("#aktion").aria_snapshot(), rf'^- button "{anzahl} bestellen · {anzahl * 380 // 100},{anzahl * 380 % 100:02d} € …"')

    def test_zahlen_der_vorschau_rollen_beim_abwaehlen(self):
        for ruhig in (False, True):
            with self.subTest(ruhig=ruhig):
                seite = self.oeffnen("handy", ruhig=ruhig)
                for kind in ("anna", "ben"):
                    seite.locator(f'button.wochenwahl[data-kind="{kind}"][data-woche="2026-12-07"]').click()
                self.fertig(seite)
                seite.evaluate("window.bewegungen.length = 0")
                seite.locator("#aktion").click()
                knopf, summe, konto = seite.locator("#bestaetigen"), seite.locator("dialog .v-summe"), seite.locator('[data-konto="anna"]')
                expect(knopf).to_have_text("10 Essen bestellen (38,00 €)")
                self.assertNotIn("rolle", " ".join(seite.evaluate("window.bewegungen")))  # beim Öffnen steht alles gleich richtig da
                # Angehalten in der Bewegung: Der Text nennt schon den neuen Wert, darüber liegen die rollenden Ziffern.
                seite.evaluate("""() => { const alt = Element.prototype.animate; Element.prototype.animate = function (...a) { const l = alt.apply(this, a);
                  if (this.classList.contains("rolle")) { l.pause(); l.currentTime = 150; } return l; }; }""")
                tag = seite.locator('dialog [data-tag="anna|2026-12-07"] input')
                for text, woche, zahl, waehlen in (("9 Essen bestellen (34,20 €)", "9 Essen · 34,20 €", "4", tag.uncheck), ("10 Essen bestellen (38,00 €)", "10 Essen · 38,00 €", "5", tag.check)):
                    waehlen()
                    expect(knopf).to_have_text(text)
                    expect(knopf).to_be_enabled()
                    expect(summe).to_have_text(woche)
                    expect(konto.locator(".zahl-bestellen")).to_have_text(zahl)
                    for ort in (knopf, summe, konto):
                        self.assertEqual(ort.locator(".rolle").count() > 0, not ruhig)
                    # Beim Rollen bricht der Text im Knopf genauso um wie derselbe Text in Ruhe.
                    rollend, ruhend = knopf.evaluate("""(k) => { const h = k.offsetHeight, t = k.firstElementChild; t.textContent = t.textContent; return [h, k.offsetHeight]; }""")
                    self.assertEqual(rollend, ruhend)
                self.assertEqual(self.anbieter.gesendet, [])
                seite.close()

    def test_vorschau_nennt_eine_langsame_pruefung_und_sperrt_sofort(self):
        seite = self.oeffnen()
        seite.locator('button.wochenwahl[data-kind="anna"][data-woche="2026-12-07"]').click()
        seite.locator("#aktion").click()
        knopf = seite.locator("#bestaetigen")
        expect(knopf).to_have_text("5 Essen bestellen (19,00 €)")
        halten = []
        seite.route("**/api/vorschau", lambda route: halten.append(route))
        for tag in ("2026-12-07", "2026-12-08"):
            seite.locator(f'dialog [data-tag="anna|{tag}"] input').uncheck()
            expect(knopf).to_be_disabled(timeout=300)
        expect(knopf).to_have_text("Vorschau wird aktualisiert …")
        self.assertEqual(len(halten), 2)
        for route in halten:
            route.continue_()
        expect(knopf).to_have_text("3 Essen bestellen (11,40 €)")
        expect(knopf).to_be_enabled()
        seite.wait_for_timeout(500)  # der späte Hinweis darf eine fertige Vorschau nicht mehr überschreiben (dafür gibt es kein Ereignis)
        expect(knopf).to_have_text("3 Essen bestellen (11,40 €)")

    def test_abgleich_im_hintergrund_bewegt_nichts(self):
        seite = self.oeffnen()
        seite.locator('button.wochenwahl[data-kind="anna"][data-woche="2026-12-07"]').click()
        self.fertig(seite)
        seite.evaluate("window.bewegungen.length = 0")
        seite.evaluate("async () => { const m = await import('/bestellung/index.js'); await m.ansichtAbgleichen(true); await window.route?.(); }")
        seite.evaluate("async () => { await statusZeilenAktualisieren(); auswahlAktualisieren(); }")
        self.assertEqual(seite.evaluate("window.bewegungen"), [])

    def test_bewegung_reduzieren_schaltet_alles_ab(self):
        seite = self.oeffnen("handy", ruhig=True)
        seite.locator('button.wochenwahl[data-kind="anna"][data-woche="2026-12-07"]').click()
        seite.locator('[data-quadrat^="anna|2026-12"].gewaehlt').first.click()
        test_oberflaeche.filter_aufklappen(seite)
        seite.get_by_role("radio", name="4 Wochen", exact=True).check()
        expect(seite.locator("tr.wochenzeile")).to_have_count(4)
        self.assertEqual(seite.evaluate("window.bewegungen"), [])
        seite.locator("#aktion").click()
        expect(seite.locator("#fenster")).to_be_visible()
        self.assertEqual(seite.evaluate("getComputedStyle(document.querySelector('#fenster')).translate"), "none")

    def test_zeitraum_markierung_gleitet_ueber_den_neuaufbau_und_raeumt_auf(self):
        seite = self.oeffnen()
        seite.get_by_role("radio", name="4 Wochen", exact=True).check()
        expect(seite.locator("tr.wochenzeile")).to_have_count(4)
        self.assertIn("gleiter", seite.evaluate("window.bewegungen"))
        self.fertig(seite)
        expect(seite.locator(".gleiter, .ankommend")).to_have_count(0)
        expect(seite.get_by_role("radio", name="4 Wochen", exact=True)).to_be_checked()

    def test_schneller_zeitraumwechsel_markiert_nur_die_juengste_wahl(self):
        # Die erste Antwort baut die Tafel schon mit der zweiten Wahl auf; der ältere Wechsel darf Markierung und Fokus nicht zurückholen (Review PR #45).
        seite = self.oeffnen()
        seite.evaluate("""() => { const jetzt = performance.now(); performance.now = () => jetzt; const alt = Element.prototype.animate;
          Element.prototype.animate = function (...a) { const l = alt.apply(this, a); if (this.className === "gleiter") l.pause(); return l; }; }""")
        gehalten = []
        def antworten(route):
            gehalten.append(route)
            if len(gehalten) == 1:
                route.continue_()
        seite.route("**/api/uebersicht*", antworten)
        seite.evaluate("""() => { for (const n of [2, 4]) { const w = document.querySelector(`#zeitraum-wahl input[value="${n}"]`); w.focus(); w.click(); } }""")
        self.warten_auf(seite, gehalten, 2)
        expect(seite.locator("tr.wochenzeile")).to_have_count(4)  # Antwort 1 ist da, Antwort 2 steht aus
        lage = """() => { const x = (q) => document.querySelector(q)?.offsetLeft; return {marke: x("#zeitraum-wahl > .gleiter"),
          gewaehlt: document.querySelector('#zeitraum-wahl input:checked').closest(".chip").offsetLeft, wert: document.querySelector('#zeitraum-wahl input:checked').value,
          fokus: document.activeElement.value, ankommend: document.querySelectorAll(".ankommend").length}; }"""
        for schritt in ("nach Antwort 1", "nach Antwort 2"):
            with self.subTest(schritt):
                seite.wait_for_function("() => document.querySelector('#zeitraum-wahl > .gleiter') && document.activeElement.closest('#zeitraum-wahl')")
                stand = seite.evaluate(lage)
                self.assertAlmostEqual(stand["marke"], stand["gewaehlt"], delta=1)
                self.assertEqual((stand["wert"], stand["fokus"], stand["ankommend"]), ("4", "4", 1))
            if len(gehalten) == 2 and schritt == "nach Antwort 1":
                seite.evaluate("document.querySelector('#zeitraum-wahl').dataset.alt = '1'")
                gehalten[1].continue_()
                seite.wait_for_function("() => !document.querySelector('#zeitraum-wahl').dataset.alt")
        seite.evaluate("() => document.getAnimations().forEach((a) => a.finish())")
        self.fertig(seite)
        expect(seite.locator(".gleiter, .ankommend")).to_have_count(0)

    def test_welle_dauert_auch_ueber_viele_wochen_hoechstens_eine_halbe_sekunde(self):
        seite = self.oeffnen()
        for wochen in (1, 4, 12):
            with self.subTest(wochen=wochen):
                if wochen > 1:
                    seite.get_by_role("radio", name=f"{wochen} Wochen", exact=True).check()
                    expect(seite.locator("tr.wochenzeile")).to_have_count(wochen)
                    self.fertig(seite)
                enden = seite.evaluate("""() => { document.querySelector('[aria-label="Alle angezeigten Tage wählen"]').click();
                  return document.getAnimations().filter((a) => !(a instanceof CSSTransition) && a.effect.target.dataset.quadrat).map((a) => a.effect.getComputedTiming().endTime); }""")
                self.assertGreater(len(enden), 0)
                self.assertLessEqual(max(enden), 500.5)
                self.fertig(seite)

    def test_welle_bewegt_am_handy_die_sichtbare_flaeche_der_felder(self):
        for ansicht, klasse in (("handy", "status"), ("pc", "zelle")):
            with self.subTest(ansicht=ansicht):
                seite = self.oeffnen(ansicht)
                felder = seite.evaluate("""() => { const vorher = getComputedStyle(document.querySelector('[data-zeile="anna|2026-12-11"] .status')).backgroundColor;
                  document.querySelector('[aria-label="Alle angezeigten Tage wählen"]').click();
                  return document.getAnimations().filter((a) => !(a instanceof CSSTransition)).map((a) => a.effect.target).filter((e) => e.closest(".tafel")).map((e) => {
                    return [e.classList[0], getComputedStyle(e).backgroundColor === vorher]; }); }""")
                self.assertGreater(len(felder), 5)
                self.assertEqual({k for k, _ in felder}, {klasse})
                if ansicht == "handy":
                    self.assertTrue(felder[-1][1])  # der letzte Tag ist noch ungefüllt, während die Welle läuft
                self.fertig(seite)

    def test_menue_ist_beim_schliessen_sofort_zu(self):
        seite = self.oeffnen()
        seite.locator("#aktion-menue").click()
        expect(seite.locator("#modus-bestellen")).to_be_visible()
        self.fertig(seite)
        zu = seite.evaluate("""() => { document.querySelector("#aktion-menue").click(); const m = document.querySelector("#aktionsmenue");
          return [m.hidden, getComputedStyle(m).pointerEvents]; }""")
        self.assertEqual(zu, [True, "none"])
        expect(seite.locator("#aktionsmenue")).to_be_hidden()

    def test_fortschritt_fuellt_den_knopf_und_wird_ohne_bestaetigung_nie_voll(self):
        weiter = threading.Event()
        self.anbieter.beim_klick = lambda kind, tag: weiter.wait(25) if len(self.anbieter.gesendet) == 2 else None
        seite = self.oeffnen()
        seite.locator("#aktion").click()
        knopf = seite.locator("#bestaetigen")
        expect(knopf).to_contain_text("Essen bestellen")
        knopf.click()
        try:
            laufend = seite.locator("#fenster .knopf.laeuft")
            expect(laufend).to_have_text(re.compile(r"^\d+ von \d+ bearbeitet …$"), timeout=10000)
            anteil = int(laufend.evaluate("(k) => k.style.backgroundSize").split("%")[0])
            self.assertTrue(0 < anteil < 95, anteil)
            expect(seite.locator(".mit-zeichen.haken")).to_have_count(0)
        finally:
            weiter.set()
        expect(seite.get_by_role("heading", name="Ergebnis")).to_be_visible(timeout=30000)
        expect(seite.locator(".meldung.gut .mit-zeichen.haken")).to_have_count(1)
        expect(seite.locator(".mit-zeichen.frage")).to_have_count(0)

    def ziehen(self, seite, weg, fenster="#fenster"):
        """Zieht am Kopf des Fensters nach unten, langsam genug, dass nur die Strecke zählt."""
        self.fertig(seite)
        k = seite.locator(f"{fenster} h2").first.bounding_box()
        seite.mouse.move(k["x"] + 20, k["y"] + 10)
        seite.mouse.down()
        seite.mouse.move(k["x"] + 20, k["y"] + 10 + weg, steps=4)
        self.assertEqual(seite.locator(fenster).evaluate("(f) => f.style.translate"), f"0px {weg}px")
        seite.wait_for_timeout(120)  # Tempo unter der Schwelle
        seite.mouse.up()

    def test_fenster_liegt_am_handy_unten_und_laesst_sich_wegziehen(self):
        seite = self.oeffnen("handy")
        seite.locator("#aktion").click()
        expect(seite.locator("#bestaetigen")).to_be_enabled()
        self.fertig(seite)
        kasten = seite.locator("#fenster").bounding_box()
        self.assertEqual((kasten["x"], kasten["width"], round(kasten["y"] + kasten["height"])), (0, 375, 760))
        self.ziehen(seite, 40)
        self.assertTrue(seite.evaluate("document.querySelector('#fenster').open"))  # zu kurz: federt zurück
        self.ziehen(seite, 200)
        expect(seite.locator("#fenster")).to_be_hidden()
        self.assertEqual(self.anbieter.gesendet, [])

    def test_wegziehen_fragt_bei_geaenderter_vorschau_nach(self):
        seite = self.oeffnen("handy")
        seite.locator("#aktion").click()
        seite.locator(".v-abwahl").first.uncheck()
        self.ziehen(seite, 200)
        expect(seite.locator("#abwahl-frage")).to_be_visible()
        self.assertTrue(seite.evaluate("document.querySelector('#fenster').open"))
        self.assertEqual(seite.evaluate("document.querySelector('#fenster').style.translate"), "")
        # Auch die Rückfrage lässt sich wegziehen und führt wie Escape zur Vorschau zurück (Review homebase PR #67).
        self.ziehen(seite, 40, "#abwahl-frage")
        expect(seite.locator("#abwahl-frage")).to_be_visible()  # zu kurz: federt zurück
        self.ziehen(seite, 200, "#abwahl-frage")
        expect(seite.locator("#abwahl-frage")).to_have_count(0)
        self.assertTrue(seite.evaluate("document.querySelector('#fenster').open"))
        self.assertEqual(seite.evaluate("document.querySelector('#fenster').style.translate"), "")
        expect(seite.locator(".v-abwahl").first).not_to_be_checked()
        self.assertEqual(self.anbieter.gesendet, [])

    def test_schliessen_ohne_requestclose_im_browser(self):
        # Review homebase PR #71: Ohne requestClose() blieb das Fenster nach dem Wegziehen offen und verschoben, Kreuz und „Abbrechen“ taten nichts.
        seite = self.oeffnen("handy")
        seite.evaluate("() => { delete HTMLDialogElement.prototype.requestClose; }")
        test_oberflaeche.filter_aufklappen(seite)
        seite.locator("#eigener-zeitraum").click()
        self.ziehen(seite, 200, "#kalender")
        expect(seite.locator("#kalender")).to_be_hidden()
        self.assertEqual(seite.locator("#kalender").evaluate("(f) => [f.style.translate, f.classList.contains('gezogen')]"), ["", False])
        seite.evaluate("fensterOeffnen('Test')")  # ohne „Abbrechen“ schließt das Kreuz
        seite.locator("#fenster").get_by_role("button", name="Fenster schließen").click()
        expect(seite.locator("#fenster")).to_be_hidden()
        seite.locator("#aktion").click()
        seite.locator("#fenster").get_by_role("button", name="Abbrechen", exact=True).click()
        expect(seite.locator("#fenster")).to_be_hidden()
        # Mit abgewähltem Tag kommt weiter die Rückfrage, und die Vorschau bleibt offen.
        seite.locator("#aktion").click()
        seite.locator(".v-abwahl").first.uncheck()
        self.ziehen(seite, 200)
        expect(seite.locator("#abwahl-frage")).to_be_visible()
        self.ziehen(seite, 200, "#abwahl-frage")
        expect(seite.locator("#abwahl-frage")).to_have_count(0)
        self.assertEqual(seite.locator("#fenster").evaluate("(f) => [f.open, f.style.translate]"), [True, ""])
        self.assertEqual(self.anbieter.gesendet, [])

    def test_fenster_bleibt_am_pc_in_der_mitte_und_folgt_der_maus_nicht(self):
        seite = self.oeffnen("pc")
        seite.locator("#aktion").click()
        expect(seite.locator("#bestaetigen")).to_be_enabled()
        self.fertig(seite)
        kasten = seite.locator("#fenster").bounding_box()
        self.assertAlmostEqual(kasten["x"] + kasten["width"] / 2, 640, delta=10)
        k = seite.locator("#fenster-titel").bounding_box()
        seite.mouse.move(k["x"] + 20, k["y"] + 10)
        seite.mouse.down()
        seite.mouse.move(k["x"] + 20, k["y"] + 210)
        seite.mouse.up()
        self.assertTrue(seite.evaluate("document.querySelector('#fenster').open"))
        self.assertEqual(seite.evaluate("document.querySelector('#fenster').style.translate"), "")


# Die geerbten Tests laufen schon in test_oberflaeche.py.
for _name in [n for n in dir(test_oberflaeche.Oberflaeche) if n.startswith("test_")]:
    setattr(Bewegung, _name, None)


if __name__ == "__main__":
    unittest.main()
