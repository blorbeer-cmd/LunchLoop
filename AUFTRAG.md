# Aktueller Auftrag: Seitencheck und Bestandsvergleich (Etappe 3)

**Auftrag vom 09.12.2026** (Nutzer bestätigte den Merge von Etappe 2 mit „Ja“ und „Ist gemerged“; die Koordination beauftragte darauf
Etappe 3): Mensahaus-Änderungen erkennen und melden (`KONZEPT.md`, Abschnitt 7). **Seitencheck:** Vor jedem Lesen und Bestellen prüft
LunchLoop Anmeldefelder, Menüpunkt „Essen bestellen / stornieren“, Wochenanzeige, Menüzeile, Markierung „= bereits bestellt“ und vor dem
Bestellen die Aktionen „Bestellen“ und „Stornieren“. Fehlt etwas, wird nie geklickt, die Meldung nennt alles Fehlende, und die Automatik pausiert,
bis eine Seite wieder lesbar ist. **Bestandsvergleich:** Jeder Abruf wird mit dem letzten verglichen; gemeldet wird bestelltes Essen,
das nicht mehr bestellt ist (ohne eigene Abbestellung), eine ganze Woche „Keine Ausgabe“ und eine Preisänderung. Nur Simulator und
erfundene Daten, keine echten Konten. *Fertig, wenn* eine veränderte Simulator-Seite „pausiert“ ergibt und nie eine Buchung
(`KONZEPT.md`, Abschnitt 8). Abschluss als Draft-PR.

Grenzen: Keine Oberfläche und keine Windows-Benachrichtigung (Etappen 4 und 5); hier entstehen Prüfung, Speicherung (`seitencheck_*`,
`hinweise` im Speicher) und die Pause-Regel der Automatik (`automatik.pause_grund`). Der Lauf der Automatik folgt mit Etappe 4.

Entscheidungen des Nutzers vom 08.12.2026 gelten weiter: jede Familie betreibt selbst, einfache Installation, nur Mensahaus,
Betreuer unterstützt, haftet aber nicht für Fehlbuchungen, Oberfläche modern, Änderungen bei Mensahaus erkennen und melden,
Handy im WLAN ohne HTTPS zunächst in Ordnung, homebase und LunchLoop nicht weit auseinanderlaufen lassen, Betrieb nur nebenher.

## Frühere Aufträge

- **Kern herauslösen (Etappe 2), 08.12.2026, erledigt (PR #2):** `mensamax.py`, `buchen.py`, `automatik.py`, `mensamax_sim.py`,
  Windows-Teil von `geheim.py` und Tests aus homebase `main` (`db3d6a5`) übernommen und entkoppelt; Mensahaus und „Tagesessen Kita“
  als Einstellung; Herkunftsvermerk je Datei und CI-Vergleich mit homebase. Cross-Review (Codex, 6 Runden) und vollständiges Review: alle Findings behoben.
- **Repo einrichten (Etappe 1), 08.12.2026, erledigt (PR #1):** Regeldateien aus dem Home-Lab-Repo (`vorlagen/app-repo/`), eigene
  `AGENTS.md`, `DEVELOPMENT_GUIDELINES.md` und `CLAUDE.md`, `KONZEPT.md`, `README.md`, MIT-Lizenz, Prüfbefehl `scripts/qa.sh`
  und CI.
