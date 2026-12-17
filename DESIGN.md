# Design von LunchLoop

Die Oberfläche übernimmt Farben, Abstände und Bedienelemente von homebase (`DESIGN.md` dort), damit beide Apps zusammengehören.
Für alle gilt der Design-Mindeststandard aus `GEMEINSAME_REGELN.md`, Abschnitt 7.

## Gestaltungswerte (`lunchloop/static/app.css`)

- **Farben** als benannte Werte mit hell und dunkel (`light-dark`), folgen der Systemeinstellung: `--paper`, `--sheet`, `--ink`, `--muted-ink`, `--edge`,
  `--field-edge`, `--plum` (Hauptfarbe, Knöpfe, Fokus), Zustandsfarben `--mint`/`--pine` (gut), `--sky`/`--sky-ink` (zweite Kinderfarbe), `--sq-rand` (Rand der Quadrate in der Übersicht), `--apricot`/`--alert` (Achtung), `--rose`/`--berry` (Fehler).
- **Schrift:** Systemschrift (`Segoe UI`), Größen `--text-s` 0,8125 rem, `--text-m` 1 rem, `--text-l` 1,125 rem, `--text-xl` 1,5 rem.
- **Abstände:** `--space-1` bis `--space-6` (4, 8, 12, 16, 24, 32 px); Breite der Seitenleiste `--seitenleiste` 216 px, Höhe der Leiste unten am Handy `--tabbar` 64 px; Radien `--radius-s` 8 px, `--radius-m` 14 px.
- **Knöpfe:** sichtbare Höhe `--knopf` 40 px, Berührungsfläche `--touch` 44 px (per `::before`). Hauptaktion in `--plum`, Gefahr (Entfernen) in Rosa.
  Eingabefelder 44 px hoch, Rand mit mindestens 3:1 Kontrast.

## Ansichten

Navigation am PC als Seitenleiste links (unten Darstellung und „Beenden“), am Handy als Leiste unten mit Symbol und Text:
**Essen**, **Kinder**, **Automatik**, **Meldungen** (mit Zähler offener Hinweise).

- **Essen** (von oben nach unten):
  - **Kopf:** „Essen“, Abrufstand und „MensaMax abrufen“ als Symbolknopf mit Tooltip. Zu erledigen steht nur, was eine Entscheidung braucht:
    Tage mit „Stand unbekannt“ („Jetzt nachsehen“) und ein Guthaben, das für die Auswahl nicht reicht. Ohne gültigen Stand ist die Zeile ausgeblendet.
  - **Wochenansicht:** immer genau eine Woche. Pfeile (Tooltip „Eine Woche zurück/weiter“) neben „Diese Woche · KW 50 · 07.12. bis 11.12.“ und
    „Heute“. Tage als Zeilen, Kinder als Spalten (am Handy je Tag ein Block mit den Kindern nebeneinander). Die Zelle ist die Auswahlfläche:
    Kästchen, Status als Text mit Symbol, Gericht und Preis. Gewählt werden können nicht bestellte Tage (bestellen) und bestellte Tage
    (abbestellen, rosa). Ist die Frist der Kita vorbei, zeigt die Zelle ein Schloss mit „Frist vorbei“ statt des Kästchens. „Offene wählen“ im
    Spaltenkopf wählt die nicht bestellten Tage des Kindes in dieser Woche; das Guthaben steht darunter (Abrufzeit im Tooltip).
  - **Eine Aktionsleiste** (klebt am Rand): Ohne Auswahl meint sie die Woche („n offene bestellen · € …“, „m abbestellen …“), mit Auswahl
    nur die gewählten Tage („x bestellen · € …“, „y abbestellen …“, dazu Anzahl, Summe und Verteilung je Kind, „Gewählte Tage ansehen“,
    „Aufheben“). Beide Knöpfe öffnen immer zuerst die **Vorschau** (Kind, Tag, Aktion, Preis, Summe); gesendet wird erst nach der
    Bestätigung. Danach zeigt das Ergebnis je Kind und Tag: von MensaMax bestätigt, nicht gebucht oder unklar (mit Grund). Eine gemischte
    Auswahl bestellt und bestellt ab jeweils mit eigener Zahl, die Automatik bestellt nie ab.
  - **Nächste Wochen** (unter der Woche, auch am Handy): je Woche ein Block mit je Kind einer Zeile aus fünf Quadraten (Bestellt,
    Nicht bestellt, Stand unbekannt, Kein Kita-Tag; Tooltip nennt Kind, Tag und Status; gewählte Tage mit Rand), dazu die Legende. Ein Klick auf
    einen Block öffnet die Woche oben; die angezeigte Woche ist hervorgehoben. Das Fenster beginnt bei der heutigen Woche (4 Wochen).
  - **Im Voraus bestellen:** „Zeitraum wählen …“ öffnet die Seitenleiste mit Von/Bis, Wochentagen und Kindern. Vor dem Klick steht die Wirkung
    da („N Tage werden gewählt, davon M noch nicht bestellt“); „N Tage auswählen“ wählt nur aus, bestellt wird über die Aktionsleiste.
    Ein abgelehnter Zeitraum bleibt zur Korrektur offen. Noch nicht gelesene Wochen lassen sich einzeln abwählen.
- **Kinder:** Kind hinzufügen, ändern, entfernen. Je Kind ein **Standardmenü** (Auswahl: Tagesessen Kita, Tagesessen Krippe, Allergikeressen,
  Vegetarische Alternative, Glutenfreies Menü; leer = das Menü aus den Einstellungen). Es gilt beim Abrufen, Bestellen und in der Automatik; die
  Kinderkarte nennt es. Nach einer Änderung gilt der bisherige Stand des Kindes als unbekannt, bis MensaMax neu abgerufen ist. In der Wochenansicht
  nennt der Spaltenkopf das Menü nur, wenn die Kinder verschiedene haben; die Vorschau nennt es immer.
  **Menü je Tag:** Hat ein noch nicht bestellter Tag mehrere Menüs, zeigt die Zelle eine Schaltfläche mit dem Menünamen; sie öffnet ein Fenster mit Menü, Gericht und
  Preis; erst „Übernehmen“ setzt die Wahl (Pfeiltasten wählen nur an, „Abbrechen“ ändert nichts). Fehlt das Standardmenü an einem Tag („Kein Angebot“), MensaMax bietet aber andere an, steht dort „Menü wählen“; die Wahl macht den Tag bestellbar. Die Wahl gilt nur für diesen Tag, kreuzt ihn an und steht in der Vorschau; bestellte Tage nennen ein vom Standard abweichendes Menü („Menü: …“), die Übersicht im Hinweis des Quadrats. Die Bestellvorschau nennt Menü und Gericht je Tag; im Zeitraum gilt immer das Standardmenü. Wird ein gewähltes Menü nach einem neuen Abruf nicht mehr angeboten, steht über der Tabelle ein Hinweis und der Tag ist abgewählt (nie still mit dem Standardmenü). Das Kennwort wird nur geschrieben; die Oberfläche zeigt nur „Kennwort gespeichert“.
- **Automatik:** an/aus (standardmäßig aus), Wochen im Voraus, Höchstpreis (Pflicht zum Einschalten), nächster Lauf, Ergebnisse der letzten Wochen. Es wird nur bestellt.
- **Meldungen:** offene Hinweise des Bestandsvergleichs (mit „Gelesen“) und die letzten Abrufe.
- **Beenden** (Seitenleiste unten, am Handy Symbol oben rechts): Das Schließen des Fensters beendet LunchLoop nicht, die Verknüpfung öffnet es wieder.
  Der Knopf fragt vorher (Wirkung, Automatik bleibt über die Aufgabenplanung eingerichtet, Abbrechen) und beendet dann den Prozess; die
  Seite zeigt danach nur noch „LunchLoop ist beendet“. Während einer Bestellung oder eines Automatik-Laufs lehnt der Dienst ab und sagt warum.
- **Banner** über allen Ansichten: geänderte Mensahaus-Seite (Bestellen und Automatik pausiert) und noch nicht bestätigte Bestellungen.
- **Erklärtexte** nur, wo sie eine Entscheidung tragen; Hinweise zu Bedienelementen stehen im Tooltip (`title`).

## Zustände und Regeln

- Ein Zustand steht immer als Text, nie nur als Farbe. Ein Abruffehler oder alter Stand heißt „Stand unbekannt“, nie „nicht bestellt“.
- Fenster (`<dialog>`) haben ein Schließen-Kreuz und „Abbrechen“. Bei geänderter Seite ist „bestellen“ in der Vorschau gesperrt.
- Alle Inhalte aus der API werden als Text eingesetzt, nie als HTML.
- Darstellung wählbar (System, Hell, Dunkel; gespeichert im Dienst, daher unabhängig vom Port). Geprüft in 375 px (Handy) und 1280 px (PC) ohne seitliches Scrollen (`tests/test_oberflaeche.py`). Handy im WLAN folgt mit Etappe 7.
