# Änderungen am Bestellkern

Jede Änderung im Ordner `lunchloop/bestellkern/` erhöht `VERSION` und steht hier. Freigegeben wird ein Stand mit dem Git-Tag
`kern-vX.Y.Z` in LunchLoop; homebase übernimmt nur freigegebene Stände ([Plan](../../docs/bestellkern-abgleich.md), Abschnitt 5.3).

## 1.0.0

Paket 2: Kern aus den bisherigen LunchLoop-Modulen gebündelt, ohne Änderung im Verhalten.

- Module: `mensamax`, `seitencheck`, `bestandsvergleich`, `abruf`, `buchungen` (bisher `buchen`), `vorschau` (bisher `ansicht`),
  `automatik`, `regeln`, `konto`, `sim` (bisher `mensamax_sim`), neu `ablauf` (Prüfung bestätigter Bestellungen, bisher in
  `lunchloop/dienst.py`).
- Schnittstellen zur App: `app.py` (Texte), `anbieter.py` (Mensahaus und Menüs), `schnittstellen.py` (Speicher, Anmeldespeicher,
  `GeheimFehler`).
- Plan-Haken `vorschau.bestell_vorschau(einordnen=…)` für den Familienplan von homebase; ohne Haken gelten die Wochentage des Kindes.
- Markierungen auf der MensaMax-Seite heißen `data-bestellkern-…` statt `data-lunchloop-…`.
- Bestellablauf (Schritt 2 von Paket 2, bisher in `lunchloop/static/app.js`): `ablauf.lesen_eingabe`, `lesen_wochen` und
  `nach_dem_lesen` (ungelesene Tage erst lesen, dann nur bestellen, wenn die bestätigten Tage unverändert sind und nur gelesene
  Tage hinzukommen) sowie `beides_weiter` (kombinierte Aktion: bestellen nur, wenn MensaMax jede Abbestellung bestätigt hat).
- Texte für den Abbruch eines laufenden Auftrags auf Wunsch: `ablauf.ABGEBROCHEN_GRUND` (Grund je nicht gesendetem Tag),
  `ABGEBROCHEN_NICHTS` und `BEIDES_ABGEBROCHEN`.
