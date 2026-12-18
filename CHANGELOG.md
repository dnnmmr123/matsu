# Changelog

All notable changes to **matsu** (Telegram Search Username) are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-12-18

### Added
- Hybrid async username checker in `main.py` verifying both `Fragment.com` and `t.me` with redirect tracking, `og:*` metadata fallbacks, entity type detection, and verdict resolution (`available`, `auction`, `sold`, `taken`, `hidden_or_reserved`, `invalid`, `error`).
- Proxy rotation (HTTP/SOCKS5), exponential backoff with jitter on `429`/`5xx`, optional `stel_ssid` cookie support, and canary probing with adaptive delay scaling.
- Persistent SQLite state tracking (`checks` history and `latest_state` diffing with `previous_verdict` and `status_changed`) alongside JSON, CSV, and JSONL hit autosaving (`logs/`).
- Continuous `--watch` mode with `--interval`, `--watch-cycles`, and `--only-changes`, plus webhook dispatch (including Discord/Slack formatting) and local `--on-hit-script` hooks.
- Candidate similarity generator (`--similar-to`) and `maccrypto_to_watchlist.py` utility to normalize and import exports (JSON, JSONL, CSV, SQLite) into `watchlist.txt`.
- Packaging and repository baseline in `pyproject.toml`, `.gitignore`, and optional backward-compatible `tg_checker.py` shim.
