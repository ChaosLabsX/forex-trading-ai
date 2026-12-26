r"""The backtest manages a stop the way the engine does, and the fixed model is unchanged.

    .venv\Scripts\python.exe scripts\test_backtest_exits.py

Until 2026-10-12 scripts/backtest.py held every stop where the strategy put it,
while the engine moves it to entry at +1R. So 12.7 years of backtest described a
strategy that wasn't the one trading. These checks walk hand-built H1 bars through
simulate_outcome() both ways: with the engine's own DefaultExecutionEngine moving
the stop, and with the stop held fixed exactly as before.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from backtest import (                                                            # noqa: E402
    StopManager, SymbolCosts, TradeOutcome, commission_in_r, cost_in_r, preregistered_checks,
    simulate_outcome, subset_stats,
)
from engine.config import Settings                                                 # noqa: E402
from engine.core.models import Candle, Direction, Timeframe                       # noqa: E402
from engine.plugins.execution.default_execution_engine import DefaultExecutionEngine  # noqa: E402

T0 = datetime(2026, 10, 12, 8, tzinfo=timezone.utc)
LONG, SHORT = Direction.LONG, Direction.SHORT
# entry 1.0000, risk 0.0010 (10 pips): stop 0.9990, target +1.5R = 1.0015
ENTRY, STOP, TARGET = 1.0000, 0.9990, 1.0015


def check(label: str, got, want) -> bool:
    if isinstance(want, tuple) and len(want) == 2 and isinstance(want[1], float):
        ok = got[0] == want[0] and abs(got[1] - want[1]) < 1e-9
    else:
        ok = got == want
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if not ok:
        print(f"         expected: {want}\n         actual  : {got}")
    return ok


def bars(*ohlc):
    return [Candle("EURUSD", Timeframe.H1, T0 + timedelta(hours=i), o, h, low, c, 1.0)
            for i, (o, h, low, c) in enumerate(ohlc)]


def both(direction, entry, stop, target, path, settings=None):
    manager = StopManager(settings or Settings(_env_file=None))
    return (simulate_outcome(direction, entry, stop, target, path, manager),
            simulate_outcome(direction, entry, stop, target, path))


def main() -> int:
    passed = []
    defaults = Settings(_env_file=None)
    print(f"(engine settings: breakeven at +{defaults.breakeven_at_r}R, trail past +{defaults.trail_start_r}R "
          f"by {defaults.trail_distance_r}R, enabled={defaults.trail_enabled})\n")

    print("the fixed model is exactly the old one")
    _, fixed = both(LONG, ENTRY, STOP, TARGET, bars((1.0, 1.0016, 0.9995, 1.0012)))
    passed.append(check("straight to target: +1.5R", fixed, ("win", 1.5)))
    _, fixed = both(LONG, ENTRY, STOP, TARGET, bars((1.0, 1.0005, 0.9989, 0.9992)))
    passed.append(check("straight to stop: -1R", fixed, ("loss", -1.0)))
    _, fixed = both(LONG, ENTRY, STOP, TARGET, bars((1.0, 1.0016, 0.9989, 1.0)))
    passed.append(check("one bar touching both: the stop (conservative)", fixed, ("loss", -1.0)))

    print("\ntoday's CHFJPY shape: +1R, then back to entry")
    path = bars((1.0, 1.0011, 0.9995, 1.0008),   # reaches +1.1R, closes +0.8R
                (1.0008, 1.0009, 0.9999, 1.0003),  # dips through entry
                (1.0003, 1.0016, 1.0001, 1.0014))  # then would have hit the target
    managed, fixed = both(LONG, ENTRY, STOP, TARGET, path)
    passed.append(check("managed: stop moved to entry, out at 0R", managed, ("moved_stop", 0.0)))
    passed.append(check("fixed: rides on to the target", fixed, ("win", 1.5)))

    print("\na bar that reaches +1R and closes below entry")
    path = bars((1.0, 1.0011, 0.9995, 0.9997), (0.9997, 0.9998, 0.9989, 0.9990))
    managed, fixed = both(LONG, ENTRY, STOP, TARGET, path)
    passed.append(check("managed: out at entry inside that bar", managed, ("moved_stop", 0.0)))
    passed.append(check("fixed: carried to the full stop", fixed, ("loss", -1.0)))

    print("\nbelow the +1R trigger nothing moves")
    path = bars((1.0, 1.0009, 0.9995, 1.0004), (1.0004, 1.0005, 0.9989, 0.9990))
    managed, fixed = both(LONG, ENTRY, STOP, TARGET, path)
    passed.append(check("+0.9R then the stop: -1R both ways", (managed, fixed), (("loss", -1.0), ("loss", -1.0))))

    print("\nshorts are the mirror image")
    path = bars((1.0, 1.0005, 0.9989, 0.9992), (0.9992, 1.0001, 0.9991, 0.9999),
                (0.9999, 1.0, 0.9984, 0.9986))
    managed, fixed = both(SHORT, ENTRY, 1.0010, 0.9985, path)
    passed.append(check("short managed: out at entry", managed, ("moved_stop", 0.0)))
    passed.append(check("short fixed: target", fixed, ("win", 1.5)))

    print("\ntrailing, for a target beyond +2R")
    path = bars((1.0, 1.0031, 0.9995, 1.0028), (1.0028, 1.0029, 1.0020, 1.0022))
    managed, fixed = both(LONG, ENTRY, STOP, 1.0050, path)
    passed.append(check("+3.1R: stop trails to +2.1R and is hit there", managed, ("moved_stop", 2.1)))
    passed.append(check("fixed: still open, marked to the last close", fixed, ("timeout", 2.2)))

    print("\nthe engine's switch is honoured")
    off = Settings(_env_file=None, trail_enabled=False)
    path = bars((1.0, 1.0011, 0.9995, 1.0008), (1.0008, 1.0009, 0.9999, 1.0003), (1.0003, 1.0016, 1.0001, 1.0014))
    managed, fixed = both(LONG, ENTRY, STOP, TARGET, path, off)
    passed.append(check("trail_enabled=false: managed == fixed", managed, fixed))

    print("\nit is the engine's code, not a copy")
    passed.append(check("StopManager drives DefaultExecutionEngine",
                        type(StopManager(defaults)._engine), DefaultExecutionEngine))
    manager = StopManager(defaults)
    a = simulate_outcome(LONG, ENTRY, STOP, TARGET, bars((1.0, 1.0011, 0.9995, 1.0008), (1.0008, 1.0009, 0.9999, 1.0)), manager)
    b = simulate_outcome(LONG, 2.0, 1.998, 2.003, bars((2.0, 2.0021, 1.9995, 2.0015), (2.0015, 2.0016, 1.9999, 2.0)), manager)
    passed.append(check("one manager, many trades: each keeps its own risk", (a, b), (("moved_stop", 0.0), ("moved_stop", 0.0))))

    print("\nthe fixed copy of a trade")
    o = TradeOutcome("EURUSD", LONG, T0, ENTRY, STOP, TARGET, "moved_stop", 0.0, -0.07, 0.07, 0.001,
                     fixed_result="win", fixed_gross_r=1.5)
    f = o.as_fixed()
    passed.append(check("as_fixed: fixed result, same cost", (f.result, f.gross_r, round(f.net_r, 6), f.cost_r),
                        ("win", 1.5, 1.43, 0.07)))
    passed.append(check("as_fixed keeps the commission share", o.as_fixed().commission_r, o.commission_r))

    print("\nthe 2026-11-03 pre-registered checks")
    costs = SymbolCosts(spread_price=0.00002, value_per_price_per_lot=100_000.0, min_stop_price=0.0,
                        point=0.00001, available=True)
    passed.append(check("commission share: $7 on a 10-pip stop at $10/pip = 0.07R",
                        round(commission_in_r(costs, 0.0010), 4), 0.07))
    passed.append(check("cost = spread + commission (0.02 + 0.07)", round(cost_in_r(costs, 0.0010), 4), 0.09))

    def trade(hour, net, commission_r=0.05, day=0):
        t = T0.replace(hour=hour) + timedelta(days=day)
        return TradeOutcome("EURUSD", LONG, t, ENTRY, STOP, TARGET, "win" if net > 0 else "loss",
                            net + 0.05, net, 0.05, 0.001, commission_r=commission_r)
    steady = [trade(7, 0.8 if i % 3 else -1.0, day=i) for i in range(300)]  # +0.2R a trade, 2 wins in 3
    st = subset_stats(steady)
    passed.append(check("steady winner: CI above zero and both halves positive -> PASS",
                        (st["passed"], st["lo"] > 0, st["first"] > 0, st["second"] > 0), (True, True, True, True)))
    fades = [trade(7, 0.6, day=i) for i in range(150)] + [trade(7, -0.7, day=150 + i) for i in range(150)]
    st = subset_stats(fades)
    passed.append(check("good first half, bad second half -> fail even if the total is ~0",
                        (st["passed"], st["first"] > 0, st["second"] < 0), (False, True, True)))
    noisy = [trade(7, 1.5 if i % 2 else -1.0, day=i) for i in range(20)]
    passed.append(check("positive mean on few trades but CI crosses zero -> fail", subset_stats(noisy)["passed"], False))
    passed.append(check("empty subset -> no stats", subset_stats([]), None))

    import io, contextlib
    mix = [trade(7, 0.5, 0.05, day=i) for i in range(60)] + [trade(9, -1.0, 0.15, day=i) for i in range(40)]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        preregistered_checks(mix)
    text = out.getvalue()
    line = lambda label: next(l for l in text.splitlines() if label in l)  # noqa: E731
    passed.append(check("H1 table sorts by the breakout bar's hour",
                        ("   60 trades" in line("07:00 bar  "), "   40 trades" in line("09:00 bar")), (True, True)))
    passed.append(check("H2 table splits commission at 0.08R",
                        ("   60 trades" in line("under 0.08R"), "   40 trades" in line("0.12R and over")), (True, True)))
    passed.append(check("rules are judged: H1 alone passes, the whole set is not judged",
                        (line("H1: 07:00 bar only").rstrip().endswith("PASS"),
                         line("(every trade").rstrip().endswith(("PASS", "fail"))), (True, False)))

    print("\nthe spread it charges is the usual one, not this second's")
    import types
    import numpy as np
    import backtest as bt
    from engine.plugins.brokers.mt5_time import ny_close_offset_seconds
    asked = []

    def ticks(symbol, start, end, flags):
        """Server-stamped ticks: 1 point wide on ordinary days, 70 on Christmas Eve, none on Christmas Day."""
        utc = start - timedelta(seconds=ny_close_offset_seconds(start))
        asked.append((utc.month, utc.day, utc.hour))
        if (utc.month, utc.day) == (12, 25):
            return np.zeros(0, dtype=[("bid", float), ("ask", float)])
        thin, points = (utc.month, utc.day) == (12, 24), 70 if (utc.month, utc.day) == (12, 24) else 1
        out = np.zeros(50 if thin else 1000, dtype=[("bid", float), ("ask", float)])
        out["bid"], out["ask"] = 1.1, 1.1 + points * 1e-5
        return out

    real = bt.mt5
    bt.mt5 = types.SimpleNamespace(copy_ticks_range=ticks, COPY_TICKS_INFO=1)
    try:
        got = bt.typical_spread("EURUSD", 1e-5, now=datetime(2026, 12, 26, 4, 10, tzinfo=timezone.utc))
        passed.append(check("run on the Saturday after Christmas: 1.0 point over 15 ordinary hours, not the 70 on screen",
                            (round(got[0], 6), got[1]), (1.0, 15)))
        passed.append(check("the holidays and the weekend are skipped; it went back to the 17th",
                            (min(asked), {h for *_, h in asked}), ((12, 17, 8), {8, 10, 14})))
        bt.mt5.copy_ticks_range = lambda *a: None
        passed.append(check("no ticks at all: says it does not know", bt.typical_spread("EURUSD", 1e-5), None))
    finally:
        bt.mt5 = real

    print("\nwith the market shut, the bars themselves prove the broker's clock - or stop the run")

    def week_bars(offset_hours):
        """Hourly bars of three years of FX weeks, stamped by a server whose offset is offset_hours(utc)."""
        stamps, sunday = [], datetime(2023, 1, 8, tzinfo=timezone.utc)
        while sunday.year < 2026:
            opens = sunday + timedelta(hours=21 if bt.new_york_is_dst(sunday + timedelta(hours=12)) else 22)
            for h in range(120):
                utc = opens + timedelta(hours=h)
                stamps.append(int((utc + timedelta(hours=offset_hours(utc))).timestamp()))
            sunday += timedelta(days=7)
        return stamps

    ny_server = week_bars(lambda utc: 3 if bt.new_york_is_dst(utc) else 2)
    eu_server = week_bars(lambda utc: 3 if bt.europe_is_dst(utc) else 2)
    on_time, weeks, telling_ok, telling = bt.weeks_on_ny_close(ny_server)
    passed.append(check("a server on the New York close: every week opens Monday 00:00",
                        (on_time == weeks > 150, telling_ok == telling >= 9), (True, True)))
    on_time, weeks, telling_ok, telling = bt.weeks_on_ny_close(eu_server)
    passed.append(check("a server on European time looks right most of the year, and is wrong in exactly the telling weeks",
                        (on_time > 0.9 * weeks, telling_ok, telling >= 9), (True, 0, True)))

    def closed_market():
        raise bt.ServerTimeUnavailable("EURUSD is not ticking")

    def verdict(stamps):
        md = types.SimpleNamespace(_offset=closed_market)
        bt.mt5 = types.SimpleNamespace(TIMEFRAME_H1=1, copy_rates_from_pos=lambda *a: np.array(
            [(t,) for t in stamps], dtype=[("time", "i8")]))
        try:
            bt.confirm_clock(md)
            return md._offset() / 3600 in (2.0, 3.0)
        except SystemExit as exc:
            return str(exc)[:5]
        finally:
            bt.mt5 = real
    passed.append(check("New York server, no live tick: runs", verdict(ny_server), True))
    passed.append(check("European server, no live tick: stops", verdict(eu_server), "STOP:"))
    passed.append(check("too little history to tell: stops", verdict(ny_server[:120 * 20]), "STOP:"))

    print(f"\n{sum(passed)}/{len(passed)} checks passed")
    return 0 if all(passed) else 1


if __name__ == "__main__":
    sys.exit(main())
