# Aktueller Auftrag: Abbestellen nach Fristende: auf das Neuladen der Seite warten

**Auftrag vom 17.12.2026** (Nutzer: „Auch in lunchloop beheben“, nach der Ursachensuche in homebase): Im echten MensaMax ruft der Knopf
`showBitteWarten();addMenu(…)`. addMenu färbt die Zelle sofort selbst rot („tdSelected3“) und lädt die Seite dann mit der Aktion neu;
erst die Antwort des Servers zeigt das Fenster „Meldung“. LunchLoop hielt die rote Zelle für das Ergebnis, lud die Woche neu und brach
das Neuladen ab („keine Änderung“). Übernommen wird der Fix aus homebase PR #54: nach dem Klick und nach „Ja“/„Nein“ warten, bis eine
gestartete Seite neu geladen ist, dazu der Simulator-Modus „wie MensaMax“ mit Tests. Nur Simulator und erfundene Daten, kein Zugriff
auf echte Konten. Abschluss als Draft-PR.

## Frühere Aufträge

- **Abbestellen ohne erkannte Meldung nachvollziehbar machen (16.12.2026), erledigt (PR #12):** Diagnose nach dem Klick aus homebase.

- **Kind eintragen und Ferienwoche lesen (16.12.2026), erledigt (PR #9, #11):** Kürzel aus dem Namen, Ferienwoche mit mehreren Menüzeilen, kein „null“ im Ergebnisfenster.

- **Windows-Paket (Etappe 5), 15.12.2026, erledigt (PR #6, #7, #8):** Edge-App-Fenster, Aufgabenplanung, Benachrichtigung, Update-Hinweis, Installer.

- **Oberfläche und Automatik-Steuerung (Etappe 4), 09.12.2026, erledigt (PR #4, #5):** Dienst, lokale API und Oberfläche am PC, `DESIGN.md`.

- **Seitencheck und Bestandsvergleich (Etappe 3), 09.12.2026, erledigt (PR #3):** Seitenprüfung vor jedem Lesen und Bestellen, Pause der Automatik, Vergleich der Abrufe und Hinweise.

- **Kern herauslösen (Etappe 2), 08.12.2026, erledigt (PR #2):** `mensamax.py`, `buchen.py`, `automatik.py`, `mensamax_sim.py`,
  Windows-Teil von `geheim.py` und Tests aus homebase `main` (`db3d6a5`) übernommen und entkoppelt; Mensahaus und „Tagesessen Kita“
  als Einstellung; Herkunftsvermerk je Datei und CI-Vergleich mit homebase. Cross-Review (Codex, 6 Runden) und vollständiges Review: alle Findings behoben.
- **Repo einrichten (Etappe 1), 08.12.2026, erledigt (PR #1):** Regeldateien aus dem Home-Lab-Repo (`vorlagen/app-repo/`), eigene
  `AGENTS.md`, `DEVELOPMENT_GUIDELINES.md` und `CLAUDE.md`, `KONZEPT.md`, `README.md`, MIT-Lizenz, Prüfbefehl `scripts/qa.sh`
  und CI.
