#!/bin/sh
# Tägliches Datenbank-Backup (pg_dump, Custom-Format) mit Aufbewahrungsfrist.
# Uhrzeit und Frist kommen aus llm_settings (in der App einstellbar); /backups/.request löst sofort ein Backup aus.
# Status für die App: /backups/last.json. Läuft im Container „backup“ (Image wie db, enthält pg_dump/psql).
set -u
umask 077
export PGPASSWORD="$POSTGRES_PASSWORD"
DB="-h db -U parallax -d parallax"
last_day=""
while true; do
  cfg=$(psql $DB -tAc "select backup_hour || ' ' || backup_keep_days from llm_settings where id = 1" 2>/dev/null)
  hour=$(echo "$cfg" | cut -d' ' -f1); keep=$(echo "$cfg" | cut -d' ' -f2)
  case "$hour" in ''|*[!0-9]*) hour=3 ;; esac
  case "$keep" in ''|*[!0-9]*) keep=14 ;; esac
  now_h=$(date +%-H); today=$(date +%F)
  if [ -f /backups/.request ] || { [ "$now_h" -eq "$hour" ] && [ "$last_day" != "$today" ]; }; then
    rm -f /backups/.request
    f="/backups/parallax_$(date +%F_%H%M).dump"
    start=$(date +%s)
    if pg_dump $DB -Fc -f "$f.tmp" 2>/backups/last.err && mv "$f.tmp" "$f"; then
      size=$(stat -c %s "$f"); status=ok; err=""
    else
      rm -f "$f.tmp"; size=0; status=error; err=$(head -c 300 /backups/last.err | tr '"\n' "' ")
    fi
    find /backups -name 'parallax_*.dump' -mtime +"$keep" -delete
    printf '{"at":"%s","file":"%s","bytes":%s,"status":"%s","seconds":%s,"error":"%s"}\n' \
      "$(date -Iseconds)" "$(basename "$f")" "$size" "$status" "$(( $(date +%s) - start ))" "$err" > /backups/last.json
    last_day=$today
  fi
  sleep 60
done
