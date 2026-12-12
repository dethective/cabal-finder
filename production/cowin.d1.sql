-- Production: the D1 tables behind dethective.com/tailers/<caller>/cabal (Worker binding COWIN, read by cabal.ts).
-- The weekly batch writes the cowin_* result tables and meta; the Worker only reads them.
-- Additive changes only; anything else bumps metric_version.
--
-- Data: CoinGecko On-Chain API (GeckoTerminal). Money is USD. Times are epoch milliseconds.
-- pnl = REALIZED PnL from CoinGecko top_traders (money taken out), lifetime on that token, as of the fetch.
-- A "win" = the wallet is in the token's top 50 traders with realized pnl > 0. A co-winner is NOT an identity claim.
-- Relayers (wallets that pay the fee for other people's swaps, so CoinGecko credits them with those trades)
-- are dropped: CoinGecko transfers show no transfer in or out of a token they "bought", in that same window.
-- Exports: the weekly batch replaces cowin_kols / cowin_kol_tokens / cowin_wallets / cowin_tokens in full;
-- a queued request replaces only that KOL's rows. meta is written last (built_at = the Worker's cache key).

CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT
);
-- keys: metric_version, built_at, kols, data_source, and the rule parameters (window_days, max_tokens,
-- volume_share, min_token_buy_usd, min_wins, hft_median_trades, breadth_max_share, min_pool_tokens, timing_top)

CREATE TABLE IF NOT EXISTS cowin_kols (
  kol_wallet     TEXT PRIMARY KEY,
  handle         TEXT,                -- KOLlector account at build time (most followers), NULL if unknown
  platform       TEXT,                -- pump | fomo
  x_handle       TEXT,
  window_from    INTEGER NOT NULL,    -- the KOL's swaps analysed: [window_from, window_to]
  window_to      INTEGER NOT NULL,
  status         TEXT NOT NULL,       -- ok | truncated (a week hit the page cap) | no_trades
  trade_pages    INTEGER,
  swaps          INTEGER,             -- KOL swaps in the window (SOL/stable legs only, not counted)
  tokens_traded  INTEGER,
  buy_usd_total  REAL,
  tokens_excluded INTEGER,            -- not memecoins, left out of everything: tokenized stocks, wrapped /
  buy_usd_excluded REAL,              --   staked tokens, stablecoins, exchange tokens (CoinGecko categories, else the name)
  tokens_older   INTEGER,             -- left out: launched before the window, or already held by the KOL when it starts
                                      --   (its first buy would be unknown); only tokens launched in the window count
  tokens_kept    INTEGER,             -- biggest buys covering ~2/3 of the remaining buy volume, max 100, none < $300
  buy_usd_kept   REAL,
  tokens_failed  INTEGER,             -- kept tokens CoinGecko had no top traders for
  kol_in_top50   INTEGER,             -- kept tokens where the KOL itself is in the top 50
  top50_wallets  INTEGER,             -- distinct other wallets in those top 50s
  dropped_hft    INTEGER,             -- 2+ wins but median trades per token >= 100
  dropped_breadth INTEGER,            -- 2+ wins but in the top 50 of too many other tokens (infrastructure)
  dropped_relayers INTEGER,           -- 2+ wins but a relayer (see above)
  cowinners      INTEGER,             -- rows in cowin_wallets
  computed_at    INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS cowin_kol_tokens (
  kol_wallet       TEXT NOT NULL,
  mint             TEXT NOT NULL,
  symbol           TEXT,
  name             TEXT,
  image_url        TEXT,
  kol_buy_usd      REAL,
  kol_sell_usd     REAL,
  kol_first_buy_at INTEGER,
  kol_last_sell_at INTEGER,
  kol_pnl_usd      REAL,              -- realized; NULL when the KOL is not in the token's top 50
  volume_rank      INTEGER,           -- 1 = the KOL's biggest buy
  cowinners        INTEGER,           -- co-winners (cowin_wallets) that won on this token
  PRIMARY KEY (kol_wallet, mint)
);

CREATE TABLE IF NOT EXISTS cowin_wallets (
  kol_wallet       TEXT NOT NULL,
  wallet           TEXT NOT NULL,
  rank             INTEGER NOT NULL,  -- by wins desc, pnl desc
  wins             INTEGER NOT NULL,
  appearances      INTEGER NOT NULL,  -- kept tokens where the wallet is in the top 50 (win or not)
  pnl_usd          REAL,              -- summed over its wins
  realized_pnl_usd REAL,
  kol_pnl_same_usd REAL,              -- the KOL's pnl on those tokens (where the KOL is in the top 50)
  median_trades    REAL,              -- buys + sells per winning token
  no_buy_wins      INTEGER,           -- wins with 0 buys: got the tokens without buying
  timing_checked   INTEGER,           -- wins with a first-buy lookup; 0 = not checked (below the top 60)
  bought_before    INTEGER,           -- first buy before the KOL's first buy
  bought_after     INTEGER,
  outside_window   INTEGER,           -- bought, but not within 15 days of the KOL's first buy
  median_lead_s    INTEGER,           -- median (wallet first buy - KOL first buy), seconds; negative = before
  breadth_tokens   INTEGER,           -- in the top 50 of this many other analysed tokens ...
  pool_tokens      INTEGER,           -- ... out of this many
  verified         INTEGER,           -- 1: CoinGecko transfers show it received a token it bought (not a relayer);
                                      -- 0: not checked (only wallets in the top 60 are)
  known_handle     TEXT,              -- KOLlector account using this wallet, if any
  known_platform   TEXT,
  known_x_handle   TEXT,
  known_avatar     TEXT,              -- that account's avatar, an https URL (KOLlector's mirror or the original)
  PRIMARY KEY (kol_wallet, wallet)
);
CREATE INDEX IF NOT EXISTS cowin_wallets_by_rank ON cowin_wallets(kol_wallet, rank);

CREATE TABLE IF NOT EXISTS cowin_tokens (
  kol_wallet       TEXT NOT NULL,
  wallet           TEXT NOT NULL,
  mint             TEXT NOT NULL,     -- a cowin_kol_tokens row of the same KOL
  pnl_usd          REAL,
  realized_pnl_usd REAL,
  buy_count        INTEGER,
  sell_count       INTEGER,
  buy_usd          REAL,
  sell_usd         REAL,
  timing           TEXT,              -- before | after | no_buy | outside_window | NULL (not checked)
  first_buy_at     INTEGER,           -- within ±15 days of the KOL's first buy
  last_sell_at     INTEGER,
  PRIMARY KEY (kol_wallet, wallet, mint)
);
