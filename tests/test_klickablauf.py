# Herkunft: homebase tests/test_buchen.py @ db3d6a5ace599602f6f680738840e3ea269cd370: Klassen LokalerAnbieterPortal und KlickablaufImBrowser
# Angepasst für LunchLoop: Importe, gemeinsame Hilfen in tests/hilfen.py; Test zum Stopp nach unbekannter Bestätigungsfrage; Meldung der fehlenden Markierung als Seitenänderung.
"""Klickablauf von Bestellen und Abbestellen gegen eine erfundene lokale Wochenseite mit Bestätigungsdialog (nie das echte Portal)."""

import json
import unittest
from datetime import date, timedelta

from lunchloop import mensamax, regeln

from .hilfen import MO, PFLICHT, browser_starten, sync_playwright

MONTAG, DIENSTAG = date(2026, 12, 7), date(2026, 12, 8)


class LokalerAnbieterPortal(mensamax.Portal):
    """Erfundene MensaMax-Wochenseite mit Bestätigungsdialog. "Server" ist ein Python-Dict; ein Neuladen zeichnet die Seite daraus."""

    def __init__(self, page, start: date, bestellt: set | None = None, preise: dict | None = None):
        self.page = self.frame = page
        self.menue = mensamax.MENUE
        self.start = start
        self.bestellt = set(bestellt or ())
        self.preise = dict(preise or {})
        self.ablehnen: set[date] = set()
        self.gesperrt: set[date] = set()
        self.ohne_knopf: set[date] = set()
        self.titel_bestellt = "Stornieren"  # Aufschrift der Aktion an einem bestellten Tag
        self.ohne_gericht: set[date] = set()
        self.dialogtext: str | None = None
        self.nach_senden_defekt = False
        self.klicks: list[str] = []
        self.markierung = "tdselected"
        self.mitaendern: set[date] = set()  # Seite ändert beim Klick auch andere Tage (z. B. Sammelstorno)
        self.preise_nach_klick: dict[date, int] = {}  # Preisänderungen, die MensaMax nach dem ersten Klick vornimmt
        self.neu_geladen = False
        page.expose_function("server_klick", self._klick)
        self.zeichnen()

    def _klick(self, zelle_id: str) -> dict:
        tag = date(int(zelle_id[2:6]), int(zelle_id[6:8]), int(zelle_id[8:10]))
        self.klicks.append(zelle_id)
        if tag in self.ablehnen:
            return {}
        self.bestellt.symmetric_difference_update({tag} | self.mitaendern)
        self.preise.update(self.preise_nach_klick)
        aenderungen = {f"td{t:%Y%m%d}_{(t - self.start).days + 1}": f"{p // 100},{p % 100:02d} €" for t, p in self.preise_nach_klick.items()}
        self.preise_nach_klick = {}
        return aenderungen

    def zeichnen(self, defekt: bool = False):
        zeilen = ""
        for i in range(5):
            tag = self.start + timedelta(days=i)
            preis = self.preise.get(tag, 380)
            bestellt = tag in self.bestellt
            klassen = "speiseplan-menue" + (" tdSelected" if bestellt else "") + (" tdDisabled" if tag in self.gesperrt else "")
            knopf = "" if tag in self.ohne_knopf else (
                f'<tr><td title="{self.titel_bestellt if bestellt else "Bestellen"}" onclick="klick(this)">Auswählen</td></tr>')
            zeilen += (f'<td id="td{tag:%Y%m%d}_{i + 1}" class="{klassen}"><table>{knopf}<tr><td><ul>{"" if tag in self.ohne_gericht else "<li>Nudeln</li>"}</ul></td></tr></table>'
                       f'<span class="menue-preis">{preis // 100},{preis % 100:02d} €</span></td>')
        text = self.dialogtext
        frage = text or "BESTELLT"
        tabelle = "" if defekt else f'<table><tr><td class="menueCell">Tagesessen Kita</td>{zeilen}</tr></table>'
        self.page.set_content(f"""
            <span id="lblWoche">{self.start:%d.%m.%Y} - {(self.start + timedelta(6)):%d.%m.%Y}</span>
            <span class="{self.markierung}"></span><span>= bereits bestellt</span>
            <span id="lblKontostand">Guthaben 40,00 €</span>{tabelle}
            <script>
              async function klick(knopf) {{
                const zelle = knopf.closest('.speiseplan-menue');
                const bestellt = zelle.classList.contains('tdSelected');
                const frage = {json.dumps(text)} || (bestellt ? 'Wollen Sie die Bestellung wirklich stornieren?' : 'Wollen Sie wirklich bestellen?');
                if (!confirm(frage)) return;
                const neuePreise = await window.server_klick(zelle.id);
                for (const [id, text] of Object.entries(neuePreise || {{}})) document.querySelector('#' + id + ' .menue-preis').textContent = text;
                zelle.classList.toggle('tdSelected');
                knopf.setAttribute('title', bestellt ? 'Bestellen' : 'Stornieren');
              }}
            </script>""")
        del frage

    def neu_laden(self, start):
        self.neu_geladen = True
        self.zeichnen(defekt=self.nach_senden_defekt)

    def oeffnen(self):
        self.zeichnen()


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class KlickablaufImBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        try:
            cls.browser = browser_starten(cls.pw)
        except BaseException:
            cls.pw.stop()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def portal(self, **optionen):
        seite = self.browser.new_page()
        self.addCleanup(seite.close)
        return LokalerAnbieterPortal(seite, MO + timedelta(weeks=1), **optionen)

    def buchen(self, portal, tage, aktion="bestellen", vor=None):
        gesendet = []

        def vor_senden(tag):
            gesendet.append((tag, len(portal.klicks)))  # wie viele Klicks gab es bis dahin?
            if vor:
                vor(tag)

        ergebnis = portal.buchen_woche(MO + timedelta(weeks=1), tage, aktion, vor_senden)
        return ergebnis, gesendet

    def test_bestellen_klickt_nach_dem_speichern_und_bestaetigt_nach_dem_neuladen(self):
        portal = self.portal()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380})
        self.assertEqual({t: e["ergebnis"] for t, e in ergebnis["tage"].items()}, {MONTAG: "bestaetigt", DIENSTAG: "bestaetigt"})
        self.assertEqual(gesendet, [(MONTAG, 0), (DIENSTAG, 1)])  # "gesendet" wird gespeichert, bevor der Klick passiert
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})
        self.assertTrue(portal.neu_geladen)
        self.assertEqual([t["status"] for t in ergebnis["woche"]["tage"][:3]], [regeln.BESTELLT, regeln.BESTELLT, regeln.NICHT_BESTELLT])

    def test_abbestellen(self):
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(portal.bestellt, {DIENSTAG})  # nur der gewählte Tag

    def test_zielzustand_schon_erreicht_sendet_nichts(self):
        portal = self.portal(bestellt={MONTAG})
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380})
        self.assertEqual((ergebnis["tage"][MONTAG]["ergebnis"], ergebnis["tage"][MONTAG]["gesendet"]), ("nicht_gebucht", False))
        self.assertIn("schon", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual((gesendet, portal.klicks, portal.neu_geladen), ([], [], False))

    def test_geaenderter_preis_stoppt_den_tag_vor_dem_klick(self):
        portal = self.portal(preise={MONTAG: 420})
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380})
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("Preis", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(ergebnis["tage"][DIENSTAG]["ergebnis"], "bestaetigt")  # Teilfehler: der andere Tag geht durch
        self.assertEqual(portal.bestellt, {DIENSTAG})
        self.assertEqual([t for t, _ in gesendet], [DIENSTAG])

    def test_fehlender_preis_in_der_vorschau_stoppt_das_bestellen(self):
        portal = self.portal()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: None})
        self.assertEqual((ergebnis["tage"][MONTAG]["gesendet"], gesendet, portal.klicks), (False, [], []))

    def test_preis_eines_weiteren_tages_wird_vor_dessen_klick_neu_geprueft(self):
        portal = self.portal()
        portal.preise_nach_klick = {DIENSTAG: 480}  # nach dem Montagsklick steigt der Dienstagspreis
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380})
        self.assertEqual({t: e["ergebnis"] for t, e in ergebnis["tage"].items()}, {MONTAG: "bestaetigt", DIENSTAG: "nicht_gebucht"})
        self.assertIn("Preis", ergebnis["tage"][DIENSTAG]["grund"])
        self.assertEqual(([t for t, _ in gesendet], portal.bestellt), ([MONTAG], {MONTAG}))

    def test_sammeldialog_wird_nie_bestaetigt(self):
        for text in ("Möchten Sie alle Bestellungen dieser Woche stornieren?", "Wollen Sie die Bestellungen der Woche stornieren?",
                     "Möchten Sie alle bestellten Tage stornieren?"):
            with self.subTest(text=text):
                portal = self.portal(bestellt={MONTAG, DIENSTAG})
                portal.dialogtext = text
                portal.zeichnen()
                ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
                self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
                self.assertEqual((portal.klicks, portal.bestellt), ([], {MONTAG, DIENSTAG}))  # nichts geändert

    def test_nach_unbekannter_frage_wird_nichts_mehr_gesendet(self):
        portal = self.portal()

        def vor(tag):
            portal.dialogtext = "Möchten Sie alle Bestellungen dieser Woche bestellen?" if tag == MONTAG else None
            portal.zeichnen()

        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, vor=vor)
        self.assertEqual([t for t, _ in gesendet], [MONTAG])  # für den Dienstag wird nicht einmal „gesendet“ gespeichert
        self.assertEqual(portal.bestellt, set())
        self.assertEqual(ergebnis["tage"][DIENSTAG]["ergebnis"], "nicht_gebucht")
        self.assertTrue(portal.unbekannte_frage)

    def test_nur_bekannte_einzelfragen_werden_bestaetigt(self):
        for text in ("Möchten Sie die Bestellung einschließlich der Folgetermine stornieren?",
                     "Möchten Sie die Bestellung dieses Tages und alle Folgetage stornieren?",
                     "Möchten Sie die Bestellung stornieren und das Guthaben auszahlen?"):
            with self.subTest(text=text):
                portal = self.portal(bestellt={MONTAG, DIENSTAG})
                portal.dialogtext = text
                portal.zeichnen()
                ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
                self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
                self.assertEqual((portal.klicks, portal.bestellt), ([], {MONTAG, DIENSTAG}))
                self.assertIn("MensaMax fragte", ergebnis["tage"][MONTAG]["grund"])  # der Wortlaut wird gemeldet, damit er bekannt wird
        for text, bestellen in (("Möchten Sie die Bestellung für Montag, 07.12.2026 wirklich stornieren?", False),
                                ("Wollen Sie wirklich bestellen?", True)):
            with self.subTest(erlaubt=text):
                portal = self.portal(bestellt={MONTAG} if not bestellen else set())
                portal.dialogtext = text
                portal.zeichnen()
                ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "bestellen" if bestellen else "abbestellen")
                self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")

    def test_aenderung_nicht_gewaehlter_tage_ist_nie_bestaetigt(self):
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.mitaendern = {DIENSTAG}  # die Seite storniert beim Klick auf Montag auch Dienstag
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "unklar")
        self.assertIn("nicht gesendete Tage", ergebnis["tage"][MONTAG]["grund"])
        self.assertIn("08.12.", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(portal.bestellt, set())  # passiert ist es, bestätigt wird es nie

    def test_geaendert_wird_auch_ein_gewaehlter_aber_nicht_gesendeter_tag_gemeldet(self):
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.mitaendern = {DIENSTAG}  # die Seite ändert beim Klick auf Montag auch Dienstag
        spaeter = []

        def vor(tag):
            if tag == DIENSTAG:
                raise mensamax.NichtSenden("Die Abbestellfrist ist inzwischen abgelaufen – nichts gesendet.")
            spaeter.append(tag)

        ergebnis, _ = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen", vor=vor)
        self.assertEqual(portal.bestellt, set())  # beide storniert, obwohl Dienstag nicht gesendet wurde
        self.assertEqual((ergebnis["tage"][MONTAG]["ergebnis"], ergebnis["tage"][DIENSTAG]["ergebnis"]), ("unklar", "unklar"))
        self.assertIn("nicht gesendet, hat sich in MensaMax aber geändert", ergebnis["tage"][DIENSTAG]["grund"])
        self.assertIn("Abbestellfrist", ergebnis["tage"][DIENSTAG]["grund"])

    def test_ablehnung_durch_mensamax_ist_nicht_gebucht(self):
        portal = self.portal()
        portal.ablehnen = {MONTAG}
        ergebnis, _ = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380})
        self.assertEqual({t: e["ergebnis"] for t, e in ergebnis["tage"].items()}, {MONTAG: "nicht_gebucht", DIENSTAG: "bestaetigt"})
        self.assertTrue(ergebnis["tage"][MONTAG]["gesendet"])
        self.assertEqual(portal.bestellt, {DIENSTAG})

    def test_tag_ohne_gerichtstext_ist_bestellbar_und_abbestellbar(self):
        portal = self.portal()
        portal.ohne_gericht = {MONTAG, DIENSTAG}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380})
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(portal.bestellt, set())

    def test_gesperrter_tag_und_fehlender_knopf_werden_nicht_geklickt(self):
        portal = self.portal()
        portal.gesperrt, portal.ohne_knopf = {MONTAG}, {DIENSTAG}
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380})
        self.assertEqual({e["ergebnis"] for e in ergebnis["tage"].values()}, {"nicht_gebucht"})
        self.assertEqual((gesendet, portal.klicks), ([], []))

    def test_abbestellen_wie_im_echten_mensamax_ueber_bestellen_knopf(self):
        # Echtes MensaMax (Hinweis des Nutzers 12/2026): Auch das bestellte Gericht trägt „Bestellen“, ein Klick storniert.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.titel_bestellt = "Bestellen"
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual((len(gesendet), len(portal.klicks), portal.bestellt), (1, 1, {DIENSTAG}))  # nur der gewählte Tag
        # Wiederholt: Montag ist schon abbestellt, es wird nichts mehr gesendet (kein erneutes Bestellen durch den Umschalter).
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual((ergebnis["tage"][MONTAG]["ergebnis"], gesendet, len(portal.klicks)), ("nicht_gebucht", [], 1))
        self.assertEqual(portal.bestellt, {DIENSTAG})

    def test_unbekannte_aufschrift_beim_abbestellen_wird_nicht_geklickt_und_genannt(self):
        # Bens Meldung 12/2026: Abbestellen scheiterte mit „bietet Stornieren nicht eindeutig an“. Die Meldung nennt jetzt die
        # Aufschrift, die MensaMax tatsächlich zeigt, damit sie geprüft und ergänzt werden kann. Geklickt wird sie nie.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.titel_bestellt = "Neu unbekannt"
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen")
        for tag in (MONTAG, DIENSTAG):
            self.assertEqual(ergebnis["tage"][tag]["ergebnis"], "nicht_gebucht")
            self.assertIn("(gefunden: „Neu unbekannt“)", ergebnis["tage"][tag]["grund"])
        self.assertEqual((gesendet, portal.klicks, portal.bestellt), ([], [], {MONTAG, DIENSTAG}))
        portal.ohne_knopf = {MONTAG}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertIn("(gefunden: keine Aufschrift)", ergebnis["tage"][MONTAG]["grund"])

    def test_tag_ohne_menue_wird_nicht_gesendet(self):
        portal = self.portal()
        ergebnis, gesendet = self.buchen(portal, {date(2026, 12, 12): 380})  # Samstag: kein Menü
        self.assertEqual((ergebnis["tage"][date(2026, 12, 12)]["gesendet"], gesendet), (False, []))

    def test_unbekannte_seite_wirft_vor_dem_senden(self):
        portal = self.portal()
        portal.markierung = "neue-klasse"
        portal.zeichnen()
        with self.assertRaisesRegex(mensamax.SeitenFehler, "Markierung „= bereits bestellt“"):
            self.buchen(portal, {MONTAG: 380})
        self.assertEqual(portal.klicks, [])

    def test_unpassender_dialog_wird_abgebrochen_und_nicht_als_bestellt_gemeldet(self):
        portal = self.portal()
        portal.dialogtext = "Möchten Sie Ihr Kind für diesen Tag abmelden?"  # falscher Dialog beim Bestellen
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380})
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertEqual((portal.klicks, portal.bestellt), ([], set()))

    def test_seite_nach_dem_senden_nicht_lesbar_ist_unklar(self):
        portal = self.portal()
        portal.nach_senden_defekt = True
        ergebnis, _ = self.buchen(portal, {MONTAG: 380})
        self.assertEqual((ergebnis["tage"][MONTAG]["ergebnis"], ergebnis["tage"][MONTAG]["gesendet"]), ("unklar", True))
        self.assertIsInstance(ergebnis["woche"], str)
        self.assertEqual(portal.bestellt, {MONTAG})  # gesendet wurde es, bestätigt ist es nicht

    def test_speichern_des_zustands_scheitert_dann_wird_nicht_gesendet(self):
        portal = self.portal()

        def kaputt(tag):
            raise RuntimeError("Datenbank gesperrt")

        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, vor=kaputt)
        self.assertEqual((ergebnis["tage"][MONTAG]["gesendet"], ergebnis["tage"][MONTAG]["ergebnis"]), (False, "nicht_gebucht"))
        self.assertEqual((portal.klicks, portal.bestellt), ([], set()))


if __name__ == "__main__":
    unittest.main()
