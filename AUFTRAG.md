# Aktueller Auftrag: MensaMax-Kern aus homebase herauslösen (Etappe 2)

**Auftrag vom 08.12.2026** (Nutzer: „Ja“ auf den Vorschlag, Etappe 2 in einem eigenen Arbeitsstrang umzusetzen): Aus homebase
`main` (Stand `db3d6a5ace599602f6f680738840e3ea269cd370`) werden `quellen/mensamax.py`, `buchen.py`, `automatik.py`,
`mensamax_sim.py`, der Windows-Teil von `geheim.py` und die zugehörigen Tests übernommen und von homebase entkoppelt
(`regeln` und `ansicht` nur mit Fristen und Status). Mensahaus (`mensahaus.de`) und das Menü „Tagesessen Kita“ sind Einstellungen
mit diesen Standardwerten, nicht fest im Code. Jede übernommene Datei trägt einen Herkunftsvermerk mit dem homebase-Commit; eine
CI-Prüfung vergleicht sie mit homebase `main` und meldet Abweichungen. Nur Simulator und erfundene Daten, keine echten Konten
oder Zugangsdaten. Fertig, wenn alle übernommenen Tests gegen den Simulator laufen (`KONZEPT.md`, Abschnitt 8). Abschluss als
Draft-PR.

Grenzen: Keine Oberfläche, kein Installer, keine Aufgabenplanung (Etappen 4 und 5). Die Steuerung des Automatik-Laufs (in
homebase `server.py`: Wiederholungen, Wartezeiten, Nachbereitung) ist Teil der Oberfläche und folgt mit Etappe 4; hier steht nur
die Regel-Seite (`automatik.py`).

Entscheidungen des Nutzers vom 08.12.2026 gelten weiter: jede Familie betreibt selbst, einfache Installation, nur Mensahaus,
Betreuer unterstützt, haftet aber nicht für Fehlbuchungen, Oberfläche modern, Änderungen bei Mensahaus erkennen und melden,
Handy im WLAN ohne HTTPS zunächst in Ordnung, homebase und LunchLoop nicht weit auseinanderlaufen lassen, Betrieb nur nebenher.

## Frühere Aufträge

- **Repo einrichten (Etappe 1), 08.12.2026, erledigt (PR #1):** Regeldateien aus dem Home-Lab-Repo (`vorlagen/app-repo/`), eigene
  `AGENTS.md`, `DEVELOPMENT_GUIDELINES.md` und `CLAUDE.md`, `KONZEPT.md`, `README.md`, MIT-Lizenz, Prüfbefehl `scripts/qa.sh`
  und CI.
