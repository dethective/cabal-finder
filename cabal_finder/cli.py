"""cabal-finder: which wallets made money on the same memecoins as a Solana wallet, and when they bought.

  cabal-finder serve [--port 8000]
      open the page in your browser: the bundled sample (no API key needed) and anything you analysed
  cabal-finder analyse WALLET [--name NAME] [--avatar URL] [--names names.csv] [--own W2,W3]
                              [--rpm 400] [--max-requests 3000]
      fetch from the CoinGecko API (COINGECKO_API_KEY in .env), analyse, write out/<WALLET>.json
  cabal-finder rebuild
      reload data/cabal.db from the raw responses in data/raw (no API calls)
"""
from __future__ import annotations

import argparse
import contextlib
import json
import sys
import time
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlsplit

from cabal_finder import coingecko as cg
from cabal_finder import export, fetch, names, store
from cabal_finder.export import _WALLET

ROOT = Path(__file__).resolve().parent.parent     # the repository: web/ and sample/ live here
DATA = Path("data")                               # cache and tables, relative to where you run it
OUT = Path("out")


def cmd_analyse(a: argparse.Namespace) -> int:
    if not _WALLET.match(a.wallet):
        sys.exit(f"not a Solana wallet address: {a.wallet!r}")
    own = {w.strip() for w in (a.own or "").split(",") if w.strip()}
    if bad := [w for w in own if not _WALLET.match(w)]:
        sys.exit(f"--own: not Solana wallet addresses: {bad}")
    f = cg.Fetcher(cg.api_key(), rpm=a.rpm, max_requests=a.max_requests, log_file=DATA / "requests.jsonl")
    db = store.connect(DATA / "cabal.db")
    t0 = time.time()
    try:
        res, s = fetch.analyse_kol(db, f, DATA / "raw", a.wallet, name=a.name, own_wallets=own,
                                   who=names.load(Path(a.names) if a.names else None), log=print)
    except cg.BudgetExhausted as e:
        sys.exit(f"stopped: {e}. Everything fetched so far is cached; run again to continue.")
    except cg.ClientError as e:
        sys.exit(f"CoinGecko refused the request ({e}). Check COINGECKO_API_KEY and your plan.")
    path = export.write(export.page_data(res, name=a.name, avatar=a.avatar), OUT / f"{a.wallet}.json")
    k = res.kol
    print(f"\n{k['status']}: {k['cowinners']} co-winners on {k['tokens_kept']} memecoins "
          f"({k['dropped_relayers']} relayers, {k['dropped_hft']} high-frequency bots dropped)")
    print(f"{s['requests']} CoinGecko calls, {round(time.time() - t0)} s  →  {path}")
    print(f"view it:  cabal-finder serve   then open http://127.0.0.1:{a.port}/?data=out/{a.wallet}.json")
    return 0


def _available() -> list[dict[str, object]]:
    """The result files the page can open: the bundled sample first, then out/ (newest first)."""
    files = sorted((ROOT / "sample").glob("*.json")) + sorted(OUT.glob("*.json"), key=lambda p: -p.stat().st_mtime)
    out = []
    for p in files:
        try:
            k = json.loads(p.read_text())["kol"]
        except (ValueError, KeyError, OSError):
            continue
        rel = f"sample/{p.name}" if p.parent == ROOT / "sample" else f"out/{p.name}"
        out.append({"path": rel, "name": k.get("name"), "cowinners": k.get("cowinners")})
    return out


class Handler(SimpleHTTPRequestHandler):
    """web/ at /, plus read-only JSON from sample/ and out/; listens on 127.0.0.1 only."""

    def translate_path(self, path: str) -> str:
        p = urlsplit(path).path
        for prefix, base in (("/sample/", ROOT / "sample"), ("/out/", OUT.resolve())):
            if p.startswith(prefix):
                name = Path(p[len(prefix):]).name
                return str(base / name) if name.endswith(".json") else str(ROOT / "web" / "_none")
        return super().translate_path(path)

    def do_GET(self) -> None:  # noqa: N802
        if urlsplit(self.path).path == "/files.json":
            body = json.dumps(_available()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def log_message(self, fmt: str, *args: object) -> None:
        pass


def cmd_serve(a: argparse.Namespace) -> int:
    httpd = ThreadingHTTPServer(("127.0.0.1", a.port), partial(Handler, directory=str(ROOT / "web")))
    first = _available()
    url = f"http://127.0.0.1:{a.port}/" + (f"?data={quote(first[0]['path'])}" if first else "")
    print(f"Cabal Finder on {url}  (Ctrl-C to stop)")
    if not a.no_browser:
        webbrowser.open(url)
    with contextlib.suppress(KeyboardInterrupt):
        httpd.serve_forever()
    return 0


def cmd_rebuild(a: argparse.Namespace) -> int:
    db_path = DATA / "cabal.db"
    db_path.unlink(missing_ok=True)
    print(json.dumps(store.run(store.connect(db_path), DATA / "raw"), indent=1))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="cabal-finder", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    an = sub.add_parser("analyse", help="analyse a Solana wallet (needs COINGECKO_API_KEY)")
    an.add_argument("wallet")
    an.add_argument("--name", help="display name for this wallet")
    an.add_argument("--avatar", help="https URL of its avatar")
    an.add_argument("--names", help="CSV wallet,handle[,x_handle][,avatar] to name co-winners")
    an.add_argument("--own", help="the wallet's other addresses (comma-separated), never listed as co-winners")
    an.add_argument("--rpm", type=float, default=400, help="CoinGecko requests per minute (Analyst plan: 500)")
    an.add_argument("--max-requests", type=int, default=3000, help="stop after this many calls")
    an.add_argument("--port", type=int, default=8000, help=argparse.SUPPRESS)
    an.set_defaults(fn=cmd_analyse)
    sv = sub.add_parser("serve", help="open the page (bundled sample + your results)")
    sv.add_argument("--port", type=int, default=8000)
    sv.add_argument("--no-browser", action="store_true")
    sv.set_defaults(fn=cmd_serve)
    sub.add_parser("rebuild", help="reload data/cabal.db from data/raw").set_defaults(fn=cmd_rebuild)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
