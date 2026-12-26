# Herkunft: homebase tests/teilen.py @ 6eb6624bfbc4d60e385c948b2898fb602cfec9d7
# Angepasst für LunchLoop: erste Zeile des Docstrings nennt auch den lokalen Prüfbefehl (scripts/qa.sh); mehrere
# Prozesse je Teil (<gleichzeitig>) am 26.12.2026 ergänzt.
"""Führt einen Teil der Tests aus, damit Prüfbefehl und CI sie parallel laufen lassen können.

Aufruf: ``python -m tests.teilen <nummer> <anzahl> [<gleichzeitig>]``, etwa ``python -m tests.teilen 2 3``.

Alle Teile finden dieselben Tests wie ``python -m unittest discover -s tests -t .`` in derselben
Reihenfolge. Test Nummer i (ab 0) gehört zu Teil ``i % anzahl + 1``. So läuft jeder Test in genau einem
Teil, kein Test entfällt, und lange Testklassen (etwa die Oberflächentests) verteilen sich gleichmäßig.
Ein Modul, das sich nicht laden lässt, erscheint als fehlschlagender Test in einem der Teile.

Mit ``<gleichzeitig>`` größer als 1 laufen die Tests des Teils in so vielen eigenen Prozessen gleichzeitig (``python -m
tests.teilen 2 3 3``: Teil 2 von 3 in drei Prozessen). Es sind dieselben Tests wie ohne diese Angabe; die Ausgaben erscheinen
danach Prozess für Prozess. Ein Testprozess wartet meist auf den Browser und lastet einen Rechner der CI allein nicht aus.
"""
import subprocess
import sys
import tempfile
import unittest


def einzeltests(suite):
    """Alle Tests einer verschachtelten Suite in der Reihenfolge, in der unittest sie ausführt."""
    for eintrag in suite:
        if isinstance(eintrag, unittest.TestSuite):
            yield from einzeltests(eintrag)
        else:
            yield eintrag


def teil(tests, nummer, anzahl):
    """Teil ``nummer`` (1 bis ``anzahl``) der Tests; alle Teile zusammen ergeben jeden Test genau einmal."""
    if not 1 <= nummer <= anzahl:
        raise ValueError(f"Teil {nummer} gibt es bei {anzahl} Teilen nicht.")
    return [test for index, test in enumerate(tests) if index % anzahl == nummer - 1]


def unterteile(nummer, anzahl, gleichzeitig):
    """Zerlegt Teil ``nummer`` von ``anzahl`` in kleinere Teile, die zusammen genau dieselben Tests enthalten."""
    return [(nummer + anzahl * i, anzahl * gleichzeitig) for i in range(gleichzeitig)]


def gleichzeitig_ausfuehren(nummer, anzahl, gleichzeitig):
    """Startet je Unterteil einen eigenen Prozess; Rückgabe 0 nur, wenn alle erfolgreich waren."""
    laeufe = []
    try:
        for teilnummer, teile in unterteile(nummer, anzahl, gleichzeitig):
            ausgabe = tempfile.TemporaryFile()
            laeufe.append((ausgabe, subprocess.Popen([sys.executable, "-m", "tests.teilen", str(teilnummer), str(teile)],
                                                     stdout=ausgabe, stderr=subprocess.STDOUT)))
        for _, prozess in laeufe:
            prozess.wait()
    finally:  # auch beim Abbruch der CI: Prozesse beenden und zeigen, wie weit sie kamen
        for ausgabe, prozess in laeufe:
            if prozess.poll() is None:
                prozess.terminate()
                prozess.wait()
            ausgabe.seek(0)
            sys.stdout.flush()
            sys.stdout.buffer.write(ausgabe.read())
            sys.stdout.flush()
            ausgabe.close()
    fehlgeschlagen = [i for i, (_, prozess) in enumerate(laeufe, 1) if prozess.returncode != 0]
    print(f"Prozesse mit Fehlern: {fehlgeschlagen}" if fehlgeschlagen else f"Alle {gleichzeitig} Prozesse erfolgreich.", flush=True)
    return 1 if fehlgeschlagen else 0


def main(argumente):
    try:
        nummer, anzahl, gleichzeitig = (int(wert) for wert in (argumente if len(argumente) == 3 else [*argumente, 1]))
        if gleichzeitig < 1:
            raise ValueError("Es muss mindestens ein Prozess laufen.")
        if gleichzeitig > 1:
            teil([], nummer, anzahl)  # prüft die Nummer, bevor Prozesse starten
            return gleichzeitig_ausfuehren(nummer, anzahl, gleichzeitig)
        alle = list(einzeltests(unittest.defaultTestLoader.discover("tests", top_level_dir=".")))
        gewaehlt = teil(alle, nummer, anzahl)
    except ValueError as fehler:
        print(f"Aufruf: python -m tests.teilen <nummer> <anzahl> [<gleichzeitig>] ({fehler})", file=sys.stderr)
        return 2
    print(f"Teil {nummer} von {anzahl}: {len(gewaehlt)} von {len(alle)} Tests", flush=True)
    ergebnis = unittest.TextTestRunner(verbosity=2, durations=10).run(unittest.TestSuite(gewaehlt))
    return 0 if ergebnis.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
