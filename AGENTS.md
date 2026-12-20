# AGENTS.md

Verbindlicher Einstiegspunkt für Coding-Agents (Claude Code, Codex und andere) im Repository
LunchLoop. LunchLoop ist eine kostenlose Windows-App, mit der Eltern das Kita-Essen bei Mensahaus
(MensaMax) für mehrere Kinder und lange Zeiträume bestellen, auf Wunsch automatisch einmal je Woche.
Jede Familie betreibt sie selbst auf dem eigenen PC. Der MensaMax-Kern stammt aus homebase, der
App des Home-Labs für den Familienalltag; beide sollen nicht weit auseinanderlaufen.

## Pflichtlektüre

Vor Analyse, Planung oder Änderung vollständig lesen:

1. [`GEMEINSAME_REGELN.md`](GEMEINSAME_REGELN.md): Regeln für alle Home-Lab-Repos (Git, Tests,
   Design, Review und Merge). Wortgleich mit dem Home-Lab-Repo.
2. [`DEVELOPMENT_GUIDELINES.md`](DEVELOPMENT_GUIDELINES.md): Ziele, Technik, Tests und Design
   dieser App.
3. [`AUFTRAG.md`](AUFTRAG.md): aktueller Auftrag und seine Grenzen.

Bei Arbeiten am Bestellweg, an der Automatik oder am MensaMax-Kern zusätzlich lesen

- [Gemeinsamer Bestellprozess von Homebase und LunchLoop](docs/gemeinsamer-bestellprozess.md) (Entscheidung vom 20.12.2026). Die Umstellung erfolgt in eigenen Arbeitspaketen.
- [Abgleich des Bestellprozesses und Plan der Pakete 2 bis 6](docs/bestellkern-abgleich.md) (Arbeitspaket 1): verbleibende Unterschiede mit Grund.

## Prüfbefehl

`bash scripts/qa.sh` – vor dem Abschluss jeder Änderung genau einmal ausführen. Die CI führt ihn
bei jedem PR aus.

## Repository-Landkarte

- `KONZEPT.md`: Ziel, Funktionsumfang, Architektur, Übernahme aus homebase, Etappen
- `lunchloop/`: MensaMax-Kern (Etappe 2): `mensamax.py` (Anmelden, Wochen lesen, Klick je Tag), `buchen.py` (Aktionsprotokoll),
  `automatik.py` (Regeln der Wochenbestellung), `mensamax_sim.py`, `geheim.py` (Windows-Anmeldespeicher), `regeln.py` und
  `ansicht.py` (nur Fristen und Status), `speicher.py` (SQLite), `einstellungen.py` (Anbieter und Menü), `konto.py`, `abruf.py`.
  Neu ab Etappe 3: `seitencheck.py` (Was fehlt auf einer geänderten Mensahaus-Seite? Pause der Automatik) und `bestandsvergleich.py`
  (Änderungen zwischen zwei Abrufen, Hinweise im Speicher).
  Jede aus homebase übernommene Datei hat einen Herkunftsvermerk (homebase-Commit) und nennt ihre Anpassungen im Kopf; `seitencheck.py` und
  `bestandsvergleich.py` tragen einen Gegenstück-Vermerk (homebase hat sie übernommen).
- `tests/`: Tests gegen Simulator und erfundene lokale Seiten (Browsertests mit Microsoft Edge)
- `docs/`: Anleitungen und Ablauf für Review und Merge (`docs/manual-pr-review.md`)
- `scripts/`: Prüfbefehl, `homebase_vergleich.py` (Vergleich der übernommenen Dateien mit homebase `main`)
- `.github/`: CI (`qa.yml`, `homebase-vergleich.yml`), PR-Vorlage
- `lunchloop/fenster.py`, `benachrichtigung.py`, `aufgabe.py`, `update.py` (Edge-App-Fenster, Windows-Benachrichtigung, Aufgabenplanung, Update-Hinweis), `installer/lunchloop.iss`, `scripts/windows_bauen.py`, `.github/workflows/windows-paket.yml` (Etappe 5)
- `lunchloop/dienst.py` (Abruf, Vorschau, Bestellen, Automatik-Lauf), `lunchloop/server.py` (lokale API auf 127.0.0.1 mit Token), `lunchloop/static/` (Oberfläche), `lunchloop/__main__.py` (Start: `python -m lunchloop`) und `DESIGN.md`: Etappe 4; Installer ab Etappe 5 (`KONZEPT.md`, Abschnitt 8)

## Harte Grenzen (gelten immer)

- **Öffentliches Repo:** Alles hier ist für jeden sichtbar. Keine Secrets, keine echten Namen von
  Kindern, keine echten MensaMax-Zugangsdaten, Projekt- oder Einrichtungskürzel, Buchungen,
  Guthaben oder Screenshots echter Konten in Repo, Tests, Issues, PRs und Logs. Nur erfundene
  Beispieldaten.
- **Kein Zugriff auf echte Konten:** Mensahaus und andere MensaMax-Instanzen nur bei ausdrücklichem
  Auftrag des Nutzers für den konkreten Schritt. Tests laufen ausschließlich gegen den Simulator.
  Ein Beispiel oder eine Frage ist kein Buchungsauftrag.
- **Kennwörter** liegen nur im Windows-Anmeldespeicher der Familie. Nie lesen, ausgeben, loggen,
  an die Oberfläche, ans Handy oder an einen Fehlerbericht geben.
- **Keine Daten an Dritte:** Die App spricht nur mit Mensahaus und für die Update-Prüfung mit
  GitHub. Ein Fehlerbericht an den Betreuer nur nach Zustimmung im Einzelfall und ohne Namen oder
  Kontodaten.
- **Nur Mensahaus:** Weitere Anbieter oder MensaMax-Instanzen nur nach Absprache mit dem Nutzer.
- **Kein Approve, kein Push auf `main`.** Merge nur nach ausdrücklicher Freigabe für genau diesen
  PR (`GEMEINSAME_REGELN.md`, Abschnitt 8).

## Review guidelines

Diese Hinweise gelten für automatische und manuelle Reviews (auch Codex-Reviews auf GitHub).
Antworten auf Deutsch. Priorität P0 (kritisch) bis P3 (gering).

- **P0/P1 – immer melden:**
  - Secrets, echte Zugangsdaten oder echte Familiendaten im Diff.
  - Kennwörter, die in Oberfläche, Logs, Handy-Antworten, Fehlerberichten oder Dateien außerhalb
    des Windows-Anmeldespeichers landen.
  - Zugriff auf echte Konten in Tests; Daten, die an andere Stellen als Mensahaus und die
    Update-Prüfung gehen.
  - Buchungen oder Abbestellungen, die doppelt ausgeführt werden, ein nicht gewähltes Kind oder
    einen nicht gewählten Tag betreffen oder einen Erfolg melden, den Mensahaus beim erneuten Lesen
    nicht zeigt.
  - Eine geänderte oder unbekannte Mensahaus-Seite, bei der trotzdem geklickt wird.
  - Ein Abruffehler oder veralteter Stand wird als „nicht bestellt“ angezeigt statt als „Stand
    unbekannt“.
  - Zugriff auf die Oberfläche aus dem WLAN ohne gekoppeltes Gerät.
- **P2 – melden:** fehlende Tests für geänderte Regeln (Fristen, Status, Automatik, Zeitzone
  Europe/Berlin), Verstöße gegen den Design-Mindeststandard, Widersprüche zwischen `KONZEPT.md`,
  Doku und Code, unbemerkte Abweichung des MensaMax-Kerns von homebase.
- **Nur für das Codex-Review auf GitHub (`@codex review`):** Es meldet nur P0 und P1. Die
  P2-Punkte dort deshalb als P1 melden und im Text mit „(P2)“ kennzeichnen. Alle anderen Reviews
  behalten die Einstufung oben.
- **P3 – nur wenn es Klarheit für Nicht-Profis deutlich verbessert.** Keine reinen Stilwünsche.
