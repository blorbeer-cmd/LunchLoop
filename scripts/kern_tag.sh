#!/usr/bin/env bash
# Setzt den Tag kern-vX.Y.Z für den freigegebenen Stand des Bestellkerns (Ablauf .github/workflows/kern-tag.yml).
# Markiert wird der Commit auf main, der lunchloop/bestellkern/VERSION zuletzt geändert hat, also der Merge dieser Version. Ein vorhandener
# Tag wird nie verschoben oder gelöscht. Aufruf im Checkout von main mit vollständiger Historie; „--nur-zeigen“ setzt nichts.
set -euo pipefail

datei="lunchloop/bestellkern/VERSION"
version="$(tr -d '[:space:]' < "$datei")"
if ! [[ "$version" =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]]; then
  echo "FEHLER: $datei enthält keine Version der Form X.Y.Z." >&2
  exit 1
fi
if [[ "$(git rev-parse --is-shallow-repository)" == "true" ]]; then
  echo "FEHLER: Die Historie ist unvollständig, der Commit der Version lässt sich nicht bestimmen." >&2
  exit 1
fi
tag="kern-v$version"
commit="$(git log -1 --first-parent --format=%H -- "$datei")"

vorhanden="$(git ls-remote origin "refs/tags/$tag" "refs/tags/$tag^{}" | tail -n 1 | cut -f 1)"
if [[ -n "$vorhanden" ]]; then
  if [[ "$vorhanden" != "$commit" ]]; then
    echo "FEHLER: $tag zeigt auf ${vorhanden:0:7}, die Version kam aber mit ${commit:0:7}. Der Tag bleibt unverändert; bitte VERSION erhöhen." >&2
    exit 1
  fi
  echo "$tag ist schon gesetzt (${commit:0:7})."
  exit 0
fi
if [[ "${1:-}" == "--nur-zeigen" ]]; then
  echo "Würde $tag auf ${commit:0:7} setzen."
  exit 0
fi
git push --quiet origin "$commit:refs/tags/$tag"
echo "$tag gesetzt auf ${commit:0:7}."
