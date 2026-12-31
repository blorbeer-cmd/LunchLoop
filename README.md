# LunchLoop

Kita-Essen bei Mensahaus (MensaMax) einfacher bestellen: für mehrere Kinder auf einmal, für viele
Wochen im Voraus und auf Wunsch automatisch einmal pro Woche.

> **Stand:** Version 0.1.1. Was sich je Version ändert, steht in den [Änderungen](CHANGELOG.md).
> Was geplant ist, steht in [`KONZEPT.md`](KONZEPT.md).

[Gemeinsamer Bestellprozess von Homebase und LunchLoop](docs/gemeinsamer-bestellprozess.md) · Zielbild und geplante Umsetzung in sechs Schritten.

## So funktioniert es

1. LunchLoop auf dem eigenen Windows-PC installieren.
2. Unter **Einstellungen → Kinder** je Kind die MensaMax-Zugangsdaten eingeben (Projekt, Einrichtung, Benutzer, Kennwort).
3. Unter **Einstellungen → Fristen** bei Bedarf die Bestell- und Abbestellfristen der Einrichtung eintragen.
4. Kinder und Tage wählen, Vorschau prüfen, bestellen. LunchLoop liest danach bei Mensahaus nach
   und zeigt je Kind und Tag, ob die Bestellung angekommen ist.

**Neu bei „Bestellen und abbestellen“** – Das Menü zeigt die Änderung des Guthabens insgesamt und
je Kind. Ein Plus bedeutet mehr Guthaben, ein Minus weniger. Die Vorschau zeigt auch den geschätzten
Rest je Kind. Erst wenn MensaMax alle Abbestellungen bestätigt hat, sendet LunchLoop die neuen
Bestellungen. Frei werdendes Guthaben zählt nur für dasselbe Kind.

Reicht das zuletzt abgerufene Guthaben nicht für die Auswahl, warnt die Bestellvorschau je Kind
und schätzt, bis zu welchem ausgewählten Tag es reicht. Der tatsächliche Kontostand kann sich
inzwischen geändert haben; MensaMax entscheidet bei jeder einzelnen Bestellung.

Die Kennwörter bleiben im Windows-Anmeldespeicher des eigenen PCs. LunchLoop sendet nichts an
Dritte.

## Installation (Windows 10/11)

`LunchLoop-Setup.exe` aus den [Releases](https://github.com/blorbeer-cmd/LunchLoop/releases) laden und starten. Die Installation braucht
keine Administratorrechte und kein vorhandenes Python; Microsoft Edge ist unter Windows schon da. Der Installer ist nicht signiert:
Windows kann beim ersten Start mit „Weitere Informationen → Trotzdem ausführen“ vor einem unbekannten Herausgeber warnen.
Die Aufgabenplanung startet LunchLoop montags um 6:30 Uhr und bei der Anmeldung ohne Fenster; bestellt wird nur, wenn die Automatik in
LunchLoop eingeschaltet ist. War der PC eine ganze Woche aus, bestellt LunchLoop diese Woche nur nach, wenn dort auch „Verpasste Wochen nachholen“ eingeschaltet ist. Für ein Update den neuen Installer einfach über die vorhandene Installation starten; er beendet ein laufendes
LunchLoop vorher selbst, Daten und Kennwörter bleiben erhalten. Das Schließen des Fensters beendet LunchLoop nicht; ganz beenden lässt es
sich mit „Beenden“ (unten in der Seitenleiste, in einem schmalen Fenster oben rechts). Deinstallieren lässt sich LunchLoop über „Apps“ in den Windows-Einstellungen; Daten und Kennwörter bleiben dabei erhalten.

## Wichtig

- LunchLoop ist ein privates, kostenloses Projekt und **kein Angebot der MensaMax GmbH** oder des
  Mensahaus. Es nutzt die normale Weboberfläche von Mensahaus mit den eigenen Zugangsdaten.
- Bestellungen erfolgen im eigenen Namen und auf eigenes Risiko. Bitte das Ergebnis in MensaMax
  gegenprüfen. Ohne Gewähr, siehe [Lizenz](LICENSE).
- Unterstützt wird nur Mensahaus (`mensahaus.de`).

## Version veröffentlichen

In `CHANGELOG.md` die Einträge unter „Nächste Version“ in einen Abschnitt `## X.Y.Z (TT.MM.JJJJ)` übernehmen und mergen. Daraus und aus `docs/release-text.md` entsteht der Text der Release-Seite. Der Merge ist noch keine Freigabe: Veröffentlicht wird erst, wenn der Betreuer genau diese Version ausdrücklich freigegeben hat.
Nach dem Start fragt der Ablauf nicht noch einmal nach, und das Release ist sofort öffentlich. Nach der Freigabe auf GitHub **Actions → Windows-Paket → Run workflow** öffnen, `main` wählen
und die Version eintragen, zum Beispiel `0.1.0`. Der Ablauf baut und prüft den Installer und legt erst dann Tag und Release an. Ohne Version entsteht nur ein Test-Installer.

## Mitarbeit

Regeln für Entwicklung, Tests und Review: [`AGENTS.md`](AGENTS.md),
[`GEMEINSAME_REGELN.md`](GEMEINSAME_REGELN.md),
[`DEVELOPMENT_GUIDELINES.md`](DEVELOPMENT_GUIDELINES.md). Prüfbefehl: `bash scripts/qa.sh`.
