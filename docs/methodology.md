# Methodology

Cabal Finder answers one question for a Solana wallet (on dethective.com: a pump.fun caller):
**which other wallets made money on the same memecoins, and did they buy before or after it?**

Everything comes from the CoinGecko On-Chain API. The rules are constants at the top of
[`cabal_finder/analyse.py`](../cabal_finder/analyse.py) and are the same as on the live site.

## 1. The wallet's memecoins

- **Window:** the wallet's swaps over the last **30 days** (`/wallets/{w}/trades`, fetched in 7-day blocks).
- **Not memecoins, left out:** stablecoins, tokenized stocks and assets, wrapped / bridged / liquid-staking
  tokens and exchange tokens, by CoinGecko category (`/coins/{id}`) or, for unlisted tokens, by name.
- **Launched in the window only:** a token whose largest pool was created before the window, or that the
  wallet sold before its first buy in the window, is left out (its first buy is unknown).
- **The cut-off:** the remaining tokens by the wallet's buy volume, biggest first, until **2/3** of its buy
  volume is covered; at most **100** tokens, none with less than **$300** bought.

## 2. Who made money on them

- For each kept token, CoinGecko's **top 50 traders** (`/tokens/{mint}/top_traders`).
- A **win** is a realized profit (`realized_pnl_usd > 0`): money actually taken out, lifetime on that token.
- A **co-winner** has wins on **2 or more** of the same tokens. They are ranked by number of shared wins, then by
  total realized profit on those tokens.

Left out:

| Filter | Rule |
|---|---|
| The wallet's own other addresses | `--own` (on dethective.com, KOLlector's list of the person's wallets) |
| High-frequency bots | median buys + sells per winning token of 100 or more |
| Everywhere wallets | in the top 50 of more than 10% of all the other tokens analysed in the last 14 days (only once that pool has 100+ tokens) |
| Relayers | CoinGecko attributes a swap to the fee payer. A wallet that "bought" a token but has no transfer of it in or out in that window (`/wallets/{w}/transfers`) paid for someone else's swap. |

## 3. Before or after

For the **60** highest-ranked co-winners, the wallet's own swaps of each shared token within **±15 days** of
the analysed wallet's first buy (`/wallets/{w}/trades?token=`):

- **first buy** earlier → bought **before**; later → **after**. The chart uses the **median** over its shared tokens.
- No buy in that window although it traded: *bought more than 15 days away*.
- Profit without any buy: *received the tokens* (an airdrop or a transfer).

## Limits

- **Top 50 only.** Smaller winners on a token are invisible; busy tokens favour big wallets.
- **Realized only.** Paper profits don't count, so a wallet still holding isn't a winner yet.
- **Lifetime on the token.** CoinGecko's top-trader PnL covers the whole life of the token, not only the
  30-day window (the tokens themselves launched inside the window, so in practice it is close).
- **Fee-payer attribution.** Mitigated by the relayer check, which runs on the top 60 co-winners.
- **Same tokens doesn't mean connected wallets.** Busy memecoins have many of the same winners. A name next to
  a wallet is a match on the address, not a claim about who controls it.
