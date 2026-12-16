# Aktueller Auftrag: Abbestellen ohne erkannte Meldung nachvollziehbar machen

**Auftrag vom 16.12.2026** (Nutzer, Screenshot aus LunchLoop: „Abbestellung nicht bestätigt – MensaMax zeigt nach dem Senden keine
Änderung (Frist, Guthaben oder Portalhinweis?)“, außerdem „null“ im Ergebnisfenster, behoben in PR #11): Die Fristmeldung von MensaMax
wird beim Abbestellen nicht erkannt, wie zuvor in homebase. Die Diagnose aus homebase (PR #50 und #51) wird übernommen: LunchLoop
sagt, ob der Klick lief, und liest nach dem Klick sichtbare Hinweise in allen Rahmen der Seite nur zur Anzeige mit; es klickt dabei nichts
und ändert das Verhalten sonst nicht. Die Ursache wird mit der nächsten Meldung eingegrenzt und dann in beiden Apps behoben.
Nur Simulator und erfundene Daten, kein Zugriff auf echte Konten. Abschluss als Draft-PR.

## Frühere Aufträge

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
