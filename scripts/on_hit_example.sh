#!/usr/bin/env bash
set -euo pipefail

LOGS_DIR="${MATSU_LOGS_DIR:-logs}"
mkdir -p "${LOGS_DIR}"

USERNAME="${TG_CHECKER_USERNAME:-unknown}"
VERDICT="${TG_CHECKER_VERDICT:-unknown}"
PREV_VERDICT="${TG_CHECKER_PREV_VERDICT:-}"
PRICE="${TG_CHECKER_PRICE:-}"
PAYLOAD="$(cat || true)"

TIMESTAMP="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
SUMMARY="${TIMESTAMP} | @${USERNAME} | ${PREV_VERDICT:-new} -> ${VERDICT}"
if [[ -n "${PRICE}" ]]; then
  SUMMARY="${SUMMARY} | ${PRICE}"
fi

printf '%s\n' "${SUMMARY}" >> "${LOGS_DIR}/hooks.log"
if [[ -n "${PAYLOAD}" ]]; then
  printf '%s\n' "${PAYLOAD}" >> "${LOGS_DIR}/hooks.jsonl"
fi

# Опциональная отправка в Telegram Bot API (если заданы токены в окружении)
if [[ -n "${TG_BOT_TOKEN:-}" && -n "${TG_CHAT_ID:-}" ]] && command -v curl >/dev/null 2>&1; then
  curl -fsS -X POST "https://api.telegram.org/bot${TG_BOT_TOKEN}/sendMessage" \
    --data-urlencode "chat_id=${TG_CHAT_ID}" \
    --data-urlencode "text=matsu hit: ${SUMMARY}" >/dev/null || true
fi
