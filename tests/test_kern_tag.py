"""Tag für neue Kernversionen (scripts/kern_tag.sh) an einem Übungs-Repo mit eigenem „origin“, ohne Netz."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SKRIPT = Path(__file__).resolve().parent.parent / "scripts" / "kern_tag.sh"
VERSION = "lunchloop/bestellkern/VERSION"


@unittest.skipIf(os.name == "nt" or not shutil.which("bash"), "läuft in der CI unter Linux")
class KernTag(unittest.TestCase):
    def setUp(self):
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        self.basis = Path(ordner.name)
        self.repo = self.basis / "repo"
        self.git("init", "-q", "--bare", "-b", "main", str(self.basis / "origin.git"), ort=self.basis)
        self.git("init", "-q", "-b", "main", str(self.repo), ort=self.basis)
        self.git("remote", "add", "origin", str(self.basis / "origin.git"))
        self.merge("1.2.0")

    def git(self, *argumente, ort=None):
        umgebung = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.org",
                    "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.org"}
        return subprocess.run(["git", *argumente], cwd=ort or self.repo, env=umgebung, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, datei, text):
        pfad = self.repo / datei
        pfad.parent.mkdir(parents=True, exist_ok=True)
        pfad.write_text(text + "\n", encoding="utf-8")
        self.git("add", datei)
        self.git("commit", "-q", "-m", datei)
        return self.git("rev-parse", "HEAD")

    def merge(self, version):
        """Neue Version wie über einen PR: Commit auf einem Branch, danach ein Merge-Commit auf main."""
        if not (self.repo / "README").exists():
            self.commit("README", "Start")
        self.git("checkout", "-q", "-b", "pr-" + version)
        self.commit(VERSION, version)
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "Merge " + version, "pr-" + version)
        self.git("push", "-q", "origin", "main")
        return self.git("rev-parse", "HEAD")

    def skript(self, *argumente, ort=None):
        return subprocess.run(["bash", str(SKRIPT), *argumente], cwd=ort or self.repo, capture_output=True, text=True)

    def tags(self):
        return dict(reversed(zeile.split("\t")) for zeile in self.git("ls-remote", "--tags", "origin").splitlines())

    def test_setzt_den_tag_auf_den_merge_der_version_und_wiederholt_nichts(self):
        merge = self.merge("1.3.0")
        self.commit("README", "spätere Änderung")  # der Tag gehört zum Merge der Version, nicht zum neuesten Stand
        lauf = self.skript("--nur-zeigen")
        self.assertEqual((lauf.returncode, self.tags()), (0, {}), lauf.stderr)
        for _ in range(2):
            lauf = self.skript()
            self.assertEqual(lauf.returncode, 0, lauf.stderr)
            self.assertEqual(self.tags(), {"refs/tags/kern-v1.3.0": merge})
        self.assertIn("schon gesetzt", lauf.stdout)

    def test_verschiebt_nie_einen_vorhandenen_tag(self):
        falsch = self.git("rev-parse", "HEAD")
        self.merge("1.3.0")
        self.git("push", "-q", "origin", f"{falsch}:refs/tags/kern-v1.3.0")
        lauf = self.skript()
        self.assertEqual(lauf.returncode, 1)
        self.assertIn("bleibt unverändert", lauf.stderr)
        self.assertEqual(self.tags(), {"refs/tags/kern-v1.3.0": falsch})

    def test_ungueltige_version_und_unvollstaendige_historie_setzen_nichts(self):
        self.git("clone", "-q", "--depth", "1", (self.basis / "origin.git").as_uri(), str(self.basis / "flach"), ort=self.basis)
        lauf = self.skript(ort=self.basis / "flach")
        self.assertEqual(lauf.returncode, 1)
        self.assertIn("Historie", lauf.stderr)
        for version in ("1.3", "1.3.0-test", "1.3.0;x", ""):
            with self.subTest(version=version):
                self.commit(VERSION, version)
                lauf = self.skript()
                self.assertEqual(lauf.returncode, 1)
                self.assertIn("X.Y.Z", lauf.stderr)
        self.assertEqual(self.tags(), {})


if __name__ == "__main__":
    unittest.main()
