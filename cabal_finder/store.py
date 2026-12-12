"""Local storage: every raw CoinGecko response is kept (gzip JSON under data/raw/, the cache) and loaded into
typed SQLite tables (data/cabal.db) that the analysis reads. Delete data/cabal.db and run `cabal-finder
rebuild` to reload it from the raw files without any API call."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from cabal_finder import raw
from cabal_finder.coingecko import iso_ms

SOURCE = "coingecko"

SILVER = """
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS raw_loaded (path TEXT PRIMARY KEY, loaded_at REAL NOT NULL);

-- the analysed wallet's swaps, from 7-day blocks of /wallets/{w}/trades
CREATE TABLE IF NOT EXISTS swaps (
  wallet TEXT NOT NULL, id TEXT NOT NULL,
  ts INTEGER NOT NULL,              -- epoch ms
  buy INTEGER NOT NULL,             -- 1 buy of mint, 0 sell of mint
  mint TEXT NOT NULL, volume_usd REAL, pool_dex TEXT,
  PRIMARY KEY (wallet, id)
);
CREATE INDEX IF NOT EXISTS swaps_by_wallet ON swaps(wallet, ts);

-- a block is cached for good once it was fetched complete after it closed
CREATE TABLE IF NOT EXISTS trade_blocks (
  wallet TEXT NOT NULL, block_from INTEGER NOT NULL,  -- epoch s
  block_to INTEGER NOT NULL,                          -- epoch s, the `to` actually requested
  closed INTEGER NOT NULL,                            -- block_to was the block's nominal end
  pages INTEGER NOT NULL, truncated INTEGER NOT NULL, fetched_at REAL NOT NULL,
  PRIMARY KEY (wallet, block_from)
);

-- latest top_traders response per token (rows replaced on each fetch)
CREATE TABLE IF NOT EXISTS top_trader_fetches (
  mint TEXT PRIMARY KEY, fetched_at REAL NOT NULL, ok INTEGER NOT NULL, n INTEGER, error TEXT
);
CREATE TABLE IF NOT EXISTS top_traders (
  mint TEXT NOT NULL, wallet TEXT NOT NULL,
  pnl_usd REAL, realized_pnl_usd REAL,
  buy_count INTEGER, sell_count INTEGER, buy_usd REAL, sell_usd REAL,
  PRIMARY KEY (mint, wallet)
);
CREATE INDEX IF NOT EXISTS top_traders_by_wallet ON top_traders(wallet);

CREATE TABLE IF NOT EXISTS tokens (
  mint TEXT PRIMARY KEY, symbol TEXT, name TEXT, image_url TEXT, fetched_at REAL NOT NULL,
  coin_id TEXT,                     -- CoinGecko coin id when the token is listed there
  pool_created_at INTEGER           -- epoch ms, creation of the token's top pool (an upper bound on its age)
);

-- CoinGecko coin categories (/coins/{id}), used to drop tokenized stocks, wrapped / staked tokens, stablecoins
CREATE TABLE IF NOT EXISTS coins (
  coin_id TEXT PRIMARY KEY, categories TEXT, fetched_at REAL NOT NULL   -- categories: JSON list, [] if unknown
);

-- one wallet's swaps on one token around the KOL's first buy
CREATE TABLE IF NOT EXISTS timing (
  wallet TEXT NOT NULL, mint TEXT NOT NULL,
  window_from INTEGER NOT NULL, window_to INTEGER NOT NULL,   -- epoch s
  closed INTEGER NOT NULL,
  buys INTEGER, sells INTEGER, first_buy_at INTEGER, last_sell_at INTEGER,  -- epoch ms
  fetched_at REAL NOT NULL,
  PRIMARY KEY (wallet, mint)
);

-- relayer check: transfers of a token the wallet "bought" (per CoinGecko trades), in the same window.
-- CoinGecko attributes a swap to the fee payer; a relayer pays for other people's swaps and never
-- receives the tokens, so its inbound transfers are 0. Trader = any inbound; relayer = 0 on two tokens.
CREATE TABLE IF NOT EXISTS transfer_checks (
  wallet TEXT NOT NULL, mint TEXT NOT NULL,
  inbound INTEGER NOT NULL, outbound INTEGER NOT NULL, fetched_at REAL NOT NULL,
  PRIMARY KEY (wallet, mint)
);

-- KOLs analysed, with the window their results cover (gold is rebuilt from these)
CREATE TABLE IF NOT EXISTS kols (
  kol_wallet TEXT PRIMARY KEY,
  handle TEXT, platform TEXT, x_handle TEXT, person_id INTEGER,
  window_from INTEGER NOT NULL, window_to INTEGER NOT NULL,   -- epoch ms
  trade_pages INTEGER, truncated INTEGER NOT NULL DEFAULT 0,
  analysed_at REAL NOT NULL, source TEXT
);
"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=600, check_same_thread=False)
    db.executescript(SILVER)
    cols = {r[1] for r in db.execute("PRAGMA table_info(tokens)")}
    if "coin_id" not in cols or "pool_created_at" not in cols:
        for c, t in (("coin_id", "TEXT"), ("pool_created_at", "INTEGER")):
            if c not in cols:
                db.execute(f"ALTER TABLE tokens ADD COLUMN {c} {t}")
        db.execute("DELETE FROM tokens")
        db.commit()
    return db


def _f(x: Any) -> float | None:
    try:
        return float(x) if x is not None else None
    except (TypeError, ValueError):
        return None


def _swap(row: dict[str, Any], mint_filter: str | None = None) -> tuple[bool, str, int, float | None, str] | None:
    """(is_buy, mint, ts_ms, volume_usd, dex) or None for SOL/stable-only legs."""
    from cabal_finder.analyse import BASE_TOKENS

    a = row["attributes"]
    to_t, from_t = a.get("to_token_address"), a.get("from_token_address")
    if mint_filter:
        if to_t == mint_filter:
            buy = True
        elif from_t == mint_filter:
            buy = False
        else:
            return None
        mint = mint_filter
    else:
        buy = a.get("kind") == "buy"
        mint = to_t if buy else from_t
        if mint in BASE_TOKENS or not mint:
            # a "buy" into SOL is really a sell of the other leg (token-token swaps)
            other = from_t if buy else to_t
            if not other or other in BASE_TOKENS:
                return None
            buy, mint = not buy, other
    return buy, mint, iso_ms(a["block_timestamp"]), _f(a.get("volume_in_usd")), a.get("pool_dex") or ""


def load_trades_page(db: sqlite3.Connection, doc: dict[str, Any]) -> int:
    p = doc["params"]
    w = p["wallet"]
    rows = []
    for r in (doc["body"] or {}).get("data") or []:
        s = _swap(r)
        if s:
            rows.append((w, r["id"], s[2], int(s[0]), s[1], s[3], s[4]))
    db.executemany("INSERT OR REPLACE INTO swaps VALUES (?,?,?,?,?,?,?)", rows)
    if p.get("last"):
        db.execute("INSERT OR REPLACE INTO trade_blocks VALUES (?,?,?,?,?,?,?)",
                   (w, p["block_from"], p["to"], int(p["closed"]), p["page"] + 1, int(p.get("truncated", 0)),
                    doc["fetched_at"]))
    return len(rows)


def load_top_traders(db: sqlite3.Connection, doc: dict[str, Any]) -> int:
    mint, body = doc["params"]["mint"], doc["body"]
    db.execute("DELETE FROM top_traders WHERE mint=?", (mint,))
    if isinstance(body, dict) and "error" in body and "data" not in body:
        db.execute("INSERT OR REPLACE INTO top_trader_fetches VALUES (?,?,0,0,?)",
                   (mint, doc["fetched_at"], str(body["error"])[:300]))
        return 0
    traders = (((body or {}).get("data") or {}).get("attributes") or {}).get("traders") or []
    rows = []
    for x in traders:
        r, u = _f(x.get("realized_pnl_usd")), _f(x.get("unrealized_pnl_usd"))
        rows.append((mint, x["address"], (r or 0) + (u or 0), r, int(x.get("total_buy_count") or 0),
                     int(x.get("total_sell_count") or 0), _f(x.get("total_buy_usd")), _f(x.get("total_sell_usd"))))
    db.executemany("INSERT OR REPLACE INTO top_traders VALUES (?,?,?,?,?,?,?,?)", rows)
    db.execute("INSERT OR REPLACE INTO top_trader_fetches VALUES (?,?,1,?,NULL)", (mint, doc["fetched_at"], len(rows)))
    return len(rows)


def load_tokens(db: sqlite3.Connection, doc: dict[str, Any]) -> int:
    data = (doc["body"] or {}).get("data") or []
    pools = {p.get("id"): (p.get("attributes") or {}).get("pool_created_at")
             for p in (doc["body"] or {}).get("included") or [] if p.get("type") == "pool"}
    got = set()
    for t in data:
        a = t.get("attributes") or {}
        ids = [x.get("id") for x in ((t.get("relationships") or {}).get("top_pools") or {}).get("data") or []]
        created = [iso_ms(pools[i]) for i in ids if pools.get(i)]
        img = a.get("image_url")
        img = img if img and img.startswith("https://") else None  # CoinGecko sends "missing_*.png" placeholders
        db.execute("INSERT OR REPLACE INTO tokens VALUES (?,?,?,?,?,?,?)",
                   (a.get("address"), a.get("symbol"), a.get("name"), img, doc["fetched_at"],
                    a.get("coingecko_coin_id"), min(created) if created else None))
        got.add(a.get("address"))
    for m in set(doc["params"]["mints"]) - got:  # unknown to CoinGecko: remember, don't ask again
        db.execute("INSERT OR IGNORE INTO tokens VALUES (?,NULL,NULL,NULL,?,NULL,NULL)", (m, doc["fetched_at"]))
    return len(data)


def load_coin(db: sqlite3.Connection, doc: dict[str, Any]) -> int:
    cats = [c for c in ((doc["body"] or {}).get("categories") or []) if c]
    db.execute("INSERT OR REPLACE INTO coins VALUES (?,?,?)",
               (doc["params"]["coin_id"], json.dumps(cats), doc["fetched_at"]))
    return 1


def load_timing(db: sqlite3.Connection, doc: dict[str, Any]) -> None:
    """One wallet×token lookup; body = {"pages": [<trades page>, ...]} (normally one page)."""
    p = doc["params"]
    buys, sells = [], []
    for page in doc["body"]["pages"]:
        for r in (page or {}).get("data") or []:
            s = _swap(r, p["mint"])
            if s:
                (buys if s[0] else sells).append(s[2])
    db.execute("INSERT OR REPLACE INTO timing VALUES (?,?,?,?,?,?,?,?,?,?)",
               (p["wallet"], p["mint"], p["from"], p["to"], int(p["closed"]), len(buys), len(sells),
                min(buys) if buys else None, max(sells) if sells else None, doc["fetched_at"]))


def load_transfers(db: sqlite3.Connection, doc: dict[str, Any]) -> None:
    p = doc["params"]
    rows = [r.get("attributes") or {} for r in (doc["body"] or {}).get("data") or []]
    inbound = sum(1 for a in rows if a.get("direction") == "in")
    db.execute("INSERT OR REPLACE INTO transfer_checks VALUES (?,?,?,?,?)",
               (p["wallet"], p["mint"], inbound, len(rows) - inbound, doc["fetched_at"]))


def mark(db: sqlite3.Connection, path: Path, root: Path) -> None:
    db.execute("INSERT OR REPLACE INTO raw_loaded VALUES (?,?)", (str(path.relative_to(root)), time.time()))


def run(db: sqlite3.Connection, root: Path) -> dict[str, int]:
    """Load raw files not loaded yet. Order matters only per key, and raw file names sort by
    key then fetch time, so the latest response of each key wins."""
    loaded = {r[0] for r in db.execute("SELECT path FROM raw_loaded")}
    counts: dict[str, int] = {}
    for endpoint, fn in (("wallet_trades", load_trades_page), ("top_traders", load_top_traders),
                         ("tokens_multi", load_tokens), ("coins", load_coin),
                         ("timing", load_timing), ("transfers", load_transfers)):
        n = 0
        for p in raw.iter_files(root, SOURCE, endpoint):
            if str(p.relative_to(root)) in loaded:
                continue
            fn(db, raw.read(p))
            mark(db, p, root)
            n += 1
        counts[endpoint] = n
    db.commit()
    return counts
