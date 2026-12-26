#!/usr/bin/env bash
# 每日事件全集：导出前 24 小时全部事件 → Markdown → 上传 Google Drive（rclone，drive.file）。
# 生产由 systemd timer infofetcher-daily-events.timer 触发：每天 UTC 23:40（北京时间 07:40，早于 Gemini 08:00 的定时总结），日志 /var/log/infofetcher-daily-events.log。
# 依赖：docker 里的 infofetcher-postgres-1、python3、rclone 远端 $REMOTE（默认 ifx-drive:）。
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REMOTE="${REMOTE:-ifx-drive:}"
FOLDER="${FOLDER:-Infofetcher 每日事件}"
SUMMARY_FOLDER="${SUMMARY_FOLDER:-Infofetcher 每日总结}"
RCLONE_CONFIG="${RCLONE_CONFIG:-/root/.config/rclone/rclone.conf}"
OUT_DIR="${OUT_DIR:-/var/lib/infofetcher-daily-events}"
KEEP_DAYS="${KEEP_DAYS:-14}"
DAY="$(TZ=Asia/Shanghai date +%F)"
mkdir -p "$OUT_DIR"
JSONL="$OUT_DIR/events-$DAY.jsonl"
MD="$OUT_DIR/infofetcher-events-$DAY.md"

docker exec -i infofetcher-postgres-1 psql -U infofetcher -d infofetcher -X -v ON_ERROR_STOP=1 \
  < "$HERE/export_events.sql" > "$JSONL.tmp"
mv "$JSONL.tmp" "$JSONL"
COUNT="$(python3 -I "$HERE/render_events.py" "$JSONL" "$MD")"
rclone --config "$RCLONE_CONFIG" copyto "$MD" "$REMOTE$FOLDER/$(basename "$MD")"
rclone --config "$RCLONE_CONFIG" lsl "$REMOTE$FOLDER/$(basename "$MD")" >/dev/null

# 预建当日总结占位 Google 文档（仅当尚不存在时），供 Gemini 覆盖写入，使 drive.file 远端可直接读取
if ! rclone --config "$RCLONE_CONFIG" lsf "$REMOTE$SUMMARY_FOLDER" 2>/dev/null | grep -q "^infofetcher-summary-$DAY\."; then
  PLACEHOLDER="$(mktemp --suffix=.html)"
  printf "<html><body><p>PENDING_GEMINI_SUMMARY %s</p></body></html>\n" "$DAY" > "$PLACEHOLDER"
  rclone --config "$RCLONE_CONFIG" copyto "$PLACEHOLDER" "$REMOTE$SUMMARY_FOLDER/infofetcher-summary-$DAY.html" \
    --drive-import-formats html --drive-export-formats html
  rm -f "$PLACEHOLDER"
fi

find "$OUT_DIR" -name 'events-*.jsonl' -mtime +"$KEEP_DAYS" -delete
find "$OUT_DIR" -name 'infofetcher-events-*.md' -mtime +"$KEEP_DAYS" -delete
echo "$(date -u +%FT%TZ) ok day=$DAY events/multi/single=$COUNT bytes=$(stat -c %s "$MD")"
