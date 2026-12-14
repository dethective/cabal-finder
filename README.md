# Cabal Finder

**Which wallets made money on the same memecoins as a pump.fun caller, and did they buy before or after them?**

- **Live:** https://dethective.com/tailers/cupsey/cabal (any caller: `dethective.com/tailers/<caller>/cabal`)
- **Demo video:** https://x.com/dethective/status/2132437160339161093

| | |
|---|---|
| ![Caller page with the Cabal Finder button](docs/screenshots/1-caller.png) | ![Headline numbers and the orbit chart](docs/screenshots/2-orbit.png) |
| ![Timing strip: buys and sells around the caller's first buy](docs/screenshots/3-timing.png) | ![Every co-winner in a table](docs/screenshots/4-table.png) |

## Run it

Python 3.11+, no dependencies.

```sh
git clone https://github.com/dethective/cabal-finder && cd cabal-finder
python3 -m venv .venv && . .venv/bin/activate && pip install -e .
```

**Without a key:** `cabal-finder serve` opens http://127.0.0.1:8000 with the real result for cupsey from the
live site (13 Dec 2026): 625 wallets, 105 known KOLs, $159k biggest winner, 68% bought before cupsey.

**With a CoinGecko key** (Analyst / Pro plan), any Solana wallet:

```sh
cp .env.example .env    # add COINGECKO_API_KEY
cabal-finder analyse AvGiSdrkwtGYhrrFXZPtdhNhV4pASUR67TmRjfaKGdMP --name wirelyss
cabal-finder serve      # pick it from the "Result" list
```

It prints its progress and ends with something like `ok: 2 co-winners on 4 memecoins … 24 CoinGecko calls,
15 s`. A typical wallet takes about 60 calls; results move with the 30-day window.

Tests: `pip install -e '.[dev]' && pytest` (no network).

## How Coingecko API is used

The only data source, five Solana on-chain endpoints:

| Endpoint | For |
|---|---|
| `/onchain/networks/solana/wallets/{w}/trades` | the caller's swaps (30 days); each top co-winner's buys around the caller's first buy: **before or after** |
| `/onchain/networks/solana/tokens/{mint}/top_traders` | the 50 biggest traders of each token, with **realized PnL** |
| `/onchain/networks/solana/tokens/multi/{mints}` | names, images, launch date (top pool) |
| `/coins/{id}` | categories, to drop stablecoins, tokenized stocks, wrapped tokens |
| `/onchain/networks/solana/wallets/{w}/transfers` | removes **relayers** (fee payers that never receive the tokens) |

The key stays in `.env` and is sent as a header only. On dethective.com a weekly batch stores the results, so
no key ever reaches the browser. Data is attributed on every page.

## How Solana is used

Everything is Solana on-chain data: wallet swaps, token top traders, SPL transfers and token metadata, about
pump.fun callers and the memecoins they trade. Co-winners link to their pump.fun profiles, tokens to their charts.

## Built since 1 December

dethective.com/tailers (the copytrader leaderboard of pump.fun callers) existed before. New from 1 Dec 2026:
the analysis over the CoinGecko API, the weekly batch over every caller, the Cabal Finder page and its share
card, and this standalone version.

## Notes

Method and limits: [docs/methodology.md](docs/methodology.md). Trading the same tokens doesn't mean the wallets
are connected. MIT license; data by [CoinGecko API](https://www.coingecko.com/en/api).
