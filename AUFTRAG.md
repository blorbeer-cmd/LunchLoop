# Aktueller Auftrag: Hinweistexte kürzen (0.1.1)

**31.12.2026** · Rückmeldung des Nutzers zu den Hinweisen von 0.1.0: Der Satz zur Testversion, die Rückfrage bei der Kita (vom Nutzer geklärt), der Punkt zur Bestellfrist (erledigt) und „ist neu“ beim
Nachholen entfallen. Der Kita-Hinweis entfällt auch im Fenster beim ersten Start. Bestellkern unverändert. Veröffentlicht wird erst nach Freigabe des Nutzers. Kein Merge durch Claude.
Nachtrag: Jede Änderung bekommt einen Eintrag (spürbar oder „Technisch“, in der App einblendbar) in `CHANGELOG.md` mit Hinweis zur Version, daraus entstehen der Release-Text und die Ansicht Einstellungen → Changelog.

## Früherer Auftrag: Erstes Release vorbereiten, erledigt (0.1.0)

**30.12.2026** · Auftrag des Nutzers („kannst du dann das erste Release vorbereiten?“), damit wenige Eltern aus der Kita LunchLoop testen können. Hinweise zu Version 0.1.0
(damals `docs/versionen/0.1.0.md`), README und Veröffentlichen auf Knopfdruck (`windows-paket.yml`). App und Bestellkern bleiben unverändert. Veröffentlicht wird erst nach Freigabe
des Nutzers. Kein Merge durch Claude.

## Früherer Auftrag: Verpasste Wochen der Automatik nachholen, erledigt (PR #79)

**30.12.2026** · Auftrag des Nutzers („baue den nachholweg ein. Der muss extra aktiviert werden.“): War der PC eine ganze Woche oder länger aus, bestellt LunchLoop die ausgelassenen Zielwochen beim nächsten
Start nach und meldet das Ergebnis. Eigener Schalter, standardmäßig aus. Der Teil liegt in der App (`lunchloop/nachholen.py`, `dienst.py`), homebase braucht ihn nicht, es läuft durchgehend auf einem
Server. Einen eigenen Rückmeldeweg für Tester will der Nutzer nicht. Nur Simulator und erfundene Daten, kein Merge durch Claude.

**Nachtrag vom 30.12.2026:** Tage, die über LunchLoop abbestellt wurden, bestellt die Automatik nicht wieder. In Essen steht dazu nichts, die Regel gehört in die Erklärung zur Automatik. Sie gilt auch in
homebase und liegt deshalb im gemeinsamen Bestellkern (1.24.0).

## Früherer Auftrag: MensaMax in den Tests realistischer nachbauen, erledigt (PR #77)

**29.12.2026** · Auftrag des Nutzers („Wir machen nachher 2“) nach einem Bericht zu Lücken in den Tests: Das nachgebaute MensaMax soll sich wie das echte verhalten. Der Nutzer hat sich dafür angemeldet und
Lesen sowie Bestellen und Abbestellen zum Testen erlaubt, der Ausgangszustand ist wiederhergestellt. Hier das Testportal und neue Tests (Kern 1.23.1), App-Code unverändert. homebase übernimmt den Kern danach.
Im Repo stehen nur Aufbau und Verhalten der Seite, alle Inhalte sind erfunden. Kein Merge durch Claude.

## Früherer Auftrag: Kurze Meldungen statt stehender Hinweise, erledigt (PR #75)

**28.12.2026** · Rückmeldung des Nutzers: Nachrichten wie „Bestellung erledigt“ sollen nichts überlagern, bis man sie wegklickt. Nach einem Entwurf mit Bildern hat er
„Ja, mit Glocke bauen“ gewählt. Hier der gemeinsame Teil (Kern 1.23.0, baut auf PR #76 auf): eine kurze Meldung, die von selbst verschwindet, und die Liste unter „Meldungen“. homebase
übernimmt den Kern danach und bekommt dafür eine Glocke. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Kalender und Vorschau in niedrigen Fenstern (PR #76)

**28.12.2026** · Fund aus dem Codex-Review des Nutzers zu homebase PR #105: Bei großer Schrift und wenig Höhe verdeckt die Fußleiste in „Eigener Zeitraum“ alle Tage. Kleiner eigener PR (Kern 1.22.1),
die Bestellvorschau hatte dieselbe Schwäche. homebase übernimmt ihn in PR #105. Nur Oberfläche, Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Ausrichtung und Abstände aller Fenster, erledigt (PR #73)

**27.12.2026** · Rückmeldung des Nutzers zu „Auswahl aufheben?“ in homebase am Handy: Der Abstand unter dem Titel ist zu groß, der über den Knöpfen zu klein, das Kreuz neben „Abbrechen“ wohl überflüssig.
Alle Fenster sollen geprüft werden. Einheitliche Regeln in `DESIGN.md` (Kern 1.22.0, baut auf PR #74 auf), homebase übernimmt den Kern danach. Nur Oberfläche, Simulator und erfundene Daten, kein
Merge durch Claude.

## Früherer Auftrag: Fortschrittskreis nur noch unten rechts, erledigt (PR #74)

**28.12.2026** · Rückmeldung des Nutzers zu homebase am Handy: Beim Scrollen in Essen schwebt die obere Anzeige des Standes ein Stück mit und verschwindet, wenn der Kreis auftaucht
(die am oberen Kreis aufgeklappte Karte), und seine Frage, ob es den Kreis oben überhaupt braucht. Er entfällt: In Essen zeigt die Leiste den Stand, sonst der Kreis unten rechts (Kern
1.21.2). homebase übernimmt den Kern danach. Nur Oberfläche, Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Fortschrittskreis beim Scrollen ohne Lücke, erledigt (PR #72)

**27.12.2026** · Fund aus dem Review des Nutzers zu homebase PR #104: Beim Scrollen in Essen fehlte der Kreis kurz, obwohl „Abbrechen“ schon aus dem Bild war. Dazu aus dem
zweiten Review: Der Tastaturfokus bleibt, wenn die aufgeklappte Karte von selbst schließt, und andere Bereiche erfahren von jeder gelesenen Woche. Kleiner
eigener PR (Kern 1.21.1), homebase übernimmt ihn in PR #104. Nur Oberfläche, Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Stand von Abruf und Bestellung überall sichtbar, erledigt (PR #71)

**27.12.2026** · Wunsch des Nutzers: Die Statusanzeige beim Abrufen, Bestellen und Abbestellen soll komprimiert überall sichtbar sein, auch beim Scrollen in
Essen. Nach zwei
Entwürfen hat er den Kreis statt einer Zeile gewählt: Er steht neben dem Abrufknopf (Nachtrag des Nutzers), schwebt sonst unten rechts und klappt beim Antippen die ausführliche Leiste mit „Abbrechen“
auf (Kern 1.21.0). homebase übernimmt den Kern danach. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Tage schon während des Vorgangs aktualisieren, erledigt (PR #70)

**27.12.2026** · Frage des Nutzers, ob sich beim Abrufen und Bestellen die Tage schon währenddessen richtig anzeigen lassen, und sein „Ja“ zum Vorschlag: Beim
Abrufen erscheint jede Woche, sobald sie gelesen ist. Beim Bestellen und Abbestellen wechseln die Tage, sobald MensaMax ihre Woche bestätigt (Kern 1.20.0).
homebase übernimmt den Kern danach. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Fortschritt beim MensaMax-Abruf, erledigt (PR #69)

**27.12.2026** · Frage des Nutzers nach dem Fortschritt beim Abrufen und sein „ja, in lunchloop und homebase“: Während MensaMax gelesen wird, zeigt Essen Kind,
Woche, Balken und „Abbrechen“, auch nach dem erneuten Öffnen (Kern 1.19.0). Dazu seine Meldung, dass „Mensahaus hat seine Seite geändert“ auch mit der neuen
Version stehen bleibt: Die Pause endet jetzt auch, wenn die gelesene Woche keine änderbaren Tage mehr hat. homebase übernimmt den Kern danach. Nur Simulator und
erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Schnellere CI, erledigt (PR #68)

**26.12.2026** · Frage des Nutzers, ob Tests und CI schneller gehen, und sein „Ja“ zum Vorschlag: Die Python-Tests laufen in der CI auf drei Rechnern statt auf
einem, mit je drei Prozessen (`.github/workflows/qa.yml`, `tests/teilen.py`). Es entfällt kein Test, der Pflicht-Check heißt weiter „QA“. homebase folgt in
einem eigenen PR. App und Bestellkern bleiben unverändert, kein Merge durch Claude.

## Früherer Auftrag: Zeitraum und Auswahl als zwei Kästen, erledigt (PR #67)

**26.12.2026** · Rückmeldung des Nutzers zu homebase am Handy: Die schwebenden Kästen für Zeitraum und Auswahl sollen doch getrennt sein. Ganz unten steht der
Zeitraum, auf derselben Höhe wie in der Übersicht von homebase, knapp darüber die Auswahl (Kern 1.18.0). homebase übernimmt den Kern danach. Nur
Oberfläche, Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Zeitraum in Daumennähe, erledigt (PR #66)

**26.12.2026** · Entscheidung des Nutzers nach vier Entwurfsrunden zu homebase („Ja, mach es so“): In der Wochenliste am Handy steht die Zeile mit dem Zeitraum
nicht mehr oben, sondern bildet unten mit der Aktionsleiste eine schwebende Karte. Das Filterfeld öffnet nach oben (Kern 1.17.0). homebase übernimmt den
Kern danach. Nur Oberfläche, Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Weitere Bestellungen einreihen, erledigt (PR #65)

**25.12.2026** · Auftrag des Nutzers („Starte auch das einreihen“): Während eine Bestellung läuft, lassen sich weitere abschicken. Sie warten, starten von
selbst nacheinander und werden vor dem Senden neu geprüft (Kern 1.16.0). Einzeln abbrechbar; nach einer unklaren Buchung hält die Reihe
an, nach einem Neustart wird nichts nachgeholt. homebase übernimmt den Kern danach. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Fortschritt der Bestellung auch bei geschlossenem Fenster, erledigt (PR #64)

**25.12.2026** · Rückmeldung des Nutzers: Wer Fenster oder App während einer größeren Bestellung schließt, sieht nur „Stand unbekannt“. Künftig zeigt eine
Leiste den Fortschritt mit „Abbrechen“, auch nach dem erneuten Öffnen, und die Tage heißen „Wird bestellt“ oder „Wird abbestellt“ (Kern 1.15.0). homebase
übernimmt den Kern danach. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Filter in Essen beim Neuladen behalten, erledigt (PR #63)

**25.12.2026** · Rückmeldung des Nutzers zu homebase („Auch in lunchloop fixen“): Beim Aktualisieren der Seite verliert Essen die eingestellten Filter.
Zeitraum, Kinder und Wochentage bleiben jetzt erhalten, bis das Fenster geschlossen wird (`lunchloop/static/app.js`). Angehakte Tage gehören nicht dazu.
Der Bestellkern bleibt unverändert; homebase hat dafür eine eigene Lösung (homebase PR #88). Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Vorschau ohne „außerhalb“, kürzere Leiste, erledigt (PR #62)

**25.12.2026** · Rückmeldung des Nutzers zu homebase am Handy: Die Vorschau soll nicht unterscheiden, ob gewählte Tage gerade zu sehen sind, und der Hinweis
„außerhalb“ in der Auswahlleiste ist missverständlich. Die Unterscheidung in der Vorschau entfällt; in der Leiste steht „✓ 10 (3)“, die Zahlen je Kind
bleiben (Kern 1.14.0). homebase übernimmt den Kern danach. Nur Oberfläche, Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Karussell beim Wischen, erledigt (PR #60)

**25.12.2026** · Entscheidung des Nutzers unter drei Animationen: Beim Wischen in der Essen-Übersicht dreht sich der nächste Zeitraum wie auf einem Würfel
schon beim Ziehen mit herein (Kern 1.13.0, baut auf PR #59 auf). homebase übernimmt den Kern danach und bekommt dieselbe Animation in Tag, Woche und
Monat. Nur Oberfläche, Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Kürzerer Guthaben-Kasten und rollende Zahlen in der Bestellvorschau, erledigt (PR #61)

**25.12.2026** · Rückmeldung des Nutzers zu homebase am Handy: Der Kasten zum Guthaben enthält zu viel Text. Er soll so knapp sein wie die Auswahlleiste; der Satz
„Erst abbestellen, dann bestellen“ und die Gesamtsumme entfallen. Beim An- und Abwählen in der Vorschau sollen die Zahlen rollen wie in der Leiste (Kern 1.12.1). homebase übernimmt den Kern danach. Nur Oberfläche, Simulator und erfundene
Daten, kein Merge durch Claude.

## Früherer Auftrag: Zeitraum durch Wischen blättern, erledigt (PR #59)

**24.12.2026** · Wunsch des Nutzers: In der Essen-Übersicht soll Wischen nach links und rechts den Zeitraum weiter- oder zurückblättern, mit Animation (Kern
1.12.0, baut auf PR #58 auf). homebase übernimmt den Kern danach. Nur Oberfläche, Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Kompakte Bestellvorschau, erledigt (PR #58)

**24.12.2026** · Rückmeldung des Nutzers zu homebase am Handy: Die Vorschau zum Bestellen soll kompakter und übersichtlicher sein. Er hat Entwurf B gewählt: dieselbe
Wochenliste wie in der Übersicht, nur mit den gewählten Tagen, dazu Kosten, Guthaben und Abweichungen (Kern 1.11.0). homebase übernimmt den Kern danach. Nur
Oberfläche, Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Doppeltes nach dem gemeinsamen Kern entfernen (Arbeitspaket 6), erledigt (PR #57)

**24.12.2026** · Letztes der sechs Arbeitspakete aus dem [gemeinsamen Bestellprozess](docs/gemeinsamer-bestellprozess.md), nachdem der Nutzer das Entfernen der
alten Essen-Ansicht in homebase freigegeben hat. Die Weiterleitungen auf den alten Pfaden (`lunchloop/mensamax.py`, `buchen.py` …) und der Vergleich mit homebase
`main` samt GitHub-Ablauf entfallen; App und Tests nutzen den Kern direkt. Kern und Verhalten bleiben unverändert (1.10.1). Kein Merge durch Claude.

## Früherer Auftrag: Zahl der Wochen in der Zeile mit dem Zeitraum, erledigt (PR #56)

**24.12.2026** · Rückmeldung des Nutzers zu homebase am Handy: Die Größen passen. In der Zeile mit dem Zeitraum soll klein stehen, wie viele Wochen gerade
gezeigt werden (Kern 1.10.1). homebase übernimmt den Kern danach. Nur Oberfläche, Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Flachere Bedienung am Handy, erledigt (PR #55)

**24.12.2026** · Rückmeldung des Nutzers zu homebase am Handy: Die Aktionsleiste ist zu groß, der Zeitraum soll dort weg und oben stehen bleiben, „noch nicht
bestellbar“ entfällt, und alle Knöpfe werden kleiner (Entwurf „Stufe 2“, Zahlen je Kind bleiben). Hier der gemeinsame Teil (Kern 1.10.0), homebase übernimmt
ihn danach zusammen mit den kleineren Größen. Nur Oberfläche, Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Kurzer Abrufstand in der Kopfzeile am Handy, erledigt (PR #54)

**24.12.2026** · In homebase bekommen alle Bereiche am Handy dieselbe flache Kopfzeile (Rückmeldung und Freigabe des Entwurfs durch den Nutzer). In der gemeinsamen
Bestelloberfläche steht deshalb neben „Essen“ nur noch „Stand 06:56“, Antippen zeigt den ganzen Text, Fehler stehen immer ausgeschrieben da (Kern 1.9.0). Das gilt
auch für LunchLoop am Handy. homebase übernimmt den Kern danach. Nur Oberfläche, Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Zeitraum in der Wochenliste wählen, erledigt (PR #53)

**23.12.2026** · Rückmeldung des Nutzers zur Wochenliste in homebase: Mehrere Wochen lassen sich nur einzeln wählen, und „Heute“ fehlt. Entscheidung: Bedienung
wie vorher mit Kalender, Wochenzahl, Pfeilen, „Heute“ und Filtern, nur ohne Detailtafel (Kern 1.8.0). Ohne Haken gelten wieder alle offenen Tage des
Zeitraums. „Heute“ schwebt und erscheint nur, wenn die aktuelle Woche nicht zu sehen ist. Am Handy legt sich das Filterfeld über den Inhalt,
auch in LunchLoop. homebase übernimmt den Kern danach. Nur Oberfläche, Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Kein Fehlalarm der Seitenprüfung in der Weihnachtswoche, erledigt (PR #52)

**23.12.2026** · homebase meldete „MensaMax hat seine Seite geändert“ und sperrte Bestellen, Abbestellen und Automatik für alle Wochen, vermutlich nur weil
die Weihnachtswoche keine Knöpfe mehr zeigt. Vergangene Tage zählen nicht mehr mit, eine einzelne Woche ohne Knöpfe sperrt nicht mehr alles, und die Meldung
nennt die Woche. Bei einer echten Seitenänderung bleibt der Stopp. Gemeinsamer Kern (1.7.1), homebase übernimmt ihn danach. Nur Simulator und erfundene
Daten, kein Merge durch Claude.

## Früherer Auftrag: Farbe und Foto je Kind einstellbar, erledigt (PR #51)

**23.12.2026** · Der Nutzer möchte die Kinder leichter unterscheiden und je Kind eine Farbe und ein Foto einstellen, in LunchLoop und in homebase. In
LunchLoop stehen beide unter Einstellungen → Kinder und bleiben auf dem PC der Familie. Prüfung, Zeichen und Felder liegen im gemeinsamen Kern (1.7.0),
homebase übernimmt sie danach. Kein Eingriff in den Bestellweg. Nur Simulator und erfundene Daten und Bilder, kein Merge durch Claude.

## Früherer Auftrag: Datum in der Übersicht, Wochenliste mit Details für homebase, erledigt (PR #50)

**23.12.2026** · Rückmeldungen des Nutzers vom Handy: „Heute“, die Auswahl und die Farbe der Kinder sind in der Zwölf-Wochen-Übersicht schwer zu
unterscheiden. Über den Quadraten stehen deshalb Wochentag und Datum mit hervorgehobenem Heute. homebase soll statt der Detailtafel nur noch die Wochenliste
zeigen, mit Gerichten, Preisen und Hinweisen zum Aufklappen; LunchLoop behält die Tafel für die Menüwahl. Dazu ein Fund aus dem Review von homebase PR #73:
Der Hinweis auf einen fertigen Auftrag bleibt beim Scrollen sichtbar. Kern 1.6.0, homebase übernimmt ihn danach. Nur Oberfläche, Simulator und erfundene
Daten, kein Merge durch Claude.

## Früherer Auftrag: Essen-Ansicht am Handy kompakter, erledigt (PR #49)

**23.12.2026** · Rückmeldung des Nutzers nach dem Ausprobieren der neuen Ansicht in homebase am Handy: Filter und Zeitraum zusammenklappen, die Aktionsleiste
viel kleiner und schwebend, die Kästchen moderner, übersichtlicher und kompakter. Umsetzung in der gemeinsamen Bestelloberfläche (Kern 1.5.0), homebase
übernimmt sie danach. Nur Oberfläche, Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Fenster in älteren Browsern schließen, erledigt (PR #48)

**22.12.2026** · Fund aus dem Review von homebase PR #71: In Browsern ohne `requestClose()` blieben Vorschau, Kalender und Rückfrage nach dem Wegziehen
offen und verschoben stehen, und Kreuz und „Abbrechen“ der Vorschau taten nichts. Kleiner eigener PR (Kern 1.4.3), homebase übernimmt ihn in PR #71. Nur
Oberfläche, Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Rückfrage am Handy wegziehen, erledigt (PR #47)

**22.12.2026** · Fund aus dem Review von homebase PR #67: Vorschau und Kalender lassen sich am Handy nach unten wegziehen, die Rückfrage „Tag wirklich
abwählen?“ nicht. Kleiner eigener PR (Kern 1.4.2), homebase übernimmt ihn mit dem Kern. Nur Oberfläche, Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Betreuungstage am Wochenende in der Zwölf-Wochen-Übersicht, erledigt (PR #46)

**22.12.2026** · Fund aus dem Review von homebase PR #67: Die Übersicht zeigte und wählte nur Montag bis Freitag, auch wenn ein Kind samstags oder sonntags
Betreuung hat. Der Nutzer hat entschieden, das in einem eigenen PR hier zu beheben (Kern 1.4.1). homebase übernimmt den Stand vor dem Einschalten der neuen
Ansicht. Nur Oberfläche, Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Moderne Bewegungen in der Oberfläche, erledigt (PR #45)

**22.12.2026** · Der Nutzer hat sieben Effekte an einer Demo ausprobiert und alle beauftragt („Baue alle effekte ein“). In LunchLoop: Häkchen-Welle, rollende
Zahlen, Fortschritt im Knopf, Menü aus dem Pfeil, gleitende Zeitraum-Markierung und Fenster von unten am Handy. Sie liegen in `lunchloop/static/bestellung/`
(Kern 1.4.0), homebase übernimmt sie nach Paket 5 mit dem Kern. Am Bestellweg ändert sich nichts. Regeln in `DESIGN.md`, Abschnitt „Bewegungen“. Nur
Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Tag für neue Kernversionen automatisch setzen, erledigt (PR #43)

**22.12.2026** · Der Nutzer ist selten am Rechner und soll Kern-Tags nicht mehr von Hand setzen. Ein Ablauf auf GitHub (`.github/workflows/kern-tag.yml`,
`scripts/kern_tag.sh`) setzt den Tag `kern-vX.Y.Z`, sobald eine neue `lunchloop/bestellkern/VERSION` auf `main` gemergt ist, und holt `kern-v1.3.0` nach. Der Merge
ist die Freigabe. Vorhandene Tags bleiben unverändert. Keine Änderung an App und Kern, kein Merge durch Claude.

## Früherer Auftrag: Bestelloberfläche herauslösen (Arbeitspaket 4), erledigt (PR #42)

**21.12.2026** · Viertes der sechs Arbeitspakete aus dem [gemeinsamen Bestellprozess](docs/gemeinsamer-bestellprozess.md): Tafel, Auswahl,
Vorschau, Ergebnis und Zwölf-Wochen-Übersicht kommen aus `lunchloop/static/app.js` und `app.css` in den Ordner `lunchloop/static/bestellung/`
mit eigenem Zustand, damit homebase dieselbe Oberfläche in Paket 5 übernehmen kann. Farben und Schrift liefert die App, die Menüwahl ist
abschaltbar (homebase hat keine), Planhinweise sind ein freiwilliges Feld. Die Bedienung von LunchLoop bleibt gleich, die vorhandenen
Browsertests bleiben unverändert. Stand in [`docs/bestellkern-abgleich.md`](docs/bestellkern-abgleich.md), Abschnitt 5.9 (wortgleich in
homebase). Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Steuerung in den Kern für homebase (Arbeitspaket 3), erledigt (PR #40, #41)

**21.12.2026** · Drittes der sechs Arbeitspakete aus dem [gemeinsamen Bestellprozess](docs/gemeinsamer-bestellprozess.md): homebase
übernimmt den Kern (homebase-PR aus demselben Auftrag). Damit die Steuerung der Aufträge (laufende Aufträge, Sperren, Durchgang,
kombinierte Aktion, Abbruch) nicht in homebase doppelt entsteht, kommt sie aus `lunchloop/dienst.py` als `steuerung.Bestellsteuerung`
in den Kern (Kern 1.2.0), mit Schalter für Apps ohne Menüwahl und Plan-Haken mit „prüfen“. Das Verhalten von LunchLoop bleibt gleich.
Stand nach Paket 3 in [`docs/bestellkern-abgleich.md`](docs/bestellkern-abgleich.md), Abschnitt 5.8 (wortgleich in homebase). Nur
Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Gemeinsamen Bestellkern bündeln (Arbeitspaket 2), erledigt (PR #38, #39)

**20.12.2026** · Zweites der sechs Arbeitspakete aus dem [gemeinsamen Bestellprozess](docs/gemeinsamer-bestellprozess.md), Plan in
[`docs/bestellkern-abgleich.md`](docs/bestellkern-abgleich.md), Abschnitt 5: Die gemeinsamen Funktionen kommen in den Ordner
`lunchloop/bestellkern/` ohne Abhängigkeit von Windows oder der Oberfläche, mit Schnittstellen zur App, Version und gemeinsamen Tests
(`tests/kern/`). Der Bestellablauf mit ungelesenen Tagen und die kombinierte Aktion laufen danach auf dem Server, die Oberfläche löst sie
nur noch aus. Umgesetzt in zwei Schritten im selben PR: zuerst der Kernordner ohne Änderung im Verhalten, danach der Bestellablauf. homebase wird erst in
Paket 3 umgestellt; es bekommt keine Menüwahl. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Früherer Auftrag: Bestellprozess angleichen (Arbeitspaket 1), erledigt (PR #37)

**20.12.2026** · Erstes der sechs Arbeitspakete aus dem [gemeinsamen Bestellprozess](docs/gemeinsamer-bestellprozess.md): Unterschiede
zwischen homebase und LunchLoop vollständig analysieren und bereinigen. Sinnvolle Korrekturen und Schutzmechanismen aus homebase in
LunchLoop übernehmen (Klick-Diagnose aus homebase PR #53, Löschfrist von einem Jahr, keine Änderung von Konto oder Standardmenü während
einer laufenden Bestellung des Kindes), fehlende Regressionstests ergänzen, das Vergleichsskript um Gegenstücke erweitern und alle
verbleibenden Unterschiede mit Grund sowie den technischen Plan für die Pakete 2 bis 6 in
[`docs/bestellkern-abgleich.md`](docs/bestellkern-abgleich.md) festhalten (wortgleich in homebase). Noch kein Umbau in einen gemeinsamen
Kern (Paket 2). Nur Simulator und erfundene Daten.

## Früherer Auftrag: Gemeinsamen Bestellprozess dokumentieren

**20.12.2026** · [Gemeinsamer Bestellprozess von Homebase und LunchLoop](docs/gemeinsamer-bestellprozess.md) in beiden Projekten wortgleich hinterlegen und verlinken. Dieser Auftrag umfasst nur die Dokumentation. Die sechs Umsetzungspakete folgen gesondert.

## Früherer Auftrag: Gemeinsame Bestellvorschau

**Auftrag vom 19.12.2026:** Die Bestellaktion und „außerhalb“ öffnen dieselbe Vorschau.
Bestätigen und Abbrechen bleiben in einer schwebenden Leiste am unteren Rand sichtbar. Häkchen ändern zunächst nur die Vorschau.
Die Abwahl gilt erst beim Bestätigen der Bestellung oder nach einer Rückfrage beim Schließen mit der Anzahl der abgewählten Tage.
Eine unveränderte Zeitraumvorschau setzt beim Abbrechen keine Häkchen in der Wochenansicht.
Ein Klick neben ein Dialogfenster schließt es.

## Früherer Auftrag: Guthaben in der Bestellvorschau

**Auftrag vom 18.12.2026:** Vor der Bestellung je Kind warnen, wenn das zuletzt abgerufene
Guthaben für die Auswahl nicht ausreicht. Die Vorschau schätzt anhand der ausgewählten Essen in
zeitlicher Reihenfolge, bis zu welchem Tag das Guthaben reicht, und nennt den Stand des Abrufs.
Die Auswahl und das Bestellverhalten bleiben unverändert; MensaMax entscheidet über jede Buchung.

## Früherer Auftrag: Eigenes Logo statt des einfachen „L“

**Auftrag vom 18.12.2026** (Nutzer: „Überlege dir nochmal ein cooleres Logo, als das einfache L. Das sollte auch unten in der Taskleiste so angezeigt werden“):
Neues Logo „L mit Schleife“ (Entwurf G, vom Nutzer gewählt; Hintergrund dunkle Pflaume) in der Seitenleiste, als Symbol des App-Fensters (Taskleiste) und der Verknüpfungen im Startmenü und auf dem Desktop sowie für
Installer und Deinstallation. Nur Oberfläche und Installer, kein Eingriff in den MensaMax-Kern.

## Frühere Aufträge

- **Übersicht über zwölf Wochen, Kalender und Abruf bis zwölf Wochen, Teil 2 (17.12.2026), erledigt (PR #19):** 12-Wochen-Übersicht mit Menükürzeln, „Eigener Zeitraum“ im Kalender, alter Bereich „Im Voraus“ entfällt, Abruf, Automatik und offene Wochen bis zwölf Wochen (Kern, homebase PR #55).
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
