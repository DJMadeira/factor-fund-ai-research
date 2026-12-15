#!/usr/bin/env bash
# Claude-Abo auf dem Server anmelden: Token erzeugen und (unsichtbar) in die .env eintragen.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
export PATH="$HOME/.local/bin:$PATH"
claude setup-token
echo
echo "Den angezeigten Token (beginnt mit sk-ant-oat) kopieren, hier einfügen und Enter drücken."
read -rsp "Token (bleibt unsichtbar): " TOKEN
# Umgebrochene Zeilen beim Einfuegen mitnehmen
while IFS= read -rs -t 1 MORE; do TOKEN="$TOKEN$MORE"; done
TOKEN="$TOKEN${MORE:-}"
echo
TOKEN="$(printf '%s' "$TOKEN" | tr -d '[:space:]')"
if [ "${#TOKEN}" -lt 80 ]; then echo "Der Token ist zu kurz (${#TOKEN} Zeichen), nichts gespeichert. Bitte noch einmal starten." >&2; exit 1; fi
case "$TOKEN" in
  sk-ant-oat*) ;;
  *) echo "Das sieht nicht nach einem Token aus, nichts gespeichert. Bitte noch einmal starten." >&2; exit 1 ;;
esac
umask 077
tmp="$(mktemp .env.XXXXXX)"
grep -v '^CLAUDE_CODE_OAUTH_TOKEN=' .env > "$tmp" || true
printf '\nCLAUDE_CODE_OAUTH_TOKEN=%s\n' "$TOKEN" >> "$tmp"
mv "$tmp" .env
echo "Gespeichert. Test:"
.venv/bin/python -m hedgefund check
