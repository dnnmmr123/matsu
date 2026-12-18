#!/usr/bin/env python3
"""tg-checker: Working hybrid Telegram username checker (t.me + Fragment)."""

from __future__ import annotations

import argparse
import asyncio
import csv
import difflib
import html as html_lib
import json
import os
import random
import re
import secrets
import sqlite3
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Literal

import httpx
from rich.console import Console
from rich.table import Table

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{5,32}$")
TITLE_RE = re.compile(r'<div[^>]+class="[^"]*tgme_page_title[^"]*"[^>]*>(.*?)</div>', re.S | re.I)
EXTRA_RE = re.compile(r'<div[^>]+class="[^"]*tgme_page_extra[^"]*"[^>]*>(.*?)</div>', re.S | re.I)
DESC_RE = re.compile(r'<div[^>]+class="[^"]*tgme_page_description[^"]*"[^>]*>(.*?)</div>', re.S | re.I)
OG_TITLE_RE = re.compile(
    r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\'](.*?)["\']', re.I
)
OG_DESC_RE = re.compile(
    r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\'](.*?)["\']', re.I
)
TAG_RE = re.compile(r"<[^>]+>")
PRICE_RE = re.compile(
    r"(?:TON|USD)\s*[0-9][0-9\s,._]*|[0-9][0-9\s,._]*\s*(?:TON|USD)", re.I
)

FragmentState = Literal[
    "available", "auction", "sold", "taken_or_reserved", "unknown", "error"
]
WebState = Literal["taken", "available_or_hidden", "invalid", "error"]
FinalVerdict = Literal[
    "available",
    "auction",
    "sold",
    "taken",
    "hidden_or_reserved",
    "invalid",
    "error",
]

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15",
]

console = Console()


@dataclass
class CheckRecord:
    username: str
    verdict: FinalVerdict
    fragment_state: FragmentState = "unknown"
    fragment_price: str | None = None
    fragment_url: str = ""
    fragment_final_url: str = ""
    web_state: WebState = "available_or_hidden"
    web_url: str = ""
    web_final_url: str = ""
    entity_type: str | None = None
    title: str | None = None
    extra: str | None = None
    description: str | None = None
    similarity_to_seed: float | None = None
    previous_verdict: str | None = None
    status_changed: bool = False
    attempts: int = 0
    latency_ms: int = 0
    error: str | None = None
    checked_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return asdict(self)


def _clean_html(raw: str | None) -> str | None:
    if not raw:
        return None
    text = TAG_RE.sub(" ", raw)
    return " ".join(html_lib.unescape(text).split()) or None


def _detect_type(extra: str | None, username: str) -> str:
    if username.lower().endswith("bot"):
        return "bot"
    low = (extra or "").lower()
    if "subscriber" in low:
        return "channel"
    if "member" in low:
        return "group"
    if low.startswith("@"):
        return "user"
    return "unknown"


def _parse_web(
    username: str, code: int, body: str, final_url: str
) -> tuple[WebState, str | None, str | None, str | None, str | None]:
    if code in (429, 500, 502, 503, 504):
        return "error", None, None, None, f"t.me HTTP {code}"

    t_m = TITLE_RE.search(body) or OG_TITLE_RE.search(body)
    e_m = EXTRA_RE.search(body)
    d_m = DESC_RE.search(body) or OG_DESC_RE.search(body)

    title = _clean_html(t_m.group(1)) if t_m else None
    extra = _clean_html(e_m.group(1)) if e_m else None
    desc = _clean_html(d_m.group(1)) if d_m else None

    low_title = (title or "").lower()
    generic_landing = final_url.rstrip("/") in {
        "https://t.me",
        "https://telegram.org",
    } or ("if you have telegram, you can contact" in body.lower() and not extra)

    if extra or (
        title and not generic_landing and not low_title.startswith("telegram: contact @")
    ):
        etype = _detect_type(extra, username)
        if "/s/" in final_url.lower() and etype == "unknown":
            etype = "channel"
        return "taken", etype, title, extra, desc
    return "available_or_hidden", None, title, extra, desc


def _parse_fragment(
    code: int, body: str, final_url: str = ""
) -> tuple[FragmentState, str | None, str | None]:
    low = body.lower()
    pm = PRICE_RE.search(body)
    price = " ".join(pm.group(0).split()) if pm else None
    if code == 404:
        return "available", None, None
    if code in (429, 502, 503, 504):
        return "error", price, f"Fragment HTTP {code}"
    if "sold" in low and ("fragment" in low or "owner" in low):
        return "sold", price, None
    if (
        "on auction" in low
        or "place bid" in low
        or ("auction" in low and "/username/" in final_url.lower())
    ):
        return "auction", price, None
    if "username is available" in low or "tm-status-avail" in low:
        return "available", price, None
    if "taken" in low or "unavailable" in low or "tm-status-taken" in low:
        return "taken_or_reserved", price, None
    if code == 200:
        return ("auction" if "auction" in low else "taken_or_reserved"), price, None
    return "unknown", price, f"Fragment HTTP {code}"


def _resolve_verdict(
    frag: FragmentState, web: WebState, etype: str | None
) -> FinalVerdict:
    if web == "invalid":
        return "invalid"
    if frag == "auction":
        return "auction"
    if frag == "sold":
        return "sold"
    if web == "taken" or etype in {"channel", "group", "bot", "user"}:
        return "taken"
    if frag == "available" and web == "available_or_hidden":
        return "available"
    if frag == "error" and web == "error":
        return "error"
    return "hidden_or_reserved" if web == "available_or_hidden" else "taken"


def load_fragment_cookies(stel_ssid: str | None = None) -> dict[str, str]:
    val = (stel_ssid or os.getenv("STEL_SSID") or os.getenv("STEL_SSDI") or "").strip()
    return {"stel_ssid": val} if val else {}


async def probe_canary(
    client: httpx.AsyncClient, canary: str | None = None
) -> tuple[bool, str]:
    name = canary or f"chk_{secrets.token_hex(6)}"[:32]
    try:
        resp = await client.get(
            f"https://fragment.com/username/{name}",
            headers={"User-Agent": random.choice(USER_AGENTS)},
        )
    except httpx.HTTPError as exc:
        return False, f"canary error: {exc}"
    state, _p, err = _parse_fragment(resp.status_code, resp.text, str(resp.url))
    if err or resp.status_code == 429:
        return False, err or "rate limited (429)"
    if state == "unknown" and resp.status_code != 404:
        return False, f"unexpected canary HTTP {resp.status_code}"
    return True, f"ok ({state})"


def autosave_hits(
    records: Iterable[CheckRecord], logs_dir: Path = Path("logs"), prefix: str = "hits"
) -> Path | None:
    hits = [r.to_dict() for r in records if r.verdict in {"available", "auction"}]
    if not hits:
        return None
    logs_dir.mkdir(parents=True, exist_ok=True)
    out = (
        logs_dir
        / f"{prefix}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.jsonl"
    )
    out.write_text(
        "\n".join(json.dumps(h, ensure_ascii=False) for h in hits) + "\n",
        encoding="utf-8",
    )
    return out


class StateStore:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS checks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT, verdict TEXT, previous_verdict TEXT, status_changed INTEGER,
                fragment_state TEXT, fragment_price TEXT, fragment_final_url TEXT,
                web_state TEXT, web_final_url TEXT, entity_type TEXT, title TEXT,
                extra TEXT, description TEXT, similarity_to_seed REAL,
                attempts INTEGER, latency_ms INTEGER, error TEXT, checked_at REAL
            );
            CREATE TABLE IF NOT EXISTS latest_state (
                username TEXT PRIMARY KEY, verdict TEXT, fragment_price TEXT, updated_at REAL
            );
            """
        )
        self.conn.commit()

    def apply(self, records: list[CheckRecord]) -> list[CheckRecord]:
        alerts: list[CheckRecord] = []
        now = time.time()
        for r in records:
            row = self.conn.execute(
                "SELECT verdict FROM latest_state WHERE username = ?", (r.username,)
            ).fetchone()
            prev = row[0] if row else None
            r.previous_verdict = prev
            r.status_changed = prev is not None and prev != r.verdict
            self.conn.execute(
                "INSERT INTO checks VALUES (NULL,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    r.username,
                    r.verdict,
                    r.previous_verdict,
                    int(r.status_changed),
                    r.fragment_state,
                    r.fragment_price,
                    r.fragment_final_url,
                    r.web_state,
                    r.web_final_url,
                    r.entity_type,
                    r.title,
                    r.extra,
                    r.description,
                    r.similarity_to_seed,
                    r.attempts,
                    r.latency_ms,
                    r.error,
                    r.checked_at,
                ),
            )
            self.conn.execute(
                """
                INSERT INTO latest_state VALUES (?,?,?,?)
                ON CONFLICT(username) DO UPDATE SET verdict=excluded.verdict, fragment_price=excluded.fragment_price, updated_at=excluded.updated_at
                """,
                (r.username, r.verdict, r.fragment_price, now),
            )
            if r.status_changed or r.verdict in {"available", "auction"}:
                alerts.append(r)
        self.conn.commit()
        return alerts

    def close(self) -> None:
        self.conn.close()


def generate_similar(seed: str, limit: int = 15) -> list[str]:
    base = re.sub(r"[^a-z0-9_]", "", seed.strip().lstrip("@").lower()).strip("_")
    if len(base) < 3:
        return []
    out, seen = [], {base}
    for cand in [
        *(
            f"{base[:i]}{base[i+1:i+2]}{base[i:i+1]}{base[i+2:]}"
            for i in range(len(base) - 1)
        ),
        *(f"{base}{s}" for s in ("_hq", "_official", "_real", "_tg", "01", "_bot")),
        *(f"{p}{base}" for p in ("real_", "the_", "get_")),
    ]:
        cand = re.sub(r"[^a-z0-9_]", "", cand).strip("_")
        if USERNAME_RE.match(cand) and cand not in seen:
            seen.add(cand)
            out.append(cand)
    out.sort(key=lambda c: (-difflib.SequenceMatcher(None, base, c).ratio(), len(c), c))
    return out[:limit]


async def _fetch(
    client: httpx.AsyncClient, url: str, retries: int, backoff: float
) -> tuple[int, str, str, int, str | None]:
    err: str | None = None
    attempts = 0
    for attempt in range(retries + 1):
        attempts = attempt + 1
        try:
            resp = await client.get(
                url, headers={"User-Agent": random.choice(USER_AGENTS)}
            )
            if resp.status_code in (429, 502, 503, 504) and attempt < retries:
                await asyncio.sleep(backoff * (2**attempt) + random.uniform(0.05, 0.3))
                continue
            return resp.status_code, resp.text, str(resp.url), attempts, None
        except httpx.HTTPError as exc:
            err = str(exc)
            if attempt < retries:
                await asyncio.sleep(backoff * (2**attempt) + random.uniform(0.05, 0.3))
    return 0, "", url, attempts, err


class HybridChecker:
    def __init__(
        self,
        concurrency: int = 5,
        timeout: float = 12.0,
        delay: float = 0.15,
        retries: int = 2,
        proxies: list[str] | None = None,
        use_fragment: bool = True,
        use_web: bool = True,
        stel_ssid: str | None = None,
        enable_canary: bool = False,
        seed: str | None = None,
    ) -> None:
        self.concurrency = max(1, concurrency)
        self.timeout = timeout
        self.delay = max(0.0, delay)
        self.retries = max(0, retries)
        self.proxies = proxies or []
        self.use_fragment = use_fragment
        self.use_web = use_web
        self.cookies = load_fragment_cookies(stel_ssid)
        self.enable_canary = enable_canary
        self.seed = seed.strip().lstrip("@").lower() if seed else None
        self._pidx = 0

    def _next_proxy(self) -> str | None:
        if not self.proxies:
            return None
        p = self.proxies[self._pidx % len(self.proxies)]
        self._pidx += 1
        return p

    async def check_one(self, raw: str, sem: asyncio.Semaphore) -> CheckRecord:
        username = raw.strip().lstrip("@")
        web_url, frag_url = (
            f"https://t.me/{username}",
            f"https://fragment.com/username/{username}",
        )
        sim = (
            round(difflib.SequenceMatcher(None, self.seed, username.lower()).ratio(), 3)
            if self.seed
            else None
        )
        if not USERNAME_RE.match(username):
            return CheckRecord(
                username=username,
                verdict="invalid",
                web_state="invalid",
                web_url=web_url,
                fragment_url=frag_url,
                similarity_to_seed=sim,
                error="5-32 chars: A-Z, 0-9, _",
            )

        t0 = time.perf_counter()
        proxy = self._next_proxy()
        kwargs: dict = {
            "timeout": self.timeout,
            "follow_redirects": True,
            "cookies": self.cookies,
        }
        if proxy:
            kwargs["proxy"] = proxy

        async with sem:
            if self.delay:
                await asyncio.sleep(self.delay)
            async with httpx.AsyncClient(**kwargs) as client:
                jobs = []
                if self.use_web:
                    jobs.append(("web", _fetch(client, web_url, self.retries, 0.6)))
                if self.use_fragment:
                    jobs.append(("frag", _fetch(client, frag_url, self.retries, 0.6)))
                res = dict(
                    zip(
                        (k for k, _ in jobs),
                        await asyncio.gather(*(v for _, v in jobs)),
                    )
                )

        attempts, errs = 0, []
        web_state: WebState = "available_or_hidden"
        web_final, frag_final = web_url, frag_url
        etype = title = extra = desc = frag_price = None
        frag_state: FragmentState = "unknown"

        if "web" in res:
            code, body, web_final, att, werr = res["web"]
            attempts += att
            if werr:
                web_state = "error"
                errs.append(f"t.me: {werr}")
            else:
                web_state, etype, title, extra, desc = _parse_web(
                    username, code, body, web_final
                )
        if "frag" in res:
            code, body, frag_final, att, ferr = res["frag"]
            attempts += att
            if ferr:
                frag_state = "error"
                errs.append(f"fragment: {ferr}")
            else:
                frag_state, frag_price, perr = _parse_fragment(code, body, frag_final)
                if perr:
                    errs.append(perr)

        return CheckRecord(
            username=username,
            verdict=_resolve_verdict(frag_state, web_state, etype),
            fragment_state=frag_state,
            fragment_price=frag_price,
            fragment_url=frag_url,
            fragment_final_url=frag_final,
            web_state=web_state,
            web_url=web_url,
            web_final_url=web_final,
            entity_type=etype,
            title=title,
            extra=extra,
            description=desc,
            similarity_to_seed=sim,
            attempts=attempts,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            error="; ".join(errs) or None,
        )

    async def check_batch(
        self,
        usernames: list[str],
        on_result: Callable[[CheckRecord], None] | None = None,
    ) -> list[CheckRecord]:
        if self.enable_canary and self.use_fragment:
            kwargs: dict = {
                "timeout": self.timeout,
                "follow_redirects": True,
                "cookies": self.cookies,
            }
            if p := self._next_proxy():
                kwargs["proxy"] = p
            async with httpx.AsyncClient(**kwargs) as client:
                ok, reason = await probe_canary(client)
                if not ok:
                    self.delay = max(self.delay * 2.0, 0.8)
                    console.print(
                        f"[yellow]Canary:[/yellow] {reason} -> delay={self.delay:.2f}s"
                    )
        sem = asyncio.Semaphore(self.concurrency)
        out = []
        for fut in asyncio.as_completed(
            [asyncio.create_task(self.check_one(u, sem)) for u in usernames]
        ):
            rec = await fut
            out.append(rec)
            if on_result:
                on_result(rec)
        order = {u.strip().lstrip("@"): i for i, u in enumerate(usernames)}
        out.sort(key=lambda r: order.get(r.username, len(order)))
        return out


async def dispatch_webhooks(
    urls: list[str], records: list[CheckRecord], event: str
) -> None:
    if not urls or not records:
        return
    payload = {"event": event, "records": [r.to_dict() for r in records]}
    msg = "**tg-checker**\n" + "\n".join(
        f"@{r.username}: {r.verdict}" for r in records[:15]
    )
    async with httpx.AsyncClient(timeout=8.0) as client:
        for url in urls:
            body = (
                {"content": msg}
                if ("discord.com/api/webhooks" in url or "hooks.slack.com" in url)
                else payload
            )
            try:
                await client.post(url, json=body)
            except httpx.HTTPError as exc:
                console.print(f"[yellow]Webhook error:[/yellow] {exc}")


def run_hook_script(script: str, rec: CheckRecord) -> None:
    env = os.environ.copy()
    env.update(
        {
            "TG_CHECKER_USERNAME": rec.username,
            "TG_CHECKER_VERDICT": rec.verdict,
            "TG_CHECKER_JSON": json.dumps(rec.to_dict(), ensure_ascii=False),
        }
    )
    try:
        subprocess.run(
            [script],
            input=json.dumps(rec.to_dict(), ensure_ascii=False),
            text=True,
            env=env,
            timeout=15,
            check=False,
        )
    except OSError as exc:
        console.print(f"[yellow]Hook error:[/yellow] {exc}")


def export_records(records: list[CheckRecord], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    ext = out.suffix.lower()
    if ext == ".json":
        out.write_text(
            json.dumps([r.to_dict() for r in records], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    elif ext == ".csv":
        rows = [r.to_dict() for r in records]
        with out.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()) if rows else [])
            w.writeheader()
            w.writerows(rows)
    elif ext in {".sqlite", ".db"}:
        st = StateStore(out)
        try:
            st.apply(records)
        finally:
            st.close()
    else:
        raise ValueError("Use .json, .csv, .sqlite or .db")


def print_table(records: list[CheckRecord], verdict_filter: str | None = None) -> None:
    t = Table(title="tg-checker")
    for col in ("Username", "Verdict", "Fragment", "t.me", "Type/Price", "Title", "ms"):
        t.add_column(col)
    for r in records:
        if verdict_filter and r.verdict != verdict_filter:
            continue
        meta = " / ".join(x for x in (r.entity_type, r.fragment_price) if x) or "-"
        t.add_row(
            f"@{r.username}",
            r.verdict,
            r.fragment_state,
            r.web_state,
            meta,
            (r.title or r.error or "-")[:45],
            str(r.latency_ms),
        )
    console.print(t)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="tg-checker")
    p.add_argument("usernames", nargs="*")
    p.add_argument("-f", "--file")
    p.add_argument("-o", "--output")
    p.add_argument("-p", "--proxy", action="append", default=[])
    p.add_argument("-c", "--concurrency", type=int, default=5)
    p.add_argument("-d", "--delay", type=float, default=0.15)
    p.add_argument("--retries", type=int, default=2)
    p.add_argument("--stel-ssid")
    p.add_argument("--canary", action="store_true")
    p.add_argument("--autosave-hits", action="store_true")
    p.add_argument("--logs-dir", default="logs")
    p.add_argument("--state-db", default="logs/state.sqlite")
    p.add_argument("--similar-to")
    p.add_argument("--webhook", action="append", default=[])
    p.add_argument("--on-hit-script")
    p.add_argument("--watch", action="store_true")
    p.add_argument("--interval", type=float, default=60.0)
    p.add_argument("--watch-cycles", type=int, default=0)
    p.add_argument("--only-changes", action="store_true")
    p.add_argument("--filter", dest="verdict_filter")
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)

    names = list(args.usernames or [])
    if args.file:
        names.extend(
            line.strip()
            for line in Path(args.file).read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        )
    if args.similar_to:
        names.extend([args.similar_to, *generate_similar(args.similar_to)])
    usernames = list(dict.fromkeys(u.strip().lstrip("@") for u in names if u.strip()))
    if not usernames:
        p.error("Provide at least one username, --similar-to, or -f")

    checker = HybridChecker(
        concurrency=args.concurrency,
        delay=args.delay,
        retries=args.retries,
        proxies=args.proxy,
        stel_ssid=args.stel_ssid,
        enable_canary=args.canary,
        seed=args.similar_to,
    )
    store = StateStore(Path(args.state_db))
    try:
        cycle = 0
        while True:
            cycle += 1
            records = asyncio.run(checker.check_batch(usernames))
            alerts = store.apply(records)
            if args.json and not args.watch:
                print(
                    json.dumps(
                        [r.to_dict() for r in records], ensure_ascii=False, indent=2
                    )
                )
            elif not args.only_changes or alerts:
                print_table(
                    alerts if (args.watch and args.only_changes) else records,
                    args.verdict_filter,
                )
            if args.autosave_hits:
                autosave_hits(
                    alerts if args.watch else records,
                    Path(args.logs_dir),
                    prefix=f"c{cycle}",
                )
            if alerts and args.webhook:
                asyncio.run(dispatch_webhooks(args.webhook, alerts, f"cycle_{cycle}"))
            if alerts and args.on_hit_script:
                for r in alerts:
                    run_hook_script(args.on_hit_script, r)
            if args.output and not args.watch:
                export_records(records, Path(args.output))
            if not args.watch or (args.watch_cycles and cycle >= args.watch_cycles):
                break
            time.sleep(max(1.0, args.interval))
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
