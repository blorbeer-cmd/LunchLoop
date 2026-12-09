# LunchLoop

Kita-Essen bei Mensahaus (MensaMax) einfacher bestellen: für mehrere Kinder auf einmal, für viele
Wochen im Voraus und auf Wunsch automatisch einmal pro Woche.

> **Stand:** in Entwicklung, noch nicht nutzbar. Der MensaMax-Kern (Lesen, Bestellen, Abbestellen,
> Regeln der Automatik) ist aus homebase übernommen und getestet, aber es gibt noch keine Oberfläche
> und keinen Installer. Was geplant ist, steht in [`KONZEPT.md`](KONZEPT.md).

## So soll es funktionieren

1. LunchLoop auf dem eigenen Windows-PC installieren.
2. Je Kind die MensaMax-Zugangsdaten eingeben (Projekt, Einrichtung, Benutzer, Kennwort).
3. Kinder und Tage wählen, Vorschau prüfen, bestellen. LunchLoop liest danach bei Mensahaus nach
   und zeigt je Kind und Tag, ob die Bestellung angekommen ist.

Die Kennwörter bleiben im Windows-Anmeldespeicher des eigenen PCs. LunchLoop sendet nichts an
Dritte.

## Wichtig

- LunchLoop ist ein privates, kostenloses Projekt und **kein Angebot der MensaMax GmbH** oder des
  Mensahaus. Es nutzt die normale Weboberfläche von Mensahaus mit den eigenen Zugangsdaten.
- Bestellungen erfolgen im eigenen Namen und auf eigenes Risiko. Bitte das Ergebnis in MensaMax
  gegenprüfen. Ohne Gewähr, siehe [Lizenz](LICENSE).
- Unterstützt wird nur Mensahaus (`mensahaus.de`).

## Mitarbeit

Regeln für Entwicklung, Tests und Review: [`AGENTS.md`](AGENTS.md),
[`GEMEINSAME_REGELN.md`](GEMEINSAME_REGELN.md),
[`DEVELOPMENT_GUIDELINES.md`](DEVELOPMENT_GUIDELINES.md). Prüfbefehl: `bash scripts/qa.sh`.
