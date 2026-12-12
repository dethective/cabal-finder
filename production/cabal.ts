// Cabal Finder: the wallets that made money on the same tokens as a caller's wallet, read from the COWIN
// database (built weekly by dethective-data `dd cowin run --callers`; contract in
// ../dethective-data/contracts/cowin.d1.sql). Every number comes from the CoinGecko On-Chain API.
// The Worker never calls CoinGecko, and there is no JSON API: the data goes into the page itself.

export interface CabalSummary { status: string; cowinners: number; tokens_kept: number }

const isWallet = (s: string | null): s is string => !!s && /^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(s);
const https = (v: unknown, max = 512): string | null =>
  typeof v === "string" && v.startsWith("https://") && v.length <= max && !/["'<>\s]/.test(v) ? v : null;
const round = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? Math.round(v * 100) / 100 : null);
const int = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? Math.round(v) : null);
const str = (v: unknown, max = 64) => (typeof v === "string" ? v.slice(0, max) : null);

/** The caller's result row (for the button), or null when the wallet wasn't analysed or COWIN is missing. */
export async function cabalSummary(cowin: D1Database | undefined, wallet: string | null): Promise<CabalSummary | null> {
  if (!cowin || !isWallet(wallet)) return null;
  try {
    return await cowin.prepare("SELECT status, cowinners, tokens_kept FROM cowin_kols WHERE kol_wallet = ?1")
      .bind(wallet).first<CabalSummary>();
  } catch {
    return null; // the button is optional: a missing or half-loaded database never breaks the caller page
  }
}

export interface CabalData {
  kol: { status: string; window_from: number; window_to: number; tokens_kept: number; cowinners: number; computed_at: number };
  wallets: { wallet: string; rank: number; wins: number; pnl: number | null; lead_s: number | null;
    known: { handle: string; x: string | null; avatar: string | null } | null }[];
  tokens: Record<string, { symbol: string | null; name: string | null; image: string | null; kol_first_buy: number | null }>;
  trades: Record<string, { mint: string; pnl: number | null; timing: string | null; first_buy: number | null; last_sell: number | null }[]>;
}

/** Everything the page draws, or null when this wallet has no results. */
export async function cabalData(cowin: D1Database, wallet: string): Promise<CabalData | null> {
  const [k, ws, ks, ts] = await cowin.batch([
    cowin.prepare("SELECT * FROM cowin_kols WHERE kol_wallet = ?1").bind(wallet),
    // SELECT *: data published before known_avatar existed still works (no avatars)
    cowin.prepare("SELECT * FROM cowin_wallets WHERE kol_wallet = ?1 ORDER BY rank").bind(wallet),
    cowin.prepare("SELECT mint, symbol, name, image_url, kol_first_buy_at FROM cowin_kol_tokens WHERE kol_wallet = ?1").bind(wallet),
    cowin.prepare("SELECT wallet, mint, pnl_usd, timing, first_buy_at, last_sell_at FROM cowin_tokens WHERE kol_wallet = ?1").bind(wallet),
  ]);
  const row = k.results[0] as any;
  if (!row) return null;
  const trades: CabalData["trades"] = {};
  for (const t of ts.results as any[]) {
    if (!isWallet(t.wallet)) continue;
    (trades[t.wallet] ??= []).push({ mint: String(t.mint).slice(0, 64), pnl: round(t.pnl_usd), timing: str(t.timing, 24),
      first_buy: int(t.first_buy_at), last_sell: int(t.last_sell_at) });
  }
  return {
    kol: { status: String(row.status), window_from: row.window_from, window_to: row.window_to, tokens_kept: row.tokens_kept,
      cowinners: row.cowinners, computed_at: row.computed_at },
    wallets: (ws.results as any[]).filter((w) => isWallet(w.wallet)).map((w) => ({
      wallet: w.wallet, rank: w.rank, wins: w.wins, pnl: round(w.pnl_usd), lead_s: int(w.median_lead_s),
      known: w.known_handle ? { handle: str(w.known_handle)!, x: str(w.known_x_handle), avatar: https(w.known_avatar) } : null,
    })),
    tokens: Object.fromEntries((ks.results as any[]).map((t) => [String(t.mint).slice(0, 64), {
      symbol: str(t.symbol, 32), name: str(t.name), image: https(t.image_url), kol_first_buy: int(t.kol_first_buy_at),
    }])),
    trades,
  };
}

/** JSON that is safe inside <script type="application/json">: no "<" can close the element. */
export const inlineJson = (v: unknown) =>
  JSON.stringify(v).replace(/[<\u2028\u2029]/g, (ch) => "\\u" + ch.charCodeAt(0).toString(16).padStart(4, "0"));
