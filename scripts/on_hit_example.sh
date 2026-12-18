#!/usr/bin/env bash
set -euo pipefail

LOGS_DIR="${MATSU_LOGS_DIR:-logs}"
mkdir -p "${LOGS_DIR}"

USERNAME="${TG_CHECKER_USERNAME:-unknown}"
VERDICT="${TG_CHECKER_VERDICT:-unknown}"
PREV_VERDICT="${TG_CHECKER_PREV_VERDICT:-}"
PRICE="${TG_CHECKER_PRICE:-}"

PAYLOAD=""
if [[ ! -t 0 ]]; then
  PAYLOAD="$(cat || true)"
fi
if [[ -z "${PAYLOAD}" && -n "${TG_CHECKER_JSON:-}" ]]; then
  PAYLOAD="${TG_CHECKER_JSON}"
fi

TIMESTAMP="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
TRANSITION="${PREV_VERDICT:-new} -> ${VERDICT}"
SUMMARY="${TIMESTAMP} | @${USERNAME} | ${TRANSITION}"
if [[ -n "${PRICE}" ]]; then
  SUMMARY="${SUMMARY} | ${PRICE}"
fi

printf '%s\n' "${SUMMARY}" >> "${LOGS_DIR}/hooks.log"

if [[ -n "${PAYLOAD}" ]]; then
  if command -v python3 >/dev/null 2>&1 && NORMALIZED_JSON="$(printf '%s' "${PAYLOAD}" | python3 -c 'import json, sys; print(json.dumps(json.load(sys.stdin), ensure_ascii=False))' 2>/dev/null)"; then
    printf '%s\n' "${NORMALIZED_JSON}" >> "${LOGS_DIR}/hooks.jsonl"
  else
    printf '%s\n' "${PAYLOAD}" >> "${LOGS_DIR}/hooks.raw.log"
  fi
fi

if [[ -n "${TG_BOT_TOKEN:-}" && -n "${TG_CHAT_ID:-}" ]] && command -v curl >/dev/null 2>&1; then
  curl -fsS --max-time 10 -X POST "https://api.telegram.org/bot${TG_BOT_TOKEN}/sendMessage" \
    --data-urlencode "chat_id=${TG_CHAT_ID}" \
    --data-urlencode "text=matsu: ${SUMMARY}" >/dev/null || {
      printf '%s | WARN | telegram sendMessage failed\n' "${TIMESTAMP}" >> "${LOGS_DIR}/hooks.log"
    }
fi
