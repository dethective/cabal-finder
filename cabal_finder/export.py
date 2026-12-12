"""Results → the JSON the page draws (web/cabal.js). Same shape and the same clean-up as the production
Worker (production/cabal.ts): https-only images, rounded dollars, Solana-format wallets only."""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

from cabal_finder import analyse as A

_WALLET = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


def _https(v: Any, n: int = 512) -> str | None:
    return v if isinstance(v, str) and v.startswith("https://") and len(v) <= n and not re.search(r"[\"'<>\s]", v) else None


def _round(v: Any) -> float | None:
    return round(v, 2) if isinstance(v, (int, float)) else None


def _int(v: Any) -> int | None:
    return round(v) if isinstance(v, (int, float)) else None


def _str(v: Any, n: int = 64) -> str | None:
    return v[:n] if isinstance(v, str) else None


def page_data(res: A.Result, *, name: str | None = None, avatar: str | None = None) -> dict[str, Any]:
    """One wallet's results as the page reads them."""
    k, w = res.kol, res.kol["kol_wallet"]
    trades: dict[str, list[dict[str, Any]]] = {}
    for t in res.tokens:
        if _WALLET.match(t["wallet"]):
            trades.setdefault(t["wallet"], []).append({
                "mint": str(t["mint"])[:64], "pnl": _round(t["pnl_usd"]), "timing": _str(t["timing"], 24),
                "first_buy": _int(t["first_buy_at"]), "last_sell": _int(t["last_sell_at"])})
    return {
        "kol": {"wallet": w, "name": name or f"{w[:4]}…{w[-4:]}", "avatar": _https(avatar),
                "status": k["status"], "window_from": k["window_from"], "window_to": k["window_to"],
                "tokens_kept": k["tokens_kept"], "cowinners": k["cowinners"], "computed_at": k["computed_at"]},
        "wallets": [{
            "wallet": r["wallet"], "rank": r["rank"], "wins": r["wins"], "pnl": _round(r["pnl_usd"]),
            "lead_s": _int(r["median_lead_s"]),
            "known": {"handle": _str(r["known_handle"]), "x": _str(r["known_x_handle"]),
                      "avatar": _https(r.get("known_avatar"))} if r["known_handle"] else None,
        } for r in res.wallets if _WALLET.match(r["wallet"])],
        "tokens": {str(t["mint"])[:64]: {"symbol": _str(t["symbol"], 32), "name": _str(t["name"]),
                                         "image": _https(t["image_url"]), "kol_first_buy": _int(t["kol_first_buy_at"])}
                   for t in res.kol_tokens},
        "trades": trades,
        "meta": {**{key: str(v) for key, v in A.PARAMS.items()},
                 "data_source": "CoinGecko On-Chain API", "exported_at": int(time.time() * 1000),
                 "dropped": {"hft": k["dropped_hft"], "breadth": k["dropped_breadth"], "relayers": k["dropped_relayers"]},
                 "tokens_traded": k["tokens_traded"], "tokens_excluded": k["tokens_excluded"],
                 "tokens_older": k["tokens_older"], "swaps": k["swaps"]},
    }


def write(doc: dict[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, separators=(",", ":")))
    os.replace(tmp, path)
    return path
