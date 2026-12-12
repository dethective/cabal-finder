"""Who made money alongside a wallet: pure computation over the local tables (no network).
This is the exact analysis behind dethective.com/tailers/<caller>/cabal (docs/methodology.md).

Rules:
- window: the KOL's swaps over the last WINDOW_DAYS;
- tokens kept: by the KOL's buy volume, largest first, until VOLUME_SHARE of its buy volume is covered,
  at most MAX_TOKENS, none under MIN_TOKEN_BUY_USD;
- a co-trader is a wallet in the top 50 (CoinGecko top_traders) of a kept token; a "win" has pnl > 0;
- kept co-winners: MIN_WINS+ wins, median buys+sells per winning token < HFT_MEDIAN_TRADES, in the top 50 of
  at most BREADTH_MAX_SHARE of the pool's other tokens (only applied once the pool has MIN_POOL_TOKENS),
  and not one of the KOL's own other wallets (--own).
"""
from __future__ import annotations

import json
import re
import sqlite3
import statistics as st
from dataclasses import dataclass, field
from typing import Any

BASE_TOKENS = frozenset({
    "So11111111111111111111111111111111111111112",   # wSOL
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",  # USDT
})
# Not memecoins: a co-winner on these is a stock / blue-chip holder, not someone trading alongside the KOL.
# CoinGecko categories first (listed tokens), then a name rule for the unlisted ones.
EXCLUDED_CATEGORIES = frozenset({
    "Tokenized Stocks", "Tokenized Assets", "Real World Assets (RWA)", "BackedFi xStocks Ecosystem",
    "Liquid Staking Tokens", "Liquid Staking", "Liquid Staked SOL", "Wrapped-Tokens", "Bridged-Tokens",
    "Stablecoins", "USD Stablecoin", "Fiat-backed Stablecoin",
    "Exchange-based Tokens", "Centralized Exchange (CEX) Token",
})
EXCLUDED_NAME = re.compile(r"xStock|Backpack Securities|PreStocks|\bWrapped\b|\bStaked\b|\(Wormhole\)|"
                           r"\bBridged\b|Tokenized", re.I)
METRIC_VERSION = "v1"
WINDOW_DAYS = 30
MAX_TOKENS = 100
VOLUME_SHARE = 2 / 3
MIN_TOKEN_BUY_USD = 300.0
MIN_WINS = 2
HFT_MEDIAN_TRADES = 100
BREADTH_MAX_SHARE = 0.10
MIN_POOL_TOKENS = 100
POOL_DAYS = 14             # top_traders fetched this recently form the breadth pool
TOP_TRADERS_TTL_S = 24 * 3600
TIMING_TOP = 60            # co-winners per KOL that get the first-buy / last-sell lookup
TIMING_MAX_CALLS = 600
TIMING_HALF_WINDOW_S = 15 * 86400
RELAYER_CHECKS = 1         # one token it bought, with no transfer in or out in that window, marks a relayer

PARAMS = {"metric_version": METRIC_VERSION, "window_days": WINDOW_DAYS, "max_tokens": MAX_TOKENS,
          "volume_share": round(VOLUME_SHARE, 4), "min_token_buy_usd": MIN_TOKEN_BUY_USD, "min_wins": MIN_WINS,
          "hft_median_trades": HFT_MEDIAN_TRADES, "breadth_max_share": BREADTH_MAX_SHARE,
          "min_pool_tokens": MIN_POOL_TOKENS, "timing_top": TIMING_TOP,
          "pnl": "realized PnL only (CoinGecko top_traders)",
          "relayers": "dropped: trades of a token but no transfer of it in or out in that window (CoinGecko transfers)",
          "tokens": "launched inside the window only (top pool created after window_from, KOL did not sell first)",
          "excluded_categories": ", ".join(sorted(EXCLUDED_CATEGORIES))}


def positions(db: sqlite3.Connection, wallet: str, wfrom_ms: int, wto_ms: int) -> dict[str, dict[str, Any]]:
    pos: dict[str, dict[str, Any]] = {}
    for buy, mint, ts, vol in db.execute(
            "SELECT buy, mint, ts, volume_usd FROM swaps WHERE wallet=? AND ts BETWEEN ? AND ?",
            (wallet, wfrom_ms, wto_ms)):
        p = pos.setdefault(mint, {"buy_usd": 0.0, "sell_usd": 0.0, "buys": 0, "sells": 0,
                                  "first_buy": None, "first_sell": None, "last_sell": None})
        if buy:
            p["buy_usd"] += vol or 0
            p["buys"] += 1
            p["first_buy"] = ts if p["first_buy"] is None else min(p["first_buy"], ts)
        else:
            p["sell_usd"] += vol or 0
            p["sells"] += 1
            p["last_sell"] = ts if p["last_sell"] is None else max(p["last_sell"], ts)
            p["first_sell"] = ts if p["first_sell"] is None else min(p["first_sell"], ts)
    return pos


def held_before(p: dict[str, Any]) -> bool:
    """The KOL sold before its first buy in the window: it already held the token, so its first buy is unknown."""
    return p["first_sell"] is not None and (p["first_buy"] is None or p["first_sell"] < p["first_buy"])


def excluded(db: sqlite3.Connection, mints: list[str], window_from: int | None = None,
             pos: dict[str, dict[str, Any]] | None = None) -> dict[str, str]:
    """mint -> reason, for tokens left out: not memecoins (categories / name), launched before the window
    (top pool older than window_from), or already held by the KOL when the window starts."""
    out: dict[str, str] = {m: "held_before" for m in mints if pos and m in pos and held_before(pos[m])}
    for i in range(0, len(mints), 500):
        chunk = mints[i:i + 500]
        for mint, name, cats, created in db.execute(
                f"""SELECT t.mint, t.name, c.categories, t.pool_created_at FROM tokens t LEFT JOIN coins c USING (coin_id)
                    WHERE t.mint IN ({','.join('?' * len(chunk))})""", chunk):
            hit = sorted(EXCLUDED_CATEGORIES.intersection(json.loads(cats or "[]")))
            if hit:
                out[mint] = hit[0]
            elif name and EXCLUDED_NAME.search(name):
                out[mint] = "name"
            elif window_from is not None and created is not None and created < window_from:
                out.setdefault(mint, "older")
    return out


def pick(pos: dict[str, dict[str, Any]], skip: dict[str, str] | None = None) -> list[str]:
    """The KOL's biggest buys covering VOLUME_SHARE of its buy volume; `skip` tokens count nowhere."""
    skip = skip or {}
    total = sum(p["buy_usd"] for m, p in pos.items() if m not in skip)
    kept, cum = [], 0.0
    for m in sorted((m for m in pos if pos[m]["buys"] and m not in skip), key=lambda m: -pos[m]["buy_usd"]):
        if len(kept) >= MAX_TOKENS or cum >= VOLUME_SHARE * total or pos[m]["buy_usd"] < MIN_TOKEN_BUY_USD:
            break
        kept.append(m)
        cum += pos[m]["buy_usd"]
    return kept


def timing_state(t: tuple | None, kol_first_buy: int | None, tt_buy_count: int) -> tuple[str | None, int | None]:
    """(state, lead_ms). t = (buys, first_buy_at) from silver timing, None = not looked up."""
    if t is None or kol_first_buy is None:
        return None, None
    buys, first_buy = t
    if buys:
        lead = first_buy - kol_first_buy
        return ("before" if lead < 0 else "after"), lead
    return ("no_buy" if tt_buy_count == 0 else "outside_window"), None


def relayer_status(db: sqlite3.Connection) -> tuple[set[str], set[str]]:
    """(relayers, verified traders) from the transfer checks: a relayer has trades of a token in a window but
    no transfer of it in or out there (the tokens went to someone else); a verified trader received a token it bought."""
    rel, ver = set(), set()
    for w, mx_in, mx_out, n in db.execute(
            "SELECT wallet, max(inbound), max(outbound), count(*) FROM transfer_checks GROUP BY wallet"):
        if mx_in > 0:
            ver.add(w)
        elif mx_out == 0 and n >= RELAYER_CHECKS:
            rel.add(w)
    return rel, ver


@dataclass
class Result:
    kol: dict[str, Any]
    kol_tokens: list[dict[str, Any]] = field(default_factory=list)
    wallets: list[dict[str, Any]] = field(default_factory=list)
    tokens: list[dict[str, Any]] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    pos: dict[str, dict[str, Any]] = field(default_factory=dict)


def analyse(db: sqlite3.Connection, kol: dict[str, Any], *, own_wallets: set[str],
            who: dict[str, tuple[str, str, str | None, str | None]], now_s: float) -> Result:
    """kol: a `kols` row as dict. who: address -> (handle, platform, x_handle, avatar) for named wallets."""
    w = kol["kol_wallet"]
    pos = positions(db, w, kol["window_from"], kol["window_to"])
    skip = excluded(db, list(pos), kol["window_from"], pos)
    kept = pick(pos, skip)
    marks = ",".join("?" * len(kept))
    status = "no_trades" if not pos else ("truncated" if kol.get("truncated") else "ok")
    res = Result(kol={}, kept=kept, pos=pos)

    fetch_ok = {m for m, ok in db.execute(
        f"SELECT mint, ok FROM top_trader_fetches WHERE mint IN ({marks})", kept) if ok} \
        if kept else set()
    apps: dict[str, dict[str, tuple]] = {}
    kol_rows: dict[str, tuple] = {}
    for m in kept:
        if m not in fetch_ok:
            continue
        # profit = REALIZED PnL only (money taken out), so a "win" is a realized gain
        for row in db.execute("""SELECT wallet, coalesce(realized_pnl_usd, 0), realized_pnl_usd, buy_count, sell_count,
                                        buy_usd, sell_usd FROM top_traders WHERE mint=?""", (m,)):
            if row[0] == w:
                kol_rows[m] = row
            elif row[0] not in own_wallets:
                apps.setdefault(row[0], {})[m] = row

    pool_since = now_s - POOL_DAYS * 86400
    not_kept = f"mint NOT IN ({marks})" if kept else "1"
    pool_n = db.execute(f"SELECT count(*) FROM top_trader_fetches WHERE ok=1 AND fetched_at>=? AND {not_kept}",
                        (pool_since, *kept)).fetchone()[0]
    timing = {(r[0], r[1]): (r[2], r[3]) for r in db.execute(
        f"SELECT wallet, mint, buys, first_buy_at FROM timing WHERE mint IN ({marks})",
        kept)} if kept else {}

    relayers, verified = relayer_status(db)
    dropped_hft = dropped_breadth = dropped_relayers = 0
    for addr, v in apps.items():
        wins = [m for m in kept if m in v and v[m][1] > 0]
        if len(wins) < MIN_WINS:
            continue
        if addr in relayers:
            dropped_relayers += 1
            continue
        med = st.median(v[m][3] + v[m][4] for m in wins)
        if med >= HFT_MEDIAN_TRADES:
            dropped_hft += 1
            continue
        breadth = db.execute(
            f"""SELECT count(*) FROM top_traders t JOIN top_trader_fetches f USING (mint)
                WHERE t.wallet=? AND f.ok=1 AND f.fetched_at>=? AND t.{not_kept}""",
            (addr, pool_since, *kept)).fetchone()[0]
        if pool_n >= MIN_POOL_TOKENS and breadth > BREADTH_MAX_SHARE * pool_n:
            dropped_breadth += 1
            continue
        states, leads, token_rows = [], [], []
        for m in wins:
            r = v[m]
            state, lead = timing_state(timing.get((addr, m)), pos[m]["first_buy"], r[3])
            t = db.execute("SELECT first_buy_at, last_sell_at FROM timing WHERE wallet=? AND mint=?",
                           (addr, m)).fetchone() if state else None
            states.append(state)
            if lead is not None:
                leads.append(lead)
            token_rows.append({"kol_wallet": w, "wallet": addr, "mint": m, "pnl_usd": r[1], "realized_pnl_usd": r[2],
                               "buy_count": r[3], "sell_count": r[4], "buy_usd": r[5], "sell_usd": r[6],
                               "timing": state, "first_buy_at": t[0] if t else None,
                               "last_sell_at": t[1] if t else None})
        k = who.get(addr)
        res.wallets.append({
            "kol_wallet": w, "wallet": addr, "rank": 0, "wins": len(wins), "appearances": len(v),
            "pnl_usd": sum(v[m][1] for m in wins), "realized_pnl_usd": sum(v[m][2] or 0 for m in wins),
            "kol_pnl_same_usd": sum(kol_rows[m][1] for m in wins if m in kol_rows) if any(
                m in kol_rows for m in wins) else None,
            "median_trades": med, "no_buy_wins": sum(1 for m in wins if v[m][3] == 0),
            "timing_checked": sum(1 for s in states if s), "bought_before": states.count("before"),
            "bought_after": states.count("after"), "outside_window": states.count("outside_window"),
            "median_lead_s": round(st.median(leads) / 1000) if leads else None,
            "breadth_tokens": breadth, "pool_tokens": pool_n, "verified": int(addr in verified),
            "known_handle": k[0] if k else None, "known_platform": k[1] if k else None,
            "known_x_handle": k[2] if k else None, "known_avatar": k[3] if k and len(k) > 3 else None})
        res.tokens += token_rows

    res.wallets.sort(key=lambda r: (-r["wins"], -r["pnl_usd"], r["wallet"]))
    for i, r in enumerate(res.wallets, 1):
        r["rank"] = i
    cw_per_mint: dict[str, int] = {}
    for t in res.tokens:
        cw_per_mint[t["mint"]] = cw_per_mint.get(t["mint"], 0) + 1

    meta = {m: (s, n, i) for m, s, n, i in db.execute(
        f"SELECT mint, symbol, name, image_url FROM tokens WHERE mint IN ({marks})",
        kept)} if kept else {}
    for rank, m in enumerate(kept, 1):
        p, s = pos[m], meta.get(m, (None, None, None))
        res.kol_tokens.append({
            "kol_wallet": w, "mint": m, "symbol": s[0], "name": s[1], "image_url": s[2],
            "kol_buy_usd": p["buy_usd"], "kol_sell_usd": p["sell_usd"], "kol_first_buy_at": p["first_buy"],
            "kol_last_sell_at": p["last_sell"], "kol_pnl_usd": kol_rows[m][1] if m in kol_rows else None,
            "volume_rank": rank, "cowinners": cw_per_mint.get(m, 0)})

    res.kol = {
        "kol_wallet": w, "handle": kol.get("handle"), "platform": kol.get("platform"),
        "x_handle": kol.get("x_handle"), "window_from": kol["window_from"], "window_to": kol["window_to"],
        "status": status, "trade_pages": kol.get("trade_pages"),
        "swaps": sum(p["buys"] + p["sells"] for p in pos.values()), "tokens_traded": len(pos),
        "buy_usd_total": sum(p["buy_usd"] for p in pos.values()), "tokens_excluded": sum(1 for r in skip.values() if r not in ("older", "held_before")),
        "tokens_older": sum(1 for r in skip.values() if r in ("older", "held_before")),
        "tokens_kept": len(kept),
        "buy_usd_excluded": sum(pos[m]["buy_usd"] for m, r in skip.items() if r not in ("older", "held_before")),
        "buy_usd_kept": sum(pos[m]["buy_usd"] for m in kept), "tokens_failed": len(kept) - len(fetch_ok),
        "kol_in_top50": len(kol_rows), "top50_wallets": len(apps), "dropped_hft": dropped_hft,
        "dropped_breadth": dropped_breadth, "dropped_relayers": dropped_relayers, "cowinners": len(res.wallets),
        "computed_at": int(kol["analysed_at"] * 1000)}
    return res
