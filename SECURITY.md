# Security Policy

## Scope & Intended Use
**matsu** is designed strictly for checking publicly accessible web pages (`t.me` and `Fragment.com`) and managing local watchlists. Do not use it to bypass rate limits, scrape private data, or conduct automated abuse against third-party services.

## Secrets & Artifacts
- Never commit `.env`, session cookies (`stel_ssid` / `STEL_SSID`), proxy lists, raw exports, or `logs/` directories to Git.
- Rotate any exposed `stel_ssid` cookie or webhook URL immediately.
- Treat `--on-hit-script` paths as trusted local executables; review hook scripts before running them in `--watch` mode.

## Reporting Vulnerabilities
If you find a security issue (such as credential leaks, unsafe subprocess handling, or injection flaws in hooks/exports), please open a private security advisory or contact the maintainer directly instead of posting exploit details in a public issue.
