"""Vergleich der übernommenen Dateien mit homebase main (scripts/homebase_vergleich.py), gegen ein erfundenes lokales Repo."""

import contextlib
import importlib.util
import io
import subprocess
import tempfile
import unittest
from pathlib import Path

SKRIPT = Path(__file__).resolve().parent.parent / "scripts" / "homebase_vergleich.py"
spec = importlib.util.spec_from_file_location("homebase_vergleich", SKRIPT)
vergleich = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vergleich)


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.org", *args],
                          capture_output=True, text=True, check=True).stdout.strip()


class Vergleich(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.homebase = Path(temp.name) / "homebase"
        self.lunchloop = Path(temp.name) / "lunchloop"
        (self.homebase / "homebase").mkdir(parents=True)
        git(self.homebase, "init", "--quiet", "-b", "main")
        (self.homebase / "homebase" / "kern.py").write_text("a = 1\nb = 2\n", encoding="utf-8")
        git(self.homebase, "add", ".")
        git(self.homebase, "commit", "--quiet", "-m", "Stand eins")
        self.eins = git(self.homebase, "rev-parse", "HEAD")
        (self.lunchloop / "lunchloop").mkdir(parents=True)
        (self.lunchloop / "tests").mkdir()
        self.datei = self.lunchloop / "lunchloop" / "kern.py"
        self.datei.write_text(f"# Herkunft: homebase homebase/kern.py @ {self.eins}\n# Angepasst: nichts\na = 1\nb = 2\n", encoding="utf-8")

    def lauf(self, *args: str) -> tuple[int, str]:
        ausgabe, fehler = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(ausgabe), contextlib.redirect_stderr(fehler):
            code = vergleich.main(["--homebase", str(self.homebase), "--zweig", "main", "--wurzel", str(self.lunchloop), *args])
        return code, ausgabe.getvalue() + fehler.getvalue()

    def homebase_aendern(self, text="a = 1\nb = 3\n"):
        (self.homebase / "homebase" / "kern.py").write_text(text, encoding="utf-8")
        git(self.homebase, "commit", "--quiet", "-am", "Stand zwei")
        return git(self.homebase, "rev-parse", "HEAD")

    def test_unveraendert_ist_keine_abweichung(self):
        code, text = self.lauf()
        self.assertEqual(code, 0, text)
        self.assertIn("Keine Abweichung", text)

    def test_gegenstueck_wird_wie_herkunft_verglichen_und_uebernommen(self):
        # seitencheck.py und bestandsvergleich.py sind in LunchLoop entstanden; homebase hat sie übernommen. Ändert homebase sie, meldet
        # der Vergleich das ebenso.
        self.datei.write_text(f"# Gegenstück: homebase homebase/kern.py @ {self.eins}\na = 1\nb = 2\n", encoding="utf-8")
        zwei = self.homebase_aendern()
        code, text = self.lauf()
        self.assertEqual(code, 1, text)
        self.assertIn("ABWEICHUNG: lunchloop/kern.py", text)
        self.assertEqual(self.lauf("--uebernommen", "lunchloop/kern.py")[0], 0)
        self.assertIn(f"# Gegenstück: homebase homebase/kern.py @ {zwei}", self.datei.read_text(encoding="utf-8"))
        self.datei.write_text("# Gegenstück: homebase homebase/kern.py\n", encoding="utf-8")
        code, text = self.lauf()
        self.assertEqual(code, 1, text)
        self.assertIn("unvollständig", text)

    def test_geaenderte_quelle_wird_gemeldet_und_schlaegt_fehl(self):
        self.homebase_aendern()
        code, text = self.lauf()
        self.assertEqual(code, 1, text)
        self.assertIn("ABWEICHUNG: lunchloop/kern.py", text)
        self.assertIn("-b = 2", text)
        self.assertIn("+b = 3", text)

    def test_nur_melden_schlaegt_nicht_fehl(self):
        self.homebase_aendern()
        code, text = self.lauf("--nur-melden")
        self.assertEqual(code, 0, text)
        self.assertIn("ABWEICHUNG", text)

    def test_nach_dem_abgleich_setzt_uebernommen_den_stand(self):
        neu = self.homebase_aendern()
        code, text = self.lauf("--uebernommen", "lunchloop/kern.py")
        self.assertEqual(code, 0, text)
        self.assertIn(neu, self.datei.read_text(encoding="utf-8"))
        self.assertEqual(self.lauf()[0], 0)

    def test_nicht_geaenderte_andere_datei_in_homebase_stoert_nicht(self):
        (self.homebase / "homebase" / "anderes.py").write_text("x = 1\n", encoding="utf-8")
        git(self.homebase, "add", ".")
        git(self.homebase, "commit", "--quiet", "-m", "andere Datei")
        self.assertEqual(self.lauf()[0], 0)

    def test_quelle_in_homebase_geloescht_wird_gemeldet(self):
        git(self.homebase, "rm", "--quiet", "homebase/kern.py")
        git(self.homebase, "commit", "--quiet", "-m", "gelöscht")
        code, text = self.lauf()
        self.assertEqual((code, "nicht mehr" in text), (1, True))

    def test_unbekannter_commit_und_unvollstaendiger_vermerk_sind_fehler(self):
        self.datei.write_text("# Herkunft: homebase homebase/kern.py @ " + "0" * 40 + "\n", encoding="utf-8")
        code, text = self.lauf("--nur-melden")
        self.assertEqual(code, 1, text)  # Fehler zählen auch mit --nur-melden
        self.assertIn("gibt es in homebase nicht", text)
        self.datei.write_text("# Herkunft: homebase homebase/kern.py\n", encoding="utf-8")
        code, text = self.lauf()
        self.assertEqual(code, 1, text)
        self.assertIn("unvollständig", text)

    def test_ohne_erreichbares_homebase_ist_der_ausgang_2(self):
        code, text = self.lauf("--zweig", "gibt-es-nicht")
        self.assertEqual(code, 2, text)

    def test_die_echten_dateien_dieses_repos_tragen_gueltige_vermerke(self):
        gefunden, schlecht = vergleich.vermerke(vergleich.WURZEL)
        self.assertEqual(schlecht, [])
        kern = {str(d) for d in gefunden}
        for pflicht in ("lunchloop/bestellkern/mensamax.py", "lunchloop/bestellkern/buchungen.py", "lunchloop/bestellkern/automatik.py",
                        "lunchloop/bestellkern/sim.py", "lunchloop/geheim.py", "lunchloop/bestellkern/regeln.py",
                        "lunchloop/bestellkern/vorschau.py", "lunchloop/speicher.py", "lunchloop/bestellkern/seitencheck.py"):
            self.assertIn(pflicht, kern)  # vermerke() liefert auch unter Windows Pfade mit /


if __name__ == "__main__":
    unittest.main()
