# matsu

**matsu** (*Telegram Search Username*) — асинхронный гибридный CLI-инструмент на Python для проверки Telegram-юзернеймов через **Fragment.com** и **t.me** с SQLite-историей изменений, режимом `--watch`, вебхуками, локальными хуками, генерацией похожих вариантов и импортом списков из `MacCrypto`.

## Возможности

* **Гибридная проверка и вердикты:** сверяет карточку `t.me` (с учётом редиректов и `og:*`) и статус лота на `Fragment.com`, возвращая `available`, `auction`, `sold`, `taken`, `hidden_or_reserved`, `invalid` или `error`.
* **Устойчивость к лимитам:** ротация HTTP/SOCKS5-прокси, экспоненциальный backoff с jitter на `429`/`5xx`, опциональный cookie `stel_ssid` и canary-проверка с автоподъёмом задержки.
* **SQLite diff и экспорт:** хранит историю проверок (`checks`) и текущее состояние (`latest_state`) с определением `previous_verdict` и `status_changed`, поддерживает экспорт в JSON, CSV, SQLite и автосохранение хитов в JSONL (`logs/`).
* **Непрерывный мониторинг:** режим `--watch` с `--interval`, `--watch-cycles`, `--only-changes`, отправкой вебхуков (включая Discord/Slack) и вызовом локальных скриптов через `--on-hit-script`.
* **Похожие ники и `MacCrypto`:** генерация кандидатов через `--similar-to` и утилита `maccrypto_to_watchlist.py` для подготовки `watchlist.txt` (и опциональных весов).
* **Совместимость:** основной вход — `main.py`, сохранён лёгкий шим `tg_checker.py` для старых импортов.

## Установка

Требуется **Python 3.10+**.

```bash
git clone <repo-url>
cd matsu
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env

