"""CoinGecko On-Chain API client (Pro / Analyst plan), standard library only.

Endpoints used (all Solana):
- /onchain/networks/solana/wallets/{w}/trades        a wallet's swaps; `from`/`to` both or neither, span <= 30 days,
                                                      per_page <= 300, cursor paging (meta.next_cursor)
- /onchain/networks/solana/tokens/{mint}/top_traders  the 50 biggest traders of a token, with realized PnL
- /onchain/networks/solana/tokens/multi/{a,b,...}     token metadata + top pool (launch date), 30 per call
- /onchain/networks/solana/wallets/{w}/transfers      SPL transfers: tells real traders from relayers
- /coins/{id}                                         categories of listed tokens (stablecoins, tokenized stocks...)

The key is COINGECKO_API_KEY (environment, else ./.env). It is sent as a header only and never printed or
logged: the request log records route, status and timing, not URLs.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

BASE = "https://pro-api.coingecko.com/api/v3"
NET = "/onchain/networks/solana"
PER_PAGE = 300
MULTI_MAX = 30


class FetchError(RuntimeError):
    pass


class ClientError(FetchError):
    """A 4xx other than 404/408/429: the request itself is wrong (bad key, unsupported token...).
    Retrying cannot help, so the caller records it and moves on."""

    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body[:200]}")
        self.status = status
        self.body = body[:300]


class BudgetExhausted(RuntimeError):
    """The run's request budget (--max-requests) is used up."""


def api_key(env_file: Path = Path(".env")) -> str:
    if k := os.environ.get("COINGECKO_API_KEY"):
        return k.strip()
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            v = line.split("=", 1)[1].strip().strip("'\"") if line.strip().startswith("COINGECKO_API_KEY=") else ""
            if v:
                return v
    raise SystemExit("COINGECKO_API_KEY is missing: copy .env.example to .env and add your key "
                     "(or run `cabal-finder serve` to browse the bundled sample without one)")


def _http_get(url: str, headers: Mapping[str, str], timeout: float) -> tuple[int, str, Mapping[str, str]]:
    req = urllib.request.Request(url, headers=dict(headers))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace"), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), dict(e.headers or {})
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return -1, repr(e), {}


@dataclass
class Fetcher:
    """Paced JSON GETs: one shared rate (requests per minute), CoinGecko's error model
    (4xx fail fast; 408/429/5xx/transport back off 5, 10, 20, 40, 60, 60 s), a request counter and budget."""
    key: str
    rpm: float = 400
    max_requests: int | None = None
    log_file: Path | None = None
    base: str = BASE
    timeout: float = 30
    get: Callable[[str, Mapping[str, str], float], tuple[int, str, Mapping[str, str]]] = _http_get
    sleep: Callable[[float], None] = time.sleep
    requests: int = 0
    _next: float = field(default=0.0, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def _pace(self) -> None:
        with self._lock:
            if self.max_requests is not None and self.requests >= self.max_requests:
                raise BudgetExhausted(f"request budget of {self.max_requests} used")
            now = time.monotonic()
            wait = self._next - now
            self._next = max(now, self._next) + 60.0 / self.rpm
            self.requests += 1
        if wait > 0:
            self.sleep(wait)

    def _log(self, route: str, status: int, ms: int) -> None:
        if self.log_file:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.log_file, "a") as f:
                f.write(json.dumps({"ts": time.time(), "route": route, "status": status, "ms": ms}) + "\n")

    def get_json(self, path: str, params: Mapping[str, Any] | None = None, *, route: str) -> Any:
        """Decoded JSON, or None on 404."""
        query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None})
        url = self.base + path + ("?" + query if query else "")
        headers = {"x-cg-pro-api-key": self.key, "accept": "application/json", "user-agent": "cabal-finder/1.0"}
        status, body = 0, ""
        for attempt in range(7):
            self._pace()
            t0 = time.time()
            status, body, resp_headers = self.get(url, headers, self.timeout)
            self._log(route, status, round((time.time() - t0) * 1000))
            if status == 200:
                return json.loads(body)
            if status == 404:
                return None
            if 400 <= status < 500 and status not in (408, 429):
                raise ClientError(status, body)
            retry_after = {k.lower(): v for k, v in resp_headers.items()}.get("retry-after")
            try:
                ra = float(retry_after) if retry_after else 0.0
            except ValueError:
                ra = 0.0
            self.sleep(max(ra, min(5 * 2 ** attempt, 60)))
        raise FetchError(f"{route}: HTTP {status}: {body[:200]}")


def iso_ms(s: str) -> int:
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)


def wallet_trades(f: Fetcher, wallet: str, frm_s: int, to_s: int, *, token: str | None = None,
                  max_pages: int = 200) -> Iterator[tuple[int, dict[str, Any], dict[str, Any], bool]]:
    """Yields (page_no, params, body, is_last) for every page of a wallet's swaps in [frm_s, to_s]."""
    cursor = None
    for page in range(max_pages):
        params = {"from": frm_s, "to": to_s, "per_page": PER_PAGE, "token": token, "cursor": cursor}
        body = f.get_json(f"{NET}/wallets/{wallet}/trades", params, route="wallet_trades") or {"data": []}
        cursor = (body.get("meta") or {}).get("next_cursor")
        last = not cursor or page == max_pages - 1
        yield page, {k: v for k, v in params.items() if v is not None}, body, last
        if not cursor:
            return


def top_traders(f: Fetcher, mint: str) -> Any:
    return f.get_json(f"{NET}/tokens/{mint}/top_traders",
                      {"traders": "max", "include_address_label": "true"}, route="top_traders")


def tokens_multi(f: Fetcher, mints: list[str]) -> Any:
    assert len(mints) <= MULTI_MAX
    # top_pools: the token's largest pool, whose creation date bounds the token's age
    return f.get_json(f"{NET}/tokens/multi/{','.join(mints)}", {"include": "top_pools"}, route="tokens_multi")


def wallet_transfers(f: Fetcher, wallet: str, token: str, frm_s: int, to_s: int) -> Any:
    """First page of a wallet's SPL transfers of one token in [frm_s, to_s] (span <= 30 days)."""
    return f.get_json(f"{NET}/wallets/{wallet}/transfers",
                      {"token": token, "from": frm_s, "to": to_s, "per_page": 100}, route="transfers")


def coin(f: Fetcher, coin_id: str) -> Any:
    """CoinGecko coin page without the heavy parts (only `categories` is used)."""
    return f.get_json(f"/coins/{coin_id}", {"localization": "false", "tickers": "false", "market_data": "false",
                                            "community_data": "false", "developer_data": "false",
                                            "sparkline": "false"}, route="coin")
