# Aktueller Auftrag: Eine Essen-Ansicht für Woche und Zeitraum

**Auftrag vom 17.12.2026** (Nutzer: „Bauen“, nach den Entwürfen N1–N5): Die Essen-Ansicht zeigt Woche und längeren Zeitraum in einem Rahmen. Zeitraum-Chips
1/2/4/8/12 Wochen (Standard eine Woche), Pfeile springen um die Länge des Zeitraums, „Heute“ behält ihn. „Bestellen für“ wählt die Kinder (Standard alle),
Wochentage und (bei mehreren Wochen) ein Filter blenden Tage aus. Aktionsleiste oben im Rahmen mit „Alle offenen“, „Alle bestellten“ und sichtbarem „Auswahl
aufheben“. Kästchen je Tag, Woche, Kind und für alle angezeigten Tage; die Liste ist kompakter. Das Limit steigt von 8 auf 12 Wochen. **Pull Request 1 von 2:**
dieser Umbau. Pull Request 2: Übersicht „Nächste Wochen“ mit Menükürzeln, Kalender für „Eigener Zeitraum“, das alte „Im Voraus bestellen“ entfällt, und der MensaMax-Abruf (Dienst und Automatik) wird von acht auf zwölf Wochen angehoben, damit sich auch zwölf Wochen bestellen lassen. Das ändert den MensaMax-Kern (Meldung an homebase); Wochen, die MensaMax noch nicht zeigt, bleiben „Stand unbekannt“ und werden nie bestellt.
MensaMax zeigt höchstens acht Wochen im Voraus: Tage dahinter bleiben „Stand unbekannt“ und nicht bestellbar. Nur Simulator und erfundene Daten.

## Frühere Aufträge

- **Menü je einzelnem Tag wählen (17.12.2026), erledigt (PR #17):** Menü je Kind und Tag in der Wochentafel, bestelltes Menü erkennen, Vorschau und Klick je Menü (Kern: `mensamax.py`, `buchen.py`).
- **Essensansicht modernisieren und Standardmenü je Kind (17.12.2026), erledigt (PR #15, #16):** Woche oben, „Nächste Wochen“, „Im Voraus bestellen“, eine Aktionsleiste;
  je Kind ein Standardmenü für Abrufen, Bestellen und Automatik.
- **Abbestellen nach Fristende (17.12.2026), erledigt (PR #13):** Warten auf das Neuladen der Seite nach dem Klick und nach „Ja“/„Nein“ (homebase PR #54), Simulator-Modus „wie MensaMax“.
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
