"""Raw responses: immutable, append-only, the API cache.

Layout: data/raw/<source>/<endpoint>/dt=YYYY-MM-DD/<key>__<fetched_ms>.json.gz
Each file is {"fetched_at": <epoch s>, "params": {...}, "body": <raw JSON>}.
Nothing edits these; the SQLite tables can always be rebuilt from them.
"""
from __future__ import annotations

import gzip
import json
import os
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_SAFE = re.compile(r"[^A-Za-z0-9_.-]")


def _key(key: str) -> str:
    return _SAFE.sub("_", key)[:120]


def write(root: Path, source: str, endpoint: str, key: str, body: Any, *,
          fetched_at: float, params: dict[str, Any] | None = None) -> Path:
    day = datetime.fromtimestamp(fetched_at, UTC).strftime("%Y-%m-%d")
    p = root / source / endpoint / f"dt={day}" / f"{_key(key)}__{int(fetched_at * 1000)}.json.gz"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with gzip.open(tmp, "wt") as f:
        json.dump({"fetched_at": fetched_at, "params": params or {}, "body": body}, f)
    os.replace(tmp, p)  # atomic: a crash never leaves a half-written raw file
    return p


def read(path: Path) -> dict[str, Any]:
    with gzip.open(path, "rt") as f:
        return json.load(f)


def iter_files(root: Path, source: str, endpoint: str) -> Iterator[Path]:
    """Every raw file of an endpoint, oldest partition first."""
    base = root / source / endpoint
    if not base.exists():
        return
    for part in sorted(base.iterdir()):
        yield from sorted(part.glob("*.json.gz"))


def key_of(path: Path) -> str:
    return path.name.rsplit("__", 1)[0]
