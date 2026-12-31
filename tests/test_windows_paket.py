# Neu für LunchLoop (Etappe 5): Windows-Paket (Fenster, Benachrichtigung, Aufgabenplanung, Update-Prüfung, Hintergrundlauf). Nur erfundene Daten.
import base64
import io
import json
import os
import tempfile
import unittest
import unittest.mock
import xml.etree.ElementTree as ET
from datetime import date, datetime
from http import HTTPStatus
from pathlib import Path
from unittest.mock import patch

from lunchloop import __main__ as start
from lunchloop import __version__, aufgabe, benachrichtigung, changelog, fenster, geheim, nachholen, update
from lunchloop.dienst import Dienst

JETZT = datetime(2026, 12, 14, 7, 0)


class Fenster(unittest.TestCase):
    def test_befehl_nutzt_app_modus_und_gibt_die_adresse_als_ein_argument(self):
        adresse = "http://127.0.0.1:5000/#t=geheim&x=1 2"
        liste = fenster.befehl(adresse, Path("C:/Edge/msedge.exe"))
        self.assertIn(f"--app={adresse}", liste)
        self.assertEqual(len(liste), 3)

    def test_ohne_edge_oeffnet_der_standardbrowser(self):
        with patch.object(fenster, "edge_pfad", return_value=None), patch.object(fenster.webbrowser, "open") as offen:
            self.assertEqual(fenster.oeffnen("http://127.0.0.1:1/"), "browser")
        offen.assert_called_once_with("http://127.0.0.1:1/")

    def test_mit_edge_startet_ein_app_fenster(self):
        with tempfile.NamedTemporaryFile(suffix=".exe") as datei, patch.dict(os.environ, {"LUNCHLOOP_EDGE": datei.name}):
            with patch.object(fenster.subprocess, "Popen") as start_:
                self.assertEqual(fenster.oeffnen("http://127.0.0.1:1/"), "edge")
        self.assertEqual(start_.call_args.args[0][0], datei.name)

    def test_start_scheitert_der_standardbrowser_springt_ein(self):
        with tempfile.NamedTemporaryFile(suffix=".exe") as datei, patch.dict(os.environ, {"LUNCHLOOP_EDGE": datei.name}):
            with patch.object(fenster.subprocess, "Popen", side_effect=OSError), patch.object(fenster.webbrowser, "open") as offen:
                self.assertEqual(fenster.oeffnen("http://127.0.0.1:1/"), "browser")
        offen.assert_called_once()

    def test_falscher_edge_pfad_wird_ignoriert(self):
        with patch.dict(os.environ, {"LUNCHLOOP_EDGE": "/gibt/es/nicht.exe"}):
            self.assertIsNone(fenster.edge_pfad())


class Changelog(unittest.TestCase):
    def test_nur_ausgelieferte_versionen_in_reihenfolge_mit_umbrochenen_eintraegen(self):
        text = "# Änderungen\n\nVorspann\n\n## Nächste Version\n\n- noch nicht da\n\n## 0.2.0 (01.02.2027)\n\n- Erstens\n  geht weiter\n- Zweitens\n\n### Technisch\n\n- `Umbau`\n\n## 0.1.1\n\n### Technisch\n\n- Nur intern\n\n## 0.1.0\n\n- Start\n"
        self.assertEqual(changelog.aus_text(text), [
            {"version": "0.2.0", "datum": "01.02.2027", "punkte": ["Erstens geht weiter", "Zweitens"], "technisch": ["Umbau"]},
            {"version": "0.1.1", "datum": None, "punkte": [], "technisch": ["Nur intern"]},
            {"version": "0.1.0", "datum": None, "punkte": ["Start"], "technisch": []}])

    def test_changelog_im_repo_ist_lesbar_und_nennt_die_aktuelle_version(self):
        self.assertIn(__version__, [v["version"] for v in changelog.lesen()["versionen"]])

    def test_fehlende_oder_kaputte_datei_ist_kein_absturz(self):
        with tempfile.TemporaryDirectory() as ordner:
            kaputt = Path(ordner, "CHANGELOG.md")
            kaputt.write_bytes(b"\xff\xfe\x00")
            self.assertIsNone(changelog.lesen((Path(ordner, "fehlt.md"), kaputt)))


class Benachrichtigung(unittest.TestCase):
    def test_text_steht_nie_im_skript_sondern_nur_in_umgebungsvariablen(self):
        liste = benachrichtigung.befehl()
        skript = base64.b64decode(liste[-1]).decode("utf-16-le")
        self.assertIn("-EncodedCommand", liste)
        self.assertIn("$env:LUNCHLOOP_TEXT", skript)
        self.assertNotIn("Anna", skript)

    def test_ausserhalb_von_windows_passiert_nichts(self):
        with patch.object(benachrichtigung, "windows", return_value=False), patch.object(benachrichtigung.subprocess, "run") as lauf:
            self.assertFalse(benachrichtigung.zeigen("LunchLoop", "Text"))
        lauf.assert_not_called()

    def test_unter_windows_gehen_titel_und_text_als_umgebung_mit_und_fehler_werden_geschluckt(self):
        with patch.object(benachrichtigung, "windows", return_value=True), patch.object(benachrichtigung.subprocess, "run") as lauf:
            lauf.return_value.returncode = 0
            self.assertTrue(benachrichtigung.zeigen("Titel", "Text'; Remove-Item *"))
            self.assertEqual(lauf.call_args.kwargs["env"]["LUNCHLOOP_TEXT"], "Text'; Remove-Item *")
            lauf.side_effect = OSError
            self.assertFalse(benachrichtigung.zeigen("Titel", "Text"))


class Aufgabenplanung(unittest.TestCase):
    def test_xml_ist_gueltig_montags_mit_nachholen_ohne_adminrechte(self):
        wurzel = ET.fromstring(aufgabe.xml(r"C:\Users\A & B\py\pythonw.exe", "-m lunchloop --hintergrund", r"C:\Users\A & B\app"))
        ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
        self.assertIsNotNone(wurzel.find(".//t:Monday", ns))
        self.assertTrue(wurzel.find(".//t:StartBoundary", ns).text.endswith("06:30:00"))
        self.assertEqual(wurzel.find(".//t:StartWhenAvailable", ns).text, "true")
        # Ein Zeitlimit würde eine während des Laufs geöffnete Oberfläche nach der Frist beenden
        self.assertEqual(wurzel.find(".//t:ExecutionTimeLimit", ns).text, "PT0S")
        self.assertEqual(wurzel.find(".//t:RunLevel", ns).text, "LeastPrivilege")
        self.assertEqual(wurzel.find(".//t:MultipleInstancesPolicy", ns).text, "IgnoreNew")
        self.assertEqual(wurzel.find(".//t:Command", ns).text, r"C:\Users\A & B\py\pythonw.exe")  # Sonderzeichen sind maskiert
        # Ohne Arbeitsordner findet `-m lunchloop` das Paket im Installer nicht (es liegt in <Ziel>\app, nicht in der Python-Umgebung)
        self.assertEqual(wurzel.find(".//t:WorkingDirectory", ns).text, r"C:\Users\A & B\app")

    def test_montagsstart_wird_stuendlich_wiederholt_falls_die_berliner_faelligkeit_spaeter_liegt(self):
        wurzel = ET.fromstring(aufgabe.xml("pythonw.exe", "-m lunchloop --hintergrund", r"C:\app"))
        ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
        trigger = wurzel.find(".//t:CalendarTrigger", ns)
        self.assertEqual([k.tag.split("}")[1] for k in trigger][:2], ["Repetition", "StartBoundary"])  # Reihenfolge laut Schema
        self.assertEqual(trigger.find("t:Repetition/t:Interval", ns).text, "PT1H")
        self.assertEqual(trigger.find("t:Repetition/t:Duration", ns).text, "P1D")

    def test_in_jeder_zeitzone_trifft_ein_start_die_berliner_faelligkeit(self):
        # Review (P1): Windows plant in Ortszeit, fällig ist Montag 6:30 in Berlin. Mit stündlicher Wiederholung über 24 Stunden liegt
        # in jeder Zeitzone von UTC−12 bis UTC+14 ein Start am Berliner Montag ab 6:30, im Winter wie im Sommer.
        from datetime import time as uhrzeit, timedelta, timezone
        from zoneinfo import ZoneInfo
        berlin = ZoneInfo("Europe/Berlin")
        wurzel = ET.fromstring(aufgabe.xml("pythonw.exe", "-m lunchloop --hintergrund", r"C:\app"))
        ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
        dauer = {"PT12H": 12, "P1D": 24}[wurzel.find(".//t:CalendarTrigger/t:Repetition/t:Duration", ns).text]
        for montag in (date(2027, 1, 4), date(2027, 3, 29), date(2027, 11, 1)):
            for viertel in range(-12 * 4, 14 * 4 + 1):
                zone = timezone(timedelta(minutes=15 * viertel))
                starts = [datetime.combine(montag, uhrzeit(6, 30), zone) + timedelta(hours=k) for k in range(dauer + 1)]
                treffer = [t for t in (s.astimezone(berlin) for s in starts) if t.date() == montag and t.time() >= uhrzeit(6, 30)]
                self.assertTrue(treffer, (montag, zone))

    def test_anmelde_ausloeser_gilt_nur_fuer_das_eigene_konto(self):
        # Review (P1): Ein Anmelde-Auslöser ohne Benutzer gilt für jeden Benutzer und verlangt Administratorrechte
        ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
        with patch.dict(os.environ, {"USERNAME": "Anna", "USERDOMAIN": "PC-1"}):
            self.assertEqual(aufgabe.konto(), "PC-1\\Anna")
            wurzel = ET.fromstring(aufgabe.xml("pythonw.exe", "-m lunchloop --hintergrund", r"C:\app"))
        anmeldung = wurzel.find(".//t:LogonTrigger", ns)
        self.assertEqual(anmeldung.find("t:UserId", ns).text, "PC-1\\Anna")
        self.assertEqual([k.tag.split("}")[1] for k in anmeldung], ["Enabled", "UserId", "Delay"])  # Reihenfolge laut Schema
        self.assertEqual(wurzel.find(".//t:Principal/t:UserId", ns).text, "PC-1\\Anna")
        # Sonderzeichen im Kontonamen sind maskiert
        wurzel = ET.fromstring(aufgabe.xml("pythonw.exe", "-m lunchloop --hintergrund", r"C:\app", benutzer="PC\\A&B"))
        self.assertEqual(wurzel.find(".//t:LogonTrigger/t:UserId", ns).text, "PC\\A&B")

    def test_ohne_kontonamen_entfaellt_der_anmelde_ausloeser(self):
        ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
        with patch.dict(os.environ, {"USERNAME": "", "USERDOMAIN": "PC-1"}):
            self.assertEqual(aufgabe.konto(), "")
            wurzel = ET.fromstring(aufgabe.xml("pythonw.exe", "-m lunchloop --hintergrund", r"C:\app"))
        self.assertIsNone(wurzel.find(".//t:LogonTrigger", ns))
        self.assertIsNone(wurzel.find(".//t:UserId", ns))
        self.assertIsNotNone(wurzel.find(".//t:CalendarTrigger", ns))
        self.assertEqual(wurzel.find(".//t:StartWhenAvailable", ns).text, "true")

    def test_aufgabenname_gilt_je_windows_benutzer(self):
        with patch.dict(os.environ, {"USERNAME": "Anna"}):
            self.assertEqual(aufgabe.name(), "LunchLoop Automatik Anna")
        with patch.dict(os.environ, {"USERNAME": 'A/B:C*'}):
            self.assertEqual(aufgabe.name(), "LunchLoop Automatik A_B_C_")
        with patch.dict(os.environ, {"USERNAME": ""}):
            self.assertEqual(aufgabe.name(), "LunchLoop Automatik")

    def test_schtasks_nutzt_den_benutzernamen_der_aufgabe(self):
        with patch.dict(os.environ, {"USERNAME": "Anna"}), patch.object(aufgabe, "windows", return_value=True), \
                patch.object(aufgabe.subprocess, "run") as lauf:
            lauf.return_value.returncode = 0
            aufgabe.einrichten("python.exe")
            aufgabe.entfernen()
            aufgabe.vorhanden()
        for aufruf in lauf.call_args_list:
            liste = aufruf.args[0]
            self.assertEqual(liste[liste.index("/TN") + 1], "LunchLoop Automatik Anna")

    def test_arbeitsordner_ist_der_app_ordner_neben_dem_python(self):
        self.assertEqual(aufgabe.arbeitsordner(r"C:\Users\A\AppData\Local\Programs\LunchLoop\python\python.exe"),
                         r"C:\Users\A\AppData\Local\Programs\LunchLoop\app")

    def test_pythonw_statt_python_damit_kein_konsolenfenster_aufgeht(self):
        self.assertEqual(aufgabe.programm_und_argumente("python.exe")[0], "pythonw.exe")
        self.assertEqual(aufgabe.programm_und_argumente("pythonw.exe")[0], "pythonw.exe")

    def test_ausserhalb_von_windows_wird_nichts_eingerichtet(self):
        with patch.object(aufgabe, "windows", return_value=False), patch.object(aufgabe.subprocess, "run") as lauf:
            self.assertFalse(aufgabe.einrichten("python.exe"))
            self.assertFalse(aufgabe.entfernen())
        lauf.assert_not_called()

    def test_unter_windows_ruft_schtasks_mit_der_xml_datei_auf(self):
        with patch.object(aufgabe, "windows", return_value=True), patch.object(aufgabe.subprocess, "run") as lauf:
            lauf.return_value.returncode = 0
            self.assertTrue(aufgabe.einrichten("python.exe"))
        liste = lauf.call_args.args[0]
        self.assertEqual(liste[:2], ["schtasks", "/Create"])
        self.assertIn("/XML", liste)
        self.assertIn("/F", liste)


class Aktualisierung(unittest.TestCase):
    def test_versionsvergleich(self):
        self.assertTrue(update.neuer("v0.2.0", "0.1.0"))
        self.assertTrue(update.neuer("0.10.0", "0.9.5"))
        self.assertFalse(update.neuer("0.1.0", "0.1.0"))
        self.assertFalse(update.neuer("kaputt", "0.1.0"))

    def _oeffnen(self, inhalt):
        class Antwort(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False
        return lambda anfrage, timeout=None: Antwort(json.dumps(inhalt).encode())

    def test_abrufen_liest_version_und_adresse(self):
        daten = {"tag_name": "v0.2.0", "html_url": "https://github.com/blorbeer-cmd/LunchLoop/releases/tag/v0.2.0"}
        self.assertEqual(update.abrufen(self._oeffnen(daten)), {"version": "0.2.0", "adresse": daten["html_url"]})

    def test_fremde_adresse_und_unlesbare_antwort_werden_verworfen(self):
        self.assertIsNone(update.abrufen(self._oeffnen({"tag_name": "v0.2.0", "html_url": "https://boese.example/x"})))
        self.assertIsNone(update.abrufen(self._oeffnen({"tag_name": "neu", "html_url": "https://github.com/blorbeer-cmd/LunchLoop/x"})))

        def kaputt(anfrage, timeout=None):
            raise OSError("kein Netz")
        self.assertIsNone(update.abrufen(kaputt))

    def test_anfrage_enthaelt_keine_persoenlichen_daten(self):
        gesehen = []

        def oeffnen(anfrage, timeout=None):
            gesehen.append(anfrage)
            raise OSError
        update.abrufen(oeffnen)
        self.assertEqual(gesehen[0].full_url, update.ADRESSE)
        self.assertEqual(gesehen[0].data, None)
        self.assertEqual(sorted(gesehen[0].headers), ["Accept", "User-agent"])


class DienstPaket(unittest.TestCase):
    def setUp(self):
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        self.gefunden = {"version": "9.0.0", "adresse": "https://github.com/blorbeer-cmd/LunchLoop/releases/tag/v9.0.0"}
        self.fragen = 0

        def abfrage():
            self.fragen += 1
            return self.gefunden
        self.dienst = Dienst(ordner.name, geheim=geheim.Speicherintern(), jetzt_fn=lambda: JETZT, update_fn=abfrage)

    def test_erststart_zeigt_hinweis_bis_er_gelesen_wurde(self):
        self.assertTrue(self.dienst.status()["erststart"])
        self.assertEqual(self.dienst.erststart_quittieren()[0], HTTPStatus.OK)
        self.assertFalse(self.dienst.status()["erststart"])

    def test_update_wird_hoechstens_einmal_am_tag_geprueft_und_gemeldet(self):
        self.assertIsNone(self.dienst.status()["update"])
        self.dienst.update_pruefen()
        self.dienst.update_pruefen()
        self.assertEqual(self.fragen, 1)
        self.assertEqual(self.dienst.status()["update"], self.gefunden)

    def test_fehlgeschlagene_pruefung_behaelt_den_letzten_bekannten_stand(self):
        self.dienst.update_pruefen()
        self.dienst.speicher.meta_json_speichern("update", {**self.dienst.speicher.meta_json("update"), "geprueft": "2026-12-01T07:00:00"})
        self.dienst.update_fn = lambda: None
        self.dienst.update_pruefen()
        self.assertEqual(self.dienst.status()["update"], self.gefunden)

    def test_automatiklaeufe_der_laufenden_app_werden_einmal_je_aenderung_gemeldet(self):
        self.dienst.speicher.seitencheck_setzen("Seite geändert: Wochenanzeige fehlt.", JETZT)
        gemeldet = []
        self.dienst.melden = gemeldet.append
        for ergebnis in ("pause", "pause", "pause", "fertig", "spaeter", "spaeter", "aufgegeben"):
            self.dienst._automatik_gemeldet(ergebnis)
        self.assertEqual(gemeldet, ["pause", "fertig", "spaeter", "aufgegeben"])  # die Wiederholungen jede Minute melden nichts erneut

    def test_gespeicherter_seitenfehler_wird_auch_nach_neustarts_nur_einmal_gemeldet(self):
        self.dienst.speicher.seitencheck_setzen("Seite geändert: Wochenanzeige fehlt.", JETZT)
        ordner = self.dienst.speicher.pfad.parent
        frische = [Dienst(ordner, geheim=geheim.Speicherintern(), jetzt_fn=lambda: JETZT) for _ in range(3)]
        self.assertEqual([d.seitenfehler_neu() for d in frische], [True, False, False])
        self.dienst.speicher.seitencheck_setzen(None, JETZT)  # Seite wieder in Ordnung
        self.assertFalse(frische[0].seitenfehler_neu())
        self.dienst.speicher.seitencheck_setzen("Seite geändert: Menüpunkt fehlt.", JETZT)  # ein neuer Fehler wird wieder gemeldet
        self.assertTrue(frische[1].seitenfehler_neu())

    def test_benachrichtigung_nennt_nicht_bestaetigte_bestellungen_ohne_namen(self):
        self.assertEqual(benachrichtigung.text("fertig", 0), benachrichtigung.TEXTE["fertig"])
        self.assertIn("1 Bestellung hat", benachrichtigung.text("fertig", 1))
        self.assertIn("3 Bestellungen hat", benachrichtigung.text("fertig", 3))
        self.assertEqual(benachrichtigung.text("spaeter", 3), benachrichtigung.TEXTE["spaeter"])

    def test_fehler_der_benachrichtigung_stoeren_die_automatik_nicht(self):
        def kaputt(_):
            raise OSError("keine Benachrichtigung")
        self.dienst.melden = kaputt
        self.dienst._automatik_gemeldet("fertig")  # kein Fehler nach außen
        self.dienst.melden = None
        self.dienst._automatik_gemeldet("fertig")

    def test_manipulierte_adresse_im_speicher_wird_nicht_angezeigt(self):
        self.dienst.speicher.meta_json_speichern("update", {"geprueft": "2026-12-14T07:00:00", "version": "9.0.0", "adresse": "https://boese.example/"})
        self.assertIsNone(self.dienst.status()["update"])


class FalscherDienst:
    """Minimaler Ersatz für den Dienst im Hintergrundlauf."""
    def __init__(self, antworten, offen=0, seitencheck=None, geplant=None):
        self.antworten, self.offen, self.aufrufe = list(antworten), offen, 0
        self.speicher = self
        self._seitencheck = seitencheck
        self.geplant = list(geplant or [])  # Reihenfolge der Antworten von automatik_naechster_versuch
        self.uhrzeit = JETZT
        self.nicht_bestaetigt = 0
        self.nachgeholt = None
        self.gemeldet = None

    def jetzt(self):
        return self.uhrzeit

    def automatik_naechster_versuch(self):
        return self.geplant.pop(0) if len(self.geplant) > 1 else (self.geplant[0] if self.geplant else None)

    def buchungen_klaeren(self): pass
    def seitencheck_laden(self): return self._seitencheck
    def automatik_offen(self): return self.nicht_bestaetigt
    def nachgeholt_text(self): return self.nachgeholt

    def seitenfehler_neu(self):
        neu = self._seitencheck is not None and self._seitencheck != self.gemeldet
        self.gemeldet = self._seitencheck
        return neu
    def buchungen(self, nur_offen=False): return [1] * self.offen

    def automatik_pruefen(self):
        self.aufrufe += 1
        antwort = self.antworten.pop(0) if self.antworten else None
        if isinstance(antwort, Exception):
            raise antwort
        return antwort


class Hintergrund(unittest.TestCase):
    def lauf(self, dienst, **kw):
        uhr = iter(range(0, 10_000, 30))
        return start.hintergrund_lauf(dienst, **{"warten": lambda s: None, "uhr": lambda: next(uhr), **kw})

    def test_abgelehnte_bestellungen_stehen_als_zahl_in_der_meldung(self):
        dienst = FalscherDienst(["fertig"])
        dienst.nicht_bestaetigt = 5
        self.assertIn("5 Bestellungen hat MensaMax nicht bestätigt", self.lauf(dienst))
        self.assertEqual(self.lauf(FalscherDienst(["fertig"])), benachrichtigung.TEXTE["fertig"])

    def test_nachgeholte_wochen_stehen_vor_dem_ergebnis_der_woche_oder_allein(self):
        for ergebnis, dazu in (("nachgeholt", "„Meldungen“"), ("fertig", "abgearbeitet"), ("aufgegeben", "konnte nichts bestellen")):
            with self.subTest(ergebnis=ergebnis):
                dienst = FalscherDienst([ergebnis])
                dienst.nachgeholt = "Verpasste Wochen nachgeholt: 28 Essen bestellt, 12 nicht bestellt. 2 Wochen waren schon vorbei."
                text = self.lauf(dienst)
                self.assertTrue(text.startswith(dienst.nachgeholt))
                self.assertIn(dazu, text)
                self.assertLessEqual(len(text), 250)  # Windows bekommt höchstens 250 Zeichen (benachrichtigung.zeigen)

    def test_lange_meldung_nennt_ausgang_und_naechsten_schritt_vollstaendig(self):
        stand = nachholen.Stand(True, erledigt=(date(2027, 1, 4), date(2027, 1, 11)), vorbei=(date(2026, 12, 21), date(2026, 12, 28)))
        _, ueblich = nachholen.bericht(stand, {date(2027, 1, 4): {"gebucht": range(30)}, date(2027, 1, 11): {"fehler": "x"}})
        for satz in (ueblich, ueblich + " Noch ein Satz." * 10):
            for ergebnis, offen, schritt in (("aufgegeben", 0, "Bitte in LunchLoop selbst bestellen."), ("fertig", 5, "nachsehen."), ("fertig", 0, "abgearbeitet"),
                                             ("spaeter", 0, "später noch einmal"), ("nachgeholt", 0, "")):
                for pause in (False, True):
                    with self.subTest(laenge=len(satz), ergebnis=ergebnis, offen=offen, pause=pause):
                        text = benachrichtigung.text(ergebnis, offen, satz, pause=pause)
                        schritt = "Bitte direkt bei Mensahaus prüfen und bestellen." if pause and ergebnis == "aufgegeben" else schritt
                        self.assertLessEqual(len(text), benachrichtigung.LAENGE)
                        self.assertEqual("Mensahaus hat seine Seite geändert" in text, pause and ergebnis != "spaeter")
                        self.assertIn(schritt, text)
                        self.assertTrue(benachrichtigung.BERICHT in text or satz == ueblich and satz in text, text)

    def test_derselbe_seitenfehler_wird_bei_spaeteren_starts_nicht_erneut_gemeldet(self):
        dienst = FalscherDienst([None, "pause", None], seitencheck={"seit": "x", "text": "Seite geändert"})
        self.assertIn("Seite geändert", self.lauf(dienst))
        self.assertIsNone(self.lauf(dienst))  # Automatik aus: nichts
        self.assertIsNone(self.lauf(dienst))  # Automatik pausiert, Fehler unverändert: nichts

    def test_ausgang_der_woche_steht_auch_bei_geaenderter_seite_in_der_meldung(self):
        for antworten, offen, erwartet in ((["spaeter", "aufgegeben"], 0, benachrichtigung.GESCHEITERT_PAUSE), (["aufgegeben", "pause"], 1, benachrichtigung.GESCHEITERT_PAUSE),
                                           (["nachgeholt", "pause"], 1, benachrichtigung.SEITE), (["fertig"], 0, "Wochenbestellung abgearbeitet. Mensahaus hat seine Seite geändert")):
            for bekannt in (False, True):  # auch wenn der Seitenfehler schon früher gemeldet wurde
                with self.subTest(antworten=antworten, bekannt=bekannt):
                    dienst = FalscherDienst(list(antworten), offen=offen, seitencheck={"seit": "x", "text": "Seite geändert"})
                    if bekannt:
                        dienst.seitenfehler_neu()
                    self.assertIn(erwartet, self.lauf(dienst, maximal=60))

    def test_nichts_zu_tun_beendet_sofort_ohne_meldung(self):
        dienst = FalscherDienst([None])
        self.assertIsNone(self.lauf(dienst))
        self.assertEqual(dienst.aufrufe, 1)

    def test_spaeterer_versuch_wird_abgewartet_dann_gemeldet(self):
        dienst = FalscherDienst(["spaeter", "fertig"])
        self.assertIn("abgearbeitet", self.lauf(dienst))
        self.assertEqual(dienst.aufrufe, 2)

    def test_geplanter_spaeterer_versuch_haelt_den_lauf_offen_bis_er_faellig_ist(self):
        from datetime import timedelta
        spaeter = JETZT + timedelta(minutes=30)
        # nach „spaeter“ liefert die Automatik bis zum geplanten Zeitpunkt None: der Lauf muss trotzdem weiterwarten
        dienst = FalscherDienst(["spaeter", None, None, "fertig"], geplant=[spaeter, spaeter, spaeter, None])
        self.assertIn("abgearbeitet", self.lauf(dienst))
        self.assertEqual(dienst.aufrufe, 4)

    def test_beenden_in_der_oberflaeche_beendet_auch_einen_wartenden_hintergrundlauf(self):
        # Review PR #10 R2 (P2): ein geplanter Versuch hält den Lauf sonst bis zu HINTERGRUND_MAX offen
        import threading
        beenden = threading.Event()
        dienst = FalscherDienst(["spaeter"] * 1000)
        self.lauf(dienst, beenden=beenden, warten=lambda s: beenden.set())
        self.assertEqual(dienst.aufrufe, 1)  # nach dem ersten Warten Schluss, nicht erst nach der Höchstzeit

    def test_dauerhaft_spaeter_endet_nach_der_hoechstzeit_mit_warnung(self):
        dienst = FalscherDienst(["spaeter"] * 1000)
        text = self.lauf(dienst, maximal=120)
        self.assertIn("Nicht alles", text)
        self.assertLess(dienst.aufrufe, 10)

    def test_fehler_der_automatik_ist_nie_ein_stiller_erfolg(self):
        self.assertIn("Nicht alles", self.lauf(FalscherDienst([RuntimeError("x")] * 1000), maximal=60))

    def test_aufgegebene_automatik_wird_nie_als_erfolg_gemeldet(self):
        self.assertEqual(self.lauf(FalscherDienst(["aufgegeben"])), benachrichtigung.TEXTE["aufgegeben"])
        self.assertNotIn("abgearbeitet", benachrichtigung.TEXTE["aufgegeben"])

    def test_wartezeit_deckt_alle_geplanten_wiederholungen_ab(self):
        from lunchloop.bestellkern import automatik
        self.assertGreaterEqual(start.HINTERGRUND_MAX, automatik.VERSUCHE * automatik.PAUSE.total_seconds())

    def test_geaenderte_seite_wird_gemeldet(self):
        self.assertIn("Seite geändert", self.lauf(FalscherDienst(["pause"], seitencheck={"text": "x"})))

    def test_offene_buchung_nach_ablauf_wird_gemeldet(self):
        self.assertIn("Nicht alles", self.lauf(FalscherDienst([None] * 1000, offen=1), maximal=60))


class Bauskript(unittest.TestCase):
    def laden(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("windows_bauen", Path(__file__).resolve().parent.parent / "scripts" / "windows_bauen.py")
        modul = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modul)
        return modul

    def test_version_wird_nur_im_paket_gesetzt(self):
        modul = self.laden()
        with tempfile.TemporaryDirectory() as ordner:
            paket = Path(ordner)
            (paket / "app" / "lunchloop").mkdir(parents=True)
            datei = paket / "app" / "lunchloop" / "__init__.py"
            datei.write_text('# Kopf\n__version__ = "0.1.0"\n', encoding="utf-8")
            modul.version_setzen(paket, "2.3.4")
            self.assertIn('__version__ = "2.3.4"', datei.read_text(encoding="utf-8"))
            with self.assertRaises(SystemExit):
                modul.version_setzen(paket, '1.0.0"; import os')  # nie beliebiger Text in den Programmcode

    def test_paketversion_im_repo_ist_eine_gueltige_version(self):
        from lunchloop import __version__
        self.assertIsNotNone(update.version_tupel(__version__))


    def test_verknuepfungen_und_installer_tragen_das_logo(self):
        wurzel = Path(__file__).resolve().parent.parent
        iss = (wurzel / "installer" / "lunchloop.iss").read_text(encoding="utf-8")
        ico = wurzel / "lunchloop" / "static" / "lunchloop.ico"
        kopf = ico.read_bytes()[:6]
        self.assertEqual(kopf[:4], b"\x00\x00\x01\x00")  # ICO-Datei
        self.assertGreaterEqual(int.from_bytes(kopf[4:6], "little"), 4)  # mehrere Größen, auch 16 px für die Taskleiste
        self.assertIn("SetupIconFile=..\\lunchloop\\static\\lunchloop.ico", iss)
        verknuepfungen = [z for z in iss.splitlines() if z.startswith("Name: \"{auto")]
        self.assertEqual(len(verknuepfungen), 2)
        for zeile in verknuepfungen:  # das Paket kopiert lunchloop/ nach {app}/app/lunchloop
            self.assertIn('IconFilename: "{app}\\app\\lunchloop\\static\\lunchloop.ico"', zeile)


class Aufruf(unittest.TestCase):
    def test_zweiter_start_oeffnet_das_fenster_des_laufenden_lunchloop_erneut(self):
        with tempfile.TemporaryDirectory() as ordner, patch.dict(os.environ, {"LUNCHLOOP_DATEN": ordner}):
            sperre = start.ordner_sperren(Path(ordner))
            try:
                start.adresse_merken(Path(ordner), "http://127.0.0.1:4711/?token=abc")
                with patch.object(start.fenster, "oeffnen") as offen, self.assertRaises(SystemExit) as e:
                    start.main([])
            finally:
                sperre.close()
        self.assertEqual(e.exception.code, 0)
        offen.assert_called_once_with("http://127.0.0.1:4711/?token=abc")

    def setUp(self):
        self.abfragen = unittest.mock.Mock(return_value=None)  # nie echtes Netz

    def _hintergrundstart(self, lauf):
        """main(["--hintergrund"]) mit echtem Dienst und Server im Testordner; `lauf` ersetzt den eigentlichen Hintergrundlauf."""
        warten = []

        def ende(_beenden):
            warten.append(True)
            raise KeyboardInterrupt

        with tempfile.TemporaryDirectory() as ordner, patch.dict(os.environ, {"LUNCHLOOP_DATEN": ordner}):
            with patch.object(start.geheim, "standard", geheim.Speicherintern), patch.object(start, "hintergrund_lauf", lauf), \
                    patch.object(start.benachrichtigung, "zeigen"), patch.object(start, "_dauerhaft_warten", ende), \
                    patch.object(update, "abrufen", self.abfragen):
                start.main(["--hintergrund"])
            uebrig = (Path(ordner) / start.ADRESSDATEI).exists()
        return warten, uebrig

    def test_beenden_in_der_oberflaeche_beendet_das_warten(self):
        import threading
        beenden = threading.Event()
        threading.Timer(0.2, beenden.set).start()
        fertig = threading.Event()
        faden = threading.Thread(target=lambda: (start._dauerhaft_warten(beenden), fertig.set()), daemon=True)
        faden.start()
        self.assertTrue(fertig.wait(5))

    def test_hintergrundlauf_stellt_die_oberflaeche_bereit_und_beendet_sich_ohne_nutzung(self):
        gesehen = []

        def lauf(dienst, **_):
            gesehen.append((Path(os.environ["LUNCHLOOP_DATEN"]) / start.ADRESSDATEI).read_text(encoding="utf-8"))  # Adresse liegt schon bereit
        warten, uebrig = self._hintergrundstart(lauf)
        self.assertTrue(gesehen[0].startswith("http://127.0.0.1:"))
        self.assertEqual(warten, [])  # niemand hat die Oberfläche geöffnet: der Prozess endet
        self.assertFalse(uebrig)

    def test_oeffnet_die_familie_waehrend_des_hintergrundlaufs_die_oberflaeche_bleibt_lunchloop_bestehen(self):
        import urllib.request

        class KeinFolgen(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None

        dienste = []

        def lauf(dienst, **_):
            dienste.append(dienst)
            adresse = (Path(os.environ["LUNCHLOOP_DATEN"]) / start.ADRESSDATEI).read_text(encoding="utf-8")
            try:
                urllib.request.build_opener(KeinFolgen).open(adresse, timeout=5)
            except urllib.error.HTTPError:
                pass  # 303 mit Cookie ist die erwartete Antwort
        warten, uebrig = self._hintergrundstart(lauf)
        self.assertEqual(warten, [True])  # wie ein normaler Start: es wartet weiter, bis es beendet wird
        self.assertIsNotNone(dienste[0].melden)  # und meldet weitere Automatik-Läufe per Windows-Benachrichtigung
        self.assertFalse(uebrig)  # beim Beenden ist die Adresse wieder weg

    def test_beenden_waehrend_des_hintergrundlaufs_bei_offener_oberflaeche_beendet_den_prozess(self):
        import urllib.request

        class KeinFolgen(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None

        def lauf(dienst, beenden):
            adresse = (Path(os.environ["LUNCHLOOP_DATEN"]) / start.ADRESSDATEI).read_text(encoding="utf-8")
            try:
                urllib.request.build_opener(KeinFolgen).open(adresse, timeout=5)  # Oberfläche geöffnet
            except urllib.error.HTTPError:
                pass
            beenden.set()  # wie nach POST /api/beenden
        warten, uebrig = self._hintergrundstart(lauf)
        self.assertEqual(warten, [])  # bleibt nicht als normales LunchLoop bestehen
        self.assertFalse(uebrig)

    def test_faellige_updatepruefung_laeuft_schon_beim_hintergrundstart(self):
        reihenfolge = []
        self.abfragen.side_effect = lambda: reihenfolge.append("update")
        self._hintergrundstart(lambda dienst, **_: reihenfolge.append("lauf"))
        self.assertEqual(reihenfolge, ["update", "lauf"])  # vor dem Lauf, nicht erst nach der ersten Minute

    def test_fehler_der_updatepruefung_verhindert_den_start_nicht(self):
        self.abfragen.side_effect = RuntimeError("kein Netz")
        gelaufen = []
        self._hintergrundstart(lambda dienst, **_: gelaufen.append(True))
        self.assertEqual(gelaufen, [True])

    def test_fremde_adresse_in_der_datei_wird_nie_geoeffnet(self):
        with tempfile.TemporaryDirectory() as ordner:
            start.adresse_merken(Path(ordner), "https://boese.example/")
            with patch.object(start.fenster, "oeffnen") as offen:
                self.assertFalse(start.vorhandene_oeffnen(Path(ordner)))
            offen.assert_not_called()
            self.assertFalse(start.vorhandene_oeffnen(Path(ordner) / "gibtsnicht"))


    def test_unbekannte_angabe_wird_abgelehnt(self):
        with self.assertRaises(SystemExit) as e:
            start.main(["--quatsch"])
        self.assertIn("Unbekannte Angabe", str(e.exception))

    def test_hintergrundstart_bei_laufender_app_beendet_still(self):
        with tempfile.TemporaryDirectory() as ordner, patch.dict(os.environ, {"LUNCHLOOP_DATEN": ordner}):
            sperre = start.ordner_sperren(Path(ordner))
            try:
                with self.assertRaises(SystemExit) as e:
                    start.main(["--hintergrund"])
            finally:
                sperre.close()
        self.assertEqual(e.exception.code, 0)

    def test_aufgabe_einrichten_meldet_den_ausgang_als_exitcode(self):
        for ok, code in ((True, 0), (False, 1)):
            with patch.object(start.aufgabe, "einrichten", return_value=ok), self.assertRaises(SystemExit) as e:
                start.main(["--aufgabe", "einrichten"])
            self.assertEqual(e.exception.code, code)


if __name__ == "__main__":
    unittest.main()
