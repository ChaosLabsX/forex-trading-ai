r"""The backtest walks the bar a trade is entered on.

    .venv\Scripts\python.exe scripts\test_backtest_entry_bar.py

Found 2026-12-24 by four independent reads of scripts/backtest.py. A signal on
bar i is filled at bar i+1's OPEN - so everything bar i+1 then did happened
with the trade on - but the walk began at bar i+2. The trade's first hour was
exempt from its stop, its target and the move to entry:

  * a stop pierced in that hour and recovered from was never booked: the trade
    was carried on and could go on to "win";
  * a target touched in that hour and lost again was never booked either.

Stops sit nearer than targets, so the net error was optimistic. The research
log had recorded it as "a stop touched inside it is seen one bar late"; it was
not late, it was missed, and no test pinned either behaviour - all 179 checks
in the backtest's other test files passed before and after the repair.

Drives the real run_backtest_for_symbol on hand-built H1 bars with a strategy
that fires on chosen bars. No broker, no database, no network.
"""
from __future__ import annotations

import contextlib
import io
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import backtest as bt                                                              # noqa: E402
from engine.config import Settings                                                 # noqa: E402
from engine.core.interfaces.strategy import StrategyEvaluation, StrategyPlugin     # noqa: E402
from engine.core.models import Candle, Direction, Signal, Timeframe               # noqa: E402

UTC = timezone.utc
T0 = datetime(2026, 3, 2, 0, tzinfo=UTC)
FLAT = 320                      # quiet bars before anything happens (the strategy window is 300)
ENTRY, STOP, TARGET = 1.0000, 0.9990, 1.0015   # a long: risk 10 pips, target +1.5R
QUIET = (1.0000, 1.0002, 0.9998, 1.0000)


def check(label: str, got, want) -> bool:
    ok = got == want
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if not ok:
        print(f"         expected: {want}\n         actual  : {got}")
    return ok


def run(after_signal: list[tuple], fire_offsets=(0,), take_profit=TARGET, stop=STOP, max_hold=None, managed=True,
        leave_after=None):
    """Bars: FLAT quiet ones, the signal bar (closing at ENTRY), then
    `after_signal` as (open, high, low, close) - its first element is the ENTRY
    bar. The strategy fires on the bars FLAT + each of `fire_offsets`. Returns
    [(managed result, managed R, fixed result, fixed R)] per trade."""
    ohlc = [QUIET] * (FLAT + 1) + list(after_signal) + [QUIET] * 6
    history = [Candle("EURUSD", Timeframe.H1, T0 + timedelta(hours=i), o, h, low, c, 1.0)
               for i, (o, h, low, c) in enumerate(ohlc)]
    fire_times = {history[FLAT + k].time for k in fire_offsets}

    def evaluate(ctx):
        latest = ctx.candles_by_timeframe[Timeframe.H1][-1]
        if latest.time not in fire_times or ctx.open_positions:
            return StrategyEvaluation(None, "quiet")
        return StrategyEvaluation(
            Signal("stub", ctx.symbol, Direction.LONG, Timeframe.H1, ENTRY, stop, take_profit, "fire"), "fire")

    strategy = types.SimpleNamespace(name="stub", required_timeframes=(Timeframe.H1,), evaluate=evaluate)
    if leave_after is not None:  # a real plugin that leaves once `leave_after` bars have closed since it got in

        class ByTheClock(StrategyPlugin):
            name, required_timeframes, instruments, manage_stops = "stub", (Timeframe.H1,), ("EURUSD",), False

            def evaluate(self, context):
                return evaluate(context)

            def exit_reason(self, position, candles):
                done = [c for c in candles[Timeframe.H1] if c.time >= position.opened_at]
                return "time" if len(done) >= leave_after else None
        strategy = ByTheClock()
    if max_hold is not None:
        strategy.backtest_max_hold_bars = max_hold
    md = types.SimpleNamespace(get_history=lambda symbol, tf, count: history)
    manager = bt.StopManager(Settings(_env_file=None)) if managed else None
    with contextlib.redirect_stdout(io.StringIO()):  # the per-symbol banner and the no-terminal cost warning
        outcomes = bt.run_backtest_for_symbol(strategy, md, "EURUSD", manager)
    return [(o.result, round(o.gross_r, 6), o.fixed_result, round(o.fixed_gross_r, 6)) for o in outcomes]


def main() -> int:
    passed = []

    print("the first hour of a trade counts")
    got = run([(1.0000, 1.0003, 0.9989, 1.0002),    # entry bar: stop pierced, closes back above entry
               (1.0002, 1.0016, 1.0001, 1.0014)])   # then straight to the target
    passed.append(check("stop pierced inside the entry bar, then a rally to target: a LOSS (was booked as a win)",
                        got, [("loss", -1.0, "loss", -1.0)]))
    got = run([(1.0000, 1.0016, 0.9996, 1.0004),    # entry bar: target touched
               (1.0004, 1.0005, 0.9989, 0.9990)])   # then down through the stop
    passed.append(check("target reached inside the entry bar, then a fall through the stop: a WIN (was a loss)",
                        got, [("win", 1.5, "win", 1.5)]))
    got = run([(1.0000, 1.0016, 0.9989, 1.0000)])
    passed.append(check("the entry bar touches both: the stop, as on any other bar (conservative)",
                        got, [("loss", -1.0, "loss", -1.0)]))
    got = run([QUIET, (1.0000, 1.0001, 0.9989, 0.9991)])
    passed.append(check("a quiet entry bar changes nothing: stopped on the next bar", got, [("loss", -1.0, "loss", -1.0)]))

    print("\nthe engine's stop management sees the first hour too")
    got = run([(1.0000, 1.0011, 0.9997, 1.0006),    # entry bar reaches +1.1R: the engine moves the stop to entry
               (1.0006, 1.0007, 0.9999, 1.0003),    # dips through entry
               (1.0003, 1.0016, 1.0002, 1.0014)])   # then would have reached the target
    passed.append(check("+1R inside the entry bar, back through entry: stopped at entry; the fixed model wins",
                        got, [("moved_stop", 0.0, "win", 1.5)]))

    print("\none position per symbol still holds, counted from the entry bar")
    got = run([(1.0000, 1.0003, 0.9989, 1.0000),    # trade 1: entered here, stopped here
               QUIET,                               # second signal fires on this bar's close...
               (1.0000, 1.0016, 0.9997, 1.0012)],   # ...and is entered here: target
              fire_offsets=(0, 2))
    passed.append(check("a trade that ended inside its entry bar no longer blocks the next signal",
                        got, [("loss", -1.0, "loss", -1.0), ("win", 1.5, "win", 1.5)]))
    got = run([(1.0000, 1.0003, 0.9989, 1.0000),    # trade 1: entered and stopped here; the signal fires again on its close
               (1.0000, 1.0016, 0.9997, 1.0012)],   # trade 2: entered here
              fire_offsets=(0, 1))
    passed.append(check("...not even one on that very bar's close, which the engine would take (a leftover check dropped it)",
                        got, [("loss", -1.0, "loss", -1.0), ("win", 1.5, "win", 1.5)]))
    got = run([QUIET, QUIET, QUIET, (1.0000, 1.0016, 0.9997, 1.0012)], fire_offsets=(0, 2))
    passed.append(check("a trade still open when the second signal fires blocks it, as the engine would",
                        got, [("win", 1.5, "win", 1.5)]))

    print("\na time exit lands on the same bar as before")
    rising = [(1.0000, 1.0002, 0.9999, 1.0000 + 0.0001 * k) for k in range(1, 8)]
    got = run(rising, take_profit=None, stop=0.9000, max_hold=3, managed=False)
    passed.append(check("hold limit 3 = three bars AFTER the entry bar: marked out at that bar's close (+0.004)",
                        got, [("timeout", 0.004, "timeout", 0.004)]))

    print("\nan exit the strategy decides, as the engine asks for it")
    path = [QUIET, (1.0000, 1.0012, 0.9999, 1.0010), (1.0010, 1.0011, 0.9998, 1.0003), (1.0005, 1.0005, 1.0005, 1.0005)]
    got = run(path, take_profit=None, stop=0.9990, leave_after=3)
    passed.append(check("out at the open after the third bar closes (+0.5R), its stop not moved to entry at +1.2R on the way",
                        got, [("timeout", 0.5, "timeout", 0.5)]))
    got = run([QUIET, (1.0000, 1.0001, 0.9989, 0.9999), QUIET], take_profit=None, stop=0.9990, leave_after=3)
    passed.append(check("its stop still comes first", got, [("loss", -1.0, "loss", -1.0)]))
    got = run([QUIET, (1.0004, 1.0004, 1.0004, 1.0004), QUIET, QUIET], fire_offsets=(0, 1, 2), take_profit=None, stop=0.9990, leave_after=1)
    passed.append(check("it can leave and get in again on the same bar", len(got), 3))

    print("\na bar that opens beyond the stop fills at its open")
    got = run([QUIET, (0.9985, 0.9988, 0.9980, 0.9986)])
    passed.append(check("a gap of 5 pips past a 10-pip stop: -1.5R, not -1R", got, [("loss", -1.5, "loss", -1.5)]))
    got = run([(1.0000, 1.0012, 0.9997, 1.0010), (0.9995, 1.0000, 0.9993, 0.9996)])
    passed.append(check("...past a stop already moved to entry: -0.5R; the fixed stop is not reached",
                        got, [("moved_stop", -0.5, "timeout", got[0][3])]))

    print(f"\n{sum(passed)}/{len(passed)} checks passed")
    return 0 if all(passed) else 1


if __name__ == "__main__":
    sys.exit(main())
