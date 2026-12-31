# Changelog

Was sich je Version ändert, neueste oben: zuerst, was die Familien merken, unter „Technisch“ der Rest. Die App zeigt alles unter Einstellungen → Changelog
(`lunchloop/changelog.py`), die Release-Seite nur das Spürbare der jeweiligen Version (`scripts/release_text.sh`).

## Nächste Version

## 0.1.1 (31.12.2026)

- Unter Einstellungen → Changelog steht, was sich mit jeder Version geändert hat. Auf Wunsch auch die technischen Änderungen.
- Die Hinweise auf der Download-Seite und beim ersten Start sind kürzer.
- Der Hinweis auf eine neue Version führt jetzt mit „Changelog und Download“ zur Download-Seite.
- „Erneut laden“ unter Einstellungen → Fristen springt nicht mehr zurück, wenn du inzwischen einen anderen Reiter geöffnet hast.

### Technisch

- Das Changelog liegt dem Windows-Paket bei, die Release-Seite entsteht daraus (`scripts/release_text.sh`).
- Veröffentlichen bricht ab, wenn der Abschnitt zur Version fehlt oder unter „Nächste Version“ noch Einträge stehen.
- Ein Browsertest zu „Meldungen“ wartet jetzt, bis der Start der App fertig ist, statt gelegentlich zu scheitern.

## 0.1.0 (30.12.2026)

- Erste veröffentlichte Version: Essen für mehrere Kinder und bis zu zwölf Wochen bestellen und abbestellen, auf Wunsch automatisch einmal je Woche.

### Technisch

- Gemeinsamer Bestellkern mit homebase in Version 1.24.0.
- Installer und Release entstehen per Knopfdruck auf GitHub, gebunden an den geprüften Stand.
