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
- **Logo „L mit Schleife“:** ein kräftiges L, dessen Fuß in eine Schleife ausläuft (Loop: jede Woche wieder), mit Farbverlauf Lila, Pink, Orange auf
  einer abgerundeten Kachel in dunkler Pflaume (#2d2266 bis #17123a); dieselbe Kachel in hell und dunkel. Quelle `lunchloop/static/logo.svg` (Seitenleiste, 26 px);
  daraus gerechnet `logo-32.png` und `logo-192.png` (Symbol des Edge-App-Fensters und damit der Taskleiste) und `lunchloop.ico` mit 16 bis 256 px
  (Startmenü, Desktop, Installer, „Apps & Features“). Ändert sich das SVG, alle drei Bilddateien neu rechnen.

## Ansichten

Navigation am PC als Seitenleiste links (unten Darstellung und „Beenden“), am Handy als Leiste unten mit Symbol und Text:
**Essen**, **Kinder**, **Automatik**, **Meldungen** (mit Zähler offener Hinweise).

- **Essen** (von oben nach unten):
  - **Kopf:** „Essen“, Abrufstand und „MensaMax abrufen“ als Symbolknopf mit Tooltip (liest nur den angezeigten Zeitraum, bei einer Woche also eine Woche). Zu erledigen steht nur, was eine Entscheidung braucht:
    Tage mit „Stand unbekannt“ („Jetzt nachsehen“) und ein Guthaben, das für die Auswahl nicht reicht. Ohne gültigen Stand ist die Zeile ausgeblendet.
  - **Eine Ansicht für Woche und Zeitraum** (ein Rahmen, von oben nach unten):
    1. *Blättern und Kinder:* Pfeile (Tooltip „Eine Woche zurück/weiter“, bei mehreren Wochen „4 Wochen zurück/weiter“) springen um die Länge des
       Zeitraums; die Mitte nennt „Diese Woche · KW 50 · 07.12. bis 11.12.“ bzw. „KW 49–52“ mit Datum; „Heute“ springt zur heutigen Woche und
       behält den Zeitraum. Rechts „Bestellen für“: ein Chip je Kind, voreingestellt alle. Ein abgewähltes Kind verliert seine Auswahl, seine Zellen
       sind gedämpft ohne Kästchen und alle Sammelknöpfe und Summen lassen es aus; mindestens ein Kind bleibt gewählt.
    2. *Zeitraum, Wochentage, Anzeige:* Chips „1 Woche“ (Standard), 2, 4, 8, 12 Wochen und „Eigener Zeitraum …“ (am meisten 12; LunchLoop liest bis zwölf Wochen im
       Voraus, Tage, die MensaMax noch nicht zeigt, bleiben „Stand unbekannt“ und sind nicht bestellbar). Wochentage lassen sich ausblenden; sie gelten auch für die
       Sammelknöpfe. Es gibt keine Anzeigefilter und keine Knöpfe „Alle offenen/Alle bestellten“ (Entscheidung des Nutzers vom 18.12.2026); gewählt wird mit den Kästchen. Ein Sammelkästchen,
       unter dem nichts wählbar ist, verschwindet (der Platz bleibt).
    3. *Wählen und Aktionen (oben, nicht am Rand klebend):* Die Kästchen in der Tafel wählen Tage, Wochen, Kinder oder alles. Die Leiste
       zeigt in einer Zeile links die Anzahl („32 gewählt“, ohne Auswahl der Zeitraum) und je Kind, wie viele Tage bestellt und wie viele abbestellt werden („Anna 25 / 12 · Ben 2 / 23“: erst zu bestellen, dann abzubestellen; Tooltip und Vorleser nennen es ausgeschrieben, die Farben Plum und Beere sind nur Zusatz). Die Zahlen stehen auch ohne Auswahl da und zählen dann die offenen und bestellten Tage des Zeitraums, also genau die, die der Hauptknopf bei einem Klick nähme. Rechts steht ein rotes Kreuz
       „Auswahl aufheben“ (öffnet zuerst die Rückfrage „Auswahl aufheben?“ mit „Aufheben“ und „Abbrechen“, Fokus auf „Abbrechen“; es wird nichts bestellt oder abbestellt; ohne Auswahl bleibt sein Platz frei, damit die Aktionen rechtsbündig stehen und nicht springen) und der **Knopf mit Pfeil**: Der Hauptknopf führt die gewählte Aktion aus, Standard „Bestellen“ („x bestellen · € …“, ohne Auswahl „n offene bestellen · € …“). Der Pfeil daneben öffnet ein Menü mit „Bestellen“, „Abbestellen“ und „Bestellen und abbestellen“ (je mit Zahl der Tage; ein Eintrag ohne Tage ist gesperrt, „beides“ nur, wenn beides ansteht). Eine Wahl ändert nur die Beschriftung des Hauptknopfs („y abbestellen …“, „x bestellen · y abbestellen …“, am Handy „x + y …“) und sendet nie etwas; sie gilt für eine Aktion und springt danach, beim Aufheben der Auswahl und auch dann zurück, wenn der letzte Haken fällt (Kästchen, Fenster „außerhalb“); wer ohne Auswahl ausdrücklich „Abbestellen“ wählt, behält die Zeitraumaktion. Besteht die Auswahl nur aus bestellten Tagen, steht „Abbestellen“ von selbst da, ohne Auswahl wird nie von selbst abbestellt. Das Menü öffnet mit Maus, Pfeiltasten, Enter und Leertaste (per Tastatur mit Fokus im Menü) und schließt mit Escape (Fokus zurück zum Pfeil), Tab und einem Klick daneben, auch wenn es mit der Maus geöffnet wurde (der Fokus bleibt dann am Pfeil, der Pfeil behandelt Escape und Tab selbst); Pfeiltasten wählen die Einträge.
       „Bestellen und abbestellen“ zeigt eine Vorschau mit zwei Abschnitten („Abbestellen (n Tage)“ zuerst, „Bestellen (n Tage)“) und einer Bestätigung („x Essen bestellen und y abbestellen“). Gesendet wird nacheinander zuerst das Abbestellen, dann das Bestellen, je als eigener Auftrag; ist nicht jedes Abbestellen von MensaMax bestätigt (nichts gesendet, Ausgang unklar, oder eine Antwort mit Tagen unter „Nicht bestätigt“, „Unklar“ oder „Übersprungen“, auch bei regulärer Antwort), geht der zweite nie raus; das Ergebnis des Abbestellens steht dann mit einem Hinweis da. Scheitert das Bestellen danach, bleibt das Ergebnis des Abbestellens als Hinweis „Ansehen“ stehen. Ändert sich die Auswahl, während die beiden Vorschauen laden, wird nichts davon gezeigt („Auswahl geändert … Es wurde nichts gesendet“): beide Teile gehören immer zu derselben Auswahl. Das Ergebnis zeigt beide Abschnitte.
       Die Leiste hat eine feste Mindesthöhe und ändert sie weder mit der Auswahl noch mit dem Chip (der Textteil reserviert bis 100 rem Fensterbreite zwei Zeilen (Anzahl und Kinder, darunter der Hinweis), am Handy drei; erst breiter passt alles in eine Zeile), damit die Ansicht nicht springt. Gewählte, aber gerade
       nicht angezeigte Tage (anderer Zeitraum, Wochentag) meldet nur der Chip „⇱ n außerhalb“ im Textteil; er öffnet ein Fenster mit den
       Tagen nach Wochen, mit „Abwählen“ je Tag, „Woche abwählen“ und „Alle abwählen“. Jeder Tag im Fenster nennt als Text, was mit ihm geschieht („bestellen“ oder „abbestellen“, ohne gültigen Stand „Stand unbekannt“; Rand und Schrift in Plum bzw. Beere nur als Zusatz), je Woche und oben im Fenster steht die Summe („25 bestellen · 12 abbestellen“). Das Fenster bleibt beim Abwählen offen (Scrollposition des Fensters und der inneren Liste bleibt, der Fokus rückt zum nächsten Eintrag) und schließt, wenn nichts mehr übrig ist; der Fokus kehrt dann zum Hinweis in der Leiste zurück.
       Beide Knöpfe öffnen immer zuerst die **Vorschau** (Kind, Tag, Aktion, Preis, Summe); gesendet wird erst nach der Bestätigung. Danach zeigt das
       Ergebnis je Kind und Tag: von MensaMax bestätigt, nicht gebucht oder unklar (mit Grund). Eine gemischte Auswahl bestellt und bestellt ab jeweils
       mit eigener Zahl, die Automatik bestellt nie ab.
    4. *Liste:* Tage als Zeilen, Kinder als Spalten (am Handy je Tag ein Block mit den Kindern nebeneinander), bei mehreren Wochen mit einer
       Zeile je Woche („KW 50 · 07.12. bis 11.12. · 9 offen · 1 bestellt“). Kästchen wählen die ganze Gruppe: im Kopf alle angezeigten Tage, je Kind
       eine Spalte, je Woche, je Tag beide Kinder; „teils“ zeigt eine Teilauswahl. Die Zelle ist die Auswahlfläche: Kästchen, Status als Text mit
       Symbol, Menü-Schaltfläche, Gericht und Preis. Gewählt werden können nicht bestellte Tage (bestellen) und bestellte Tage (abbestellen, rosa).
       Ist die Frist der Kita vorbei, zeigt die Zelle ein Schloss mit „Frist vorbei“ statt des Kästchens. Das Guthaben steht im Spaltenkopf
       (Abrufzeit im Tooltip). Bei mehreren Wochen scrollt die Liste in einem Rahmen mit festem Kopf (nicht am Handy).
  - **Nächste 12 Wochen** (unter der Woche, auch am Handy): je Woche ein Block mit je Kind einer Zeile aus fünf Quadraten (Bestellt, Nicht bestellt,
    Stand unbekannt, Kein Kita-Tag; Tooltip nennt Kind, Tag, Status und Menü; gewählte Tage mit Rand). Bestellte Tage zeigen das Kürzel des Menüs
    (K Tagesessen Kita, Kr Krippe, V Vegetarische Alternative, Al Allergikeressen, G Glutenfreies Menü; ein anderes Menü zeigt seine ersten zwei Buchstaben),
    die Legende nennt je vorkommendem Menü Kürzel und Namen. Ein Klick auf den Kopf eines Blocks (KW und Datum) springt zu dieser Woche; alle Wochen des angezeigten Zeitraums sind
    hervorgehoben. Die Quadrate sind Knöpfe: Ein Klick wählt den Tag dieses Kindes an oder ab (nur wo es eine Aktion gibt, wie beim Kästchen in der Tafel; sonst
    `aria-disabled`; auch nicht an einem abgewählten Wochentag), der Buchstabe des Kindes vor seinen Quadraten wählt oder löscht alle wählbaren Tage der Woche für dieses Kind (der Kopf des Blocks hat keine zweiten Knöpfe); `aria-pressed` zeigt die Wahl (`mixed` bei einer Teilauswahl) und folgt auch den einzelnen Quadraten; ohne wählbaren Tag in der Woche ist der Knopf gesperrt (`aria-disabled`, gedämpft). Gesperrte Quadrate und Wochenknöpfe stehen nicht in der Tab-Reihenfolge (`tabindex=-1`, Name und Zustand bleiben für den Vorleser), damit die Tastatur schnell zur nächsten Woche oder zur Seitenleiste kommt. Das Fenster umfasst immer 12 Wochen ab der heutigen Woche (bei einem Zeitraum weiter vorn ab dessen Beginn). Bis 52 rem Breite und auf Touch-Geräten sind Tagesquadrate 44 × 44 px und der Wochenbuchstabe mindestens 28 px breit und 44 px hoch (bis 360 px Breite 28 px und engerer Innenabstand, damit fünf Quadrate à 44 px in einen Block passen); am Handy steht ein Block je Zeile, bis 52 rem zwei oder mehr nebeneinander, darüber die kleine Mausgröße.
    Am PC zeigt die Tafel bei mehreren Wochen nur gut eine Woche (höchstens 30 rem) und scrollt für sich, damit die Übersicht darunter früh sichtbar ist. Die Kopfzeile der langen Tafel liegt beim Scrollen über allen Kästchen (z-index 3, die Gruppenkästchen sind je für sich gestapelt).
  - **Eigener Zeitraum:** Der Chip „Eigener Zeitraum …“ (neben 1–12 Wochen) öffnet einen Kalender mit zwei Monaten (am Handy untereinander,
    Zeitraum und Knöpfe bleiben unten sichtbar). Erster Klick = Beginn, zweiter = Ende; ein früherer Tag wird zum neuen Beginn, das Ende liegt nie davor, Tage
    vor heute und hinter der zwölften Woche nach dem Beginn sind gesperrt, Pfeiltasten bewegen sich durch die Tage. Erst „Übernehmen“ stellt die Ansicht
    ein (Tage außerhalb von Beginn und Ende bleiben ausgeblendet, der Chip nennt den Zeitraum); der Kalender wählt keine Tage. Danach wählen die Kästchen wie in jeder Ansicht. Blättern oder ein Wochenchip beendet den eigenen Zeitraum. Es gibt keinen eigenen Bereich „Im Voraus“ mehr.
  - **Noch nicht gelesene Wochen:** LunchLoop liest bis zwölf Wochen nach der laufenden Woche bei MensaMax; „MensaMax abrufen“ und „Jetzt nachsehen“ lesen nur den angezeigten Zeitraum, der Knopf „12 Wochen abrufen“ an der Übersicht das ganze Fenster ab der laufenden Woche, auch wenn die angezeigte Woche schon vorbei ist (dauert länger). Läuft ein Abruf (auch in einem anderen Fenster oder am Handy, und schon ab dem Klick bis zur Antwort auf den Start; ebenso solange ein gewechselter Zeitraum noch lädt), sind der Knopf oben, „12 Wochen abrufen“ und „Jetzt nachsehen“ gesperrt, auch nach dem Neuaufbau der Ansicht. Ungelesene
    Wochen bleiben „Stand unbekannt“ und werden nie gewählt oder bestellt; „Zu erledigen“ nennt sie für den angezeigten Zeitraum. Zeigt MensaMax sie noch nicht (hinter der Grenze von zwölf Wochen oder beim letzten Lesen am selben Tag als „nicht verfügbar“ gemeldet), steht dieselbe Karte „Tage mit Stand unbekannt“ ohne „Jetzt nachsehen“ da (ein Abruf bliebe vergeblich) und nennt, ab wann die Woche lesbar ist. Ein gewöhnlicher Abruffehler behält „Jetzt nachsehen“. Die Aktionsleiste hat immer zwei Zeilen: In einer Woche ohne Kita-Tage steht in der zweiten „Kein Kita-Tag“.
- **Kinder:** Kind hinzufügen, ändern, entfernen. Je Kind ein **Standardmenü** (Auswahl: Tagesessen Kita, Tagesessen Krippe, Allergikeressen,
  Vegetarische Alternative, Glutenfreies Menü; leer = das Menü aus den Einstellungen). Es gilt beim Abrufen, Bestellen und in der Automatik; die
  Kinderkarte nennt es. Nach einer Änderung gilt der bisherige Stand des Kindes als unbekannt, bis MensaMax neu abgerufen ist. In der Wochenansicht
  nennt der Spaltenkopf das Menü nur, wenn die Kinder verschiedene haben; die Vorschau nennt es immer.
  **Menü je Tag:** Hat ein noch nicht bestellter Tag mehrere Menüs, zeigt die Zelle eine Schaltfläche mit dem Menünamen; sie öffnet ein Fenster mit Menü, Gericht und
  Preis; erst „Übernehmen“ setzt die Wahl (Pfeiltasten wählen nur an, „Abbrechen“ ändert nichts). Fehlt das Standardmenü an einem Tag („Kein Angebot“), MensaMax bietet aber andere an, steht dort „Menü wählen“; die Wahl macht den Tag bestellbar. Die Wahl gilt nur für diesen Tag, kreuzt ihn an und steht in der Vorschau; bestellte Tage nennen ein vom Standard abweichendes Menü („Menü: …“), die Übersicht im Hinweis des Quadrats und im zugänglichen Namen des Wochenblocks (je Kind Wochentag und Menü, z. B. „Bestellt 2 (Montag Allergikeressen, Dienstag Tagesessen Kita)“). Die Bestellvorschau nennt Menü und Gericht je Tag. Die sichtbare Tageswahl bleibt für Vorschau und Preis erhalten, auch wenn der Tag abgewählt und im eigenen Zeitraum über „Alle offenen“ wieder aufgenommen wird; wo es keine Tageswahl gibt (andere Tage des Zeitraums, Automatik), gilt das Standardmenü des Kindes. Wird ein gewähltes Menü nach einem neuen Abruf nicht mehr angeboten, steht über der Tabelle ein Hinweis und der Tag ist abgewählt (nie still mit dem Standardmenü). Das Kennwort wird nur geschrieben; die Oberfläche zeigt nur „Kennwort gespeichert“.
- **Automatik:** an/aus (standardmäßig aus), Wochen im Voraus, Höchstpreis (Pflicht zum Einschalten), nächster Lauf, Ergebnisse der letzten Wochen. Es wird nur bestellt. Ein aufgeklappter Abschnitt „So läuft die Automatik“ erklärt Zeitpunkt (montags ab 6:30 Uhr, Zielwoche), dass die App dafür nicht laufen muss (Windows-Aufgabe: PC an, angemeldet, online; verpasste Läufe bis Sonntag nachgeholt), was bestellt wird (feste Wochentage, Standardmenü, Höchstpreis), dass nie abbestellt wird und wo das Ergebnis steht.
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
