# Entwicklungsrichtlinien für LunchLoop

Ergänzt [`GEMEINSAME_REGELN.md`](GEMEINSAME_REGELN.md) um das, was nur für LunchLoop gilt.
Fachlich maßgeblich ist [`KONZEPT.md`](KONZEPT.md). Weicht der Code davon ab, Dokumentation und
Code im selben Arbeitspaket in Einklang bringen oder die Abweichung melden.

## 1. Ziele – in dieser Reihenfolge

1. **Datenschutz:** Kennwörter und Daten der Familie bleiben auf ihrem PC.
2. **Verlässliche Aussagen:** Ein falscher Erfolg ist schlimmer als „Stand unbekannt“. Erfolg zählt
   nur, wenn Mensahaus ihn beim erneuten Lesen zeigt, je Kind und Tag.
3. **Einfache Bedienung:** Installieren, MensaMax-Daten eingeben, bestellen, ohne Erklärung.
4. **Schlanke Wartbarkeit:** LunchLoop wird nebenher von einer Person betreut. Wenig Abhängigkeiten,
   wenig eigener Code neben dem Bestellkern.

Bei Zielkonflikten gewinnt die weiter oben stehende Priorität.

## 2. Technik

| Bereich | Bestätigt | Vorschlag | Offen |
|---|---|---|---|
| Betrieb | Jede Familie betreibt die App selbst auf ihrem Windows-PC (Entscheidung des Nutzers vom 08.12.2026); kein zentraler Server | – | Mac |
| Anbieter | nur Mensahaus (`mensahaus.de`), Menü „Tagesessen Kita“; beides als Einstellung mit diesen Standardwerten | – | weitere nur nach Absprache |
| Sprache / Laufzeit | – | Python 3.12 mit Standardbibliothek (`http.server`, `zoneinfo`, `sqlite3`), wie homebase; Playwright mit installiertem Microsoft Edge (`channel=msedge`); pywin32 für den Anmeldespeicher | – |
| Datenhaltung | – | SQLite unter `%LOCALAPPDATA%\LunchLoop` | – |
| Oberfläche | modern, deutlich über dem Windows-Prototyp von homebase | HTML, CSS, JavaScript ohne Framework nach dem Design von homebase, geöffnet per `msedge --app` | – |
| Handy | im heimischen WLAN, ohne HTTPS (Entscheidung des Nutzers vom 08.12.2026), Kopplung per QR-Code | – | unterwegs |
| Auslieferung | – | Installer (Inno Setup) ohne Admin-Rechte mit eingebautem Python; Updates als GitHub-Release dieses Repos | Code-Signatur |
| MensaMax-Kern | gemeinsamer Bestellkern `lunchloop/bestellkern/`, hier gepflegt; homebase übernimmt freigegebene Versionen (Nutzer, 20.12.2026) | – | – |

Neue Plattformen, Frameworks oder größere Abhängigkeiten nur mit Nutzen, Folgenabschätzung und
Zustimmung des Nutzers.

## 3. Fachliche Regeln im Code

- Zeitzone ist immer Europe/Berlin. Datumsangaben im Code als Datum, nicht als Text.
- Status des Essens: „bestellt“, „nicht bestellt“ (nur nach erfolgreichem Abruf), „kein Angebot“,
  „Stand unbekannt“. Ein Abruffehler erzeugt nie „nicht bestellt“.
- Kostenpflichtige oder ändernde Aktionen: vorher Vorschau mit Kind, Tagen und Preis; „gesendet“
  wird vor dem Klick gespeichert; danach erneut lesen; wiederholte Ausführung erzeugt keine zweite
  Buchung. Ausnahme ungelesene Tage (Entscheidung des Nutzers vom 21.12.2026): Die Vorschau nennt Kind
  und Tage mit „Preis laut MensaMax“; bestellt wird in einem Durchgang zum Preis, den MensaMax beim
  Klick zeigt, und das Ergebnis meldet jede Abweichung.
- Unbekannte Seitenstruktur stoppt alle Klicks, pausiert die Automatik und meldet, was fehlt.
- Die Automatik bestellt nur, nie ab, und ist standardmäßig aus.

## 4. Tests

- Prüfbefehl: `bash scripts/qa.sh` (Markdown, YAML, Review-Skills, Python-Tests, Secret-Scan). Die
  Python-Tests einschließlich der Browsertests laufen mit `python -m unittest discover -s tests -t .`; sie brauchen
  `requirements.txt` und Microsoft Edge (lokal ersatzweise ein Chromium über `LUNCHLOOP_TEST_BROWSER`; ohne Browser werden
  die Browsertests übersprungen, in der CI sind sie Pflicht). Der Prüfbefehl lässt sie in drei gleichzeitigen Teilen laufen
  (`tests/teilen.py`, `QA_TEILE`; mit `QA_TEILE=1` nacheinander).
- In der CI (`qa.yml`) laufen die Python-Tests auf drei Rechnern mit je drei Prozessen, die übrigen Prüfungen in einem eigenen Job
  (`QA_TESTS=aus`). Pflicht-Check für `main` ist „QA“; er ist nur grün, wenn alle Jobs davor erfolgreich waren.
- Die Klick- und Testportal-Tests verkürzen die MensaMax-Zeitlimits (`ZEITLIMIT_MS`, `NACH_KLICK_SEKUNDEN`) auf wenige
  Sekunden, weil die Testseiten sofort antworten. Im Betrieb gelten die vollen Werte.
- Mensahaus wird in Tests immer simuliert (erfundene lokale Seiten und `Anbieter`-Simulator, aus homebase übernommen). Keine
  echten Konten, keine Netzwerkzugriffe auf Mensahaus; die Tests des Testportals sperren jede andere Adresse.
- Jede geänderte fachliche Regel bekommt einen Test mit erfundenen Daten für zwei Kinder,
  einschließlich Fehlerfall und wiederholter Ausführung.
- Feste Wartezeiten (`sleep`, `wait_for_timeout`) nur, wenn es kein Ereignis gibt, auf das gewartet
  werden kann.

## 5. Design

- Design-Mindeststandard aus `GEMEINSAME_REGELN.md`, Abschnitt 7. Eine eigene `DESIGN.md` entsteht
  mit der Oberfläche (Etappe 4) und übernimmt die benannten Werte von homebase.

## 6. Zusätzliche Definition of Done

- Jeder PR ergänzt im selben PR einen Eintrag in `CHANGELOG.md` unter „Nächste Version“. Merken die Familien die Änderung (Bedienung, Verhalten, behobener Fehler,
  Installation), steht sie direkt dort: ein kurzer Satz ohne Fachbegriffe, der sagt, was sich für sie ändert. Alles andere (Tests, CI, Umbauten, Abhängigkeiten) steht
  darunter unter `### Technisch`; die App zeigt es nur auf Wunsch, die Release-Seite nicht (hat eine Version nur Technisches, steht dort ein neutraler Hinweis). Ausgenommen sind reine Korrekturen an der Dokumentation und automatische
  Dependabot-PRs. Der Nutzer kann entscheiden, dass eine Änderung nicht ins Changelog kommt, auch nicht unter „Technisch“. Der PR nennt dann „Kein Changelog-Eintrag
  (Entscheidung des Nutzers)“, und das Review meldet das Fehlen nicht. Agents entscheiden das nie selbst, können es aber vorschlagen. Für ein Release wandern die Einträge unter `## X.Y.Z (TT.MM.JJJJ)`. Ohne diesen Abschnitt oder mit
  übrigen Einträgen unter „Nächste Version“ bricht das Veröffentlichen ab.
- Der Bestellkern (`lunchloop/bestellkern/`, `lunchloop/static/bestellung/`, `tests/kern/`) wird nur hier geändert, mit neuer `VERSION` und Eintrag in
  `AENDERUNGEN.md`. homebase übernimmt ihn byte-gleich aus dem Tag `kern-vX.Y.Z` und prüft die Gleichheit in seiner CI.
