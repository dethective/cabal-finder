"""The analysis rules: token cut-off, weekly blocks, timing states, co-winner filters (synthetic data, no network).
Ported unchanged from the production pipeline's tests."""
import time

from cabal_finder import analyse as A
from cabal_finder import fetch
from cabal_finder import store as stage

KOL = "Ko1Wa11et111111111111111111111111111111111"
NOW = int(time.time())
DAY_MS = 86_400_000


def test_pick_volume_share_cap_and_floor():
    pos = {f"m{i}": {"buy_usd": v, "buys": 1} for i, v in enumerate([5000, 3000, 1000, 500, 250])}
    # total 9750; 2/3 = 6500 → m0 + m1 (8000) covers it
    assert A.pick(pos) == ["m0", "m1"]
    pos = {f"m{i}": {"buy_usd": 1000, "buys": 1} for i in range(300)}
    assert len(A.pick(pos)) == A.MAX_TOKENS
    assert A.pick({"a": {"buy_usd": 299, "buys": 1}}) == []
    assert A.pick({"a": {"buy_usd": 900, "buys": 0}}) == []  # sold only: no buy to compare against


def test_blocks_are_monday_aligned_and_cover_the_window():
    frm, to = NOW - 30 * 86400, NOW
    bs = fetch.blocks(frm, to)
    assert all((b - fetch.MONDAY0) % fetch.WEEK == 0 for b, _ in bs)
    assert bs[0][0] <= frm and bs[-1][1] >= to
    assert time.gmtime(bs[0][0]).tm_wday == 0


def test_timing_state():
    assert A.timing_state(None, 1000, 1) == (None, None)
    assert A.timing_state((2, 400), 1000, 2) == ("before", -600)
    assert A.timing_state((1, 1000), 1000, 1) == ("after", 0)
    assert A.timing_state((0, None), 1000, 0) == ("no_buy", None)
    assert A.timing_state((0, None), 1000, 3) == ("outside_window", None)


def _silver(tmp_path):
    db = stage.connect(tmp_path / "w.db")
    t0 = (NOW - 5 * 86400) * 1000
    mints = [f"mint{i}" for i in range(4)]
    for i, m in enumerate(mints):  # KOL buys each token, biggest first
        db.execute("INSERT INTO swaps VALUES (?,?,?,?,?,?,?)", (KOL, f"b{i}", t0 + i * 1000, 1, m, 5000 - i * 1000, "x"))
    db.execute("INSERT INTO kols VALUES (?,?,?,?,?,?,?,?,?,?,?)",
               (KOL, "kolname", "pump", "kolx", 7, t0 - 10 * DAY_MS, NOW * 1000, 1, 0, NOW, "test"))
    rows = []
    for m in mints:
        db.execute("INSERT INTO top_trader_fetches VALUES (?,?,1,50,NULL)", (m, NOW))
        rows += [(m, KOL, 10.0, 10.0, 1, 1, 100.0, 110.0),
                 (m, "Winner", 500.0, 500.0, 1, 1, 100.0, 600.0),     # wins on all 4
                 (m, "Hft", 900.0, 900.0, 300, 300, 1e4, 1e4),       # high frequency
                 (m, "Own", 50.0, 50.0, 1, 1, 1.0, 51.0)]            # the KOL's other wallet
    rows += [(mints[0], "Once", 70.0, 70.0, 1, 1, 1.0, 71.0),         # one win only
             (mints[0], "Gift", 30.0, 30.0, 0, 1, 0.0, 30.0), (mints[1], "Gift", 30.0, 30.0, 0, 1, 0.0, 30.0),
             (mints[0], "Paper", 900.0, 0.0, 1, 0, 100.0, 0.0), (mints[1], "Paper", 900.0, 0.0, 1, 0, 100.0, 0.0)]
    db.executemany("INSERT INTO top_traders VALUES (?,?,?,?,?,?,?,?)", rows)
    db.execute("INSERT INTO timing VALUES (?,?,?,?,1,2,1,?,?,?)",
               ("Winner", mints[0], 0, 1, t0 - 60_000, t0 + 3_600_000, NOW))
    db.execute("INSERT INTO tokens (mint, symbol, name, image_url, fetched_at) VALUES (?,?,?,?,?)",
               (mints[0], "AAA", "Aaa", None, NOW))
    db.commit()
    return db, mints


def test_analyse_rules(tmp_path):
    db, mints = _silver(tmp_path)
    kol = fetch.kol_row(db, KOL)
    res = A.analyse(db, kol, own_wallets={KOL, "Own"}, who={"Gift": ("giftguy", "pump", None, "https://dethective.com/kollector/a/0123456789abcdef0123.webp")}, now_s=NOW)
    by = {w["wallet"]: w for w in res.wallets}
    assert set(by) == {"Winner", "Gift"}               # Hft, Own, Once dropped; Paper only has unrealized gains
    assert res.kol["dropped_hft"] == 1 and res.kol["kol_in_top50"] == len(res.kept)
    w = by["Winner"]
    assert w["rank"] == 1 and w["wins"] == len(res.kept) and w["timing_checked"] == 1
    assert w["bought_before"] == 1 and w["median_lead_s"] == -60
    assert by["Gift"]["no_buy_wins"] == 2 and by["Gift"]["known_handle"] == "giftguy"
    assert by["Gift"]["known_avatar"] == "https://dethective.com/kollector/a/0123456789abcdef0123.webp"
    assert res.kol_tokens[0]["symbol"] == "AAA" and res.kol_tokens[0]["kol_pnl_usd"] == 10.0
    t = [x for x in res.tokens if x["wallet"] == "Winner" and x["mint"] == mints[0]][0]
    assert t["timing"] == "before" and t["last_sell_at"] is not None


def test_relayers_are_dropped_and_traders_verified(tmp_path):
    db, mints = _silver(tmp_path)
    kol = fetch.kol_row(db, KOL)
    db.executemany("INSERT INTO transfer_checks VALUES (?,?,?,?,?)",
                   [("Winner", mints[0], 0, 0, NOW),    # bought, yet no token moved in or out: relayer
                    ("Gift", mints[1], 0, 3, NOW)])     # only sells seen in that window: not a relayer
    res = A.analyse(db, kol, own_wallets={KOL, "Own"}, who={}, now_s=NOW)
    assert {w["wallet"] for w in res.wallets} == {"Gift"} and res.kol["dropped_relayers"] == 1
    db.execute("INSERT INTO transfer_checks VALUES ('Gift', ?, 2, 1, ?)", (mints[0], NOW))
    res = A.analyse(db, kol, own_wallets={KOL, "Own"}, who={}, now_s=NOW)
    assert res.wallets[0]["verified"] == 1


def test_breadth_filter_needs_a_big_pool(tmp_path, monkeypatch):
    db, _ = _silver(tmp_path)
    for i in range(10):  # "Winner" is everywhere in the rest of the pool
        db.execute("INSERT INTO top_trader_fetches VALUES (?,?,1,50,NULL)", (f"other{i}", NOW))
        db.execute("INSERT INTO top_traders VALUES (?,?,1,1,1,1,1,1)", (f"other{i}", "Winner"))
    kol = fetch.kol_row(db, KOL)
    res = A.analyse(db, kol, own_wallets={KOL}, who={}, now_s=NOW)
    # 10 others + mint3 (not kept: the first three already cover 2/3 of buy volume); pool too small to filter
    assert any(w["wallet"] == "Winner" and w["breadth_tokens"] == 11 for w in res.wallets)
    monkeypatch.setattr(A, "MIN_POOL_TOKENS", 5)
    res = A.analyse(db, kol, own_wallets={KOL}, who={}, now_s=NOW)
    assert all(w["wallet"] != "Winner" for w in res.wallets) and res.kol["dropped_breadth"] == 1
