r"""The mechanics of scripts/rebalancing_test.py, with no market data.

    .venv\Scripts\python.exe scripts\test_rebalancing.py
"""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import rebalancing_test as rt  # noqa: E402


def check(label: str, got, want) -> bool:
    ok = got == want
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if not ok:
        print(f"         expected: {want}\n         actual  : {got}")
    return ok


def weekdays(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def main() -> int:
    passed = []
    print("the drifting portfolio")
    passed.append(check("stocks +10% against bonds in a day: 2.26 points overweight (the paper's own example)",
                        round((rt.drift(0.6, 0.10, 0.0) - 0.6) * 100, 2), 2.26))
    flat = np.zeros(6)
    up = np.array([0.0, 0.03, 0.0, 0.0, 0.0, 0.0])
    none = np.zeros(6, bool)
    threshold, calendar = rt.signals(up, flat, none)
    one = rt.drift(0.6, 0.03, 0.0) - 0.6
    passed.append(check("one +3% day: every portfolio is overweight by the same 0.71 points at its close",
                        (round(threshold[1], 6), round(calendar[1], 6)), (round(one, 6), round(one, 6))))
    above = (rt.THRESHOLDS < one).sum()  # these sell back to 60/40 the next day
    passed.append(check("the day after, those with a tighter band are back at 60/40; the wide ones and the monthly one are not",
                        (round(threshold[2], 6), round(calendar[2], 6)),
                        (round(one * (26 - above) / 26, 6), round(one, 6))))
    month_end = np.array([False, False, True, False, False, False])
    _, calendar = rt.signals(up, flat, month_end)
    passed.append(check("the monthly portfolio keeps its overweight on the last day of the month and is reset after it",
                        [round(x, 6) for x in calendar], [0, round(one, 6), round(one, 6), 0, 0, 0]))

    print("the calendar")
    days = weekdays(date(2026, 9, 1), 60)  # 1 September to 23 November: the last month is incomplete
    last, in_week, first = rt.month_position(days)
    passed.append(check("last business days", [d for d, x in zip(days, last) if x], [date(2026, 9, 30), date(2026, 10, 30)]))
    passed.append(check("the last week is five business days", [d.day for d, x in zip(days, in_week) if x and d.month == 9],
                        [24, 25, 28, 29, 30]))
    passed.append(check("first business days", [d for d, x in zip(days, first) if x],
                        [date(2026, 9, 1), date(2026, 10, 1), date(2026, 11, 2)]))
    passed.append(check("an unfinished final month has no last week yet", [d for d, x in zip(days, in_week) if x and d.month == 11], []))

    print("the position: against the overweight, then with it")
    threshold = np.full(60, 0.0075)
    calendar = np.full(60, 0.02)
    held = dict(zip(days, rt.positions(threshold, calendar, in_week, first)))
    passed.append(check("mid-month: only the threshold part, half of -0.75%/1.5%", held[date(2026, 9, 15)], -0.25))
    passed.append(check("last week, stocks ahead: short a further half", held[date(2026, 9, 28)], -0.75))
    passed.append(check("first day of the month: the calendar part turns long for the reversal", held[date(2026, 10, 1)], 0.25))
    passed.append(check("second day: threshold part alone again", held[date(2026, 10, 2)], -0.25))

    print("no look-ahead")
    rng = np.random.default_rng(1)
    s, b = rng.normal(0, 0.01, 60), rng.normal(0, 0.003, 60)
    s2, b2 = s.copy(), b.copy()
    s2[40:], b2[40:] = rng.normal(0, 0.05, 20), rng.normal(0, 0.02, 20)
    p1 = rt.positions(*rt.signals(s, b, last), in_week, first)
    p2 = rt.positions(*rt.signals(s2, b2, last), in_week, first)
    passed.append(check("a different future changes no position taken before it",
                        (bool(np.array_equal(p1[:40], p2[:40])), bool(np.array_equal(p1[40:], p2[40:]))), (True, False)))

    print("the bond, the interval, and the sign of a planted effect")
    r = rt.bond_returns(np.array([4.0, 4.0, 4.1]), np.array([0.0, 1.0, 1.0]))
    passed.append(check("yield unchanged: one day's coupon (1.1bp); up 0.1 point: about -0.80%",
                        (round(r[1] * 1e4, 1), round(r[2] * 100, 2)), (1.1, -0.80)))
    n = 1500
    long_days = weekdays(date(2017, 1, 2), n)
    last, in_week, first = rt.month_position(long_days)
    s, b = rng.normal(0, 0.011, n), rng.normal(0, 0.003, n)
    for t in range(n - 1):  # plant the paper's effect: next-day return falls 17bp per SD of overweight
        thr, _ = (s[max(0, t - 9):t + 1].sum(), 0)
        s[t + 1] -= 0.0017 * thr / 0.035
    held = rt.positions(*rt.signals(s, b, last), in_week, first)
    planted = held[:-1] * (s[1:] - b[1:])
    lo, hi, months = rt.month_ci(planted, long_days[1:])
    passed.append(check("an effect of the published size, planted, comes out positive", planted.mean() > 0, True))
    passed.append(check("the interval contains the mean and counts months, not days",
                        (lo < planted.mean() < hi, months), (True, 69)))
    noise = rng.normal(0, 0.01, n)
    lo, hi, _ = rt.month_ci(noise - noise.mean(), long_days)
    passed.append(check("no effect: the interval spans zero", lo < 0 < hi, True))

    print(f"\n{sum(passed)}/{len(passed)} checks passed")
    return 0 if all(passed) else 1


if __name__ == "__main__":
    sys.exit(main())
