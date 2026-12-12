"""Fetch step: CoinGecko → raw cache → SQLite tables, for one wallet. The raw files double as the cache:

- KOL swaps come in 7-day blocks aligned to Monday 00:00 UTC. A block fetched complete more than
  CLOSED_GRACE_S after it ended is never fetched again; the open block is re-fetched after OPEN_FRESH_S.
- top_traders: shared by every KOL, re-fetched after TOP_TRADERS_TTL_S.
- token metadata: once.
- timing (a co-winner's swaps on one token, ±15 days around the KOL's first buy): final once that window
  has closed, else re-fetched after TOP_TRADERS_TTL_S.
"""
from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from cabal_finder import analyse as A
from cabal_finder import coingecko as cg
from cabal_finder import raw
from cabal_finder import store as stage
from cabal_finder.store import SOURCE

WEEK = 7 * 86400
MONDAY0 = 4 * 86400          # 1970-01-05 00:00 UTC was a Monday
CLOSED_GRACE_S = 3600        # indexer lag: a block is final only once fetched this long after it ended
OPEN_FRESH_S = 3600
MAX_PAGES_PER_BLOCK = 200    # 60k swaps a week; Cupsey does ~8k
TIMING_MAX_PAGES = 5


def blocks(frm_s: int, to_s: int) -> list[tuple[int, int]]:
    start = frm_s - (frm_s - MONDAY0) % WEEK
    out = []
    while start <= to_s:
        out.append((start, start + WEEK - 1))
        start += WEEK
    return out


def _store(db: sqlite3.Connection, root: Path, endpoint: str, key: str, body: Any, params: dict[str, Any],
           loader: Callable[[sqlite3.Connection, dict[str, Any]], Any]) -> None:
    t = time.time()
    p = raw.write(root, SOURCE, endpoint, key, body, fetched_at=t, params=params)
    loader(db, {"fetched_at": t, "params": params, "body": body})
    stage.mark(db, p, root)
    db.commit()


def fetch_trades(db: sqlite3.Connection, f: cg.Fetcher, root: Path, wallet: str, frm_s: int,
                 now_s: int) -> tuple[int, bool]:
    """Every block covering [frm_s, now_s]; returns (pages, truncated) over those blocks."""
    pages, truncated = 0, False
    for bf, nominal_end in blocks(frm_s, now_s):
        row = db.execute("SELECT closed, pages, truncated, fetched_at FROM trade_blocks WHERE wallet=? AND block_from=?",
                         (wallet, bf)).fetchone()
        if row and ((row[0] and row[3] > nominal_end + CLOSED_GRACE_S)
                    or (not row[0] and nominal_end > now_s and now_s - row[3] < OPEN_FRESH_S)):
            pages += row[1]
            truncated |= bool(row[2])
            continue
        req_to = min(nominal_end, now_s)
        for page, _params, body, last in cg.wallet_trades(f, wallet, bf, req_to, max_pages=MAX_PAGES_PER_BLOCK):
            cut = bool(last and (body.get("meta") or {}).get("next_cursor"))
            params = {"wallet": wallet, "block_from": bf, "to": req_to, "closed": req_to == nominal_end,
                      "page": page, "last": last, "truncated": cut}
            _store(db, root, "wallet_trades", f"{wallet}_{bf}_p{page:04d}", body, params, stage.load_trades_page)
            pages += 1
            truncated |= cut
    return pages, truncated


def fetch_top_traders(db: sqlite3.Connection, f: cg.Fetcher, root: Path, mints: list[str], now_s: float) -> int:
    fresh = {m for (m,) in db.execute("SELECT mint FROM top_trader_fetches WHERE fetched_at>=?",
                                      (now_s - A.TOP_TRADERS_TTL_S,))}
    n = 0
    for m in mints:
        if m in fresh:
            continue
        try:
            body = cg.top_traders(f, m)
            if body is None:
                body = {"error": "404"}
        except cg.ClientError as e:  # e.g. tokens created before Sep 2023
            body = {"error": f"{e.status}: {e.body}"}
        _store(db, root, "top_traders", m, body, {"mint": m}, stage.load_top_traders)
        n += 1
    return n


def fetch_tokens(db: sqlite3.Connection, f: cg.Fetcher, root: Path, mints: list[str]) -> int:
    known = {m for (m,) in db.execute("SELECT mint FROM tokens")}
    todo = [m for m in mints if m not in known]
    for i in range(0, len(todo), cg.MULTI_MAX):
        chunk = todo[i:i + cg.MULTI_MAX]
        try:
            body = cg.tokens_multi(f, chunk) or {"data": []}
        except cg.ClientError:
            body = {"data": []}
        _store(db, root, "tokens_multi", f"{chunk[0]}_{len(chunk)}", body, {"mints": chunk}, stage.load_tokens)
    return (len(todo) + cg.MULTI_MAX - 1) // cg.MULTI_MAX


def fetch_coins(db: sqlite3.Connection, f: cg.Fetcher, root: Path, mints: list[str]) -> int:
    """Categories of the listed ones among `mints` (once per coin id, shared by every KOL)."""
    marks = ",".join("?" * len(mints))
    todo = [c for (c,) in db.execute(
        f"""SELECT DISTINCT t.coin_id FROM tokens t LEFT JOIN coins c USING (coin_id)
            WHERE t.mint IN ({marks}) AND t.coin_id IS NOT NULL AND c.coin_id IS NULL""", mints)] if mints else []
    for cid in todo:
        try:
            body = cg.coin(f, cid) or {}
        except cg.ClientError:
            body = {}
        body = {"id": cid, "categories": body.get("categories") or []}  # the rest is large and unused
        _store(db, root, "coins", cid, body, {"coin_id": cid}, stage.load_coin)
    return len(todo)


def pick_memecoins(db: sqlite3.Connection, f: cg.Fetcher, root: Path, pos: dict[str, Any],
                   window_from: int) -> list[str]:
    """Pick, learn what the picked tokens are, drop excluded ones, pick again, until nothing new is learned."""
    kept: list[str] = []
    for _ in range(10):
        kept = A.pick(pos, A.excluded(db, list(pos), window_from, pos))
        if not (fetch_tokens(db, f, root, kept) + fetch_coins(db, f, root, kept)):
            break
    return kept


def timing_due(db: sqlite3.Connection, wallet: str, mint: str, now_s: float) -> bool:
    row = db.execute("SELECT closed, window_to, fetched_at FROM timing WHERE wallet=? AND mint=?",
                     (wallet, mint)).fetchone()
    if row is None:
        return True
    closed, wto, fetched = row
    return not ((closed and fetched > wto + CLOSED_GRACE_S) or (not closed and now_s - fetched < A.TOP_TRADERS_TTL_S))


def fetch_timing(db: sqlite3.Connection, f: cg.Fetcher, root: Path, wallet: str, mint: str,
                 kol_first_buy_ms: int, now_s: int) -> None:
    half = A.TIMING_HALF_WINDOW_S - 60  # the API's limit is 30 days, stay just under
    frm, nominal_to = kol_first_buy_ms // 1000 - half, kol_first_buy_ms // 1000 + half
    to = min(nominal_to, now_s)
    pages = [body for _p, _params, body, _last in
             cg.wallet_trades(f, wallet, frm, to, token=mint, max_pages=TIMING_MAX_PAGES)]
    params = {"wallet": wallet, "mint": mint, "from": frm, "to": to, "closed": to == nominal_to}
    _store(db, root, "timing", f"{wallet}_{mint}", {"pages": pages}, params, stage.load_timing)


def fetch_transfer_check(db: sqlite3.Connection, f: cg.Fetcher, root: Path, wallet: str, mint: str,
                         frm_s: int, to_s: int) -> bool:
    """One relayer check (stored only on success: an API error must not look like "no transfers")."""
    try:
        body = cg.wallet_transfers(f, wallet, mint, frm_s, to_s)
    except cg.ClientError:
        return False
    if body is None:
        return False
    params = {"wallet": wallet, "mint": mint, "from": frm_s, "to": to_s}
    _store(db, root, "transfers", f"{wallet}_{mint}", body, params, stage.load_transfers)
    return True


def check_relayers(db: sqlite3.Connection, f: cg.Fetcher, root: Path, res: A.Result) -> int:
    """Transfer checks for the top wallets not classified yet, on tokens with a known buy window."""
    rel, ver = A.relayer_status(db)
    calls = 0
    for wrow in res.wallets[:A.TIMING_TOP]:
        addr = wrow["wallet"]
        if addr in rel or addr in ver:
            continue
        wins = {t["mint"] for t in res.tokens if t["wallet"] == addr}
        done = {m for (m,) in db.execute("SELECT mint FROM transfer_checks WHERE wallet=?", (addr,))}
        cands = [r for r in db.execute("SELECT mint, window_from, window_to FROM timing WHERE wallet=? AND buys>0",
                                       (addr,)) if r[0] in wins and r[0] not in done]
        for mint, wf, wt in cands[:max(0, A.RELAYER_CHECKS - len(done))]:
            if fetch_transfer_check(db, f, root, addr, mint, wf, wt):
                calls += 1
                if db.execute("SELECT inbound FROM transfer_checks WHERE wallet=? AND mint=?", (addr, mint)).fetchone()[0]:
                    break  # verified trader, one check is enough
    return calls


def analyse_kol(db: sqlite3.Connection, f: cg.Fetcher, root: Path, wallet: str, *, name: str | None = None,
                own_wallets: set[str] | None = None, who: dict[str, tuple] | None = None,
                now_s: int | None = None, log: Callable[[str], None] = lambda m: None) -> tuple[A.Result, dict[str, Any]]:
    """Everything for one wallet: its swaps, the memecoins it traded most, their top traders, timing and
    relayer checks for the top co-winners. `who`: address -> (handle, platform, x_handle, avatar) to name
    wallets; `own_wallets`: the wallet's other addresses, never listed as co-winners."""
    now_s = now_s or int(time.time())
    r0, t0 = f.requests, time.time()
    frm_s = now_s - A.WINDOW_DAYS * 86400
    log(f"swaps of {wallet[:4]}…{wallet[-4:]}, last {A.WINDOW_DAYS} days")
    pages, truncated = fetch_trades(db, f, root, wallet, frm_s, now_s)
    db.execute("INSERT OR REPLACE INTO kols VALUES (?,?,?,?,?,?,?,?,?,?,?)",
               (wallet, name, None, None, None, frm_s * 1000, now_s * 1000, pages,
                int(truncated), now_s, "cli"))
    db.commit()
    row = kol_row(db, wallet)
    pos = A.positions(db, wallet, row["window_from"], row["window_to"])
    log(f"  {sum(p['buys'] + p['sells'] for p in pos.values())} swaps over {len(pos)} tokens ({pages} pages)")
    kept = pick_memecoins(db, f, root, pos, row["window_from"])
    log(f"  {len(kept)} memecoins kept (launched in the window, by buy volume); top 50 traders of each")
    fetch_top_traders(db, f, root, kept, now_s)

    kw = {"own_wallets": (own_wallets or set()) | {wallet}, "who": who or {}, "now_s": now_s}
    res = A.analyse(db, row, **kw)
    calls = checks = 0
    for _ in range(4):  # dropping relayers promotes new wallets into the top: repeat until nothing new
        new = 0
        for wrow in res.wallets[:A.TIMING_TOP]:
            for t in res.tokens:
                if t["wallet"] != wrow["wallet"] or calls >= A.TIMING_MAX_CALLS:
                    continue
                fb = res.pos[t["mint"]]["first_buy"]
                if fb is not None and timing_due(db, t["wallet"], t["mint"], now_s):
                    fetch_timing(db, f, root, t["wallet"], t["mint"], fb, now_s)
                    calls += 1
                    new += 1
        if new:
            log(f"  first buy / last sell of the top co-winners: {calls} lookups so far")
        n = check_relayers(db, f, root, A.analyse(db, row, **kw) if new else res)
        checks += n
        new += n
        if not new:
            break
        res = A.analyse(db, row, **kw)
    return res, {"wallet": wallet, "handle": name, "pages": pages, "kept": len(res.kept),
                 "cowinners": len(res.wallets), "status": res.kol["status"], "timing_calls": calls, "relayer_checks": checks,
                 "relayers": res.kol["dropped_relayers"],
                 "requests": f.requests - r0, "seconds": round(time.time() - t0)}


def kol_row(db: sqlite3.Connection, wallet: str) -> dict[str, Any]:
    cur = db.execute("SELECT * FROM kols WHERE kol_wallet=?", (wallet,))
    cols = [c[0] for c in cur.description]
    r = cur.fetchone()
    return dict(zip(cols, r, strict=True)) if r else {}
