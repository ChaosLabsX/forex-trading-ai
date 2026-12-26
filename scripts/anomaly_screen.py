r"""Eight published market effects, one fixed rule each, tested once on the
years AFTER the data their authors used.

    .venv\Scripts\python.exe scripts\anomaly_screen.py --fetch --spreads   # history and costs from the local terminal (read-only)
    .venv\Scripts\python.exe scripts\anomaly_screen.py --check         # is the data fit for this? prints no returns
    .venv\Scripts\python.exe scripts\anomaly_screen.py --run           # the pre-registered test
    .venv\Scripts\python.exe scripts\anomaly_screen.py --confirm R1    # a rule that passed, on markets held back
    .venv\Scripts\python.exe scripts\anomaly_screen.py --control       # can this code find the effects where they were found?

The rules, the windows and the pass criteria are in docs/research-log.md,
"Pre-registered: eight published effects" (2026-12-26), written and committed
before any return here was computed. Nothing in RULES may be changed to make
one pass. A new idea is a new pre-registration.

Returns are in basis points of the position (100bp = 1%). Bars are BID prices:
a long pays the spread when it enters, a short when it leaves. Every cost is
today's, as a share of price, charged to every year - the question is what a
rule would make NOW, not what it made when money was free.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

DATA = ROOT / "data"
HOUR, DAY = 3600, 86400
BP = 1e4

# --- the markets -----------------------------------------------------------

# (time zone, first session hour, hour the session has ended by), local time.
# Whole hours, because the bars are: New York's 09:30-16:00 is 09-16 here, and
# Frankfurt's 17:35 auction is inside the hour that ends at 18:00.
SESSIONS = {
    "US500": ("NY", 9, 16), "USTEC": ("NY", 9, 16), "US30": ("NY", 9, 16),
    "DE40": ("CET", 9, 18), "UK100": ("LON", 8, 17),
    "JP225": ("JST", 9, 15), "HK50": ("HKT", 9, 16), "AUS200": ("SYD", 10, 16),
    # held back for --confirm
    "US2000": ("NY", 9, 16), "CA60": ("NY", 9, 16), "F40": ("CET", 9, 18),
    "STOXX50": ("CET", 9, 18), "ES35": ("CET", 9, 18), "IT40": ("CET", 9, 18),
    "NETH25": ("CET", 9, 18), "SE30": ("CET", 9, 18), "SWI20": ("CET", 9, 18),
    "MidDE50": ("CET", 9, 18), "NOR25": ("CET", 9, 17), "SA40": ("JNB", 9, 17),
    "CHINA50": ("HKT", 9, 15), "CHINAH": ("HKT", 9, 16),
}
# Tokyo's session was lengthened from 15:00 to 15:30 on 2024-11-05.
TOKYO_LONGER_FROM = np.datetime64("2024-11-05")
MAIN_INDICES = ("US500", "USTEC", "US30", "DE40", "UK100", "JP225", "HK50", "AUS200")
HELD_BACK_INDICES = ("US2000", "CA60", "F40", "STOXX50", "ES35", "IT40", "NETH25", "SE30",
                     "SWI20", "MidDE50", "NOR25", "SA40", "CHINA50", "CHINAH")
# When each cash market closes to the minute, for the last half hour (R6).
HALF_HOUR_CLOSE = {"US500": ("NY", 16.0), "USTEC": ("NY", 16.0), "US30": ("NY", 16.0),
                   "DE40": ("CET", 17.5), "UK100": ("LON", 16.5), "JP225": ("JST", 15.0),
                   "HK50": ("HKT", 16.0), "AUS200": ("SYD", 16.0)}

IBS_BUY_BELOW = 0.10  # Pagonidis 2013
STOP_ATR = 2.0        # the tradeable version's stop, in daily ATR(14)
ATR_DAYS = 14
MIN_SESSION_BARS = 3
MAX_GAP_DAYS = 6      # further apart than this and the history has a hole


@dataclass(frozen=True)
class Rule:
    key: str
    name: str
    source: str
    since: str               # the first day the authors did not have
    markets: tuple[str, ...]
    held_back: tuple[str, ...]
    long_only: bool = False  # must then also beat simply holding the market


RULES = {r.key: r for r in (
    Rule("R1", "index panic: buy a close in the bottom tenth of the day's range, sell the next close",
         "Pagonidis 2013", "2013-05-13", MAIN_INDICES, HELD_BACK_INDICES, True),
    Rule("R2", "gold in Asian hours: buy 18:00, sell 02:00 New York",
         "CBS thesis 2019", "2019-01-01", ("XAUUSD",), ("XAGUSD",), True),
    Rule("R3", "dollars into the ECB fix: sell EUR and GBP 02:00-08:00 New York",
         "Krohn, Mueller & Whelan 2024", "2020-01-01", ("EURUSD", "GBPUSD"), ("USDCHF",)),
    Rule("R4", "out of dollars after the London fix: buy EUR and GBP 11:00-16:00 New York",
         "Krohn, Mueller & Whelan 2024", "2020-01-01", ("EURUSD", "GBPUSD"), ("USDCHF",)),
    Rule("R5", "out of dollars after the Tokyo fix: buy EUR, GBP and JPY to 02:00 New York",
         "Krohn, Mueller & Whelan 2024", "2020-01-01", ("EURUSD", "GBPUSD", "USDJPY"), ("AUDUSD", "NZDUSD", "USDCHF")),
    Rule("R6", "the last half hour of a stock session follows the day",
         "Baltussen, Da, Lammers & Martens 2021", "2020-06-01", MAIN_INDICES, ("F40", "STOXX50")),
    Rule("R7", "bitcoin 21:00-23:00 UTC", "Quantpedia 2022", "2022-02-04", ("BTCUSD",), ("ETHUSD",), True),
    Rule("R8", "turn of the month: indices, the last trading day and the next three",
         "McConnell & Xu 2008", "2006-01-01", MAIN_INDICES, HELD_BACK_INDICES, True),
)}
TEST_ENDS = np.datetime64("2026-12-24")  # Christmas Eve: the last day of ordinary prices when this was written


# --- time ------------------------------------------------------------------
# zoneinfo needs a time-zone database Windows does not ship, so the four
# daylight-saving rules that matter are written out. They change on Sundays,
# when these markets are shut, so a rule per DATE is exact for all but bitcoin.

def sunday(year: int, month: int, nth: int) -> date:
    """The nth Sunday of a month; -1 is the last."""
    if nth > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (nth - 1))
    last = date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() + 1) % 7)


def _between(days: np.ndarray, start, end) -> np.ndarray:
    """Whether each day falls in [start(year), end(year))."""
    years = days.astype("datetime64[Y]").astype(int) + 1970
    out = np.zeros(len(days), bool)
    for y in np.unique(years):
        m = years == y
        out[m] = (days[m] >= np.datetime64(start(y))) & (days[m] < np.datetime64(end(y)))
    return out


def utc_offset_hours(zone: str, days: np.ndarray) -> np.ndarray:
    if zone == "NY":
        return -5 + _between(days, lambda y: sunday(y, 3, 2), lambda y: sunday(y, 11, 1)).astype(int)
    if zone in ("CET", "LON"):
        summer = _between(days, lambda y: sunday(y, 3, -1), lambda y: sunday(y, 10, -1)).astype(int)
        return (1 if zone == "CET" else 0) + summer
    if zone == "SYD":
        return 11 - _between(days, lambda y: sunday(y, 4, 1), lambda y: sunday(y, 10, 1)).astype(int)
    return np.full(len(days), {"JST": 9, "HKT": 8, "JNB": 2, "UTC": 0}[zone])


def local_seconds(server: np.ndarray, zone: str) -> np.ndarray:
    """Broker-server stamps to local wall-clock seconds. The server is New York
    plus seven hours all year (measured; see get_history in mt5_broker.py)."""
    ny_wall = server - 7 * HOUR
    days = ny_wall.astype("datetime64[s]").astype("datetime64[D]")
    utc = ny_wall - utc_offset_hours("NY", days) * HOUR
    return utc + utc_offset_hours(zone, utc.astype("datetime64[s]").astype("datetime64[D]")) * HOUR


# --- one market's history --------------------------------------------------

@dataclass
class Market:
    symbol: str
    t: np.ndarray  # server seconds, bar open
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    night_long: float = 0.0   # bp a night, negative = you pay
    night_short: float = 0.0
    triple_day: int = 4       # weekday charged three nights; 4 = Friday, -1 = none
    commission: float = 0.0   # bp a round trip
    spread: dict = field(default_factory=dict)  # server hour -> bp
    v: np.ndarray | None = None  # ticks in the bar

    def spread_at(self, i: int) -> float:
        hour = int(self.t[min(i, len(self.t) - 1)] // HOUR % 24)
        known = self.spread
        return known.get(hour, max(known.values()) if known else 0.0)

    def nights(self, i: int, j: int) -> int:
        """Rollovers between two bars: server midnights after a weekday, three
        on the day that carries the weekend. A market with no such day (crypto)
        is charged every night."""
        first, last = int(self.t[i] // DAY), int(self.t[j] // DAY)
        if self.triple_day < 0:
            return last - first
        total = 0
        for d in range(first, last):
            weekday = (d + 3) % 7  # 1970-01-01 was a Thursday
            if weekday < 5:
                total += 3 if weekday == self.triple_day else 1
        return total


@dataclass(frozen=True)
class Session:
    day: np.datetime64
    high: float
    low: float
    close: float
    after: int  # index of the first bar after it: where a rule that waited for the close can trade


def find_sessions(m: Market) -> list[Session]:
    zone, opens, ends = SESSIONS[m.symbol]
    local = local_seconds(m.t, zone)
    day = local.astype("datetime64[s]").astype("datetime64[D]")
    hour = local // HOUR % 24
    end = np.full(len(day), ends)
    if m.symbol == "JP225":
        end = np.where(day >= TOKYO_LONGER_FROM, 16, ends)
    inside = np.flatnonzero((hour >= opens) & (hour < end))
    out = []
    if not len(inside):
        return out
    cuts = np.flatnonzero(day[inside][1:] != day[inside][:-1]) + 1
    for part in np.split(inside, cuts):
        if len(part) < MIN_SESSION_BARS or part[-1] + 1 >= len(m.t):
            continue
        out.append(Session(day[part[0]], float(m.h[part].max()), float(m.l[part].min()),
                           float(m.c[part[-1]]), int(part[-1]) + 1))
    return out


def daily_atr(m: Market) -> tuple[np.ndarray, np.ndarray]:
    """(server days, ATR known at the START of each day): the mean true range of
    the 14 server days before it."""
    day = m.t // DAY
    starts = np.flatnonzero(np.r_[True, day[1:] != day[:-1]])
    high = np.maximum.reduceat(m.h, starts)
    low = np.minimum.reduceat(m.l, starts)
    close = m.c[np.r_[starts[1:] - 1, len(day) - 1]]
    before = np.r_[close[0], close[:-1]]
    true_range = np.maximum(high, before) - np.minimum(low, before)
    known = np.full(len(starts), np.nan)
    total = np.cumsum(np.r_[0.0, true_range])
    known[ATR_DAYS:] = (total[ATR_DAYS:-1] - total[:-ATR_DAYS - 1]) / ATR_DAYS
    return day[starts], known


# --- the rules -------------------------------------------------------------

@dataclass
class Trades:
    """One row per trade: entry time, the move in the trade's favour before
    costs, the costs, and the move beyond what holding the market gives."""
    rows: list = field(default_factory=list)

    def add(self, symbol, t, gross, cost, excess=float("nan"), risk=float("nan")):
        self.rows.append((symbol, int(t), gross * BP, cost, excess * BP, risk * BP))

    def arrays(self, since: str = "1970-01-01", until=TEST_ENDS):
        start = np.datetime64(since).astype("datetime64[s]").astype(int)
        end = np.datetime64(until).astype("datetime64[s]").astype(int) + DAY
        rows = sorted((r for r in self.rows if start <= r[1] < end), key=lambda r: r[1])
        cols = list(zip(*rows)) if rows else [[]] * 6
        return (np.array(cols[0], dtype=object), np.array(cols[1], dtype=np.int64),
                *(np.array(c, dtype=float) for c in cols[2:]))


def trade_cost(m: Market, i: int, j: int, long: bool) -> float:
    spread = m.spread_at(i) if long else m.spread_at(j)
    return spread + m.commission - m.nights(i, j) * (m.night_long if long else m.night_short)


def in_window(m: Market, sessions: list[Session], since: str) -> list[int]:
    """Sessions whose next one is near enough to be the next trading day."""
    first = np.datetime64(since)
    return [k for k in range(len(sessions) - 1)
            if sessions[k].day >= first
            and (sessions[k + 1].day - sessions[k].day).astype(int) <= MAX_GAP_DAYS]


def index_panic(m: Market, since: str, with_stop: bool = False) -> Trades:
    out, s = Trades(), find_sessions(m)
    usable = in_window(m, s, since)
    moves = {k: m.o[s[k + 1].after] / m.o[s[k].after] - 1 for k in usable}
    usual = float(np.mean(list(moves.values()))) if moves else 0.0
    days, atr = daily_atr(m)
    for k in usable:
        x = s[k]
        if x.high <= x.low or (x.close - x.low) / (x.high - x.low) >= IBS_BUY_BELOW:
            continue
        i, j = x.after, s[k + 1].after
        entry, gross, risk = m.o[i], moves[k], float("nan")
        if with_stop:
            known = atr[np.searchsorted(days, m.t[i] // DAY)]
            if not known > 0:
                continue
            risk = STOP_ATR * known / entry
            stop = entry * (1 - risk)
            hit = np.flatnonzero(m.l[i:j] <= stop)
            if len(hit):
                j = i + int(hit[0])
                gross = min(stop, m.o[j] if j > i else stop) / entry - 1
        out.add(m.symbol, m.t[i], gross, trade_cost(m, i, j, True), moves[k] - usual, risk)
    return out


def _at(m: Market, seconds: np.ndarray) -> np.ndarray:
    """Index of the bar opening at each instant, or -1."""
    i = np.searchsorted(m.t, seconds)
    i = np.where(i < len(m.t), i, 0)
    return np.where(m.t[i] == seconds, i, -1)


def _server_days(m: Market, since: str, weekdays_only: bool = True) -> np.ndarray:
    d = np.unique(m.t // DAY)
    d = d[d >= np.datetime64(since).astype("datetime64[D]").astype(int)]
    return d[(d + 3) % 7 < 5] if weekdays_only else d


def fixed_hours(m: Market, since: str, start, end, long: bool, drift_hours: float = 0.0,
                weekdays_only: bool = True) -> Trades:
    """Hold from one server time to another on every day. `start` and `end` are
    seconds after server midnight, a number or an array by day. drift_hours:
    the market's own trading hours a day, for the share holding it would give."""
    out = Trades()
    days = _server_days(m, since, weekdays_only)
    i, j = _at(m, days * DAY + start), _at(m, days * DAY + end)
    nxt = np.searchsorted(m.t, m.t[np.maximum(i, 0)] + DAY)  # about a day later, for the drift
    hours = np.broadcast_to(np.asarray(end) - np.asarray(start), days.shape) / HOUR
    for k in np.flatnonzero((i >= 0) & (j >= 0)):
        move = m.o[j[k]] / m.o[i[k]] - 1
        excess = float("nan")
        if drift_hours and nxt[k] < len(m.t):
            excess = move - hours[k] / drift_hours * (m.o[nxt[k]] / m.o[i[k]] - 1)
        out.add(m.symbol, m.t[i[k]], move if long else -move, trade_cost(m, i[k], j[k], long), excess)
    return out


def last_half_hour(m: Market, since: str) -> Trades:
    """30-minute bars: the sign of the move from the last cash close to half an
    hour before this one, held for that half hour."""
    out = Trades()
    zone, close = HALF_HOUR_CLOSE[m.symbol]
    local = local_seconds(m.t, zone)
    day = local // DAY
    into = local % DAY
    ends = np.full(len(day), int(close * HOUR))
    if m.symbol == "JP225":
        ends = np.where(day >= TOKYO_LONGER_FROM.astype(int), int(15.5 * HOUR), ends)
    last = np.flatnonzero(into == ends - HOUR // 2)  # the bar that is the last half hour
    first = np.datetime64(since).astype(int)
    for a, b in zip(last[:-1], last[1:]):
        if day[b] < first or day[b] - day[a] > MAX_GAP_DAYS or b + 1 >= len(m.t):
            continue
        so_far = m.o[b] / m.c[a] - 1
        if so_far == 0:
            continue
        long = so_far > 0
        move = m.c[b] / m.o[b] - 1
        out.add(m.symbol, m.t[b], move if long else -move, trade_cost(m, b, b, long))
    return out


def turn_of_month(m: Market, since: str) -> Trades:
    """In at the close before the last trading day, out at the close of the
    third day of the new month: four sessions."""
    out, s = Trades(), find_sessions(m)
    usable = in_window(m, s, since)
    usual = float(np.mean([m.o[s[k + 1].after] / m.o[s[k].after] - 1 for k in usable])) if usable else 0.0
    month = [int(x.day.astype("datetime64[M]").astype(int)) for x in s]
    for k in range(2, len(s) - 3):
        # k is the first session of a month
        if month[k] == month[k - 1] or s[k].day < np.datetime64(since) or month[k] - month[k - 1] != 1:
            continue
        if (s[k + 2].day - s[k - 2].day).astype(int) > 4 + 2 * MAX_GAP_DAYS:
            continue
        i, j = s[k - 2].after, s[k + 2].after
        move = m.o[j] / m.o[i] - 1
        out.add(m.symbol, m.t[i], move, trade_cost(m, i, j, True), move - 4 * usual)
    return out


def tokyo_fix_hour(days: np.ndarray) -> np.ndarray:
    """Server seconds of the first whole hour after Tokyo's 09:55 fix: 01:00 UTC."""
    summer = utc_offset_hours("NY", days.astype("datetime64[D]")) == -4
    return np.where(summer, 4, 3) * HOUR


def trades_for(rule: Rule, m: Market) -> Trades:
    since = rule.since
    dollar_first = m.symbol.startswith("USD")  # USDJPY, USDCHF: buying the other side is a short
    if rule.key == "R1":
        return index_panic(m, since)
    if rule.key == "R2":
        return fixed_hours(m, since, 1 * HOUR, 9 * HOUR, True, drift_hours=23)
    if rule.key == "R3":
        return fixed_hours(m, since, 9 * HOUR, 15 * HOUR, dollar_first)
    if rule.key == "R4":
        return fixed_hours(m, since, 18 * HOUR, 23 * HOUR, not dollar_first)
    if rule.key == "R5":
        return fixed_hours(m, since, tokyo_fix_hour(_server_days(m, since)), 9 * HOUR, not dollar_first)
    if rule.key == "R6":
        return last_half_hour(m, since)
    if rule.key == "R7":
        days = _server_days(m, since, weekdays_only=False)
        summer = utc_offset_hours("NY", days.astype("datetime64[D]")) == -4
        start = np.where(summer, 24, 23) * HOUR
        return fixed_hours(m, since, start, start + 2 * HOUR, True, drift_hours=24, weekdays_only=False)
    return turn_of_month(m, since)


# --- the verdict -----------------------------------------------------------

def upper_tail(t: float, df: int) -> float:
    """P(Student's t with df degrees of freedom > t), by integration."""
    if not math.isfinite(t):
        return float("nan")
    x = np.linspace(0.0, abs(t), 20_001)
    log_scale = math.lgamma((df + 1) / 2) - math.lgamma(df / 2) - 0.5 * math.log(df * math.pi)
    density = np.exp(log_scale - (df + 1) / 2 * np.log1p(x * x / df))
    area = float(((density[1:] + density[:-1]) / 2).sum() * (x[1] - x[0]))
    return 0.5 - area if t >= 0 else 0.5 + area


@dataclass(frozen=True)
class Estimate:
    mean: float
    lo: float
    hi: float
    t: float
    p: float  # one-sided: the chance of a mean this high if there is nothing
    months: int


def by_month(values: np.ndarray, times: np.ndarray) -> Estimate:
    """The mean, treating each calendar month as ONE observation: indices fall
    together, so eight trades on one bad day are nearer one bet than eight."""
    n = len(values)
    if n < 2:
        return Estimate(float("nan"), float("nan"), float("nan"), float("nan"), 1.0, 0)
    mean = float(values.mean())
    _, group = np.unique(times.astype("datetime64[s]").astype("datetime64[M]"), return_inverse=True)
    g = int(group.max()) + 1
    if g < 2:
        return Estimate(mean, float("nan"), float("nan"), float("nan"), 1.0, g)
    sums = np.bincount(group, weights=values - mean)
    se = math.sqrt(g / (g - 1) * float((sums ** 2).sum())) / n
    t = mean / se if se > 0 else float("nan")
    return Estimate(mean, mean - 1.98 * se, mean + 1.98 * se, t, upper_tail(t, g - 1), g)


def holm(ps: dict[str, float]) -> dict[str, float]:
    """Each p-value corrected for how many rules were tried."""
    out, running, left = {}, 0.0, len(ps)
    for key, p in sorted(ps.items(), key=lambda kv: kv[1]):
        running = max(running, min(1.0, p * left))
        out[key] = running
        left -= 1
    return out


@dataclass
class Verdict:
    rule: Rule
    n: int
    gross: Estimate
    net: Estimate
    cost: float
    halves: tuple[float, float]
    stressed: float
    excess: Estimate | None
    per_market: list
    per_year: list
    adjusted_p: float = 1.0

    def fails(self) -> list[str]:
        why = []
        if not self.adjusted_p < 0.05:
            why.append(f"net not significant after correcting for {len(RULES)} rules (p {self.adjusted_p:.2f})")
        if not min(self.halves) > 0:
            why.append("one half loses")
        if not self.stressed > 0:
            why.append("loses if costs are half as high again")
        if self.excess is not None and not self.excess.p < 0.05:
            why.append("no better than holding the market")
        return why


def judge(rule: Rule, trades: Trades, since: str | None = None) -> Verdict:
    symbol, t, gross, cost, excess, _ = trades.arrays(since or rule.since)
    net = gross - cost
    half = len(net) // 2
    years = t.astype("datetime64[s]").astype("datetime64[Y]").astype(int) + 1970
    known = np.isfinite(excess)
    return Verdict(
        rule, len(net), by_month(gross, t), by_month(net, t), float(cost.mean()) if len(cost) else float("nan"),
        (float(net[:half].mean()), float(net[half:].mean())) if half else (float("nan"),) * 2,
        float((gross - 1.5 * cost).mean()) if len(net) else float("nan"),
        by_month(excess[known], t[known]) if rule.long_only else None,
        [(s, int((symbol == s).sum()), float(net[symbol == s].mean())) for s in dict.fromkeys(symbol)],
        [(int(y), float(net[years == y].mean())) for y in np.unique(years)],
    )


# --- data ------------------------------------------------------------------

def load(symbol: str, timeframe: str = "H1", spreads_in: str = "spreads") -> Market | None:
    path = DATA / timeframe.lower() / f"{symbol}.npz"
    if not path.exists():
        return None
    from backtest import commission_for, swap_terms

    z = np.load(path, allow_pickle=False)
    r = z["rates"]
    # Before 2016 this broker's "hourly" index and gold history is one bar a
    # day. Keep only what is really hourly: from the first year with 10+ a day.
    t = r["time"].astype(np.int64)
    year = t.astype("datetime64[s]").astype("datetime64[Y]")
    dense = [y for y in np.unique(year)
             if (year == y).sum() >= 10 * len(np.unique(t[year == y] // DAY))]
    keep = year >= dense[0] if dense else np.zeros(len(t), bool)
    r, t = r[keep], t[keep]
    price = float(z["price"])
    contract, value = float(z["contract"]), float(z["tick_value"]) / float(z["tick_size"])
    path_name = str(z["path"])
    long_price, short_price, long_pct, short_pct, known = swap_terms(
        int(z["swap_mode"]), float(z["swap_long"]), float(z["swap_short"]), float(z["point"]), value, contract,
        quoted_in_profit_currency=bool(z["swap_in_profit_ccy"]) if "swap_in_profit_ccy" in z else True)
    if not known:
        raise SystemExit(f"{symbol}: this swap quote cannot be priced")
    measured = DATA / spreads_in / f"{symbol}.json"
    if not measured.exists():
        raise SystemExit(f"{symbol}: no measured spread - run --spreads first")
    spreads = json.loads(measured.read_text(encoding="utf-8"))
    return Market(
        symbol, t, *(r[k].astype(float) for k in ("open", "high", "low", "close")),
        night_long=(long_price / price + long_pct / 100 / 360) * BP,
        night_short=(short_price / price + short_pct / 100 / 360) * BP,
        triple_day=int(z["triple_day"]),
        commission=commission_for(path_name) / (value * price) * BP,
        spread={int(h): float(v) for h, v in spreads.items()},
        v=r["tick_volume"].astype(float),
    )


def hours_needed(symbol: str) -> list[int]:
    """Server hours at which some rule trades this market."""
    if symbol in SESSIONS:
        zone, _, ends = SESSIONS[symbol]
        days = np.array(["2026-01-15", "2026-07-15", "2026-03-20", "2026-10-28"], dtype="datetime64[D]")
        shift = 7 + utc_offset_hours("NY", days) - utc_offset_hours(zone, days)
        ending = {ends, 16} if symbol == "JP225" else {ends}
        at = {int((e + s) % 24) for e in ending for s in shift}
        return sorted(at | {(h - 1) % 24 for h in at})
    if symbol.startswith("X"):
        return [1, 9]
    if symbol in ("BTCUSD", "ETHUSD"):
        return [23, 0, 1, 2]
    return [3, 4, 9, 15, 18, 23]


def fetch(limit_seconds: float, only: set[str]) -> None:
    want = {("H1", s) for r in RULES.values() if r.key != "R6" for s in r.markets + r.held_back}
    want |= {("M30", s) for s in RULES["R6"].markets + RULES["R6"].held_back}
    download({w for w in want if not only or w[1] in only}, limit_seconds)


def download(want: set[tuple[str, str]], limit_seconds: float) -> None:
    """Bars from the local terminal, (timeframe, symbol) each. Reads only. A
    market it has never shown takes minutes, one at a time per connection: run
    several with --only."""
    import MetaTrader5 as mt5

    from engine.config import Settings
    from engine.plugins.brokers.mt5_broker import MT5BrokerAdapter

    MT5BrokerAdapter(Settings()).connect()
    want = {w for w in want if not (DATA / w[0].lower() / f"{w[1]}.npz").exists()}
    frames = {"H1": mt5.TIMEFRAME_H1, "M30": mt5.TIMEFRAME_M30}
    for _, s in want:
        mt5.symbol_select(s, True)
    seen, calm, started = {}, {}, time.monotonic()
    while want and time.monotonic() - started < limit_seconds:
        for frame, s in sorted(want):
            r = mt5.copy_rates_from_pos(s, frames[frame], 0, 99_999)
            n = 0 if r is None else len(r)
            calm[frame, s] = calm.get((frame, s), 0) + 1 if n and n == seen.get((frame, s)) else 0
            seen[frame, s] = n
            # The count must hold still for three looks - and a history that
            # begins this year or last is one still arriving, not a young market.
            recent = n and int(r[0]["time"]) > time.time() - 2 * 365 * DAY
            if calm[frame, s] < (40 if recent else 3):
                continue
            i = mt5.symbol_info(s)
            folder = DATA / frame.lower()
            folder.mkdir(parents=True, exist_ok=True)
            np.savez_compressed(
                folder / f"{s}.npz", rates=r, point=i.point, tick_value=i.trade_tick_value, tick_size=i.trade_tick_size,
                contract=i.trade_contract_size, swap_mode=i.swap_mode, swap_long=i.swap_long, swap_short=i.swap_short,
                # MT5 counts Sunday as 0; Python counts Monday as 0
                triple_day=(i.swap_rollover3days - 1) % 7 if i.swap_rollover3days < 7 else -1,
                swap_in_profit_ccy=(i.currency_base if i.swap_mode == 2 else i.currency_margin) == i.currency_profit,
                path=i.path, volume_min=i.volume_min, price=float(r[-1]["close"]))
            want.discard((frame, s))
            print(f"  {time.monotonic() - started:4.0f}s  {frame:3} {s:8} {n:6} bars from "
                  f"{np.datetime64(int(r[0]['time']), 's').astype('datetime64[D]')}", flush=True)
        time.sleep(1.5)
    print("still missing:", ", ".join(f"{f} {s}" for f, s in sorted(want)) or "nothing", flush=True)


def fetch_spreads(limit_seconds: float, only: set[str]) -> None:
    symbols = {s for r in RULES.values() for s in r.markets + r.held_back}
    measure_spreads({s: hours_needed(s) for s in symbols if not only or s in only}, limit_seconds)


def measure_spreads(wanted: dict[str, list[int]], limit_seconds: float, into: str = "spreads") -> None:
    """The median spread in the first minutes of each of a market's server
    hours, from real ticks on the 12 ordinary weekdays before Christmas week."""
    import MetaTrader5 as mt5

    from engine.config import Settings
    from engine.plugins.brokers.mt5_broker import MT5BrokerAdapter

    MT5BrokerAdapter(Settings()).connect()
    folder = DATA / into  # a file a market, so several can be measured at once
    folder.mkdir(parents=True, exist_ok=True)
    symbols = sorted(s for s in wanted if not (folder / f"{s}.json").exists())
    days, d = [], date(2026, 12, 18)
    while len(days) < 12:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    started = time.monotonic()
    for s in symbols:
        if time.monotonic() - started > limit_seconds:
            print("out of time - run again to finish", flush=True)
            break
        mt5.symbol_select(s, True)
        found = {}
        for hour in wanted[s]:
            medians = []
            for d in days:
                begins = int(np.datetime64(d).astype("datetime64[s]").astype(int)) + hour * HOUR
                ticks = mt5.copy_ticks_range(s, begins, begins + 300, mt5.COPY_TICKS_INFO)
                if ticks is None or len(ticks) < 3:
                    continue
                ok = (ticks["ask"] > 0) & (ticks["bid"] > 0)
                if ok.any():
                    medians.append(float(np.median((ticks["ask"][ok] - ticks["bid"][ok]) / ticks["bid"][ok])) * BP)
            if medians:
                found[hour] = round(float(np.median(medians)), 3)
        if found:
            (folder / f"{s}.json").write_text(json.dumps(found), encoding="utf-8")
        print(f"  {time.monotonic() - started:4.0f}s  {s:8} {found}", flush=True)


# --- the screen ------------------------------------------------------------

def show(v: Verdict, extra: str = "") -> None:
    ok = not v.fails()
    print(f"\n{v.rule.key}  {v.rule.name}\n    {v.rule.source}; tested from {v.rule.since}{extra}")
    print(f"    {v.n} trades over {v.net.months} months   before costs {v.gross.mean:+.2f}bp   costs {v.cost:.2f}bp   "
          f"NET {v.net.mean:+.2f}bp [{v.net.lo:+.2f}, {v.net.hi:+.2f}]  t {v.net.t:+.2f}")
    line = f"    halves {v.halves[0]:+.2f} / {v.halves[1]:+.2f}   at 1.5x costs {v.stressed:+.2f}   p {v.net.p:.4f}, corrected {v.adjusted_p:.4f}"
    if v.excess is not None:
        line += f"   beyond holding it {v.excess.mean:+.2f}bp (t {v.excess.t:+.2f})"
    print(line)
    print("    by market: " + "  ".join(f"{s} {m:+.1f} ({n})" for s, n, m in v.per_market))
    print("    by year:   " + "  ".join(f"{y % 100:02d} {m:+.1f}" for y, m in v.per_year))
    print(f"    {'PASS' if ok else 'FAIL: ' + '; '.join(v.fails())}")


def gather(rule: Rule, markets: tuple[str, ...]) -> tuple[Trades, list[str]]:
    all_trades, missing = Trades(), []
    for s in markets:
        m = load(s, "M30" if rule.key == "R6" else "H1")
        if m is None or not len(m.t):
            missing.append(s)
            continue
        all_trades.rows += trades_for(rule, m).rows
    return all_trades, missing


def run() -> int:
    verdicts, missing = {}, {}
    for rule in RULES.values():
        trades, missing[rule.key] = gather(rule, rule.markets)
        verdicts[rule.key] = judge(rule, trades)
    for key, p in holm({k: v.net.p for k, v in verdicts.items()}).items():
        verdicts[key].adjusted_p = p
    for key, v in verdicts.items():
        show(v, f"; NO DATA: {', '.join(missing[key])}" if missing[key] else "")
    passed = [k for k, v in verdicts.items() if not v.fails()]
    if "R1" in passed:
        tradeable("R1", RULES["R1"].markets)
    print(f"\n{len(passed)} of {len(RULES)} passed: {', '.join(passed) or 'none'}")
    return 0


def tradeable(key: str, markets: tuple[str, ...]) -> None:
    """R1 as the engine would have to trade it: with a stop, in R."""
    trades = Trades()
    for s in markets:
        m = load(s)
        if m is not None and len(m.t):
            trades.rows += index_panic(m, RULES[key].since, with_stop=True).rows
    _, t, gross, cost, _, risk = trades.arrays(RULES[key].since)
    e, r = by_month(gross - cost, t), by_month((gross - cost) / risk, t)
    print(f"\n{key} with a {STOP_ATR:g}-ATR stop, as the engine would trade it: {len(t)} trades, "
          f"NET {e.mean:+.2f}bp [{e.lo:+.2f}, {e.hi:+.2f}], {r.mean:+.4f}R [{r.lo:+.4f}, {r.hi:+.4f}] - "
          f"{'PASS' if e.lo > 0 else 'FAIL'}")


def confirm(key: str) -> int:
    """The same rule, unchanged, on markets nobody has looked at."""
    rule = RULES[key]
    trades, missing = gather(rule, rule.held_back)
    v = judge(rule, trades)
    v.adjusted_p = v.net.p  # one question, asked once
    show(v, "; HELD-BACK MARKETS" + (f"; NO DATA: {', '.join(missing)}" if missing else ""))
    return 0


# The authors' own years, as far back as this broker's bars reach. R1 and R8 have none.
AUTHORS_YEARS = {
    "R2": ("2016-01-01", "2018-12-31"), "R3": ("2010-11-18", "2019-12-31"), "R4": ("2010-11-18", "2019-12-31"),
    "R5": ("2010-11-18", "2019-12-31"), "R6": ("2015-01-01", "2020-05-31"), "R7": ("2017-01-02", "2022-02-03"),
}


def control() -> int:
    """The same rules on the years they were found in. "No effect" means little
    from code that could not have seen one. Added after --run, and it can pass
    nothing: these years are the authors' own."""
    print("before costs, bp a trade      the authors' years                since")
    for key, (since, until) in AUTHORS_YEARS.items():
        rule = RULES[key]
        old, _ = gather(replace(rule, since=since), rule.markets)
        new, _ = gather(rule, rule.markets)
        _, t0, then, *_ = old.arrays(since, until=np.datetime64(until))
        _, t1, now, *_ = new.arrays(rule.since)
        a, b = by_month(then, t0), by_month(now, t1)
        print(f"  {key}  {since[:7]} to {until[:7]}   {a.mean:+6.2f}  t {a.t:+.2f}  ({len(then)})     {b.mean:+6.2f}  t {b.t:+.2f}  ({len(now)})")
    return 0


def check() -> int:
    """What the data holds. No returns."""
    for rule in RULES.values():
        for s in rule.markets + rule.held_back:
            m = load(s, "M30" if rule.key == "R6" else "H1")
            if m is None or not len(m.t):
                print(f"{rule.key} {s:8} no data")
                continue
            line = (f"{rule.key} {s:8} {np.datetime64(int(m.t[0]), 's').astype('datetime64[D]')} on  "
                    f"night {m.night_long:+.2f}/{m.night_short:+.2f}bp x3 day {m.triple_day}  commission {m.commission:.2f}bp  "
                    f"spread {m.spread or 'NOT MEASURED'}")
            if s in SESSIONS and rule.key in ("R1", "R8"):
                x = find_sessions(m)
                at_once = sum(1 for k in x if m.t[k.after] - m.t[k.after - 1] == HOUR)
                line += f"  {len(x)} sessions, {at_once / max(1, len(x)):.0%} tradeable at the close"
            print(line)
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--fetch", action="store_true")
    p.add_argument("--spreads", action="store_true")
    p.add_argument("--check", action="store_true")
    p.add_argument("--run", action="store_true")
    p.add_argument("--confirm", metavar="RULE", choices=sorted(RULES))
    p.add_argument("--control", action="store_true")
    p.add_argument("--seconds", type=float, default=50)
    p.add_argument("--only", type=lambda x: set(x.split(",")), default=set(), metavar="SYM,SYM")
    a = p.parse_args()
    if a.fetch:
        fetch(a.seconds, a.only)
    if a.spreads:
        fetch_spreads(a.seconds, a.only)
    if a.check:
        return check()
    if a.run:
        return run()
    if a.confirm:
        return confirm(a.confirm)
    if a.control:
        return control()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
