# Cabal Finder

**The wallets that made money on the same memecoins as a Solana wallet, and whether they bought before or after it.**

pump.fun pays callers for their calls, and [dethective.com/tailers](https://dethective.com/tailers) shows what
their copytraders actually made: often a loss. Cabal Finder asks the next question: *so who did make money on
the same coins, and were they early?* On a caller's page, the **Cabal Finder** button opens the answer.

- **Live:** https://dethective.com/tailers/cupsey/cabal (any caller: `dethective.com/tailers/<caller>/cabal`)
- **Demo video (3 min):** TODO
- **This repo:** the Cabal Finder feature on its own: the analysis, the page, a real sample and the production
  glue, so you can run it end to end on any wallet.

| | |
|---|---|
| ![The caller page with the Cabal Finder button](docs/screenshots/1-caller.png) | ![Cabal Finder: takeaways and the orbit chart](docs/screenshots/2-orbit.png) |
| ![The timing strip: buys and sells around the caller's first buy](docs/screenshots/3-timing.png) | ![Every co-winner in a table](docs/screenshots/4-table.png) |

## What you see

- **Headline numbers:** how many wallets made money on 2+ of the same tokens, how many are known KOLs, the
  biggest winner, and what share of the top ones bought before the caller (with an orange / blue split bar).
- **Orbit chart:** the caller in the centre. Closer = more tokens won together; left (orange) = usually bought
  **before** the caller, right (blue) = **after**, on a log time scale from minutes to days; dot size = profit;
  known KOLs show their avatar. Hover for details, click for the timing strip.
- **Timing strip:** for one wallet, each shared token: its buy (●) and sell (◆) against the caller's first buy,
  and its profit. Click a token for its pump.fun chart; "Show profile" opens the wallet on pump.fun.
- **Table:** every co-winner, with tokens in common, profit and median timing.

## Run it

Python 3.11+, no other dependencies.

```sh
git clone https://github.com/dethective/cabal-finder && cd cabal-finder
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
```

### 1. Without an API key: the bundled sample

```sh
cabal-finder serve
```

Opens http://127.0.0.1:8000 with the real result for **cupsey** (622 co-winners, computed on 12 Dec 2026 by
the live site's weekly batch: [`sample/cupsey.json`](sample/cupsey.json)). Everything on the page works.

### 2. With your key: any Solana wallet

```sh
cp .env.example .env          # then put your CoinGecko key (Analyst / Pro plan) in .env
cabal-finder analyse AvGiSdrkwtGYhrrFXZPtdhNhV4pASUR67TmRjfaKGdMP --name wirelyss
cabal-finder serve            # pick the result from the "Result" list
```

```
swaps of AvGi…GdMP, last 30 days
  41 swaps over 23 tokens (5 pages)
  4 memecoins kept (launched in the window, by buy volume); top 50 traders of each
  first buy / last sell of the top co-winners: 6 lookups so far

ok: 2 co-winners on 4 memecoins (1 relayers, 4 high-frequency bots dropped)
24 CoinGecko calls, 15 s  →  out/AvGiSdrkwtGYhrrFXZPtdhNhV4pASUR67TmRjfaKGdMP.json
```

Options: `--name` / `--avatar` for the wallet, `--names names.csv` (`wallet,handle[,x_handle][,avatar]`) to
name co-winners, `--own W2,W3` for the wallet's other addresses (never listed), `--rpm` (default 400 per
minute), `--max-requests` (default 3000). Every response is cached under `data/raw/`, so running a wallet
again only fetches what changed. `cabal-finder rebuild` reloads the tables from that cache with no API calls.

**Cost**, measured on the 311 callers of the live batch: a median of **58 calls** per wallet, 90% under 340;
the busiest wallet took 762.

```sh
pip install -e '.[dev]' && pytest     # 14 tests, no network
```

## How Coingecko API is used

CoinGecko is the only data source. Five endpoints, all Solana on-chain:

| Endpoint | Used for |
|---|---|
| `GET /onchain/networks/solana/wallets/{wallet}/trades` | the wallet's swaps over 30 days (7-day blocks, cursor paging); then each top co-winner's swaps of one token around the wallet's first buy: **before or after** |
| `GET /onchain/networks/solana/tokens/{mint}/top_traders` | the 50 biggest traders of each kept token, with **realized PnL**: who made money |
| `GET /onchain/networks/solana/tokens/multi/{mints}` | symbol, name, image, and the top pool's creation date (**launched in the window?**), 30 tokens per call |
| `GET /coins/{id}` | categories of listed tokens, to drop **non-memecoins** (stablecoins, tokenized stocks, wrapped / staked tokens) |
| `GET /onchain/networks/solana/wallets/{wallet}/transfers` | the **relayer check**: a wallet that "bought" a token but never received it paid the fee for someone else's swap |

- The key is read from `.env` and sent only as the `x-cg-pro-api-key` header. It is never logged:
  `data/requests.jsonl` records route, status and timing only.
- One shared pace (default 400 requests a minute, under the Analyst plan's 500), back-off on 429 / 5xx,
  fail-fast on other 4xx ([`cabal_finder/coingecko.py`](cabal_finder/coingecko.py)).
- In production the website never calls CoinGecko: a weekly batch computes every caller and the page reads the
  stored results, so no key reaches a browser and the pages keep working after the key expires.
- Attribution: "On-chain data by CoinGecko API" in the footer of every page that shows the data.

## How Solana is used

- **Solana on-chain data end to end:** the analysed wallet's swaps, each token's top traders, SPL token
  transfers and token metadata, all on the `solana` network, by wallet and mint address.
- **Solana-specific handling:** wSOL / USDC / USDT are the base side of a swap (a token-to-token swap is
  booked on the right leg); fee payers that submit swaps for other wallets (relayers) are detected from SPL
  transfers and left out.
- **The subject is Solana's memecoin market:** pump.fun callers and the tokens they trade, launched in the last
  30 days; every co-winner links to its pump.fun profile.

## Built since 1 December

dethective.com/tailers (the copytrader leaderboard of pump.fun callers) existed before the hackathon.
**Cabal Finder is new, built from 1 Dec 2026:**

- the analysis over the CoinGecko On-Chain API (token cut-off, top traders, relayer and bot filters, timing),
  with its raw-response cache;
- the weekly batch over every caller on the site (311 callers, published to Cloudflare D1);
- the Cabal Finder page (takeaways, orbit chart, timing strip, table) and its button on the caller pages;
- this standalone version and its tests.

## Production (dethective.com)

```
weekly batch (server, systemd timer)          Cloudflare
  every caller on /tailers                      D1 "cowin"  ──►  Worker: /tailers/<caller>/cabal
  CoinGecko → raw cache → analysis → D1 SQL ──►  (results)       page + inline data, cabal.js draws it
```

[`production/`](production/) holds the parts of the live setup that matter here: the D1 schema
([`cowin.d1.sql`](production/cowin.d1.sql)), the Worker's data loader ([`cabal.ts`](production/cabal.ts)), and
the batch's systemd units. The page script [`web/cabal.js`](web/cabal.js) is byte-for-byte the live one.

## Repository

```
cabal_finder/   coingecko.py (API client)  fetch.py (what to fetch, cached)  store.py + raw.py (cache, tables)
                analyse.py (the rules)  export.py (page JSON)  names.py  cli.py
web/            index.html  viewer.js  cabal.js (chart, same as live)  d3-7.9.0.min.js
sample/         cupsey.json: a real result from the live site
production/     cowin.d1.sql  cabal.ts  cowin-batch.service / .timer
docs/           methodology.md  screenshots/
tests/          analysis rules, export, API client, end to end against canned responses
```

## Methodology and limits

The rules, filters and limits are in **[docs/methodology.md](docs/methodology.md)**. In short: the top 50
traders per token only, realized profit only, and **the same tokens don't mean connected wallets**: busy
memecoins have many of the same winners, and a name next to a wallet is a match on the address, not a claim
about who controls it.

## License

MIT. D3 is ISC (© Mike Bostock). "Show profile" links carry dethective's pump.fun referral code, as on the
live site. Data by [CoinGecko API](https://www.coingecko.com/en/api).
