#!/usr/bin/env python3
"""Vergleicht die aus homebase übernommenen Dateien mit homebase `main` und meldet Abweichungen.

Jede übernommene Datei trägt einen Herkunftsvermerk in einer Kommentarzeile:

    # Herkunft: homebase homebase/quellen/mensamax.py @ <40-stelliger Commit>

Dateien, die in LunchLoop entstanden sind und die homebase übernommen hat, tragen stattdessen einen Gegenstück-Vermerk
(„# Gegenstück: homebase <Pfad> @ <Commit>“); sie werden genauso verglichen.

Der Commit ist der Stand von homebase, mit dem die Datei zuletzt abgeglichen wurde. Gemeldet wird, wenn sich die Quelldatei
in homebase seitdem geändert hat (oder dort fehlt): Dann hat homebase etwas gelernt, das LunchLoop vielleicht auch braucht,
etwa eine Reaktion auf eine geänderte Mensahaus-Seite (KONZEPT.md, Abschnitt 5). Wie die Datei in LunchLoop aussieht, vergleicht
dieser Befehl nicht; die Anpassungen stehen im Kopf der jeweiligen Datei.

    python3 scripts/homebase_vergleich.py                       # holt homebase main von GitHub (öffentlich, nur lesen)
    python3 scripts/homebase_vergleich.py --homebase ../homebase  # vorhandenes Repo (Zweig origin/main bzw. main)
    python3 scripts/homebase_vergleich.py --nur-melden            # Abweichung nur melden, nie fehlschlagen
    python3 scripts/homebase_vergleich.py --uebernommen lunchloop/bestellkern/buchungen.py   # Vermerk auf den aktuellen Stand setzen (nach dem Abgleich)

Ausgang: 0 = keine Abweichung, 1 = Abweichung oder ungültiger Vermerk, 2 = homebase nicht erreichbar.
Es werden nur Dateien von homebase gelesen; nichts wird dorthin gesendet.
"""

from __future__ import annotations

import argparse
import difflib
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HOMEBASE_URL = "https://github.com/blorbeer-cmd/homebase.git"
WURZEL = Path(__file__).resolve().parent.parent
ORDNER = ("lunchloop", "tests")
# „Herkunft“: aus homebase übernommen. „Gegenstück“: in LunchLoop entstanden und von homebase übernommen (seitencheck.py,
# bestandsvergleich.py); auch dann meldet der Vergleich, wenn homebase seine Fassung seit dem Abgleich geändert hat.
VERMERK = re.compile(r"^# (?:Herkunft|Gegenstück): homebase (\S+?) @ ([0-9a-f]{40})\b", re.MULTILINE)
UNVOLLSTAENDIG = re.compile(r"^# (?:Herkunft|Gegenstück): homebase\b(?!\s+\S+?\s+@\s+[0-9a-f]{40}\b)", re.MULTILINE)
MAX_DIFF_ZEILEN = 60


class VergleichFehler(RuntimeError):
    pass


def git(repo: Path, *args: str, pruefen: bool = True) -> str:
    ergebnis = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", check=False)
    if pruefen and ergebnis.returncode != 0:
        raise VergleichFehler(f"git {' '.join(args[:2])} fehlgeschlagen: {ergebnis.stderr.strip()[:200]}")
    return ergebnis.stdout if ergebnis.returncode == 0 else ""


def vermerke(wurzel: Path) -> tuple[dict[Path, list[tuple[str, str]]], list[str]]:
    """Alle Herkunftsvermerke: {Datei: [(Pfad in homebase, Commit)]} und die Dateien mit unvollständigem Vermerk."""
    gefunden: dict[Path, list[tuple[str, str]]] = {}
    schlecht: list[str] = []
    for ordner in ORDNER:
        for datei in sorted((wurzel / ordner).rglob("*.py")):
            text = datei.read_text(encoding="utf-8")
            treffer = VERMERK.findall(text)
            if UNVOLLSTAENDIG.search(text):
                schlecht.append(datei.relative_to(wurzel).as_posix())
            if treffer:
                gefunden[datei.relative_to(wurzel).as_posix()] = treffer
    return gefunden, schlecht


def stand(repo: Path, zweig: str) -> str:
    return git(repo, "rev-parse", "--verify", f"{zweig}^{{commit}}").strip()


def inhalt(repo: Path, commit: str, pfad: str) -> str | None:
    ergebnis = subprocess.run(["git", "-C", str(repo), "show", f"{commit}:{pfad}"], capture_output=True, text=True, encoding="utf-8", check=False)
    return ergebnis.stdout if ergebnis.returncode == 0 else None


def abweichungen(wurzel: Path, repo: Path, zweig: str) -> tuple[list[dict], list[str], str]:
    """(Abweichungen, Fehler, aktueller Commit von homebase)."""
    aktuell = stand(repo, zweig)
    gefunden, schlecht = vermerke(wurzel)
    fehler = [f"{d}: Herkunftsvermerk unvollständig (erwartet: „# Herkunft: homebase <Pfad> @ <40-stelliger Commit>“)" for d in schlecht]
    treffer = []
    for datei, quellen in gefunden.items():
        for pfad, commit in quellen:
            alt = inhalt(repo, commit, pfad)
            if alt is None:
                fehler.append(f"{datei}: Commit {commit[:10]} oder Datei {pfad} gibt es in homebase nicht")
                continue
            neu = inhalt(repo, aktuell, pfad)
            if neu == alt:
                continue
            if neu is None:
                treffer.append({"datei": datei, "quelle": pfad, "commit": commit, "diff": ["Die Datei gibt es in homebase main nicht mehr."]})
                continue
            diff = list(difflib.unified_diff(alt.splitlines(), neu.splitlines(), f"homebase@{commit[:10]}", "homebase@main", lineterm="", n=1))
            treffer.append({"datei": datei, "quelle": pfad, "commit": commit, "diff": diff})
    return treffer, fehler, aktuell


def bericht(treffer: list[dict], fehler: list[str], aktuell: str) -> str:
    zeilen = [f"homebase main: {aktuell[:10]}"]
    if not treffer and not fehler:
        zeilen.append("Keine Abweichung: Alle übernommenen Dateien entsprechen dem Stand von homebase, mit dem sie abgeglichen wurden.")
    for t in treffer:
        geaendert = sum(1 for z in t["diff"] if z[:1] in "+-" and z[:3] not in ("+++", "---"))
        zeilen.append(f"\nABWEICHUNG: {t['datei']} (Quelle {t['quelle']}, abgeglichen mit {t['commit'][:10]}): {geaendert} geänderte Zeilen in homebase.")
        zeilen += ["    " + z for z in t["diff"][:MAX_DIFF_ZEILEN]]
        if len(t["diff"]) > MAX_DIFF_ZEILEN:
            zeilen.append(f"    … {len(t['diff']) - MAX_DIFF_ZEILEN} weitere Zeilen")
    zeilen += [f"\nFEHLER: {f}" for f in fehler]
    if treffer:
        zeilen.append("\nWas tun: Änderung in homebase prüfen, bei Bedarf in LunchLoop übernehmen (Anpassungen stehen im Kopf der Datei), "
                      "dann den Vermerk mit --uebernommen <Datei> auf den neuen Stand setzen. Änderungen am MensaMax-Kern nennen im PR den "
                      "Stand von homebase (DEVELOPMENT_GUIDELINES.md, Abschnitt 6).")
    return "\n".join(zeilen)


def uebernommen(wurzel: Path, dateien: list[str], aktuell: str) -> list[str]:
    """Setzt den Commit in den Herkunftsvermerken der Dateien auf aktuell (nach dem Abgleich)."""
    geaendert = []
    for name in dateien:
        pfad = (wurzel / name).resolve()
        if not pfad.is_file() or wurzel.resolve() not in pfad.parents or pfad.suffix != ".py":
            raise VergleichFehler(f"{name}: keine Python-Datei in diesem Repo")
        text = pfad.read_text(encoding="utf-8")
        neu = VERMERK.sub(lambda m: m.group(0).replace(m.group(2), aktuell), text)
        if neu == text:
            raise VergleichFehler(f"{name}: kein Herkunftsvermerk mit anderem Stand gefunden")
        pfad.write_text(neu, encoding="utf-8")
        geaendert.append(name)
    return geaendert


def holen(ziel: Path) -> Path:
    """Flacher Klon von homebase main (öffentlich, nur lesen); die Historie wird für die abgeglichenen Commits nachgeladen."""
    ergebnis = subprocess.run(["git", "clone", "--quiet", "--filter=blob:none", "--no-checkout", HOMEBASE_URL, str(ziel)],
                              capture_output=True, text=True, check=False, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if ergebnis.returncode != 0:
        raise VergleichFehler(f"homebase nicht erreichbar: {ergebnis.stderr.strip()[:200]}")
    return ziel


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--homebase", type=Path, help="vorhandenes homebase-Repo statt Download")
    parser.add_argument("--zweig", help="Zweig in homebase (Standard: origin/main, sonst main)")
    parser.add_argument("--nur-melden", action="store_true", help="Abweichungen melden, aber mit Ausgang 0 enden")
    parser.add_argument("--uebernommen", nargs="+", metavar="DATEI", help="Vermerk dieser Dateien auf den aktuellen Stand setzen")
    parser.add_argument("--wurzel", type=Path, default=WURZEL, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        with tempfile.TemporaryDirectory() as temp:
            repo = args.homebase or holen(Path(temp) / "homebase")
            zweig = args.zweig or ("origin/main" if git(repo, "rev-parse", "--verify", "--quiet", "origin/main^{commit}", pruefen=False).strip() else "main")
            treffer, fehler, aktuell = abweichungen(args.wurzel, repo, zweig)
            if args.uebernommen:
                for name in uebernommen(args.wurzel, args.uebernommen, aktuell):
                    print(f"Vermerk gesetzt auf {aktuell[:10]}: {name}")
                return 0
    except VergleichFehler as fehler_:
        print(f"Vergleich nicht möglich: {fehler_}", file=sys.stderr)
        return 2
    text = bericht(treffer, fehler, aktuell)
    print(text)
    zusammenfassung = os.environ.get("GITHUB_STEP_SUMMARY")
    if zusammenfassung:
        with open(zusammenfassung, "a", encoding="utf-8") as datei:
            datei.write("## Vergleich mit homebase main\n\n```text\n" + text + "\n```\n")
    if treffer or fehler:
        if os.environ.get("GITHUB_ACTIONS"):
            print(f"::warning title=homebase hat sich geändert::{len(treffer)} übernommene Datei(en) weichen von homebase main ab, {len(fehler)} Fehler.")
        return 0 if args.nur_melden and not fehler else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
