# Aktueller Auftrag: Oberfläche und Steuerung der Automatik (Etappe 4)

**Auftrag vom 09.12.2026** (Nutzer: „Ja“ zu Etappe 4, über die Koordination): Oberfläche am PC mit Einrichtung, Wochenübersicht, Bestellen und
Abbestellen mit Vorschau, Automatik, Meldungen und `DESIGN.md` (`KONZEPT.md`, Abschnitt 8). Umsetzung in zwei PRs: **4a** Dienst (`lunchloop/dienst.py`:
Abruf, Vorschau, Bestellen, Automatik-Lauf, Klären offener Aufträge) und lokale API (`lunchloop/server.py`, nur `127.0.0.1`, Token-Cookie, Host- und
Herkunftsprüfung); **4b** die Oberfläche (`lunchloop/static/`, `DESIGN.md`, Browsertests in Handy- und PC-Breite). *Fertig, wenn* die Browsertests grün
sind und der Betreuer mit dem eigenen Konto bestellt hat (Letzteres macht der Nutzer selbst). Nur Simulator und erfundene Daten. Abschluss als Draft-PR.

Grenzen: Kein Installer, keine Aufgabenplanung, keine Windows-Benachrichtigung (Etappe 5), keine Handy-Kopplung (Etappe 7).

## Frühere Aufträge

- **Seitencheck und Bestandsvergleich (Etappe 3), 09.12.2026, erledigt (PR #3):** Seitenprüfung vor jedem Lesen und Bestellen, Pause der Automatik, Vergleich der Abrufe und Hinweise.

- **Kern herauslösen (Etappe 2), 08.12.2026, erledigt (PR #2):** `mensamax.py`, `buchen.py`, `automatik.py`, `mensamax_sim.py`,
  Windows-Teil von `geheim.py` und Tests aus homebase `main` (`db3d6a5`) übernommen und entkoppelt; Mensahaus und „Tagesessen Kita“
  als Einstellung; Herkunftsvermerk je Datei und CI-Vergleich mit homebase. Cross-Review (Codex, 6 Runden) und vollständiges Review: alle Findings behoben.
- **Repo einrichten (Etappe 1), 08.12.2026, erledigt (PR #1):** Regeldateien aus dem Home-Lab-Repo (`vorlagen/app-repo/`), eigene
  `AGENTS.md`, `DEVELOPMENT_GUIDELINES.md` und `CLAUDE.md`, `KONZEPT.md`, `README.md`, MIT-Lizenz, Prüfbefehl `scripts/qa.sh`
  und CI.
