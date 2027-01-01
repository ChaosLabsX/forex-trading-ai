/** Each strategy's pre-registered backtest, for the browser: the numbers from
 * docs/research-log.md and the outcome in config/screens.yaml, which is what
 * the engine reads. READY needs `passed` there; this copy only explains it.
 * scripts/test_engine_rails.py fails if the two ever disagree. */
export type Backtest = {
  passed: boolean;
  n: number;
  mean: number;
  low: number;
  high: number;
  period: string;
};

export const BACKTESTS: Record<string, Backtest> = {
  london_breakout_v1: { passed: false, n: 6467, mean: -0.082, low: -0.109, high: -0.055, period: "2010-2026" },
};

/** One backtest in a sentence or two, for someone who does not read R. */
export function describeBacktest(b: Backtest): string {
  const r = `${Math.abs(b.mean).toFixed(3)}R a trade after costs, over ${b.n.toLocaleString("en-US")} trades (${b.period})`;
  const what = b.high < 0 ? `it lost ${r}.` : b.low > 0 ? `it made ${r}.` : `no clear result: ${b.mean < 0 ? "-" : "+"}${r}.`;
  return `${what} ${b.passed ? "It passed the test set for it in advance." : "It did not pass the test set for it in advance, so it cannot become READY."}`;
}
