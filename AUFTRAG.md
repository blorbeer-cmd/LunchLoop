# Aktueller Auftrag: Übersicht über zwölf Wochen, Kalender und Abruf bis zwölf Wochen (Teil 2 von 2)

**Auftrag vom 17.12.2026** (Nutzer: „Bauen“ nach den Entwürfen N1–N5, Teil 1 ist gemergt, „Ja“ zum Start von Teil 2): Die Übersicht „Nächste Wochen“ zeigt zwölf Wochen und
auf bestellten Tagen das Kürzel des Menüs (K, Kr, V, Al, G) mit Legende; der Chip „Eigener Zeitraum …“ öffnet einen Kalender (Beginn und Ende, das Ende nie vor dem Beginn,
höchstens 12 Wochen); der alte Bereich „Im Voraus bestellen“ mit Seitenleiste entfällt, bestellt wird mit „Alle offenen“ und den Kästchen in der einen Ansicht. Der
MensaMax-Abruf auf Knopfdruck (Dienst), die Zielwoche der Automatik und die offenen Wochen steigen von acht auf zwölf Wochen; der geplante Abruf liest weiter nur die laufende und die nächste Woche (`MENSAMAX_WOCHEN`, er läuft regelmäßig und blättert je Woche eine Seite). Das ändert den MensaMax-Kern (`abruf.py`, `automatik.py`, `buchen.py`: Meldung an
homebase); Wochen, die MensaMax noch nicht zeigt, bleiben „Stand unbekannt“ und werden nie bestellt. Nur Simulator und erfundene Daten.

## Frühere Aufträge

- **Eine Essen-Ansicht für Woche und Zeitraum, Teil 1 (17.12.2026), erledigt (PR #18):** Zeitraum-Chips 1/2/4/8/12 Wochen, Pfeile um die Länge des Zeitraums, „Bestellen für“, Wochentage und Filter, eine Aktionsleiste oben mit „Alle offenen“, „Alle bestellten“ und „Auswahl aufheben“, Kästchen je Tag, Woche, Kind und für alle, Limit 12 Wochen.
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
