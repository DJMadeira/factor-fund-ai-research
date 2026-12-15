#!/usr/bin/env bash
# Täglicher Lauf des Faktorfonds auf Linux / Raspberry Pi (wird per cron gestartet).
# Ausgabe landet in data/logs/JJJJ-MM-TT.log
cd "$(dirname "$(readlink -f "$0")")" || exit 1
export PATH="$HOME/.local/bin:$PATH"
export PYTHONIOENCODING=utf-8

mkdir -p data/logs

# Nie zwei Läufe gleichzeitig (sonst doppelte Orders)
exec 9>data/.run.lock
flock -n 9 || { echo "Lauf läuft bereits – abgebrochen"; exit 0; }

LOG="data/logs/$(date +%F).log"
echo "===== Start $(date '+%F %T') =====" >> "$LOG"
timeout 3600 .venv/bin/python -m hedgefund run >> "$LOG" 2>&1
RC=$?
echo "===== Ende $(date '+%F %T'), Exit-Code $RC =====" >> "$LOG"

# Absturz aufs Handy melden - bewusst ohne Python, falls genau das kaputt ist.
if [ "$RC" -ne 0 ]; then
  TOPIC="$(sed -n 's/^NTFY_TOPIC=//p' .env | tail -n 1 | tr -d '[:space:]')"
  SERVER="$(sed -n 's/^NTFY_SERVER=//p' .env | tail -n 1 | tr -d '[:space:]')"
  if [ -n "$TOPIC" ]; then
    curl -fsS -m 20 -o /dev/null -H "Title: Fonds-Lauf fehlgeschlagen" -H "Priority: high" -H "Tags: rotating_light" \
      -d "Exit-Code $RC. Heute wurde evtl. nicht gehandelt. Details stehen im Protokoll auf dem Server." \
      "${SERVER:-https://ntfy.sh}/$TOPIC" 2>/dev/null || echo "[Hinweis] Handy-Nachricht nicht gesendet" >> "$LOG"
  fi
fi
exit "$RC"
