# Aktueller Auftrag: Essensansicht modernisieren und Menü je Kind wählen

**Auftrag vom 17.12.2026** (Nutzer, mehrere Entwürfe und Rückfragen am selben Tag): Die Oberfläche der Essensansicht ist unübersichtlich. Neu:
oben eine Woche (Pfeile, Kinder als Spalten, eine Aktionsleiste „offene bestellen / bestellte abbestellen“), darunter die Übersicht der nächsten
Wochen, darunter „Im Voraus bestellen“ (PR #15, Entwurf H2). Dazu die Wahl des Menüs (Tagesessen Kita, Tagesessen Krippe, Allergikeressen,
Vegetarische Alternative, Glutenfreies Menü): **Schritt 1 (dieser PR)** ist ein Standardmenü je Kind, das beim Abrufen, Bestellen und in der
Automatik gilt. **Schritt 2 (offen)** ist die Wahl des Menüs je Tag; sie braucht, dass LunchLoop alle Menüzeilen eines Tages liest und das
bestellte Menü erkennt (Kern aus homebase, Abstimmung nötig). Nur Simulator und erfundene Daten, kein Zugriff auf echte Konten.

## Frühere Aufträge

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
