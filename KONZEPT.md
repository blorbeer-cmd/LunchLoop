# Konzept LunchLoop

**Entscheidung vom 20.12.2026** · [Gemeinsamer Bestellprozess von Homebase und LunchLoop](docs/gemeinsamer-bestellprozess.md). LunchLoop ist die fachliche Vorlage. Zuerst wird der Kern zusammengeführt, danach die Oberfläche. Frühere Überlegungen zur Aufteilung sind damit entschieden.

Stand: 08.12.2026. Entstanden aus einer Prüfung im homebase-Projekt. Fachlich maßgeblich für dieses
Repo (`DEVELOPMENT_GUIDELINES.md`).

## 1. Ziel und Ausgangslage

LunchLoop ist eine kostenlose Windows-App, mit der Eltern das Kita-Essen bei Mensahaus für mehrere
Kinder und viele Tage auf einmal bestellen und abbestellen. Auf Wunsch bestellt sie einmal pro
Woche automatisch. Jede Familie installiert sie selbst, gibt ihre MensaMax-Daten ein und kann
loslegen.

Eltern in der Kita haben drei Probleme:

- Bei mehreren Kindern muss man sich jeweils ab- und wieder anmelden. Die offizielle App kann keine
  mehreren Kinder verwalten und wurde zuletzt 2021 aktualisiert
  ([App Store](https://apps.apple.com/de/app/mensamax/id1521284373), 1,8 Sterne, Stand 12/2026).
- Lange Zeiträume lassen sich nur Tag für Tag anklicken.
- Es gibt keine automatische Bestellung. Die Dauerbestellung im Browser ist versteckt und gilt nur
  je Kind.

Der MensaMax-Teil der App homebase löst das bereits für eine Familie. LunchLoop macht diesen Teil
für andere Familien nutzbar, ohne Kalender, Abholung und Server.

## 2. Entscheidungen und Grenzen

Entscheidungen des Nutzers vom 08.12.2026:

| Thema | Festlegung |
|---|---|
| Betrieb | Jede Familie betreibt die App selbst. Kein zentraler Server, kein Hosting durch den Betreuer. |
| Installation | Installieren, MensaMax-Daten eingeben, dann läuft es. Keine Technikkenntnisse nötig. |
| Anbieter | Nur Mensahaus (`mensahaus.de`). Weitere Anbieter nur nach Absprache. |
| Verantwortung | Der Betreuer hilft bei Fragen, haftet aber nicht für Fehlbuchungen. |
| Oberfläche | Deutlich moderner als der Windows-Prototyp von homebase. |
| Änderungen bei Mensahaus | Die App erkennt sie und meldet sie. |
| Handy | Bedienbar im heimischen WLAN, zunächst ohne HTTPS. |
| Verhältnis zu homebase | Gemeinsamer Bestellkern (Entscheidung vom 20.12.2026): Er wird in LunchLoop gepflegt, homebase übernimmt ihn unverändert (Abschnitt 5). |
| Betrieb des Projekts | Nur nebenher; Wartung so gering wie möglich. |

Daraus folgen diese Grenzen:

- Die Kennwörter verlassen nie den PC der Familie.
- Die App bestellt nichts, was die Eltern nicht gewählt oder als Regel eingestellt haben. Die
  Automatik ist standardmäßig aus.
- Ein unklarer Stand wird nie als „nicht bestellt“ angezeigt.

## 3. Funktionsumfang

**Version 1** deckt die drei Probleme ab:

- **Einrichtung:** Assistent beim ersten Start. Kinder anlegen, je Kind Projekt, Einrichtung,
  Benutzer und Kennwort. Eine Testanmeldung zeigt sofort, ob die Daten stimmen.
- **Übersicht:** Wochenansicht für alle Kinder mit „bestellt“, „nicht bestellt“, „kein Angebot“
  oder „Stand unbekannt“, dazu Preis, Guthaben und Abrufzeit.
- **Bestellen und abbestellen:** Kinder, Zeitraum (wählbar 1, 2, 4, 8 oder 12 Wochen oder als
  eigener Zeitraum im Kalender) und Wochentage wählen, Vorschau mit Kind, Tagen und Summe, dann ausführen.
  Danach liest die App neu und bestätigt jeden Tag einzeln. Abruf und Automatik lesen bis zu
  zwölf Wochen nach der laufenden Woche; Tage, die MensaMax noch nicht zeigt, bleiben „Stand unbekannt“
  und nicht bestellbar, nie werden sie geraten oder bestellt. Tage, die MensaMax zeigt, die LunchLoop aber noch nicht gelesen hat,
  lassen sich direkt bestellen: Beim Bestätigen liest die App je Woche die Seite und bestellt gleich jeden gewählten Tag, den MensaMax
  offen anbietet (ein Durchgang, Entscheidung des Nutzers vom 21.12.2026: „Bestelle alles, was geht“). Das gilt im selben Auftrag auch
  für die schon bekannten Tage: Sie werden zum Preis bestellt, den MensaMax beim Klick zeigt, auch wenn er von der Vorschau abweicht.
  Eine neue Vorschau gibt es dann nicht; das Ergebnis nennt jede Abweichung und jeden unbekannten Preis erst danach.
- **Automatik:** Einmal pro Woche die Woche in X Wochen bestellen (1 bis 12), je Kind feste
  Wochentage, Preisgrenze je Essen, Ausnahmetage wie Urlaub. Standardmäßig aus.
  Über LunchLoop abbestellte Tage lässt sie aus, bis sie dort wieder bestellt sind (Entscheidung des Nutzers vom 30.12.2026).
  Mit dem eigenen Schalter „Verpasste Wochen nachholen“ (standardmäßig aus, Entscheidung des Nutzers vom 30.12.2026) bestellt
  LunchLoop nach einer Pause des PCs alle Zielwochen nach, für die noch kein Lauf stattfand, und meldet, was nicht mehr ging. Zeiten mit
  ausgeschalteter Automatik oder ausgeschaltetem Nachholen zählen nicht, auch nicht die angebrochene Woche des Einschaltens. homebase braucht das nicht, es läuft durchgehend auf dem Server.
- **Meldungen:** Windows-Benachrichtigung nach jeder Automatik, bei Fehlern, bei geänderter
  Mensahaus-Seite und bei niedrigem Guthaben.
- **Handy im WLAN:** Kopplung per QR-Code, dieselbe Oberfläche, als App-Symbol ablegbar.
- **Updates:** Prüfung beim Start, Installation nach einem Klick.

**Später, nur bei Bedarf:** Zugriff unterwegs (zum Beispiel Anleitung für Tailscale), Schließtage
(„Keine Ausgabe“) automatisch auslassen, weitere Anbieter oder Menüs nach Absprache, Mac-Version.

**Bewusst nicht enthalten:** Kalender, Abholung, Familienbildschirm, Server-Betrieb, mehrere
Haushalte in einer Installation.

## 4. Architektur

Ein kleiner Python-Dienst mit Weboberfläche. Die Oberfläche öffnet sich in einem Edge-Fenster ohne
Adressleiste. MensaMax wird über das installierte Microsoft Edge gesteuert, wie in homebase.

| Baustein | Lösung | Warum |
|---|---|---|
| Dienst | Python 3.12 mit Standardbibliothek (`http.server`), wie homebase | wenig Abhängigkeiten, Code aus homebase passt |
| Oberfläche | HTML, CSS, JavaScript nach dem Design von homebase, geöffnet per `msedge --app` | modern, hell und dunkel, fürs Handy geeignet |
| MensaMax-Zugriff | Playwright mit installiertem Edge (`channel=msedge`) | kein eigener Browser-Download, gleicher geprüfter Weg |
| Kennwörter | Windows-Anmeldespeicher (pywin32) | nie im Klartext auf der Platte oder in der Oberfläche |
| Daten | SQLite unter `%LOCALAPPDATA%\LunchLoop` | Bestellstand, Aktionsprotokoll, Einstellungen |
| Automatik | Windows-Aufgabenplanung (Montag ab 6:30 Uhr), Nachholen beim nächsten Start (bis Sonntag, mit eigenem Schalter auch frühere Wochen) | läuft auch ohne offenes Fenster |
| Handy | Dienst lauscht nur nach Kopplung im WLAN; QR-Code mit Einmal-Code, Sitzungs-Cookie, Geräte am PC widerrufbar | Kennwörter gehen nie ans Handy |
| Installer | Inno Setup, Installation nur für den eigenen Benutzer, mit eingebautem Python | Doppelklick, fertig |
| Updates | GitHub-Releases dieses Repos, Prüfung beim Start | schnell reagieren, wenn Mensahaus etwas ändert |

**Ablauf einer Bestellung:** Vorschau, nach Bestätigung je Kind und Tag „geplant“; dann je Kind
anmelden, vor jedem Klick „gesendet“ speichern, nach dem Klick neu lesen und „bestätigt“ oder
„unklar“ speichern.

**Bekannte Folgen:** Im WLAN läuft die Verbindung zum Handy ohne HTTPS. Kennwörter werden nicht
übertragen, das Sitzungs-Cookie schon. Die Windows-Firewall fragt beim ersten Koppeln einmal nach.

## 5. Übernahme aus homebase

Heute gibt es einen gemeinsamen Kern, der nur in LunchLoop geändert wird (siehe „Ein gemeinsamer Kern“ am Ende dieses Abschnitts). Die folgende
Tabelle zeigt die ursprüngliche Übernahme aus homebase in Etappe 2 (08.12.2026).

| Teil in homebase | In LunchLoop | Anpassung |
|---|---|---|
| `quellen/mensamax.py` (Anmelden, Wochen lesen, Klick je Tag, Prüfungen) | übernehmen | Abhängigkeiten zu `regeln`, `daten`, `geheim` durch kleine eigene Module ersetzen, Seitencheck ergänzen |
| `buchen.py` (Protokoll geplant, gesendet, bestätigt; offene Aufträge klären) | übernehmen | Speicher auf das neue SQLite-Schema |
| `automatik.py` (Wochenbestellung, Preisgrenze, feste Kennung je Woche) | übernehmen | feste Wochentage je Kind statt Wochenrhythmus und Kalender |
| `mensamax_sim.py` und Tests | übernehmen | Grundlage aller Tests |
| `geheim.py` | nur der Windows-Teil | – |
| Oberfläche (`static/`), `DESIGN.md` | Stil und Bausteine | eigene, kleinere Ansichten |
| `regeln.py`, `ansicht.py` | nur Fristen und Status | Rhythmus, Ausnahmen, Kalender, Abholung entfallen |
| Google, Familie, Zugänge, Fernzugang, Server-Betrieb | nicht übernehmen | – |

`mensahaus.de` und das Menü „Tagesessen Kita“ werden Einstellungen mit genau diesen
Standardwerten (`lunchloop/einstellungen.py`). Als Adresse erlaubt die Prüfung nur `mensahaus.de`; weitere Anbieter brauchen
eine Absprache (`AGENTS.md`). Das Menü ist frei einstellbar, falls Mensahaus die Zeile umbenennt.

**Stand Etappe 2 (08.12.2026, homebase `db3d6a5`):** Übernommen sind `quellen/mensamax.py`, `buchen.py`, `automatik.py` (Regeln),
`mensamax_sim.py`, der Windows-Teil von `geheim.py`, die Fristen und Status aus `regeln.py` und `ansicht.py`, der Abruf
(`abruf.py`) und ein eigenes, kleineres SQLite-Schema (`speicher.py`). Die Wochentage je Kind (`mo` bis `so`, Standard Montag bis
Freitag) ersetzen Wochenrhythmus und Kalender. Der Lauf der Automatik (Wiederholungen, Wartezeiten, Nachbereitung, in homebase
`server.py`) kommt mit der Oberfläche in Etappe 4.

**Ein gemeinsamer Kern (Stand 24.12.2026, Paket 6):** Geändert wird der Kern nur in LunchLoop. homebase übernimmt freigegebene Versionen (Tag
`kern-vX.Y.Z`) byte-gleich und prüft das in seiner CI. Der frühere Vergleich mit homebase `main` und die Weiterleitungen auf den alten Pfaden sind entfallen.

**Stand Paket 2 (gemeinsamer Bestellkern):** Die Kerndateien liegen in `lunchloop/bestellkern/` mit Version und Änderungsliste;
gemeinsame Tests in `tests/kern/`. Ungelesene Tage (seit Kern 1.1.0 in einem Durchgang: je Woche lesen und gleich bestellen, Preisabweichungen werden danach gemeldet) und die kombinierte Aktion (erst abbestellen, dann
bestellen) entscheidet der Dienst nach den Regeln in `bestellkern/ablauf.py`; die Oberfläche löst sie nur aus. Plan, Schnittstellen und
Abweichungen: [`docs/bestellkern-abgleich.md`](docs/bestellkern-abgleich.md), Abschnitte 5 und 5.7.

## 6. Sicherheit, Datenschutz, Haftung

- **Daten bleiben auf dem PC.** Netzverkehr nur zu Mensahaus und zur Update-Prüfung bei GitHub
  (nur Versionsnummer). Ein Fehlerbericht an den Betreuer ist ein freiwilliger Klick mit
  Fehlercode, ohne Namen und Kontodaten.
- **Kennwörter** nur im Windows-Anmeldespeicher, nie in Oberfläche, Logs oder auf dem Handy.
- **Löschfrist:** Gelesene Stände, Protokoll, Hinweise und abgeschlossene Aufträge werden nach einem Jahr gelöscht (wie homebase); offene Aufträge bleiben bis zur Klärung.
- **Farbe und Foto der Kinder** sind freiwillig, bleiben in der Datenbank auf dem PC und verschwinden mit dem Entfernen des Kindes oder des Fotos.
- **Doppelte oder falsche Buchungen** verhindert der Buchungsweg aus homebase (Vorschau, Prüfung
  vor jedem Klick, „gesendet“ vor dem Klick, offene Aufträge nur nachlesen).
- **Haftung:** kostenlos, MIT-Lizenz („ohne Gewähr“), Hinweis beim ersten Start: Bestellungen im
  eigenen Namen und auf eigenes Risiko, bitte in MensaMax gegenprüfen. Wer etwas verschenkt, haftet
  grundsätzlich nur für Vorsatz und grobe Fahrlässigkeit
  ([§ 521 BGB](https://www.gesetze-im-internet.de/bgb/__521.html)); Einschätzung, keine
  Rechtsberatung.
- **MensaMax-Regeln:** Auf Anmeldeseite und Datenschutzerklärung keine Nutzungsbedingungen und kein
  Verbot automatisierter Zugriffe, aber auch keine Erlaubnis
  ([Anmeldeseite](https://mensahaus.de/Login.aspx),
  [Datenschutzerklärung](https://mensamax.de/datenschutzerklaerung), Stand 12/2026). MensaMax
  könnte automatische Zugriffe sperren. Die Kita wird vor der Weitergabe informiert.
- **Last bei Mensahaus:** gering. Die Automatik startet je Installation zu einer zufälligen Minute
  zwischen 6:30 und 7:30 Uhr.
- **Code-Signatur:** zunächst keine; Windows warnt beim Installieren, die Anleitung erklärt
  „Weitere Informationen, trotzdem ausführen“.
- **Öffentliches Repo:** nur erfundene Beispieldaten, Tests nur gegen den Simulator.

## 7. Änderungen bei Mensahaus erkennen

**Seite geändert:** Vor jedem Lesen und Bestellen prüft ein Seitencheck Anmeldefelder und
angezeigten Benutzernamen, das Menü „Essen bestellen / stornieren“, die Wochenanzeige, Menüzellen,
die Markierung „= bereits bestellt“ und die Aktionen „Bestellen“ und „Stornieren“. Fehlt etwas,
klickt die App nichts mehr, pausiert die Automatik und meldet, was fehlt. Die Aktionen prüft LunchLoop wie homebase schon beim Lesen:
Bieten alle gelesenen Wochen eines Kindes mit änderbaren Menüzellen nach heute und die Wochen danach (bis zu zwölf voraus)
nirgends „Bestellen“ oder „Stornieren“ an, gilt die Seite als geändert. Fehlen die Knöpfe nur in einzelnen Wochen, lassen sich nur diese nicht ändern. Vergangene Tage, heute und ganz gesperrte
Wochen (nur gesperrte Zellen, z. B. noch nicht freigegeben) sagen darüber nichts. Eine Pause wegen fehlender
Aktionen endet, wenn irgendwo wieder „Bestellen“ oder „Stornieren“ angeboten wird.

**Rückfrage nach Fristende (aus homebase, 12/2026):** Storniert man nach Ablauf der Bestellfrist, fragt Mensahaus in einem Fenster der
Seite (kein Browserdialog): „Die Bestellfrist ist bereits abgelaufen, eine erneute Bestellung für diesen Tag ist nicht mehr möglich.
Wollen Sie diese Bestellung tatsächlich löschen?“ LunchLoop antwortet „Nein“ und meldet „Bestellfrist in MensaMax abgelaufen“. Beim
nächsten Abbestellen dieses Tages warnt die Vorschau und bietet „Trotzdem abbestellen“ an (ebenso, wenn die Bestellfrist in den
Einstellungen hinterlegt und vorbei ist). Erst danach antwortet LunchLoop „Ja“, nur beim Abbestellen, nur für die gewarnten Tage und
nur bei genau diesem Wortlaut. Jede andere Rückfrage im Fenster der Seite, ein nicht eindeutiges Fenster oder eine offen gebliebene
Rückfrage stoppt den ganzen Lauf wie eine unbekannte Bestätigungsfrage. Nach jedem Klick wartet LunchLoop bis zu 10 Sekunden auf den
neuen Stand oder die Rückfrage. Dabei zählt erst die neu geladene Seite: MensaMax färbt die Zelle beim Klick sofort selbst um (rot beim
Abbestellen), bevor der Server antwortet. LunchLoop markiert deshalb die Zelle vor dem Klick und wartet, wenn ein Neuladen beginnt,
bis die alte Seite ersetzt ist, ebenso nach „Ja“ oder „Nein“ in der Rückfrage (Seitencode gelesen am 16.12.2026).

**Bestellstand geändert:** Jeder Abruf wird mit dem letzten verglichen. Gemeldet wird, wenn ein
bestelltes Essen nicht mehr bestellt ist, eine Woche „Keine Ausgabe“ zeigt oder sich ein Preis
ändert.

**Weg zum Update:** App pausiert und meldet; Eltern melden sich oder der Betreuer bemerkt es über
homebase; Kern anpassen und gegen Simulator und eigenes Konto prüfen; neues Release; die App bietet
das Update beim nächsten Start an und prüft die Seite erneut.

## 8. Etappen

Jede Etappe ist ein eigener PR mit Tests gegen den Simulator. Insgesamt etwa M bis L.

1. **Repo einrichten (S):** Regeldateien, Lizenz, Prüfbefehl, CI. *Fertig, wenn* die QA in der CI
   grün ist.
2. **Kern herauslösen (M):** `mensamax.py`, `buchen.py`, `automatik.py`, Simulator und Tests
   übernehmen und entkoppeln, Anbieter und Menü als Einstellung, CI-Vergleich mit homebase.
   *Fertig, wenn* alle übernommenen Tests gegen den Simulator laufen. *Umgesetzt in PR (Etappe 2).*
3. **Seitencheck und Bestandsvergleich (S):** *Fertig, wenn* eine veränderte Simulator-Seite
   „pausiert“ ergibt und nie eine Buchung. *Umgesetzt in PR (Etappe 3).*
4. **Oberfläche am PC (M):** Einrichtung, Wochenübersicht, Bestellen und Abbestellen mit Vorschau,
   Automatik, Meldungen, `DESIGN.md`. *Fertig, wenn* Browsertests in Handy- und PC-Breite grün sind
   und der Betreuer mit dem eigenen Konto bestellt hat.
5. **Windows-Paket (M):** Installer, Edge-App-Fenster, Aufgabenplanung mit Nachholen,
   Benachrichtigungen, Update-Prüfung, Hinweis beim ersten Start. *Fertig, wenn* die App sich auf
   einem frischen Windows ohne Python installieren lässt und die Automatik läuft. *Umgesetzt in PR (Etappe 5); der Test auf einem echten PC steht aus.*
6. **Testgruppe (S):** 2 bis 3 Familien, Anleitung mit Bildern, Weg für Rückmeldungen. *Fertig,
   wenn* alle ohne Hilfe eingerichtet haben und eine Automatik-Woche fehlerfrei lief.
7. **Handy im WLAN (S bis M):** Kopplung per QR-Code, Geräteliste mit Widerruf, Firewall-Hinweis.
   *Fertig, wenn* Bestellen vom Handy klappt und ein entferntes Gerät keinen Zugriff mehr hat.

## 9. Offene Punkte

- Ergebnis des Tests der Mensahaus-Dauerbestellung.
- Gespräch mit der Kita vor der Weitergabe.
- Entschieden am 20.12.2026: homebase bezieht den Kern aus LunchLoop (Abschnitt 5).
