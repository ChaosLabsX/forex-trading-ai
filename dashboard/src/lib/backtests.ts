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
