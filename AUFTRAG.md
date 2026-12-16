# Aktueller Auftrag: Windows-Paket (Etappe 5)

**Auftrag vom 15.12.2026** (Nutzer: „Alles gut, starte mit der Etappe“, über die Koordination): Edge-App-Fenster, Aufgabenplanung mit Nachholen
(`--hintergrund`, `--aufgabe einrichten|entfernen`), Windows-Benachrichtigung, Update-Prüfung (nur Hinweis mit Link, nie automatische Installation),
Hinweis beim ersten Start und Installer (Inno Setup, eigenes Python, ohne Administratorrechte, Ablauf `windows-paket.yml`). *Fertig, wenn* die App
sich auf einem frischen Windows ohne Python installieren lässt und die Automatik läuft (`KONZEPT.md`, Abschnitt 8). Windows und Edge sind in dieser
Umgebung nicht prüfbar: Die Python-Teile sind getestet, der Installer wird von der Windows-CI gebaut und geprüft; ob er auf einem echten PC läuft,
prüft der Nutzer. Nur Simulator und erfundene Daten. Abschluss als Draft-PR.

Grenzen: Keine Code-Signatur, keine Handy-Kopplung (Etappe 7), kein Zugriff auf echte Konten.

## Frühere Aufträge

- **Oberfläche und Automatik-Steuerung (Etappe 4), 09.12.2026, erledigt (PR #4, #5):** Dienst, lokale API und Oberfläche am PC, `DESIGN.md`.

- **Seitencheck und Bestandsvergleich (Etappe 3), 09.12.2026, erledigt (PR #3):** Seitenprüfung vor jedem Lesen und Bestellen, Pause der Automatik, Vergleich der Abrufe und Hinweise.

- **Kern herauslösen (Etappe 2), 08.12.2026, erledigt (PR #2):** `mensamax.py`, `buchen.py`, `automatik.py`, `mensamax_sim.py`,
  Windows-Teil von `geheim.py` und Tests aus homebase `main` (`db3d6a5`) übernommen und entkoppelt; Mensahaus und „Tagesessen Kita“
  als Einstellung; Herkunftsvermerk je Datei und CI-Vergleich mit homebase. Cross-Review (Codex, 6 Runden) und vollständiges Review: alle Findings behoben.
- **Repo einrichten (Etappe 1), 08.12.2026, erledigt (PR #1):** Regeldateien aus dem Home-Lab-Repo (`vorlagen/app-repo/`), eigene
  `AGENTS.md`, `DEVELOPMENT_GUIDELINES.md` und `CLAUDE.md`, `KONZEPT.md`, `README.md`, MIT-Lizenz, Prüfbefehl `scripts/qa.sh`
  und CI.
