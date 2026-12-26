r"""The "noise area" day-trading system of Zarattini, Aziz & Barbon (2024) on
this broker's stock indices, at its costs.

    .venv\Scripts\python.exe scripts\noise_area_test.py --fetch       # history and costs from the local terminal (read-only)
    .venv\Scripts\python.exe scripts\noise_area_test.py --check       # is the data fit for this? prints no returns
    .venv\Scripts\python.exe scripts\noise_area_test.py --replicate   # is this their system? against their published months
    .venv\Scripts\python.exe scripts\noise_area_test.py --run         # the pre-registered test
    .venv\Scripts\python.exe scripts\noise_area_test.py --confirm     # the same rules on the markets held back

The rules, the windows and the pass criteria are in docs/research-log.md,
"Pre-registered: the noise area" (2026-12-26), committed before any return here
was computed.

THE SYSTEM. A stock session is expected to wander. How far, by each half hour
of the day, is the average distance from the open at that time over the last 14
sessions. That band around the open (and around yesterday's close, if it is
further out) is the noise area. On every half hour:

    above the band AND above the day's volume-weighted average price -> long
    below both                                                       -> short
    anything else                                                    -> flat

and always flat by the close, so no night is ever paid for. The one addition is
a stop one daily ATR from the entry, because the engine and the account's daily
cap need one. It is also the unit: 1R = one daily ATR.
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from anomaly_screen import (                                                      # noqa: E402
    BP, DAY, HOUR, MAX_GAP_DAYS, TEST_ENDS, TOKYO_LONGER_FROM, Estimate, Market, by_month, daily_atr, download,
    load, local_seconds, measure_spreads, trade_cost, utc_offset_hours,
)

HALF = HOUR // 2
LOOKBACK = 14   # sessions, theirs
STOP_ATR = 1.0  # daily ATR(14), ours
SPREADS = "spreads_day"
IDEAS_TRIED = 9  # with the eight rules of anomaly_screen.py, tried the same day
PUBLISHED = "2024-05-13"  # the first Monday after the paper's first version (2024-05-10): the rules were fixed by then

# The hours each stock market trades, local time.
HOURS = {
    "US500": ("NY", 9.5, 16.0), "USTEC": ("NY", 9.5, 16.0), "US30": ("NY", 9.5, 16.0),
    "DE40": ("CET", 9.0, 17.5), "UK100": ("LON", 8.0, 16.5), "JP225": ("JST", 9.0, 15.0),
    "HK50": ("HKT", 9.5, 16.0), "AUS200": ("SYD", 10.0, 16.0),
    # held back for --confirm
    "US2000": ("NY", 9.5, 16.0), "F40": ("CET", 9.0, 17.5), "STOXX50": ("CET", 9.0, 17.5),
    "ES35": ("CET", 9.0, 17.5), "IT40": ("CET", 9.0, 17.5), "NETH25": ("CET", 9.0, 17.5), "SWI20": ("CET", 9.0, 17.5),
}
MARKETS = ("US500", "USTEC", "US30", "DE40", "UK100", "JP225", "HK50", "AUS200")
HELD_BACK = ("US2000", "F40", "STOXX50", "ES35", "IT40", "NETH25", "SWI20")

# Their published monthly returns, % (the version that scales with volatility), August 2018 to April 2024:
# the months of their sample that this broker's half-hour bars cover.
THEIR_MONTHS = {
    2018: (None,) * 7 + (-1.7, -3.5, 13.4, 3.0, 12.5),
    2019: (0.9, -0.7, 2.9, 0.9, -5.1, -0.5, 1.4, 6.8, -1.4, 2.6, -1.7, 1.0),
    2020: (5.3, 1.9, -0.5, -1.8, -0.2, 8.0, 0.1, -1.8, 14.3, 2.8, -1.1, -1.9),
    2021: (7.8, 3.1, 0.7, 6.1, 2.6, -1.0, 2.8, 1.7, 2.8, 3.3, -3.2, 4.1),
    2022: (-5.5, 2.8, 0.2, 9.0, 2.1, 0.5, 0.2, 6.3, -1.0, 5.8, 1.6, 0.7),
    2023: (2.9, -1.3, 7.8, 1.8, 2.9, 4.1, 2.2, 6.0, 2.9, -1.1, 0.5, 3.8),
    2024: (8.8, -1.5, -0.4, 5.8),
}


# --- the system ------------------------------------------------------------

@dataclass(frozen=True)
class Trade:
    symbol: str
    entered: int   # server seconds
    long: bool
    gross: float   # the move in its favour, as a share of price
    cost: float    # bp
    risk: float    # distance to the stop, as a share of price
    stopped: bool


def wanted(price: float, upper: float, lower: float, vwap: float) -> int:
    """Where the system wants to be at a half-hour mark: 1 long, -1 short, 0 flat."""
    if price > max(upper, vwap):
        return 1
    if price < min(lower, vwap):
        return -1
    return 0


def session_bars(m: Market) -> tuple[list[np.ndarray], np.ndarray, np.ndarray, np.ndarray]:
    """(the bars of each session, local day, seconds into it, when that day's session ends)."""
    zone, _, closes = HOURS[m.symbol]
    local = local_seconds(m.t, zone)
    day, into = local // DAY, local % DAY
    ends = np.full(len(day), int(closes * HOUR))
    if m.symbol == "JP225":
        ends = np.where(day >= TOKYO_LONGER_FROM.astype(int), int(15.5 * HOUR), ends)
    inside = np.flatnonzero((into >= int(HOURS[m.symbol][1] * HOUR)) & (into < ends))
    cuts = np.flatnonzero(day[inside][1:] != day[inside][:-1]) + 1
    return (np.split(inside, cuts) if len(inside) else []), day, into, ends


def noise_area(m: Market) -> list[Trade]:
    """Every trade of the system. A decision at a mark uses bars closed by then
    and is filled at the next bar's open; the stop is watched inside each bar,
    before that bar's own decision."""
    sessions, day, into, ends = session_bars(m)
    atr_days, atr = daily_atr(m)
    opens = int(HOURS[m.symbol][1] * HOUR)
    moves: dict[int, deque] = defaultdict(lambda: deque(maxlen=LOOKBACK))
    last_close, last_day = None, None
    out: list[Trade] = []

    for bars in sessions:
        opening, today = float(m.o[bars[0]]), int(day[bars[0]])
        price, marks = m.c[bars], into[bars] + HALF
        volume = np.maximum(m.v[bars], 1.0)
        vwap = np.cumsum((m.h[bars] + m.l[bars] + m.c[bars]) / 3 * volume) / np.cumsum(volume)
        known = atr[np.searchsorted(atr_days, m.t[bars[0]] // DAY)]
        whole = into[bars[0]] == opens and bars[-1] + 1 < len(m.t)  # it opened on time, and something follows it
        if whole and last_close is not None and today - last_day <= MAX_GAP_DAYS and known > 0:
            top, bottom = max(opening, last_close), min(opening, last_close)
            side, i_in, paid, stop, risk = 0, -1, 0.0, 0.0, 0.0

            def close(j: int, at: float, stopped: bool = False) -> None:
                out.append(Trade(m.symbol, int(m.t[i_in]), side > 0, side * (at / paid - 1),
                                 trade_cost(m, i_in, j, side > 0), risk, stopped))

            for k, i in enumerate(bars):
                if side and ((m.l[i] <= stop) if side > 0 else (m.h[i] >= stop)):
                    close(i, min(stop, m.o[i]) if side > 0 else max(stop, m.o[i]), stopped=True)
                    side = 0
                if marks[k] >= ends[i]:
                    break
                past = moves[int(marks[k])]
                noise = sum(past) / LOOKBACK if len(past) == LOOKBACK else float("inf")
                want = wanted(price[k], top * (1 + noise), bottom * (1 - noise), vwap[k])
                if side and want != side:
                    close(i + 1, m.o[i + 1])
                    side = 0
                if want and not side and m.t[i + 1] - m.t[i] == HALF and i + 1 <= bars[-1]:
                    side, i_in, paid = want, i + 1, float(m.o[i + 1])
                    risk = STOP_ATR * known / paid
                    stop = paid * (1 - side * risk)
            if side:
                close(bars[-1] + 1, m.o[bars[-1] + 1])
        for k in range(len(bars)):
            moves[int(marks[k])].append(abs(price[k] / opening - 1))
        last_close, last_day = float(price[-1]), today
    return out


# --- the verdict -----------------------------------------------------------

@dataclass
class Result:
    n: int
    gross: Estimate        # R, before costs
    net: Estimate          # R
    cost: float            # R a trade
    halves: tuple[float, float]
    stressed: float        # net if every cost were half as high again
    since: Estimate        # net R since publication
    n_since: int
    per_market: list
    per_year: list
    sharpe: float          # of the daily total, a year
    bp: float              # net, bp of the position
    stopped: float


def assess(trades: list[Trade]) -> Result:
    end = int(TEST_ENDS.astype("datetime64[s]").astype(int)) + DAY
    rows = sorted((t for t in trades if t.entered < end), key=lambda t: t.entered)
    at = np.array([t.entered for t in rows], dtype=np.int64)
    risk = np.array([t.risk for t in rows])
    gross = np.array([t.gross for t in rows]) / risk
    cost = np.array([t.cost for t in rows]) / BP / risk
    net, symbol = gross - cost, np.array([t.symbol for t in rows], dtype=object)
    years = at.astype("datetime64[s]").astype("datetime64[Y]").astype(int) + 1970
    late = at >= int(np.datetime64(PUBLISHED).astype("datetime64[s]").astype(int))
    half = len(rows) // 2
    _, group = np.unique(at // DAY, return_inverse=True)
    daily = np.bincount(group, weights=net)
    return Result(
        len(rows), by_month(gross, at), by_month(net, at), float(cost.mean()),
        (float(net[:half].mean()), float(net[half:].mean())), float((gross - 1.5 * cost).mean()),
        by_month(net[late], at[late]), int(late.sum()),
        [(s, int((symbol == s).sum()), float(net[symbol == s].mean()), float(net[(symbol == s) & late].mean()))
         for s in dict.fromkeys(symbol)],
        [(int(y), float(net[years == y].mean())) for y in np.unique(years)],
        float(daily.mean() / daily.std(ddof=1) * np.sqrt(252)),
        float((net * risk).mean() * BP), float(np.mean([t.stopped for t in rows])),
    )


def show(r: Result, title: str) -> None:
    print(f"\n{title}\n    {r.n} trades over {r.net.months} months   before costs {r.gross.mean:+.4f}R (t {r.gross.t:+.2f})   "
          f"costs {r.cost:.4f}R   NET {r.net.mean:+.4f}R [{r.net.lo:+.4f}, {r.net.hi:+.4f}]  t {r.net.t:+.2f}  p {r.net.p:.5f}")
    print(f"    {r.bp:+.2f}bp of the position a trade   halves {r.halves[0]:+.4f} / {r.halves[1]:+.4f}   at 1.5x costs {r.stressed:+.4f}   "
          f"Sharpe {r.sharpe:.2f}   stopped out {r.stopped:.1%}")
    print(f"    since publication ({PUBLISHED}): {r.n_since} trades, {r.since.mean:+.4f}R [{r.since.lo:+.4f}, {r.since.hi:+.4f}]  "
          f"t {r.since.t:+.2f}  p {r.since.p:.4f}")
    print("    by market (all, since): " + "  ".join(f"{s} {a:+.3f} {b:+.3f} ({n})" for s, n, a, b in r.per_market))
    print("    by year:   " + "  ".join(f"{y % 100:02d} {v:+.3f}" for y, v in r.per_year))


def gather(markets: tuple[str, ...]) -> tuple[list[Trade], list[str]]:
    trades, missing = [], []
    for s in markets:
        m = load(s, "M30", SPREADS)
        if m is None or not len(m.t):
            missing.append(s)
        else:
            trades += noise_area(m)
    return trades, missing


def run() -> int:
    trades, missing = gather(MARKETS)
    r = assess(trades)
    show(r, "THE NOISE AREA, eight indices" + (f"; NO DATA: {', '.join(missing)}" if missing else ""))
    tests = [
        (f"net above zero, p < 0.05 / {IDEAS_TRIED} ideas", r.net.p < 0.05 / IDEAS_TRIED),
        ("both halves positive", min(r.halves) > 0),
        ("positive at 1.5x costs", r.stressed > 0),
        ("positive since publication", r.since.mean > 0),
        ("since publication on its own, p < 0.05", r.since.p < 0.05),
    ]
    for label, ok in tests:
        print(f"    [{'yes' if ok else 'NO '}] {label}")
    demo = all(ok for _, ok in tests[:4])
    print(f"    -> {'worth the held-back markets: run --confirm' if demo else 'FAIL'}")
    return 0


def confirm() -> int:
    trades, missing = gather(HELD_BACK)
    r = assess(trades)
    show(r, "THE NOISE AREA, HELD-BACK MARKETS" + (f"; NO DATA: {', '.join(missing)}" if missing else ""))
    print(f"    [{'yes' if r.net.p < 0.05 and r.net.mean > 0 else 'NO '}] net above zero, p < 0.05")
    print(f"    [{'yes' if r.since.mean > 0 else 'NO '}] positive since publication")
    return 0


# --- is it their system? ---------------------------------------------------

def replicate() -> int:
    """US500 on their years against their own published months: 100% of capital
    times min(4, 2% / the last 14 days' volatility), as they size it. Prints how
    alike the months are - this is a test of the code, not of the system."""
    m = load("US500", "M30", SPREADS)
    sessions, day, _, _ = session_bars(m)
    closes = np.array([m.c[b[-1]] for b in sessions])
    days = np.array([day[b[0]] for b in sessions])
    daily = np.r_[np.nan, closes[1:] / closes[:-1] - 1]
    leverage = {int(days[i]): min(4.0, 0.02 / float(np.std(daily[i - LOOKBACK:i], ddof=1))) for i in range(LOOKBACK + 1, len(days))}
    zone_day = {int(m.t[b[0]] // DAY): int(day[b[0]]) for b in sessions}
    by_day: dict[int, float] = defaultdict(float)
    for t in noise_area(m):
        d = zone_day.get(t.entered // DAY)
        by_day[d] += (t.gross - t.cost / BP) * leverage.get(d, 0.0)
    month_of = {d: str(np.datetime64(int(d), "D").astype("datetime64[M]")) for d in by_day}
    ours: dict[str, float] = defaultdict(lambda: 1.0)
    for d in sorted(by_day):
        ours[month_of[d]] *= 1 + by_day[d]
    pairs = [(v, (ours[f"{y}-{i:02d}"] - 1) * 100) for y, row in THEIR_MONTHS.items() for i, v in enumerate(row, 1) if v is not None]
    theirs, mine = np.array(pairs).T
    alike = float(np.corrcoef(theirs, mine)[0, 1])
    print(f"US500 against their SPY, {len(pairs)} months 2018-08 to 2024-04: correlation {alike:.2f}, same sign {np.mean(np.sign(theirs) == np.sign(mine)):.0%}")
    print(f"    average month: theirs {theirs.mean():+.2f}%, here {mine.mean():+.2f}%   -> {'their system' if alike >= 0.8 else 'NOT their system: the test would be void'}")
    return 0


# --- data ------------------------------------------------------------------

def session_hours(symbol: str) -> list[int]:
    """The broker-server hours this market's session touches, summer and winter."""
    zone, opens, closes = HOURS[symbol]
    days = np.array(["2026-01-15", "2026-07-15", "2026-03-20", "2026-10-28"], dtype="datetime64[D]")
    shift = 7 + utc_offset_hours("NY", days) - utc_offset_hours(zone, days)
    last = 15.5 if symbol == "JP225" else closes
    return sorted({int((h + s) % 24) for h in range(int(opens), int(last) + 1) for s in shift})


def check() -> int:
    """What the data holds, and what the smallest position would risk. No returns."""
    for s in MARKETS + HELD_BACK:
        m = load(s, "M30", SPREADS)
        if m is None or not len(m.t):
            print(f"{s:8} no data")
            continue
        sessions, _, into, ends = session_bars(m)
        on_time = np.mean([into[b[0]] == int(HOURS[s][1] * HOUR) for b in sessions])
        to_end = np.mean([into[b[-1]] + HALF == ends[b[-1]] for b in sessions])
        follows = np.mean([b[-1] + 1 < len(m.t) and m.t[b[-1] + 1] - m.t[b[-1]] == HALF for b in sessions])
        _, atr = daily_atr(m)
        spread = list(m.spread.values())
        print(f"{s:8} {np.datetime64(int(m.t[0]), 's').astype('datetime64[D]')} on, {len(sessions)} sessions, {np.median([len(b) for b in sessions]):.0f} half hours each; "
              f"open on time {on_time:.0%}, to the end {to_end:.0%}, can sell the close {follows:.0%}; "
              f"spread {min(spread):.2f}-{max(spread):.2f}bp, ATR {np.nanmedian(atr / m.c[-1]) * BP:.0f}bp")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    for name in ("--fetch", "--check", "--replicate", "--run", "--confirm"):
        p.add_argument(name, action="store_true")
    p.add_argument("--seconds", type=float, default=50)
    p.add_argument("--only", type=lambda x: set(x.split(",")), default=set(), metavar="SYM,SYM")
    a = p.parse_args()
    if a.fetch:
        symbols = [s for s in HOURS if not a.only or s in a.only]
        download({("M30", s) for s in symbols}, a.seconds)
        measure_spreads({s: session_hours(s) for s in symbols}, a.seconds, SPREADS)
    for asked, do in ((a.check, check), (a.replicate, replicate), (a.run, run), (a.confirm, confirm)):
        if asked:
            return do()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
