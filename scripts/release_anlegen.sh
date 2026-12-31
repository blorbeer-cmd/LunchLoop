#!/usr/bin/env bash
# Veröffentlicht den gebauten Installer als Release vX.Y.Z (Ablauf .github/workflows/windows-paket.yml). Aufruf im Checkout des gebauten
# Commits: release_anlegen.sh <Version> <Installer>. Der Tag muss auf genau diesen Commit zeigen: Fehlt er, wird er hier angelegt; liegt
# er auf einem anderen Commit, bricht das Skript ab. Vorhandene Tags und Releases bleiben immer unverändert.
set -euo pipefail

version="${1:-}"
installer="${2:-}"
if ! [[ "$version" =~ ^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}$ ]]; then echo "FEHLER: Ungültige Version (erwartet: 0.1.0)." >&2; exit 1; fi
if [[ ! -f "$installer" ]]; then echo "FEHLER: Datei fehlt: $installer" >&2; exit 1; fi
hinweise="$(mktemp)"
trap 'rm -f "$hinweise"' EXIT
bash "$(dirname "${BASH_SOURCE[0]}")/release_text.sh" "$version" > "$hinweise"
tag="v$version"
commit="$(git rev-parse HEAD)"

tag_commit() { git ls-remote origin "refs/tags/$tag" "refs/tags/$tag^{}" | tail -n 1 | cut -f 1; }

# Neuestes Release ist nur, was keine höhere Version über sich hat: Die Update-Prüfung der App fragt allein nach diesem Release. Vor dem
# Tag abfragen, damit ein Fehler hier nichts hinterlässt.
veroeffentlicht="$(gh release list --limit 1000 --exclude-drafts --exclude-pre-releases --json tagName --jq '.[].tagName')"
hoechste="$(printf '%s\n' "$veroeffentlicht" "$tag" | tr -d '\r' | { grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' || true; } | sort -V | tail -n 1)"
neuestes=false
if [[ "$hoechste" == "$tag" ]]; then neuestes=true; fi

if [[ -z "$(tag_commit)" ]]; then
  # Das Anlegen über die API schlägt fehl, wenn es den Tag inzwischen gibt; er wird nie verschoben
  gh api --silent -X POST "repos/{owner}/{repo}/git/refs" -f "ref=refs/tags/$tag" -f "sha=$commit"
fi
vorhanden="$(tag_commit)"
if [[ "$vorhanden" != "$commit" ]]; then
  echo "FEHLER: $tag zeigt auf ${vorhanden:0:7}, gebaut wurde ${commit:0:7}. Es wird nichts veröffentlicht." >&2
  exit 1
fi
gh release create "$tag" "$installer" --verify-tag --title "LunchLoop $version" --notes-file "$hinweise" "--latest=$neuestes"
echo "$tag veröffentlicht (${commit:0:7}, neuestes Release: $neuestes)."
