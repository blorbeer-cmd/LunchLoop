"""Release anlegen (scripts/release_anlegen.sh) an einem Übungs-Repo mit nachgebautem „gh“, ohne Netz."""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SKRIPT = Path(__file__).resolve().parent.parent / "scripts" / "release_anlegen.sh"

# Nachgebautes gh: Liste aus einer Datei, Tag über die „API“ nur, wenn es ihn noch nicht gibt, Release wird nur protokolliert
GH = r"""#!/usr/bin/env bash
set -euo pipefail
case "$1 $2" in
  "release list") [[ ! -e "$BASIS/liste-kaputt" ]] || exit 1; cat "$BASIS/releases" ;;
  "release create")
    printf '%s\n' "$@" > "$BASIS/erstellt"
    while [[ "$1" != --notes-file ]]; do shift; done
    cp "$2" "$BASIS/text" ;;
  "api --silent")
    if [[ -e "$BASIS/fremder-commit" ]]; then git push -q origin "$(cat "$BASIS/fremder-commit"):refs/tags/v0.1.1"; fi
    for wert in "$@"; do case "$wert" in ref=*) ref="${wert#ref=}" ;; sha=*) sha="${wert#sha=}" ;; esac; done
    if [[ -n "$(git ls-remote origin "$ref")" ]]; then echo "Reference already exists" >&2; exit 1; fi
    git push -q origin "$sha:$ref" ;;
  *) echo "unerwartet: $*" >&2; exit 2 ;;
esac
"""


@unittest.skipIf(os.name == "nt" or not shutil.which("bash"), "läuft in der CI unter Linux")
class ReleaseAnlegen(unittest.TestCase):
    def setUp(self):
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        self.basis = Path(ordner.name)
        self.repo = self.basis / "repo"
        programme = self.basis / "bin"
        programme.mkdir()
        (programme / "gh").write_text(GH, encoding="utf-8")
        (programme / "gh").chmod(0o755)
        self.umgebung = {**os.environ, "PATH": f"{programme}{os.pathsep}{os.environ['PATH']}", "BASIS": str(self.basis),
                         "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.org",
                         "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.org"}
        (self.basis / "releases").write_text("", encoding="utf-8")
        self.git("init", "-q", "--bare", str(self.basis / "origin.git"), ort=self.basis)
        self.git("init", "-q", str(self.repo), ort=self.basis)
        self.git("remote", "add", "origin", str(self.basis / "origin.git"))
        self.git("commit", "-q", "--allow-empty", "-m", "früher")
        self.anderer = self.git("rev-parse", "HEAD")
        (self.repo / "docs").mkdir()
        (self.repo / "docs" / "release-text.md").write_text("Einleitung\n\n{{NEU}}\n\nInstallieren\n", encoding="utf-8")
        self.changelog("- Neu A\n- Neu B")
        (self.repo / "Setup.exe").write_text("erfunden", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "gebaut")
        self.gebaut = self.git("rev-parse", "HEAD")

    def git(self, *argumente, ort=None):
        return subprocess.run(["git", *argumente], cwd=ort or self.repo, env=self.umgebung, check=True, capture_output=True, text=True).stdout.strip()

    def skript(self, version="0.1.1"):
        return subprocess.run(["bash", str(SKRIPT), version, "Setup.exe"], cwd=self.repo, env=self.umgebung, capture_output=True, text=True)

    def changelog(self, eintraege, naechste="", version="0.1.1"):
        (self.repo / "CHANGELOG.md").write_text(f"# Änderungen\n\n## Nächste Version\n\n{naechste}\n\n## {version} (01.02.2030)\n\n{eintraege}\n\n"
                                                "## 0.1.0 (01.01.2030)\n\n- Alt\n", encoding="utf-8")

    def tag(self):
        zeilen = self.git("ls-remote", "origin", "refs/tags/v0.1.1", "refs/tags/v0.1.1^{}").splitlines()
        return zeilen[-1].split("\t")[0] if zeilen else None

    def erstellt(self):
        datei = self.basis / "erstellt"
        return datei.read_text(encoding="utf-8").splitlines() if datei.exists() else None

    def test_nur_die_hoechste_version_wird_neuestes_release(self):
        for releases, neuestes in (("", "true"), ("v0.1.0\n", "true"), ("v0.2.0\nv0.1.0\n", "false"), ("v0.0.10\nv0.0.9\n", "true"), ("v0.1.10\n", "false")):
            with self.subTest(releases=releases):
                (self.basis / "releases").write_text(releases, encoding="utf-8")
                lauf = self.skript()
                self.assertEqual(lauf.returncode, 0, lauf.stderr)
                self.assertEqual(self.tag(), self.gebaut)
                self.assertIn(f"--latest={neuestes}", self.erstellt())
                self.assertIn("--verify-tag", self.erstellt())

    def test_release_seite_zeigt_nur_die_eintraege_dieser_version(self):
        lauf = self.skript()
        self.assertEqual(lauf.returncode, 0, lauf.stderr)
        self.assertEqual((self.basis / "text").read_text(encoding="utf-8"), "Einleitung\n\n- Neu A\n- Neu B\n\nInstallieren\n")

    def test_unfertiges_changelog_veroeffentlicht_nichts(self):
        for name, eintraege, naechste, version in (("leer", "", "", "0.1.1"), ("fehlt", "- X", "", "0.1.10"), ("vergessen", "- X", "- Noch offen", "0.1.1"),
                                                   ("sehr viel vergessen", "- X", ("- " + "x" * 140 + "\n") * 2000, "0.1.1")):
            with self.subTest(name):
                self.changelog(eintraege, naechste, version)
                lauf = self.skript()
                self.assertEqual(lauf.returncode, 1)
                self.assertIn("CHANGELOG.md", lauf.stderr)
                self.assertEqual((self.tag(), self.erstellt()), (None, None))

    def test_technisches_steht_nicht_auf_der_release_seite_und_zaehlt_als_offener_eintrag(self):
        self.changelog("- Spürbar\n\n### Technisch\n\n- Umbau", naechste="### Technisch")  # leerer Teil unter „Nächste Version“ stört nicht
        lauf = self.skript()
        self.assertEqual(lauf.returncode, 0, lauf.stderr)
        notiz = (self.basis / "text").read_text(encoding="utf-8")
        self.assertIn("- Spürbar", notiz)
        self.assertNotIn("Umbau", notiz)
        self.assertNotIn("Technisch", notiz)

    def test_nur_technische_version_erscheint_mit_neutralem_hinweis(self):
        self.changelog("### Technisch\n\n- Umbau")
        lauf = self.skript()
        self.assertEqual(lauf.returncode, 0, lauf.stderr)
        self.assertEqual((self.basis / "text").read_text(encoding="utf-8"),
                         "Einleitung\n\n- Verbesserungen im Hintergrund, an der Bedienung ändert sich nichts.\n\nInstallieren\n")

    def test_offener_technischer_eintrag_oder_leerer_teil_veroeffentlicht_nichts(self):
        for eintraege, naechste in (("- Spürbar", "### Technisch\n\n- Umbau"), ("### Technisch", "")):
            with self.subTest(eintraege=eintraege):
                self.changelog(eintraege, naechste=naechste)
                self.assertEqual(self.skript().returncode, 1)
                self.assertEqual((self.tag(), self.erstellt()), (None, None))

    def test_vorhandener_tag_auf_dem_gebauten_commit_gilt_auch_mit_eigener_nachricht(self):
        self.git("tag", "-a", "v0.1.1", "-m", "Version")
        self.git("push", "-q", "origin", "v0.1.1")
        lauf = self.skript()
        self.assertEqual(lauf.returncode, 0, lauf.stderr)
        self.assertIsNotNone(self.erstellt())

    def test_tag_auf_anderem_commit_veroeffentlicht_nichts(self):
        self.git("push", "-q", "origin", f"{self.anderer}:refs/tags/v0.1.1")
        lauf = self.skript()
        self.assertEqual(lauf.returncode, 1)
        self.assertIn("nichts veröffentlicht", lauf.stderr)
        self.assertEqual((self.tag(), self.erstellt()), (self.anderer, None))

    def test_tag_der_erst_beim_anlegen_dazwischenkommt_bricht_ab(self):
        (self.basis / "fremder-commit").write_text(self.anderer, encoding="utf-8")
        self.assertNotEqual(self.skript().returncode, 0)
        self.assertEqual((self.tag(), self.erstellt()), (self.anderer, None))

    def test_fehler_vor_dem_tag_hinterlassen_nichts(self):
        for version in ("0.1", "0.1.1;x", "0.9.9"):
            with self.subTest(version=version):
                self.assertEqual(self.skript(version).returncode, 1)
        (self.basis / "liste-kaputt").touch()
        self.assertNotEqual(self.skript().returncode, 0)
        self.assertEqual((self.tag(), self.erstellt()), (None, None))

    @unittest.skipUnless(shutil.which("gh"), "gh ist nicht installiert (in der CI vorhanden)")
    def test_das_echte_gh_kennt_alle_optionen(self):
        """Das nachgebaute gh nimmt jede Option an; ein Schreibfehler fiele sonst erst beim Veröffentlichen auf."""
        aufrufe = re.findall(r"\bgh (release \w+|api)\b([^\n|)]*)", "\n".join(z for z in SKRIPT.read_text(encoding="utf-8").splitlines() if not z.lstrip().startswith("#")))
        self.assertEqual([befehl for befehl, _ in aufrufe], ["release list", "api", "release create"])
        for befehl, rest in aufrufe:
            hilfe = subprocess.run(["gh", *befehl.split(), "--help"], capture_output=True, text=True, check=True).stdout
            bekannt = set(re.findall(r"--[a-z][a-z-]*", hilfe))
            optionen = set(re.findall(r"--[a-z][a-z-]*", rest))
            self.assertTrue(optionen, befehl)
            self.assertEqual(optionen - bekannt, set(), befehl)


if __name__ == "__main__":
    unittest.main()
