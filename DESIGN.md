# Design von LunchLoop

Die Oberfläche übernimmt Farben, Abstände und Bedienelemente von homebase (`DESIGN.md` dort), damit beide Apps zusammengehören.
Für alle gilt der Design-Mindeststandard aus `GEMEINSAME_REGELN.md`, Abschnitt 7.

## Gestaltungswerte (`lunchloop/static/app.css`)

- **Farben** als benannte Werte mit hell und dunkel (`light-dark`), folgen der Systemeinstellung: `--paper`, `--sheet`, `--ink`, `--muted-ink`, `--edge`,
  `--field-edge`, `--plum` (Hauptfarbe, Knöpfe, Fokus), Zustandsfarben `--mint`/`--pine` (gut), `--apricot`/`--alert` (Achtung), `--rose`/`--berry` (Fehler).
- **Schrift:** Systemschrift (`Segoe UI`), Größen `--text-s` 0,8125 rem, `--text-m` 1 rem, `--text-l` 1,125 rem, `--text-xl` 1,5 rem.
- **Abstände:** `--space-1` bis `--space-5` (4, 8, 12, 16, 24 px); Radien `--radius-s` 8 px, `--radius-m` 14 px.
- **Knöpfe:** sichtbare Höhe `--knopf` 40 px, Berührungsfläche `--touch` 44 px (per `::before`). Hauptaktion in `--plum`, Gefahr (Entfernen) in Rosa.
  Eingabefelder 44 px hoch, Rand mit mindestens 3:1 Kontrast.

## Ansichten

Navigation oben (bricht am Handy um): **Essen**, **Kinder**, **Automatik**, **Meldungen** (mit Zähler offener Hinweise).

- **Essen:** je Kind eine Karte mit den gewählten Wochentagen ab heute, Gericht, Preis, Status als Text (Bestellt, Nicht bestellt, Kein Angebot, Stand unbekannt)
  und Auswahlfeld. „Auswahl bestellen …“ und „Auswahl abbestellen …“ öffnen immer zuerst die **Vorschau** (Kind, Tag, Aktion, Preis, Summe); gesendet wird
  erst nach „N Essen bestellen“. Danach zeigt das Ergebnis je Kind und Tag: von MensaMax bestätigt, nicht gebucht oder unklar (mit Grund). „MensaMax abrufen“ liest
  im Hintergrund und zeigt den Fortschritt als Text.
- **Kinder:** Kind hinzufügen, ändern, entfernen. Das Kennwort wird nur geschrieben; die Oberfläche zeigt nur „Kennwort gespeichert“.
- **Automatik:** an/aus (standardmäßig aus), Wochen im Voraus, Höchstpreis (Pflicht zum Einschalten), nächster Lauf, Ergebnisse der letzten Wochen. Es wird nur bestellt.
- **Meldungen:** offene Hinweise des Bestandsvergleichs (mit „Gelesen“) und die letzten Abrufe.
- **LunchLoop beenden** (Kopfzeile, rechts): Das Schließen des Fensters beendet LunchLoop nicht, die Verknüpfung öffnet es wieder.
  Der Knopf fragt vorher (Wirkung, Automatik bleibt über die Aufgabenplanung eingerichtet, Abbrechen) und beendet dann den Prozess; die
  Seite zeigt danach nur noch „LunchLoop ist beendet“. Während einer Bestellung oder eines Automatik-Laufs lehnt der Dienst ab und sagt warum.
- **Banner** über allen Ansichten: geänderte Mensahaus-Seite (Bestellen und Automatik pausiert) und noch nicht bestätigte Bestellungen.

## Zustände und Regeln

- Ein Zustand steht immer als Text, nie nur als Farbe. Ein Abruffehler oder alter Stand heißt „Stand unbekannt“, nie „nicht bestellt“.
- Fenster (`<dialog>`) haben ein Schließen-Kreuz und „Abbrechen“. Bei geänderter Seite ist „bestellen“ in der Vorschau gesperrt.
- Alle Inhalte aus der API werden als Text eingesetzt, nie als HTML.
- Darstellung wählbar (System, Hell, Dunkel; gespeichert im Dienst, daher unabhängig vom Port). Geprüft in 375 px (Handy) und 1280 px (PC) ohne seitliches Scrollen (`tests/test_oberflaeche.py`). Handy im WLAN folgt mit Etappe 7.
