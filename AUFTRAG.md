# Aktueller Auftrag: Menü je einzelnem Tag wählen

**Auftrag vom 17.12.2026** (Nutzer: „Ok, dann setze es um“, nach PR #15 und #16): In der Wochentafel lässt sich für jeden noch nicht bestellten Tag
eines Kindes das Menü wählen (Tagesessen Kita, Tagesessen Krippe, Allergikeressen, Vegetarische Alternative, Glutenfreies Menü, soweit der Tag sie
anbietet). Die Wahl gilt nur für diesen Tag; ohne Wahl gilt das Standardmenü des Kindes (PR #16). LunchLoop liest dafür alle Menüzeilen eines Tages
(Name, Gericht, Preis) und erkennt das bestellte Menü; die Vorschau nennt Menü und Preis, bestätigt und gesendet wird genau dieses Menü, abbestellt nur
das tatsächlich bestellte. Ein anderes bestelltes Mittagsmenü gilt als „bestellt“ (früher „Stand unbekannt“). Die Automatik bleibt beim Standardmenü und
lässt Tage mit bestelltem anderem Menü aus. Der MensaMax-Kern ändert sich (`mensamax.py`, Abstimmung mit homebase nötig). Nur Simulator und erfundene
Daten, kein Zugriff auf echte Konten.

## Frühere Aufträge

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
