# Aktueller Auftrag: Kind eintragen und Ferienwoche lesen

**Auftrag vom 16.12.2026** (Nutzer: „ich kann in Lunchloop kein Kind eintragen“, „es geht, wenn ich keine Großbuchstaben verwende“;
danach Meldung „Keine Menüzellen im Speiseplan gefunden“ mit Screenshot der Weihnachts-Betriebsferien): Das Kürzel eines neuen Kindes
wird aus dem Namen gebildet und vereinheitlicht (Kleinbuchstaben, Umlaute als ae/oe/ue, Leerzeichen als Bindestrich). Eine Ferienwoche,
in der MensaMax „Keine Ausgabe“ in mehreren Menüzeilen zeigt, gilt als „kein Angebot“ statt als geänderte Seite; dieselbe Korrektur geht
als eigener PR nach homebase. Nur erfundene Seiten und Daten, kein Zugriff auf echte Konten. Abschluss als Draft-PR.

## Frühere Aufträge

- **Windows-Paket (Etappe 5), 15.12.2026, erledigt (PR #6, #7, #8):** Edge-App-Fenster, Aufgabenplanung, Benachrichtigung, Update-Hinweis, Installer.

- **Oberfläche und Automatik-Steuerung (Etappe 4), 09.12.2026, erledigt (PR #4, #5):** Dienst, lokale API und Oberfläche am PC, `DESIGN.md`.

- **Seitencheck und Bestandsvergleich (Etappe 3), 09.12.2026, erledigt (PR #3):** Seitenprüfung vor jedem Lesen und Bestellen, Pause der Automatik, Vergleich der Abrufe und Hinweise.

- **Kern herauslösen (Etappe 2), 08.12.2026, erledigt (PR #2):** `mensamax.py`, `buchen.py`, `automatik.py`, `mensamax_sim.py`,
  Windows-Teil von `geheim.py` und Tests aus homebase `main` (`db3d6a5`) übernommen und entkoppelt; Mensahaus und „Tagesessen Kita“
  als Einstellung; Herkunftsvermerk je Datei und CI-Vergleich mit homebase. Cross-Review (Codex, 6 Runden) und vollständiges Review: alle Findings behoben.
- **Repo einrichten (Etappe 1), 08.12.2026, erledigt (PR #1):** Regeldateien aus dem Home-Lab-Repo (`vorlagen/app-repo/`), eigene
  `AGENTS.md`, `DEVELOPMENT_GUIDELINES.md` und `CLAUDE.md`, `KONZEPT.md`, `README.md`, MIT-Lizenz, Prüfbefehl `scripts/qa.sh`
  und CI.
