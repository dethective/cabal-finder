"""Export shape (what web/cabal.js reads), names CSV, the API client's error model, the local server's paths."""
import json
import re
import time
from pathlib import Path

import pytest
from test_analyse import KOL, NOW, _silver

from cabal_finder import analyse as A
from cabal_finder import cli, export, fetch, names
from cabal_finder import coingecko as cg

ROOT = Path(__file__).resolve().parent.parent
W1 = "Winner1111111111111111111111111111111111111"


def test_page_data_shape_and_cleanup(tmp_path):
    db, mints = _silver(tmp_path)
    db.execute("UPDATE top_traders SET wallet=? WHERE wallet='Winner'", (W1,))
    db.execute("UPDATE timing SET wallet=? WHERE wallet='Winner'", (W1,))
    db.execute("UPDATE tokens SET image_url='http://insecure/x.png' WHERE mint=?", (mints[0],))
    res = A.analyse(db, fetch.kol_row(db, KOL), own_wallets={KOL, "Own"},
                    who={W1: ("<b>w</b>", "csv", None, "javascript:alert(1)")}, now_s=NOW)
    doc = export.page_data(res, name="kol", avatar="https://img.example/a.png")
    assert set(doc) == {"kol", "wallets", "tokens", "trades", "meta"}
    assert doc["kol"]["name"] == "kol" and doc["kol"]["avatar"] == "https://img.example/a.png"
    # only Solana-format wallets reach the page ("Gift" in the fixture is not an address)
    assert [w["wallet"] for w in doc["wallets"]] == [W1]
    w = doc["wallets"][0]
    assert w["known"] == {"handle": "<b>w</b>", "x": None, "avatar": None}   # non-https avatar dropped
    assert w["lead_s"] == -60 and w["wins"] == len(res.kept)
    assert doc["tokens"][mints[0]]["image"] is None                         # http image dropped
    assert doc["trades"][W1][0]["timing"] in ("before", None)
    assert doc["meta"]["data_source"] == "CoinGecko On-Chain API"
    assert export.page_data(res)["kol"]["name"] == f"{KOL[:4]}…{KOL[-4:]}"


def test_bundled_sample_is_well_formed():
    doc = json.loads((ROOT / "sample" / "cupsey.json").read_text())
    k = doc["kol"]
    assert k["cowinners"] == len(doc["wallets"]) > 0 and k["status"] in ("ok", "truncated")
    assert all(w["rank"] == i for i, w in enumerate(doc["wallets"], 1))
    assert all(t["mint"] in doc["tokens"] for ts in doc["trades"].values() for t in ts)
    text = (ROOT / "sample" / "cupsey.json").read_text()
    assert not re.search(r"CG-[A-Za-z0-9]{16,}", text) and "x-cg-pro-api-key" not in text   # no API key in the sample


def test_names_csv(tmp_path):
    p = tmp_path / "names.csv"
    p.write_text("wallet,handle,x_handle,avatar\n"
                 f"{W1},alice,@alice_x,https://img.example/a.png\n"
                 "not-a-wallet,bob,,\n"
                 f"{KOL},,,\n")
    assert names.load(p) == {W1: ("alice", "csv", "alice_x", "https://img.example/a.png")}
    assert names.load(None) == {}


def _fetcher(responses, **kw):
    calls, sleeps = [], []

    def get(url, headers, timeout):
        calls.append((url, headers))
        return responses.pop(0)

    f = cg.Fetcher("k" * 20, rpm=60_000, get=get, sleep=sleeps.append, **kw)
    return f, calls, sleeps


def test_fetcher_retries_429_then_succeeds_and_sends_the_key_as_a_header():
    f, calls, sleeps = _fetcher([(429, "slow down", {"Retry-After": "7"}), (200, '{"ok": 1}', {})])
    assert f.get_json("/x", {"a": 1, "b": None}, route="x") == {"ok": 1}
    assert 7 in sleeps   # Retry-After honoured (the rest are pacing sleeps)
    url, headers = calls[0]
    assert url.endswith("/x?a=1") and "k" * 20 not in url
    assert headers["x-cg-pro-api-key"] == "k" * 20


def test_fetcher_404_is_none_4xx_fails_fast_and_budget_stops():
    f, _, _ = _fetcher([(404, "", {})])
    assert f.get_json("/x", route="x") is None
    f, calls, _ = _fetcher([(401, "bad key", {})])
    with pytest.raises(cg.ClientError):
        f.get_json("/x", route="x")
    assert len(calls) == 1
    f, _, _ = _fetcher([(200, "{}", {})] * 3, max_requests=2)
    f.get_json("/x", route="x")
    f.get_json("/x", route="x")
    with pytest.raises(cg.BudgetExhausted):
        f.get_json("/x", route="x")


def test_api_key_never_from_an_empty_line(tmp_path, monkeypatch):
    monkeypatch.delenv("COINGECKO_API_KEY", raising=False)
    env = tmp_path / ".env"
    env.write_text("COINGECKO_API_KEY=\n")
    with pytest.raises(SystemExit):
        cg.api_key(env)
    env.write_text("COINGECKO_API_KEY='abc123'\n")
    assert cg.api_key(env) == "abc123"


def test_server_only_serves_json_from_sample_and_out(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    h = cli.Handler.__new__(cli.Handler)
    h.directory = str(ROOT / "web")
    assert h.translate_path("/sample/cupsey.json") == str(ROOT / "sample" / "cupsey.json")
    assert h.translate_path("/out/../../etc/passwd").endswith("_none")
    assert h.translate_path("/sample/../cabal_finder/cli.py").endswith("_none")
    assert h.translate_path("/out/x.json") == str(tmp_path / "out" / "x.json")
    files = cli._available()
    assert files[0]["path"] == "sample/cupsey.json" and files[0]["name"] == "cupsey"


def test_analyse_end_to_end_offline(tmp_path, monkeypatch):
    """The whole fetch → analyse → export path against canned CoinGecko responses (no network)."""
    monkeypatch.chdir(tmp_path)
    now = int(time.time())
    mint = "Mint111111111111111111111111111111111111111"
    other = "Pther11111111111111111111111111111111111111"   # base58: no 0, O, I or l
    swap = {"id": "s1", "attributes": {"kind": "buy", "to_token_address": mint,
                                        "from_token_address": "So11111111111111111111111111111111111111112",
                                        "block_timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 86400)),
                                        "volume_in_usd": "5000", "pool_dex": "pump-fun"}}
    mint2 = "Mint222222222222222222222222222222222222222"
    swap2 = {"id": "s2", "attributes": {**swap["attributes"], "to_token_address": mint2, "volume_in_usd": "4000"}}
    traders = lambda m: {"data": {"attributes": {"traders": [  # noqa: E731
        {"address": other, "realized_pnl_usd": "900", "unrealized_pnl_usd": "0", "total_buy_count": 1,
         "total_sell_count": 1, "total_buy_usd": "100", "total_sell_usd": "1000"}]}}}

    def get(url, headers, timeout):
        assert headers["x-cg-pro-api-key"] == "testkey1234567890"
        if "/trades" in url and "token=" not in url:
            return 200, json.dumps({"data": [swap, swap2], "meta": {}}), {}
        if "/trades" in url:
            return 200, json.dumps({"data": [], "meta": {}}), {}
        if "/top_traders" in url:
            return 200, json.dumps(traders(mint if mint in url else mint2)), {}
        if "/tokens/multi/" in url:
            return 200, json.dumps({"data": [{"attributes": {"address": m, "symbol": s, "name": s}} for m, s in
                                             ((mint, "AAA"), (mint2, "BBB"))]}), {}
        if "/transfers" in url:
            return 200, json.dumps({"data": [{"attributes": {"direction": "in"}}]}), {}
        return 404, "", {}

    monkeypatch.setenv("COINGECKO_API_KEY", "testkey1234567890")
    monkeypatch.setattr(cg, "_http_get", get)
    monkeypatch.setattr(cg.Fetcher, "__init__", _patched_init(get))
    assert cli.main(["analyse", KOL.replace("1", "2"), "--name", "kol"]) == 0
    out = list((tmp_path / "out").glob("*.json"))
    assert len(out) == 1
    doc = json.loads(out[0].read_text())
    assert doc["kol"]["name"] == "kol" and doc["kol"]["tokens_kept"] == 2
    assert [w["wallet"] for w in doc["wallets"]] == [other] and doc["wallets"][0]["wins"] == 2
    assert (tmp_path / "data" / "raw").exists() and (tmp_path / "data" / "cabal.db").exists()


def _patched_init(get):
    orig = cg.Fetcher.__init__

    def init(self, *a, **kw):
        orig(self, *a, **{**kw, "get": get, "sleep": lambda s: None})
    return init
