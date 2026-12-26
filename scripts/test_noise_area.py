r"""The mechanics of scripts/noise_area_test.py, on made-up days whose trades can
be worked out by hand. No market data.

    .venv\Scripts\python.exe scripts\test_noise_area.py

Fourteen quiet sessions that stray 10bp from their open at every half hour, so
the band is 10bp wide, and then the day under test.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import noise_area_test as n                                     # noqa: E402
from anomaly_screen import DAY, HOUR, Market                    # noqa: E402

RESULTS: list[bool] = []
HALF = HOUR // 2
QUIET = [10, -10] * 6 + [0]          # New York's 13 half hours, bp from 100, back to 100 by the close
FIRST = np.datetime64("2025-01-06")  # a Monday in winter: 09:30 New York is 16:30 on the broker's clock


def check(label: str, got, want) -> None:
    ok = got == want
    RESULTS.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if not ok:
        print(f"         expected: {want}\n         actual  : {got}")


def stamp(text: str) -> int:
    return int(np.datetime64(text).astype("datetime64[s]").astype(int))


def weekdays(count: int) -> list[int]:
    d, out = int(FIRST.astype(int)), []
    while len(out) < count:
        if (d + 3) % 7 < 5:
            out.append(d)
        d += 1
    return out


def market(*paths, opens_at=None, swing=100, drop=(), bend=None, symbol="US500", spread=None) -> Market:
    """A day a path of closes, bp from 100, in half hours from 09:30 New York.
    `swing`: how far each night strays both ways - that sets the ATR. `drop`:
    server times with no bar. `bend`: {server time: (open, low, high) in bp}."""
    rows = []
    for k, (day, path) in enumerate(zip(weekdays(len(paths)), paths)):
        level = (opens_at or {}).get(k, 0)
        for slot in range(2, 48):  # the broker's day is 01:00 to midnight
            at = day * DAY + slot * HALF
            if 33 <= slot < 33 + len(path):
                close, before = path[slot - 33], (level if slot == 33 else path[slot - 34])
                rows.append([at, before, max(before, close), min(before, close), close])
            else:
                here = level if slot < 33 else path[-1]
                rows.append([at, here, here + (swing if slot == 10 else 0), here - (swing if slot == 10 else 0), here])
    for r in rows:
        if bend and r[0] in bend:
            r[1], r[3], r[2] = bend[r[0]]
    rows = np.array([r for r in rows if r[0] not in set(drop)], dtype=float)
    o, h, l, c = (100 * (1 + rows[:, i] / 1e4) for i in (1, 2, 3, 4))
    return Market(symbol, rows[:, 0].astype(np.int64), o, h, l, c, spread=spread or {17: 1.0, 23: 3.0}, v=np.ones(len(rows)))


TEST_DAY = weekdays(15)[-1]


def on(clock: str) -> int:
    """That server time on the day under test."""
    hours, minutes = clock.split(":")
    return TEST_DAY * DAY + int(hours) * HOUR + int(minutes) * 60


def told(trades) -> list[tuple]:
    """(when it got in, side, bp made before costs) for each trade."""
    return [(str(np.datetime64(t.entered, "s"))[11:16], "long" if t.long else "short", round(t.gross * 1e4, 1)) for t in trades]


def main() -> int:
    quiet = [QUIET] * 14
    print("getting in and out")
    up = [5, 15, 30] + [40] * 10
    m = market(*quiet, up)
    got = n.noise_area(m)
    check("inside the band at 10:00, above it at 10:30: long at 10:30, out at the close", told(got), [("17:30", "long", 25.0)])
    check("it pays the spread of the hour it got in", got[0].cost, 1.0)
    check("one daily ATR to the stop: two hundred bp here", round(got[0].risk * 1e4), 200)
    down = n.noise_area(market(*quiet, [-x for x in up]))
    check("the mirror image: short", told(down), [("17:30", "short", 25.0)])
    check("a short pays the spread of the hour it gets out", down[0].cost, 3.0)
    check("a quiet day: nothing", told(n.noise_area(market(*quiet, QUIET))), [])
    later = n.noise_area(market(*quiet, up[:3] + [-200] * 10))
    check("what happens afterwards does not change where it got in", later[0].entered, got[0].entered)
    check("thirteen quiet sessions are not enough to know the band", n.noise_area(market(*quiet[:13], up)), [])

    print("the rules")
    flip = [15, 15, -15] + [-30] * 10
    check("through the other side: out, and short at the same mark", told(n.noise_area(market(*quiet, flip))),
          [("17:00", "long", -30.0), ("18:00", "short", 15.0)])
    check("back under the day's average price: out, though still above the band, and not in again",
          told(n.noise_area(market(*quiet, [60, 60, 60] + [20] * 10))), [("17:00", "long", -39.8)])
    check("back inside the band: out", told(n.noise_area(market(*quiet, [15, 15, 5, 5] + [5] * 9))), [("17:00", "long", -10.0)])
    gap = {14: 30}
    check("opened 30bp up: 25bp down from there is still above yesterday's band",
          told(n.noise_area(market(*quiet, [5] * 13, opens_at=gap))), [])
    check("...and below yesterday's close and its band is a short",
          told(n.noise_area(market(*quiet, [5, -15] + [-25] * 11, opens_at=gap))), [("17:30", "short", 10.0)])
    truth = [n.wanted(*x) for x in ((12, 10, -10, 5), (12, 10, -10, 13), (-12, 10, -10, -5), (-12, 10, -10, -13), (0, 10, -10, 1))]
    check("above both, above one, below both, below one, between", truth, [1, 0, -1, 0, 0])

    print("the stop")
    small = dict(swing=10)  # ATR 20bp
    spike = {on("18:00"): (30, -50, 40)}
    check("a plunge inside a bar: out at the stop, not at the bar's close, and in again at the next mark if still above",
          told(n.noise_area(market(*quiet, up, bend=spike, **small))), [("17:30", "long", -20.0), ("18:30", "long", 0.0)])
    fell = {on("18:30"): (-40, -50, 40)}
    check("a bar that opens beyond the stop fills at its open",
          told(n.noise_area(market(*quiet, up, bend=fell, **small)))[0], ("17:30", "long", -54.9))
    check("the stop is marked as one", [t.stopped for t in n.noise_area(market(*quiet, up, bend=spike, **small))], [True, False])

    print("hours")
    early = [on("20:00") + k * HALF for k in range(7)]
    check("a session cut short: out at the next price there is",
          told(n.noise_area(market(*quiet, up[:7] + [90] * 6, drop=early))), [("17:30", "long", 74.9)])
    lunch = [on("17:30")]
    check("no bar at the mark: no entry then; the next mark decides again",
          told(n.noise_area(market(*quiet, up, drop=lunch))), [("18:30", "long", 0.0)])
    check("the session that opened late is left out", n.noise_area(market(*quiet, up, drop=[on("16:30")])), [])
    t = np.arange(stamp("2024-10-28"), stamp("2024-11-16"), HALF)
    t = t[(t // DAY + 3) % 7 < 5]  # weekdays: the clocks change on a Sunday
    tokyo = Market("JP225", t, *(np.ones(len(t)),) * 4, v=np.ones(len(t)))
    check("Tokyo trades 12 half hours a day, 13 from 5 November 2024",
          sorted({len(b) for b in n.session_bars(tokyo)[0]}), [12, 13])

    print("does it find a trend, and only a trend?")

    def many(trend: float, seed: int) -> n.Result:
        rng = np.random.default_rng(seed)
        paths = [np.cumsum(rng.normal(trend * rng.choice((-1, 1)), 15, 13)).round(3) for _ in range(900)]
        return n.assess(n.noise_area(market(*paths, spread={17: 0.0})))
    planted, nothing = many(6, 1), many(0, 2)
    check("days that lean one way: found", (planted.gross.t > 5, planted.gross.mean > 0), (True, True))
    check("days that do not: nothing to find", abs(nothing.gross.t) < 2.5, True)

    print("the sums")
    when = [stamp(d) for d in ("2024-01-10", "2024-02-10", "2025-01-10", "2025-02-10")]
    r = n.assess([n.Trade("US500", w, True, g, 1.0, 0.01, False) for w, g in zip(when, (0.001, 0.002, 0.003, 0.004))])
    check("in R: 25bp made, 1bp paid, 100bp to the stop", (round(r.gross.mean, 4), round(r.cost, 4), round(r.net.mean, 4)), (0.25, 0.01, 0.24))
    check("the halves, and the trades since publication", (tuple(round(x, 3) for x in r.halves), r.n_since, round(r.since.mean, 3)), ((0.14, 0.34), 2, 0.34))

    print(f"\n{sum(RESULTS)}/{len(RESULTS)} checks passed")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
