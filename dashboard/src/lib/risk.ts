import type { StrategyAccount, Trade } from "../types";

/** Below this many trades an average is noise, so none is drawn as if it meant
 * something. Same number as the evaluator's first verdict
 * (readiness_min_trades_almost). On 2026-11-19 seven pairs had their live risk
 * raised 7-9x on the strength of 2-5 trades each, read off a table on this
 * page that ranked pairs by dollars and said nothing about sample size. At
 * that size about half of all pairs look like winners by chance. */
export const MIN_FOR_AVERAGE = 30;

export type Sample = {
  n: number;
  net: number;
  /** Total put at risk, in account currency. */
  risked: number;
  meanR: number | null;
  /** 95% interval on the mean, only from MIN_FOR_AVERAGE trades up. */
  low: number | null;
  high: number | null;
};

/** A result as a multiple of what the trade risked at open. */
export function rOf(t: Trade): number | null {
  if (!t.risk_amount || t.realized_pnl === null) return null;
  return t.realized_pnl / t.risk_amount;
}

/** 95% bootstrap interval on the mean, seeded so it does not flicker between
 * polls. Same method as engine/stats.py, fewer resamples. */
export function interval(values: number[], resamples = 2000): [number, number] {
  let state = 20260713;
  const random = () => {
    state = (state + 0x6d2b79f5) | 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const means: number[] = [];
  for (let i = 0; i < resamples; i++) {
    let sum = 0;
    for (let j = 0; j < values.length; j++) sum += values[Math.floor(random() * values.length)];
    means.push(sum / values.length);
  }
  means.sort((a, b) => a - b);
  return [means[Math.floor(0.025 * resamples)], means[Math.floor(0.975 * resamples)]];
}

export function sample(trades: Trade[]): Sample {
  const counted = trades.filter((t) => rOf(t) !== null);
  const r = counted.map((t) => rOf(t) as number);
  const [low, high] = r.length >= MIN_FOR_AVERAGE ? interval(r) : [null, null];
  return {
    n: counted.length,
    net: trades.reduce((sum, t) => sum + (t.realized_pnl ?? 0), 0),
    risked: counted.reduce((sum, t) => sum + (t.risk_amount as number), 0),
    meanR: r.length ? r.reduce((a, b) => a + b, 0) / r.length : null,
    low,
    high,
  };
}

/** One row per symbol in NAME order - never by result. A list of pairs sorted
 * best-first reads as "these work" whatever the numbers beside them say. */
export function bySymbol(trades: Trade[]): (Sample & { symbol: string })[] {
  const groups = new Map<string, Trade[]>();
  for (const t of trades) {
    if (t.realized_pnl === null) continue;
    groups.set(t.symbol, [...(groups.get(t.symbol) ?? []), t]);
  }
  return [...groups.entries()]
    .map(([symbol, group]) => ({ symbol, ...sample(group) }))
    .sort((a, b) => a.symbol.localeCompare(b.symbol));
}

/** What an open trade can still lose: its risk at open, scaled to where the
 * stop is now. 0 once the stop is at or past entry; null if it can't be known
 * (no stop) - which must never be shown as zero. */
export function riskStillOpen(t: Trade): number | null {
  if (!t.risk_amount || t.stop_loss === null || t.initial_stop_loss === null) return null;
  const planned = t.entry_price - t.initial_stop_loss;
  if (planned === 0) return null;
  return t.risk_amount * Math.max(0, (t.entry_price - t.stop_loss) / planned);
}

export function openRisk(trades: Trade[]): { total: number; unknown: number } {
  let total = 0;
  let unknown = 0;
  for (const t of trades) {
    const risk = riskStillOpen(t);
    if (risk === null) unknown += 1;
    else total += risk;
  }
  return { total, unknown };
}

/** Risk by currency, netted, biggest first. Buying USDCHF is long USD and
 * short CHF; selling CHFJPY is short CHF again - two positions, one bet. That
 * pair of trades lost $81.69 on 2026-12-17. */
export function currencyRisk(trades: Trade[]): { currency: string; amount: number }[] {
  const net = new Map<string, number>();
  for (const t of trades) {
    const risk = riskStillOpen(t);
    if (!risk || !/^[A-Z]{6}$/.test(t.symbol)) continue;
    const sign = t.direction === "LONG" ? 1 : -1;
    const base = t.symbol.slice(0, 3);
    const quote = t.symbol.slice(3);
    net.set(base, (net.get(base) ?? 0) + sign * risk);
    net.set(quote, (net.get(quote) ?? 0) - sign * risk);
  }
  return [...net.entries()]
    .map(([currency, amount]) => ({ currency, amount }))
    .sort((a, b) => Math.abs(b.amount) - Math.abs(a.amount));
}

/** Today on the engine's own day: UTC (MT5BrokerAdapter._daily_stats). */
export function today(closed: Trade[], now: Date): { net: number; trades: number; lossesInARow: number } {
  const start = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  const rows = closed
    .filter((t) => t.closed_at !== null && t.realized_pnl !== null && Date.parse(t.closed_at) >= start)
    .sort((a, b) => Date.parse(b.closed_at as string) - Date.parse(a.closed_at as string));
  const firstWin = rows.findIndex((t) => (t.realized_pnl as number) >= 0);
  return {
    net: rows.reduce((sum, t) => sum + (t.realized_pnl as number), 0),
    trades: rows.length,
    lossesInARow: firstWin === -1 ? rows.length : firstWin,
  };
}

/** Smallest, typical and largest stake of the trades opened since `since`. */
export function stakes(trades: Trade[], since: Date): { min: number; typical: number; max: number } | null {
  const amounts = trades
    .filter((t) => t.risk_amount && Date.parse(t.opened_at) >= since.getTime())
    .map((t) => t.risk_amount as number)
    .sort((a, b) => a - b);
  if (!amounts.length) return null;
  return { min: amounts[0], typical: amounts[Math.floor(amounts.length / 2)], max: amounts[amounts.length - 1] };
}

export type PairRecord = { trades: number; wins: number; average: number | null; expected: number | null };
export type PairRisk = { symbol: string; pct: number; record: PairRecord | null };

/** Each pair's own risk, in name order, and when the engine last changed them
 * (null: they were set by hand). The engine keeps its notes beside the numbers,
 * under keys that start with "_" (engine/auto_risk.py). */
export function pairRisks(link: StrategyAccount): { pairs: PairRisk[]; at: string | null } {
  const { _record, _at, ...numbers } = link.symbol_risk_pct ?? {};
  const records = (_record ?? {}) as Record<string, PairRecord>;
  return {
    pairs: Object.entries(numbers)
      .filter((entry): entry is [string, number] => typeof entry[1] === "number" && entry[1] > 0)
      .map(([symbol, pct]) => ({ symbol, pct, record: records[symbol] ?? null }))
      .sort((a, b) => a.symbol.localeCompare(b.symbol)),
    at: typeof _at === "string" ? _at : null,
  };
}

export type Estimate = { n: number; mean: number; low: number | null; high: number | null };

/** What the three records say together, in one or two plain sentences. */
export function readTogether(live: Estimate | null, backtest: Estimate | null): string {
  const out: string[] = [];
  if (backtest && backtest.high !== null && backtest.high < 0) {
    out.push(`The backtest says this strategy loses: the whole range is below zero over ${backtest.n.toLocaleString("en-US")} trades.`);
  } else if (backtest && backtest.low !== null && backtest.low <= 0) {
    out.push("The backtest has not shown an edge: its range includes zero.");
  }
  if (live && backtest && live.low !== null && live.high !== null) {
    out.push(
      live.low <= backtest.mean && backtest.mean <= live.high
        ? "Live is within what the backtest predicts."
        : live.low > backtest.mean
          ? "Live is doing better than the backtest predicts."
          : "Live is doing worse than the backtest predicts."
    );
  }
  return out.join(" ");
}
