"""Optional names for wallets (who is who): a CSV with columns wallet,handle[,x_handle][,avatar].

On dethective.com the names come from KOLlector's directory of KOL wallets. Here you bring your own list;
without one, co-winners show as short addresses. A name is a match on the address, never a claim about
who controls a wallet.
"""
from __future__ import annotations

import csv
from pathlib import Path

from cabal_finder.export import _WALLET, _https


def load(path: Path | None) -> dict[str, tuple[str, str, str | None, str | None]]:
    """address -> (handle, platform, x_handle, avatar), the `who` map the analysis takes."""
    if not path:
        return {}
    out: dict[str, tuple[str, str, str | None, str | None]] = {}
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            w, h = (r.get("wallet") or "").strip(), (r.get("handle") or "").strip()
            if _WALLET.match(w) and h:
                out[w] = (h[:64], "csv", (r.get("x_handle") or "").strip().lstrip("@")[:64] or None,
                          _https((r.get("avatar") or "").strip()))
    return out
