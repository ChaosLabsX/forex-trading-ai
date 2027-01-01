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
  day_sweep_fade_v1: { passed: false, n: 10351, mean: -0.103, low: -0.127, high: -0.079, period: "2010-2026" },
  round_number_fade_v1: { passed: false, n: 9194, mean: -0.098, low: -0.124, high: -0.072, period: "2010-2026" },
  squeeze_break_v1: { passed: false, n: 4285, mean: -0.030, low: -0.070, high: 0.010, period: "2011-2026" },
  narrow_day_break_v1: { passed: false, n: 3107, mean: -0.044, low: -0.088, high: -0.000, period: "2010-2026" },
  trend_pullback_v1: { passed: false, n: 12283, mean: -0.026, low: -0.054, high: 0.002, period: "2011-2026" },
  session_momentum_v1: { passed: false, n: 6475, mean: -0.013, low: -0.047, high: 0.020, period: "2010-2026" },
  asian_fade_v1: { passed: false, n: 2161, mean: 0.027, low: -0.016, high: 0.070, period: "2010-2026" },
  weekend_gap_fade_v1: { passed: false, n: 1553, mean: -0.126, low: -0.221, high: -0.030, period: "2010-2026" },
  engulfing_turn_v1: { passed: false, n: 6736, mean: -0.046, low: -0.079, high: -0.014, period: "2011-2026" },
  big_bar_follow_v1: { passed: false, n: 9682, mean: 0.012, low: -0.020, high: 0.045, period: "2010-2026" },
  day_run_fade_v1: { passed: false, n: 3063, mean: -0.015, low: -0.055, high: 0.025, period: "2010-2026" },
  cousin_fade_v1: { passed: false, n: 1295, mean: -0.061, low: -0.127, high: 0.006, period: "2011-2026" },
  friday_unwind_v1: { passed: false, n: 4949, mean: -0.050, low: -0.094, high: -0.007, period: "2010-2026" },
  range_exhaustion_v1: { passed: false, n: 8449, mean: -0.100, low: -0.132, high: -0.068, period: "2010-2026" },
  fair_value_gap_v1: { passed: false, n: 36137, mean: -0.063, low: -0.079, high: -0.047, period: "2010-2026" },
};

/** One backtest in a sentence or two, for someone who does not read R. */
export function describeBacktest(b: Backtest): string {
  const r = `${Math.abs(b.mean).toFixed(3)}R a trade after costs, over ${b.n.toLocaleString("en-US")} trades (${b.period})`;
  const what = b.high < 0 ? `it lost ${r}.` : b.low > 0 ? `it made ${r}.` : `no clear result: ${b.mean < 0 ? "-" : "+"}${r}.`;
  return `${what} ${b.passed ? "It passed the test set for it in advance." : "It did not pass the test set for it in advance, so it cannot become READY."}`;
}
