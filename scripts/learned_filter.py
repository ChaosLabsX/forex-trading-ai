r"""Pre-registered test (docs/research-log.md, 2026-12-08): can a model that
learns from london_breakout_v1's own past trades tell its winners from its
losers before they happen?

    python scripts\learned_filter.py      # THE test - run it once

The owner asked whether the app learns from its wins and losses, and how it
could. This is the honest form of that: a model fitted only on trades that had
already closed, asked about each later trade at the moment it fires, and
refitted every year on everything seen so far - the way a live filter would
run. What it picks is judged by the bar every strategy here has faced.

  1. Replay london_breakout_v1 over all the H1 history the broker serves, 16
     symbols, through backtest.py's own run_backtest_for_symbol: the same
     fills, costs and stop management as every backtest in the research log.
     A thin subclass notes nine facts about each signal, all known when its
     bar closed.
  2. Walk forward one calendar year at a time. Fit a ridge regression of net R
     on those facts, using only trades entered 14+ days before the year
     starts, so none is still open when it begins. Predict every trade of that
     year, and keep a trade only if its predicted net R is above zero. The
     first year tested is the first with 1,000 earlier trades to learn from.
  3. Judge the kept out-of-sample trades: net expectancy 95% CI entirely above
     zero AND both chronological halves positive, on at least 100 trades.

The mechanics are tested without market data in scripts/test_learned_filter.py.
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import backtest as bt  # noqa: E402  scripts/backtest.py - the one simulator
from engine.config import Settings  # noqa: E402
from engine.core.models import Direction, Timeframe  # noqa: E402
from engine.plugins.market_data.mt5_market_data import MT5MarketDataError  # noqa: E402
from engine.plugins.strategies.london_breakout_v1 import (  # noqa: E402
    TRIGGER_START_HOUR_UTC,
    LondonBreakoutStrategy,
)

# --- fixed by the pre-registration; not to be tuned after the run -----------
FEATURES = (
    "range_atr",   # Asian range / ATR(14): how tightly coiled
    "break_atr",   # how far the breakout bar closed beyond the range, / ATR
    "bar_atr",     # the breakout bar's high-low, / ATR
    "trend_atr",   # move over the previous 120 H1 bars in the trade's direction, / ATR
    "vol_ratio",   # ATR(14) / mean true range of the 300-bar window
    "hour",        # hours after 07:00 UTC the breakout bar opened (0-3)
    "monday",      # 1 on a Monday
    "friday",      # 1 on a Friday
    "cost_r",      # modelled spread + commission, as a share of the signal's risk
)
TREND_BARS = 120
RIDGE_SHARE = 0.05             # ridge penalty = 5% of the training sample size
EMBARGO = timedelta(days=14)   # longer than the longest trade (200 H1 bars)
MIN_TRAIN = 1_000              # trades needed before a year can be tested
MIN_KEPT = 100                 # kept trades needed for a verdict at all


def signal_features(h1: list, signal) -> dict[str, float]:
    """The facts a signal was decided on. Everything here is known when the
    breakout bar closes - which is when the engine places the order - and is
    read from the window the strategy was handed, never from a later bar."""
    meta = signal.metadata
    atr_value = meta["atr"]
    is_long = signal.direction == Direction.LONG
    sign = 1.0 if is_long else -1.0
    bar = h1[-1]
    edge = meta["asian_high"] if is_long else meta["asian_low"]
    true_ranges = [
        max(c.high - c.low, abs(c.high - p.close), abs(c.low - p.close)) for p, c in zip(h1, h1[1:])
    ]
    back = h1[max(0, len(h1) - 1 - TREND_BARS)]
    return {
        "range_atr": meta["range_size"] / atr_value,
        "break_atr": sign * (bar.close - edge) / atr_value,
        "bar_atr": (bar.high - bar.low) / atr_value,
        "trend_atr": sign * (bar.close - back.close) / atr_value,
        "vol_ratio": atr_value / (sum(true_ranges) / len(true_ranges)),
        "hour": float(bar.time.hour - TRIGGER_START_HOUR_UTC),
        "monday": 1.0 if bar.time.weekday() == 0 else 0.0,
        "friday": 1.0 if bar.time.weekday() == 4 else 0.0,
        # The signal's own risk (stop distance from its close), for cost_r once
        # the symbol's costs are known. Not the fill's: that comes a bar later.
        "_risk": abs(signal.entry_price - signal.stop_loss),
    }


class RecordingLondonBreakout(LondonBreakoutStrategy):
    """london_breakout_v1 with its rules untouched, over all the history the
    broker serves, noting the facts each signal was decided on."""

    backtest_history_bars = 99_999

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.noted: dict[tuple[str, datetime], dict[str, float]] = {}

    def evaluate(self, context):
        evaluation = super().evaluate(context)
        if evaluation.signal is not None:
            h1 = context.candles_by_timeframe[Timeframe.H1]
            self.noted[(context.symbol, h1[-1].time)] = signal_features(h1, evaluation.signal)
        return evaluation


@dataclass(frozen=True)
class Row:
    outcome: bt.TradeOutcome
    x: tuple[float, ...]  # FEATURES, in order


def join(symbol: str, outcomes: list, noted: dict, costs: bt.SymbolCosts) -> list[Row]:
    """Each simulated trade with the facts its signal was decided on.
    TradeOutcome.entry_time is the signal bar's time, the key they were noted
    under. A trade with no noted signal means the join is broken: stop, never
    guess."""
    rows = []
    for o in outcomes:
        facts = noted.get((symbol, o.entry_time))
        if facts is None:
            raise RuntimeError(f"{symbol} {o.entry_time}: a trade with no noted signal - the join is broken")
        facts = dict(facts, cost_r=bt.cost_in_r(costs, facts["_risk"]))
        rows.append(Row(o, tuple(float(facts[name]) for name in FEATURES)))
    return rows


# --- the model ----------------------------------------------------------------


@dataclass(frozen=True)
class Model:
    mean: np.ndarray
    scale: np.ndarray
    beta: np.ndarray  # net R per standard deviation of each fact
    intercept: float  # the training sample's mean net R


def fit(X: np.ndarray, y: np.ndarray, ridge_share: float = RIDGE_SHARE) -> Model:
    """Ridge regression on facts standardised by THIS sample's mean and spread,
    so a later year is scaled by what was known before it, never by itself.
    The intercept is the sample's mean R and is not shrunk."""
    mean = X.mean(axis=0)
    scale = X.std(axis=0)
    scale[scale == 0] = 1.0
    Z = (X - mean) / scale
    penalty = ridge_share * len(y)
    beta = np.linalg.solve(Z.T @ Z + penalty * np.eye(Z.shape[1]), Z.T @ (y - y.mean()))
    return Model(mean, scale, beta, float(y.mean()))


def predict(model: Model, X: np.ndarray) -> np.ndarray:
    return model.intercept + ((X - model.mean) / model.scale) @ model.beta


def matrix(rows: list[Row]) -> np.ndarray:
    return np.array([r.x for r in rows], dtype=float)


def target(rows: list[Row]) -> np.ndarray:
    return np.array([r.outcome.net_r for r in rows], dtype=float)


def walk_forward(rows: list[Row], min_train: int = MIN_TRAIN) -> list[tuple[int, Row, float]]:
    """(test year, trade, predicted net R) for every trade the walk-forward
    reaches, in time order. Each year's model is fitted only on trades entered
    at least EMBARGO before the year starts."""
    rows = sorted(rows, key=lambda r: r.outcome.entry_time)
    if not rows:
        return []
    tz = rows[0].outcome.entry_time.tzinfo
    out: list[tuple[int, Row, float]] = []
    for year in sorted({r.outcome.entry_time.year for r in rows}):
        start = datetime(year, 1, 1, tzinfo=tz)
        end = datetime(year + 1, 1, 1, tzinfo=tz)
        train = [r for r in rows if r.outcome.entry_time < start - EMBARGO]
        test = [r for r in rows if start <= r.outcome.entry_time < end]
        if len(train) < min_train or not test:
            continue
        model = fit(matrix(train), target(train))
        out += [(year, r, float(p)) for r, p in zip(test, predict(model, matrix(test)))]
    return out


def judge(predictions: list[tuple[int, Row, float]]) -> tuple[dict | None, dict | None, bool]:
    """(every out-of-sample trade, the kept ones, passed?) - judged with
    backtest.subset_stats, the function every pre-registered filter in the
    research log was judged with."""
    every = bt.subset_stats([r.outcome for _, r, _ in predictions])
    kept = bt.subset_stats([r.outcome for _, r, p in predictions if p > 0])
    passed = kept is not None and kept["n"] >= MIN_KEPT and kept["passed"]
    return every, kept, passed


# --- the run --------------------------------------------------------------------


def settled_history(md, symbol: str, pause: float = 5.0, tries: int = 3) -> None:
    """Stop unless the terminal has finished downloading `symbol`'s hourly
    history. Two reads `pause` seconds apart must agree: no older bars may
    arrive in between, and no gap may fill inside the span both cover. A failed
    read is retried, because a symbol mid-download looks like that too.

    Not an analysis choice - a check that the data has stopped moving. The
    first attempt (2026-12-08 12:32 UTC) stopped on NZDUSD failing
    mid-download, after USDCAD had been served from 2025-01-01 at 11,733 bars;
    minutes later it read 12,037 from 2025-01-02. No result had been printed.
    How far back a symbol goes is the server's business, not this check's: on
    this demo server USDCAD, AUDJPY and CADJPY begin on 2025-01-02 on every
    timeframe, daily included."""

    def read() -> list:
        for attempt in range(tries):
            try:
                return md.get_history(symbol, Timeframe.H1, RecordingLondonBreakout.backtest_history_bars)
            except MT5MarketDataError:
                if attempt == tries - 1:
                    raise
                time.sleep(5)
        return []

    first = read()
    time.sleep(pause)
    second = read()
    if not first or not second:
        raise SystemExit(f"STOP: no H1 history for {symbol}.")
    if second[0].time < first[0].time:
        raise SystemExit(f"STOP: older {symbol} bars are still arriving ({first[0].time:%Y-%m-%d} -> "
                         f"{second[0].time:%Y-%m-%d}). Let the terminal finish, then run again.")
    # The span both reads cover: from where the second starts (a capped read
    # slides forward as new bars form) to where the first ends.
    start, end = second[0].time, first[-1].time
    if [c.time for c in first if start <= c.time <= end] != [c.time for c in second if start <= c.time <= end]:
        raise SystemExit(f"STOP: {symbol}'s history changed between two reads {pause:g}s apart - it is "
                         f"still downloading. Run again once it settles.")


def build(settings: Settings) -> list[Row]:
    strategy = RecordingLondonBreakout(settings)
    manager = bt.StopManager(settings)
    broker = bt.MT5BrokerAdapter(settings)
    broker.connect()  # blank MT5_LOGIN -> read-only attach
    md = bt.MT5MarketDataProvider(settings)
    try:
        from engine.plugins.brokers.mt5_time import follows_ny_close

        if not follows_ny_close(md._offset(), datetime.now(timezone.utc)):
            raise SystemExit("STOP: the broker clock does not follow the New-York-close rule - "
                             "historical bars cannot be given their right hours.")
        probe = bt.mt5.symbol_info_tick("EURUSD")
        if probe is None or probe.ask - probe.bid <= 0:
            # A one-shot test does not run on a zero spread snapshot.
            raise SystemExit("STOP: no EURUSD spread - the market looks closed. Run it while FX trades.")
        for symbol in strategy.instruments:  # every symbol checked before any is run
            settled_history(md, symbol)
        rows: list[Row] = []
        for symbol in strategy.instruments:
            outcomes = bt.run_backtest_for_symbol(strategy, md, symbol, manager)
            rows += join(symbol, outcomes, strategy.noted, bt.resolve_costs(symbol))
    finally:
        broker.disconnect()
    return sorted(rows, key=lambda r: r.outcome.entry_time)


def _line(label: str, st: dict | None, verdict: str = "") -> None:
    if st is None:
        print(f"  {label:38s}     0 trades{verdict}")
        return
    print(f"  {label:38s} {st['n']:5d} trades  {st['mean']:+.3f}R  CI [{st['lo']:+.3f}, {st['hi']:+.3f}]"
          f"  halves {st['first']:+.3f} / {st['second']:+.3f}{verdict}")


def report(rows: list[Row], predictions: list[tuple[int, Row, float]]) -> bool:
    outcomes = [r.outcome for r in rows]
    print(f"\nDataset: {len(rows)} london_breakout_v1 trades, "
          f"{outcomes[0].entry_time:%Y-%m-%d} -> {outcomes[-1].entry_time:%Y-%m-%d}\n")
    bt.summarize("ALL TRADES, whole history, unfiltered (descriptive)", outcomes)

    print("Walk-forward, one calendar year at a time (each model fitted on earlier trades only):")
    print("  year  trades  kept   every trade  kept trades")
    for year in sorted({y for y, _, _ in predictions}):
        this = [(r, p) for y, r, p in predictions if y == year]
        kept = [r.outcome.net_r for r, p in this if p > 0]
        every = sum(r.outcome.net_r for r, _ in this) / len(this)
        kept_mean = f"{sum(kept) / len(kept):+.3f}R" if kept else "     -"
        print(f"  {year}  {len(this):6d}  {len(kept):4d}   {every:+.3f}R      {kept_mean}")

    every, kept, passed = judge(predictions)
    print("\nTHE TEST (pre-registered 2026-12-08): net R of the trades the model kept, out of sample")
    print(f"PASS needs: >= {MIN_KEPT} kept trades, CI entirely above zero, both halves positive.\n")
    _line("every out-of-sample trade (reference)", every)
    _line("kept by the learned filter", kept, "   PASS" if passed else "   FAIL")
    kept_outcomes = [r.outcome for _, r, p in predictions if p > 0]
    if kept_outcomes:
        gross = [o.gross_r for o in kept_outcomes]
        glo, ghi = bt.bootstrap_expectancy_ci(gross)
        print(f"  {'kept, GROSS - before costs (descriptive)':38s} {len(gross):5d} trades  "
              f"{sum(gross) / len(gross):+.3f}R  CI [{glo:+.3f}, {ghi:+.3f}]")
        print(f"  kept {100 * len(kept_outcomes) / len(predictions):.0f}% of the out-of-sample trades")

    model = fit(matrix(rows), target(rows))
    print("\nThe model fitted on ALL trades (descriptive): net R per standard deviation of each fact")
    print(f"  {'baseline (mean net R)':22s} {model.intercept:+.4f}")
    for name, b in sorted(zip(FEATURES, model.beta), key=lambda kv: -abs(kv[1])):
        print(f"  {name:22s} {b:+.4f}")
    print(f"\nVERDICT: {'PASS' if passed else 'FAIL'}")
    return passed


def main() -> None:
    started = datetime.now(timezone.utc)
    print(f"learned_filter - the test pre-registered in docs/research-log.md on 2026-12-08.\n"
          f"Started {started:%Y-%m-%d %H:%M} UTC.\n")
    rows = build(Settings())
    if len(rows) <= MIN_TRAIN:
        raise SystemExit(f"only {len(rows)} trades - too few to walk forward")
    predictions = walk_forward(rows)
    report(rows, predictions)
    print(f"Finished {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC.")


if __name__ == "__main__":
    main()
