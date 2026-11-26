#!/usr/bin/env bash
set -euo pipefail

DATA_DIR="${OCRUI_DATA:-/data}"
PORT="${OCRUI_PORT:-8848}"

mkdir -p "$DATA_DIR/jobs" "$DATA_DIR/uploads" "$DATA_DIR/output"

# 首次运行给一份默认配置（令牌留空 => 完全离线，不联网）
if [ ! -f "$DATA_DIR/config.json" ]; then
  cat > "$DATA_DIR/config.json" <<'JSON'
{
  "paddle": {
    "base_url": "https://paddleocr.aistudio-app.com",
    "token": "",
    "model": "PP-OCRv6",
    "orientation": false,
    "unwarp": false,
    "visualize": true,
    "request_timeout": 180,
    "poll_timeout": 1800
  }
}
JSON
fi

echo "[ocr-studio] data=$DATA_DIR port=$PORT"
exec python /app/app.py
