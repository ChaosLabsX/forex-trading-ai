r"""learned_filter.py's mechanics, checked without market data.

    python scripts\test_learned_filter.py

The real test runs once (docs/research-log.md, 2026-12-08), so everything it
relies on is checked first, on data whose answers are known:

  - the nine facts, through the REAL strategy, on a hand-built London morning,
    long and short - and the recording subclass changes no decision;
  - the join, and no look-ahead, through backtest.py's REAL
    run_backtest_for_symbol: change what happens after the signal and the
    trade's result changes while its facts do not;
  - the ridge regression against plain least squares and its known shrinkage;
  - the walk-forward: each year fitted only on trades from 14+ days before it,
    and every trade tested once;
  - the verdict, through backtest.subset_stats.
"""
from __future__ import annotations

import sys
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import backtest as bt                                          # noqa: E402
import learned_filter as lf                                    # noqa: E402
from engine.config import Settings                             # noqa: E402
from engine.core.interfaces.strategy import StrategyContext    # noqa: E402
from engine.core.models import Candle, Direction, Timeframe    # noqa: E402
from engine.indicators import atr                              # noqa: E402
from engine.plugins.strategies.london_breakout_v1 import LondonBreakoutStrategy  # noqa: E402

UTC = timezone.utc
H1 = Timeframe.H1
MONDAY = datetime(2026, 11, 16, tzinfo=UTC)
DRIFT = 0.000002  # per hour in the run-up, so trend_atr has a trend to measure
COSTS = bt.SymbolCosts(spread_price=0.00002, value_per_price_per_lot=100_000.0,
                       min_stop_price=0.0, point=0.00001, available=True)


def check(label: str, got, want) -> bool:
    ok = got == want
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if not ok:
        print(f"         expected: {want!r}\n         actual  : {got!r}")
    return ok


def near(label: str, got: float, want: float, tol: float = 1e-9) -> bool:
    ok = abs(got - want) <= tol
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if not ok:
        print(f"         expected: {want!r} (+/- {tol})\n         actual  : {got!r}")
    return ok


def candle(t: datetime, o: float, h: float, l: float, c: float) -> Candle:
    return Candle("EURUSD", H1, t, o, h, l, c, 0.0)


def morning(direction: Direction, run_up: int) -> list[Candle]:
    """`run_up` drifting hours, then Monday's Asian session (00:00-06:00,
    range 1.0995-1.1005), then a 07:00 bar breaking it in `direction`."""
    bars = []
    for k in range(run_up):
        mid = 1.0990 + DRIFT * k
        bars.append(candle(MONDAY - timedelta(hours=run_up - k), mid, mid + 0.0005, mid - 0.0005, mid))
    for h in range(7):
        bars.append(candle(MONDAY + timedelta(hours=h), 1.1000, 1.1005, 1.0995, 1.1000))
    seven = MONDAY + timedelta(hours=7)
    if direction == Direction.LONG:
        bars.append(candle(seven, 1.1000, 1.1012, 1.0998, 1.1010))
    else:
        bars.append(candle(seven, 1.1000, 1.1002, 1.0988, 1.0990))
    return bars


def expected_facts(window: list[Candle], direction: Direction) -> dict[str, float]:
    """The nine facts' definitions, written out again independently."""
    a = atr(window, 14)
    last = window[-1]
    asian = [c for c in window if c.time.date() == last.time.date() and c.time.hour < 7]
    hi, lo = max(c.high for c in asian), min(c.low for c in asian)
    s = 1.0 if direction == Direction.LONG else -1.0
    trs = [max(c.high - c.low, abs(c.high - p.close), abs(c.low - p.close)) for p, c in zip(window, window[1:])]
    return {
        "range_atr": (hi - lo) / a,
        "break_atr": s * (last.close - (hi if s > 0 else lo)) / a,
        "bar_atr": (last.high - last.low) / a,
        "trend_atr": s * (last.close - window[-121].close) / a,
        "vol_ratio": a / (sum(trs) / len(trs)),
        "hour": 0.0,
        "monday": 1.0,
        "friday": 0.0,
    }


def context(window: list[Candle]) -> StrategyContext:
    return StrategyContext(symbol="EURUSD", candles_by_timeframe={H1: window},
                           account_state=bt.PLACEHOLDER_ACCOUNT, open_positions=[])


class FakeMarketData:
    """get_history as backtest.py calls it, serving fixed bars plus a forming
    one at the end (which run_backtest_for_symbol drops, as with MT5)."""

    def __init__(self, bars: list[Candle]) -> None:
        self.bars = bars

    def get_history(self, symbol, timeframe, count):
        last = self.bars[-1]
        return list(self.bars) + [replace(last, time=last.time + timedelta(hours=1))]


def after_the_break(ending: str) -> list[Candle]:
    """The fill bar (08:00, filled 2 points worse than the signal's close),
    then a 09:00 bar that hits the target ("win") or the stop ("loss"), then
    quiet hours that fire nothing."""
    fill = MONDAY + timedelta(hours=8)
    bars = [candle(fill, 1.1012, 1.1013, 1.1009, 1.1010)]
    if ending == "win":
        bars.append(candle(fill + timedelta(hours=1), 1.1010, 1.1030, 1.1008, 1.1028))
        level = 1.1028
    else:
        bars.append(candle(fill + timedelta(hours=1), 1.1010, 1.1011, 1.0990, 1.1000))
        level = 1.1000
    for k in range(2, 30):
        bars.append(candle(fill + timedelta(hours=k), level, level + 0.0005, level - 0.0005, level))
    return bars


def outcome(when: datetime, net_r: float) -> bt.TradeOutcome:
    return bt.TradeOutcome(symbol="EURUSD", direction=Direction.LONG, entry_time=when, entry_price=1.0,
                           stop_loss=0.99, take_profit=1.015, result="win" if net_r > 0 else "loss",
                           gross_r=net_r, net_r=net_r, cost_r=0.0, risk_price=0.01)


def main() -> int:
    r = []
    settings = Settings()

    print("the pre-registered constants")
    r.append(check("nine facts, in order", lf.FEATURES,
                   ("range_atr", "break_atr", "bar_atr", "trend_atr", "vol_ratio", "hour",
                    "monday", "friday", "cost_r")))
    r.append(check("ridge 5% of n, 14-day embargo, 1,000 to learn from, 100 to judge",
                   (lf.RIDGE_SHARE, lf.EMBARGO, lf.MIN_TRAIN, lf.MIN_KEPT),
                   (0.05, timedelta(days=14), 1_000, 100)))
    r.append(check("the strategy is london_breakout_v1, over all the history there is",
                   (lf.RecordingLondonBreakout.name, lf.RecordingLondonBreakout.max_range_atr_multiple,
                    lf.RecordingLondonBreakout.backtest_history_bars), ("london_breakout_v1", 1.5, 99_999)))

    print("the facts, through the real strategy, on a hand-built Monday")
    for direction in (Direction.LONG, Direction.SHORT):
        window = morning(direction, 300)[-301:]
        recorder = lf.RecordingLondonBreakout(settings)
        recorded = recorder.evaluate(context(window)).signal
        plain = LondonBreakoutStrategy(settings).evaluate(context(window)).signal
        r.append(check(f"{direction.value}: fires, and the recording changes no decision",
                       (recorded is not None, recorded and (recorded.direction, recorded.stop_loss,
                                                            recorded.take_profit)),
                       (True, plain and (direction, plain.stop_loss, plain.take_profit))))
        noted = recorder.noted.get(("EURUSD", window[-1].time), {})
        want = expected_facts(window, direction)
        r.append(check(f"{direction.value}: noted under (symbol, the breakout bar's time)",
                       sorted(noted), sorted([*want, "_risk"])))
        r.append(all([near(f"{direction.value}: {name} = {want[name]:+.4f}", noted.get(name, float("nan")), value)
                      for name, value in want.items()]))
        if direction == Direction.SHORT:
            # The close (1.0990) is below the bar 120 hours back (~1.0994): a
            # fall, which is the short's own direction - so it reads positive,
            # as the break below the range does.
            r.append(check("SHORT: the break and the 120-hour fall, both in its direction, read positive",
                           (noted["break_atr"] > 0, window[-1].close < window[-121].close,
                            noted["trend_atr"] > 0), (True, True, True)))

    print("the join, and no look-ahead, through backtest.run_backtest_for_symbol")
    real_resolve = bt.resolve_costs
    bt.resolve_costs = lambda symbol: COSTS
    try:
        runs = {}
        for ending in ("win", "loss"):
            bars = morning(Direction.LONG, 320) + after_the_break(ending)
            recorder = lf.RecordingLondonBreakout(settings)
            outcomes = bt.run_backtest_for_symbol(recorder, FakeMarketData(bars), "EURUSD", bt.StopManager(settings))
            runs[ending] = (outcomes, lf.join("EURUSD", outcomes, recorder.noted, COSTS))
    finally:
        bt.resolve_costs = real_resolve
    (won, won_rows), (lost, lost_rows) = runs["win"], runs["loss"]
    seven = MONDAY + timedelta(hours=7)
    r.append(check("one trade each, entered on the 07:00 breakout",
                   ([o.entry_time for o in won], [o.entry_time for o in lost]), ([seven], [seven])))
    r.append(check("the futures differ: one wins, one loses", (won[0].result, lost[0].result), ("win", "loss")))
    r.append(check("...and the facts the filter sees are identical", won_rows[0].x, lost_rows[0].x))
    signal_risk = 1.1010 - won[0].stop_loss
    r.append(near("cost_r is priced on the signal's own risk, known at the close",
                  won_rows[0].x[lf.FEATURES.index("cost_r")], bt.cost_in_r(COSTS, signal_risk), 1e-12))
    r.append(check("...not on the fill a bar later", won_rows[0].x[-1] != won[0].cost_r, True))
    try:
        lf.join("EURUSD", won, {}, COSTS)
        r.append(check("a trade with no noted signal stops the run", "no error", "RuntimeError"))
    except RuntimeError:
        r.append(check("a trade with no noted signal stops the run", "RuntimeError", "RuntimeError"))

    print("the history guard: has the download settled?")
    from engine.plugins.market_data.mt5_market_data import MT5MarketDataError

    def hours(start: datetime, n: int, skip: int | None = None) -> list[Candle]:
        return [candle(start + timedelta(hours=k), 1.3, 1.31, 1.29, 1.3) for k in range(n) if k != skip]

    class Reads:
        """get_history serving scripted reads in turn (the last one repeats);
        an exception in the script is raised instead of served."""

        def __init__(self, *script) -> None:
            self.script = list(script)

        def get_history(self, symbol, timeframe, count):
            item = self.script.pop(0) if len(self.script) > 1 else self.script[0]
            if isinstance(item, Exception):
                raise item
            return list(item)

    jan_2025 = datetime(2025, 1, 2, tzinfo=UTC)
    since_2025 = hours(jan_2025, 50)
    failed = MT5MarketDataError("[-1] Terminal: Call failed")
    real_sleep = lf.time.sleep
    lf.time.sleep = lambda seconds: None
    try:
        def verdict(md) -> str:
            try:
                lf.settled_history(md, "USDCAD")
                return "runs"
            except SystemExit:
                return "STOP"
            except MT5MarketDataError:
                return "error"

        r.append(check("history from 2025 that holds still: runs - where it starts is the server's call",
                       verdict(Reads(since_2025)), "runs"))
        r.append(check("older bars arriving between the two reads: STOP",
                       verdict(Reads(since_2025, hours(datetime(2010, 11, 1, tzinfo=UTC), 5) + since_2025)), "STOP"))
        r.append(check("a gap filling between the two reads: STOP",
                       verdict(Reads(hours(jan_2025, 50, skip=20), since_2025)), "STOP"))
        r.append(check("a capped read sliding on by a new bar: runs",
                       verdict(Reads(since_2025, hours(jan_2025 + timedelta(hours=1), 50))), "runs"))
        r.append(check("a read failing twice, then served: runs", verdict(Reads(failed, failed, since_2025)), "runs"))
        r.append(check("a read failing every time: the error stops the run", verdict(Reads(failed)), "error"))
    finally:
        lf.time.sleep = real_sleep

    print("the ridge regression")
    rng = np.random.default_rng(7)
    X = rng.normal(size=(500, 3)) * [1.0, 5.0, 0.2] + [0.0, 3.0, -1.0]
    y = 0.4 + 0.8 * X[:, 0] - 0.1 * X[:, 1] + 2.0 * X[:, 2] + rng.normal(0, 0.5, 500)
    ols = lf.fit(X, y, ridge_share=0.0)
    A = np.column_stack([np.ones(len(y)), X])
    coef = np.linalg.lstsq(A, y, rcond=None)[0]
    r.append(near("with no penalty it IS least squares",
                  float(np.max(np.abs(lf.predict(ols, X) - A @ coef))), 0.0, 1e-9))
    h2 = np.array([[1.0, 1.0], [1.0, -1.0]])
    hadamard = np.kron(h2, np.kron(h2, h2))
    Xo = np.tile(hadamard[:, 1:4], (50, 1))  # orthogonal, mean 0, standard deviation 1
    yo = 1.0 + Xo @ np.array([0.5, -0.25, 0.1]) + np.tile(rng.normal(0, 0.3, 8), 50)
    plain_fit, ridge_fit = lf.fit(Xo, yo, ridge_share=0.0), lf.fit(Xo, yo)
    r.append(near("the 5% penalty shrinks each coefficient by exactly 1/1.05 (orthogonal facts)",
                  float(np.max(np.abs(ridge_fit.beta - plain_fit.beta / 1.05))), 0.0, 1e-12))
    r.append(near("...and leaves the baseline, the mean R, alone", ridge_fit.intercept, float(yo.mean()), 1e-12))
    later = X + 10.0
    by_hand = ols.intercept + ((later - X.mean(axis=0)) / X.std(axis=0)) @ ols.beta
    r.append(near("a later year is scaled by the training sample's mean and spread, not its own",
                  float(np.max(np.abs(lf.predict(ols, later) - by_hand))), 0.0, 1e-9))
    Xr = rng.normal(size=(20_000, 3))
    yr = -0.07 + 0.05 * Xr[:, 0] - 0.03 * Xr[:, 1] + rng.normal(0, 1.0, 20_000)
    found = lf.fit(Xr, yr)
    r.append(check("it finds a real but small effect, its sign, and a zero",
                   (found.beta[0] > 0.03, found.beta[1] < -0.015, abs(found.beta[2]) < 0.025), (True, True, True)))

    print("the walk-forward")
    noise = np.random.default_rng(11)
    days = [datetime(2015, 1, 1, 12, tzinfo=UTC) + timedelta(days=k) for k in range(1461)]  # to 2018-12-31
    rows = [lf.Row(outcome(t, float(noise.normal())), (float(t.toordinal()), *noise.normal(size=8))) for t in days]
    seen = []
    real_fit = lf.fit
    lf.fit = lambda X, y, ridge_share=lf.RIDGE_SHARE: (seen.append((int(X[:, 0].max()), len(y))),
                                                       real_fit(X, y, ridge_share))[1]
    try:
        predictions = lf.walk_forward(list(reversed(rows)), min_train=300)
    finally:
        lf.fit = real_fit
    years = sorted({y for y, _, _ in predictions})
    r.append(check("2015 has nothing earlier to learn from; 2016-2018 are tested", years, [2016, 2017, 2018]))
    r.append(check("each year's newest training trade is 18 Dec of the year before - 14 days clear",
                   [m for m, _ in seen], [date(y - 1, 12, 17).toordinal() for y in years]))
    r.append(check("...and the training set is everything up to then",
                   [n for _, n in seen],
                   [sum(1 for t in days if t < datetime(y, 1, 1, tzinfo=UTC) - timedelta(days=14)) for y in years]))
    tested = [row.outcome.entry_time for _, row, _ in predictions]
    r.append(check("every 2016-2018 trade is tested exactly once, in time order, under its own year",
                   (tested, all(y == row.outcome.entry_time.year for y, row, _ in predictions)),
                   ([t for t in days if t.year >= 2016], True)))

    print("the verdict, through backtest.subset_stats")
    t0 = datetime(2020, 1, 1, tzinfo=UTC)

    def preds(kept_rs: list[float], dropped: int = 50) -> list:
        out = [(2020, lf.Row(outcome(t0 + timedelta(hours=k), v), ()), 0.1) for k, v in enumerate(kept_rs)]
        out += [(2020, lf.Row(outcome(t0 + timedelta(days=30, hours=k), -1.0), ()), -0.1) for k in range(dropped)]
        out += [(2020, lf.Row(outcome(t0 + timedelta(days=60), 5.0), ()), 0.0)]  # exactly zero: not kept
        return out

    every, kept, passed = lf.judge(preds([0.5] * 150))
    r.append(check("150 kept, all +0.5R: PASS (and the zero prediction was not kept)",
                   (passed, kept["n"], every["n"]), (True, 150, 201)))
    r.append(check("99 kept, all +0.5R: FAIL - too few to judge", lf.judge(preds([0.5] * 99))[2], False))
    r.append(check("150 kept, CI above zero but the first half losing: FAIL",
                   lf.judge(preds([-0.2] * 75 + [1.2] * 75))[2], False))

    passed_n = sum(r)
    print(f"\n{passed_n}/{len(r)} passed")
    return 0 if passed_n == len(r) else 1


if __name__ == "__main__":
    sys.exit(main())
