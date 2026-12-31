#!/usr/bin/env bash
# Gibt den Text der Release-Seite aus: docs/release-text.md, darin statt der Zeile {{NEU}} der Abschnitt der Version aus CHANGELOG.md
# ohne den Teil „### Technisch“ (den zeigen App und CHANGELOG.md); gibt es nur den, steht dort ein kurzer Hinweis.
# Bricht ab, wenn der Abschnitt fehlt oder leer ist oder unter „Nächste Version“ noch Einträge stehen. Aufruf: release_text.sh <Version>
set -euo pipefail

version="${1:-}"
if ! [[ "$version" =~ ^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}$ ]]; then echo "FEHLER: Ungültige Version (erwartet: 0.1.0)." >&2; exit 1; fi

# Einträge zwischen der Überschrift, die mit $1 beginnt, und der nächsten; ohne Leerzeilen am Anfang und Ende
abschnitt() {
  tr -d '\r' < CHANGELOG.md | awk -v kopf="$1" '
    /^## / { drin = (index($0 " ", kopf) == 1); next }
    drin && (NF || text) { text = text $0 "\n" }
    END { sub(/\n+$/, "", text); print text }'
}

offen="$(abschnitt "## Nächste Version " | sed '/^### /d')"  # liest alles: „grep -q“ bräche bei viel Text die Pipe ab und meldete „nichts offen“
if [[ "$offen" =~ [^[:space:]] ]]; then
  echo "FEHLER: In CHANGELOG.md stehen noch Einträge unter „Nächste Version“. Bitte in den Abschnitt $version übernehmen." >&2
  exit 1
fi
alles="$(abschnitt "## $version " | sed '/^### /d')"
if ! [[ "$alles" =~ [^[:space:]] ]]; then echo "FEHLER: CHANGELOG.md hat keine Einträge für $version." >&2; exit 1; fi
neu="$(abschnitt "## $version " | sed '/^### /,$d')"
if ! [[ "$neu" =~ [^[:space:]] ]]; then neu="- Verbesserungen im Hintergrund, an der Bedienung ändert sich nichts."; fi  # Version nur mit technischen Änderungen
vorlage="$(tr -d '\r' < docs/release-text.md)"
if [[ "$vorlage" != *"{{NEU}}"* ]]; then echo "FEHLER: In docs/release-text.md fehlt {{NEU}}." >&2; exit 1; fi
printf '%s\n' "${vorlage%%"{{NEU}}"*}$neu${vorlage#*"{{NEU}}"}"
