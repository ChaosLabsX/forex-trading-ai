r"""The mechanics of scripts/anomaly_screen.py, on made-up prices whose answers
are known. No market data: a screen that cannot find an effect planted in front
of it, or finds one in noise, proves nothing about real markets.

    .venv\Scripts\python.exe scripts\test_anomaly_screen.py
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import anomaly_screen as a  # noqa: E402

RESULTS: list[bool] = []


def check(label: str, got, want) -> None:
    ok = got == want
    RESULTS.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if not ok:
        print(f"         expected: {want}\n         actual  : {got}")


def stamp(text: str) -> int:
    return int(np.datetime64(text).astype("datetime64[s]").astype(int))


def text(seconds: int) -> str:
    return str(np.datetime64(int(seconds), "s"))[:16]


def market(symbol: str, start: str, end: str, step=a.HOUR, first=1, last=23, move=None, seed=0, **facts) -> a.Market:
    """Bars on every server weekday, first..last hour. `move(t, n)` returns each
    bar's move; without it, a random walk."""
    days = np.arange(np.datetime64(start), np.datetime64(end))
    days = days[(days.astype(int) + 3) % 7 < 5].astype("datetime64[s]").astype(np.int64)
    t = (days[:, None] + np.arange(first * a.HOUR, (last + 1) * a.HOUR, step)[None, :]).ravel()
    rng = np.random.default_rng(seed)
    r = move(t, rng) if move else rng.normal(0, 0.001, len(t))
    c = 100 * np.exp(np.cumsum(r))
    o = np.r_[100.0, c[:-1]]
    wick = np.abs(rng.normal(0, 0.0003, len(t))) * o
    return a.Market(symbol, t, o, np.maximum(o, c) + wick, np.minimum(o, c) - wick, c, **facts)


def main() -> int:
    print("clocks")
    check("the four daylight-saving Sundays of 2026",
          [a.sunday(2026, 3, 2), a.sunday(2026, 11, 1), a.sunday(2026, 3, -1), a.sunday(2026, 10, -1)],
          [date(2026, 3, 8), date(2026, 11, 1), date(2026, 3, 29), date(2026, 10, 25)])
    check("Sydney's: first Sundays of April and October", [a.sunday(2026, 4, 1), a.sunday(2026, 10, 1)],
          [date(2026, 4, 5), date(2026, 10, 4)])
    check("last Sunday of December does not run off the year", a.sunday(2026, 12, -1), date(2026, 12, 27))

    def local(when, zone):
        return text(a.local_seconds(np.array([stamp(when)]), zone)[0])
    check("23:00 server is 16:00 New York, winter and summer",
          [local("2026-01-15T23:00", "NY"), local("2026-07-15T23:00", "NY")], ["2026-01-15T16:00", "2026-07-15T16:00"])
    check("London: 21:00 in winter and summer, 20:00 in the weeks America has changed and Europe has not",
          [local(f"2026-{d}T23:00", "LON")[-5:] for d in ("01-15", "07-15", "03-20", "10-28")], ["21:00", "21:00", "20:00", "20:00"])
    check("Tokyo's 15:00 close is 08:00 server in winter, 09:00 in summer",
          [local("2026-01-15T08:00", "JST")[-5:], local("2026-07-15T09:00", "JST")[-5:]], ["15:00", "15:00"])
    check("Sydney's 16:00 close is 07:00 server in January and 09:00 in July",
          [local("2026-01-15T07:00", "SYD")[-5:], local("2026-07-15T09:00", "SYD")[-5:]], ["16:00", "16:00"])

    print("sessions")
    m = market("US500", "2026-01-05", "2026-02-07")
    s = a.find_sessions(m)
    first = slice(15, 22)  # hours 16..22 of the first day, bars starting at 01:00
    check("one a weekday, 09:00-16:00 New York, tradeable at the 23:00 bar",
          (len(s), text(m.t[s[0].after])), (25, "2026-01-05T23:00"))
    check("its high, low and close come from those seven bars only",
          (s[0].high, s[0].low, s[0].close), (m.h[first].max(), m.l[first].min(), m.c[21]))
    short_day = np.ones(len(m.t), bool)
    short_day[first] = False
    thin = a.Market("US500", *(x[short_day] for x in (m.t, m.o, m.h, m.l, m.c)))
    check("a holiday with no session bars is not a session", len(a.find_sessions(thin)), 24)
    tokyo = market("JP225", "2024-10-28", "2024-11-16")
    ends = [text(tokyo.t[x.after])[-5:] for x in a.find_sessions(tokyo)]
    check("Tokyo's longer day from 5 November 2024 (America's clocks changed on the 3rd)",
          (ends[0], ends[4], ends[5], ends[6], ends[-1]), ("09:00", "09:00", "08:00", "09:00", "09:00"))

    print("costs")
    m = market("US500", "2026-01-05", "2026-02-07", night_long=-2.5, night_short=-0.5, commission=0.3,
               spread={23: 1.0, 1: 4.0})
    at = {text(t): i for i, t in enumerate(m.t)}
    monday, tuesday, friday, next_monday = (at[f"2026-01-{d}T23:00"] for d in ("05", "06", "09", "12"))
    check("one night Monday to Tuesday, three Friday to Monday", (m.nights(monday, tuesday), m.nights(friday, next_monday)), (1, 3))
    check("none inside a day", m.nights(at["2026-01-06T01:00"], tuesday), 0)
    m.triple_day = 2
    check("a currency's three nights fall on Wednesday", (m.nights(monday, friday), m.nights(friday, next_monday)), (6, 1))
    m.triple_day = -1
    check("crypto pays every night, weekends too", m.nights(friday, next_monday), 3)
    m.triple_day = 4
    check("a long: the spread where it gets in, commission, the night", round(a.trade_cost(m, monday, tuesday, True), 6), 3.8)
    check("a short: the spread where it gets out", round(a.trade_cost(m, monday, at["2026-01-06T01:00"], False), 6), 4.8)
    check("an hour never measured is charged the worst one that was", m.spread_at(at["2026-01-06T10:00"]), 4.0)

    print("R1, index panic")

    def rebound(t, rng):
        """Every fourth day falls into its close, and 60bp more than it lost
        comes back the next morning; the others rise into theirs."""
        day = t // a.DAY
        nth = np.unique(day, return_inverse=True)[1]
        hour = t // a.HOUR % 24
        r = rng.normal(0, 0.0004, len(t))
        inside = (hour >= 16) & (hour < 23)
        r[inside] += np.where(nth[inside] % 4 == 0, -0.004, 0.001)
        r[(nth % 4 == 1) & (hour == 10)] += 0.028 + 0.006  # the fall back, and 60bp more
        return r
    m = market("US500", "2024-01-01", "2026-01-01", move=rebound, night_long=0.0, spread={23: 0.0})
    trades = a.index_panic(m, "2013-05-13")
    symbol, t, gross, cost, excess, _ = trades.arrays()
    falls = np.unique(m.t // a.DAY)[::4]
    check("buys at 23:00 on the days that close on their low, and only those",
          (set((t // a.DAY).tolist()) <= set(falls.tolist()), len(t) >= 0.95 * (len(falls) - 1), set((t % a.DAY // a.HOUR).tolist())),
          (True, True, {23}))
    check("finds the rebound that was planted (3.4%, and that next day's own 0.7% rise)", 400 < gross.mean() < 435, True)
    check("its excess over simply holding is smaller by the market's own drift",
          round(float((gross - excess).std()), 9) == 0 and gross.mean() > excess.mean() > 0, True)
    later = a.Market("US500", m.t, *(x.copy() for x in (m.o, m.h, m.l, m.c)))
    cut = int(t[50])
    for x in (later.o, later.h, later.l, later.c):
        x[m.t > cut] *= 1.5
    again = a.index_panic(later, "2013-05-13").arrays()[1]
    check("no look-ahead: tomorrow's prices do not change today's decision", again[:51].tolist(), t[:51].tolist())

    print("R1 with its stop")
    m = market("US500", "2024-01-01", "2024-06-01", move=rebound, night_long=0.0, spread={23: 0.0})
    base = a.index_panic(m, "2013-05-13", with_stop=True).arrays()
    k = int(np.flatnonzero(m.t == base[1][5])[0])
    risk = base[5][5] / a.BP
    stop = m.o[k] * (1 - risk)
    m.l[k + 2] = stop * 0.999
    hit = a.index_panic(m, "2013-05-13", with_stop=True).arrays()
    check("touched inside a bar: out at the stop, minus one R", round(hit[2][5] / hit[5][5], 6), -1.0)
    m.o[k + 2] = stop * 0.99
    gapped = a.index_panic(m, "2013-05-13", with_stop=True).arrays()
    check("opened beyond it: out at the open, worse than one R", round(gapped[2][5] / a.BP, 6), round(stop * 0.99 / m.o[k] - 1, 6))
    check("a stop uses only days already finished", bool(np.isfinite(base[5]).all()) and base[1][0] > m.t[0] + 14 * a.DAY, True)

    print("the fixed-hour rules")
    m = market("EURUSD", "2020-01-01", "2020-03-01", first=0, move=lambda t, rng: np.where((t // a.HOUR % 24 >= 9) & (t // a.HOUR % 24 < 15), -0.0002, 0.0001))
    r3 = a.trades_for(a.RULES["R3"], m).arrays()
    r4 = a.trades_for(a.RULES["R4"], m).arrays()
    check("R3 sells the euro 09:00-15:00 server and gains the fall", (len(r3[1]), round(r3[2].mean(), 2)), (43, 11.99))
    check("R4 buys it 18:00-23:00", (set((r4[1] % a.DAY // a.HOUR).tolist()), round(r4[2].mean(), 2)), ({18}, 5.0))
    m.symbol = "USDCHF"
    check("on a pair that begins with the dollar, both are the other way round",
          (round(a.trades_for(a.RULES["R3"], m).arrays()[2].mean(), 2), round(a.trades_for(a.RULES["R4"], m).arrays()[2].mean(), 2)), (-11.99, -5.0))
    year = market("EURUSD", "2020-01-01", "2021-01-01", first=0)
    r5 = a.trades_for(a.RULES["R5"], year).arrays()[1]
    by_date = {text(x)[:10]: text(x)[-5:] for x in r5}
    check("R5 starts at 01:00 UTC: 03:00 server in winter, 04:00 in summer", (by_date["2020-01-15"], by_date["2020-07-15"]), ("03:00", "04:00"))
    btc = market("BTCUSD", "2022-01-03", "2023-01-01", first=0, triple_day=-1)
    r7 = a.trades_for(a.RULES["R7"], btc).arrays()[1]
    check("R7 buys at 21:00 UTC all year", {text(x)[-5:] for x in a.local_seconds(r7, "UTC")}, {"21:00"})
    check("...and only after the authors' data ends", text(r7[0])[:10] >= "2022-02-04", True)

    print("R6, the last half hour")
    half = market("US500", "2021-01-04", "2021-03-06", step=a.HOUR // 2,
                  move=lambda t, rng: np.where(t % a.DAY == int(22.5 * a.HOUR), 0.0010, np.where(t % a.DAY == 12 * a.HOUR, np.where(t // a.DAY % 2, 0.004, -0.004), 0)))
    half.spread = {22: 0.0}
    r6 = a.last_half_hour(half, "2020-06-01").arrays()
    # the day's move includes yesterday's nothing-after-the-close, so its sign is the planted noon move's
    check("with the day: a gain after up days, a loss after down days, in a market that always rises at the end",
          {(int(x // a.DAY % 2), round(g)) for x, g in zip(r6[1], r6[2])}, {(1, 10), (0, -10)})
    check("held for the 22:30 bar", {text(x)[-5:] for x in r6[1]}, {"22:30"})

    print("R8, the turn of the month")
    m = market("US500", "2026-01-05", "2026-04-01", move=lambda t, rng: np.zeros(len(t)))
    r8 = a.turn_of_month(m, "2006-01-01").arrays()[1]
    check("in at the close before January's and February's last day",
          [text(x) for x in r8], ["2026-01-29T23:00", "2026-02-26T23:00"])
    i = int(np.flatnonzero(m.t == r8[0])[0])
    j = int(np.flatnonzero(m.t == stamp("2026-02-04T23:00"))[0])
    m.o[j] = m.o[i] * 1.01
    check("out at the close of the third day of the new month", round(a.turn_of_month(m, "2006-01-01").arrays()[2][0], 6), 100.0)

    print("the verdict")
    check("Student's t: the usual table", [round(a.upper_tail(t, 60), 4) for t in (1.671, 2.0, 2.66)], [0.05, 0.025, 0.005])
    check("Holm's correction", {k: round(v, 3) for k, v in a.holm({"a": 0.01, "b": 0.04, "c": 0.03}).items()}, {"a": 0.03, "c": 0.06, "b": 0.06})
    rng = np.random.default_rng(3)
    months = np.arange(np.datetime64("2016-01"), np.datetime64("2026-01")).astype("datetime64[s]").astype(np.int64)
    x = rng.normal(5, 20, len(months))
    alone, copied = a.by_month(x, months), a.by_month(np.repeat(x, 8), np.repeat(months, 8))
    check("eight markets falling together count as one bet, not eight", round(copied.t, 6), round(alone.t, 6))
    false = np.mean([a.by_month(rng.normal(0, 20, len(months)), months).p < 0.05 for _ in range(2000)])
    check(f"noise passes about one time in twenty ({false:.3f})", 0.038 < false < 0.062, True)
    rule = a.RULES["R3"]
    good = a.Trades([("EURUSD", int(t), 10 + g, 1.0, np.nan, np.nan) for t, g in zip(months, rng.normal(0, 5, len(months)))])
    v = a.judge(rule, good, since="2016-01-01")
    v.adjusted_p = v.net.p * 8
    check("a real 9bp net effect passes", v.fails(), [])
    dear = a.judge(rule, a.Trades([(s, t, g, 8.0, e, r) for s, t, g, _, e, r in good.rows]), since="2016-01-01")
    dear.adjusted_p = dear.net.p * 8
    check("the same effect dies if costs 1.5x higher would eat it", "loses if costs are half as high again" in dear.fails(), True)
    held = a.Trades([("US500", int(t), 10 + g, 1.0, g, np.nan) for t, g in zip(months, rng.normal(0, 5, len(months)))])
    v = a.judge(a.RULES["R1"], held, since="2016-01-01")
    v.adjusted_p = v.net.p * 8
    check("a long-only rule that merely rode the market up fails", v.fails(), ["no better than holding the market"])

    print(f"\n{sum(RESULTS)}/{len(RESULTS)} checks passed")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
