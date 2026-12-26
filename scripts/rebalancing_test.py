r"""The pre-registered test of month-end rebalancing pressure on US500.

    .venv\Scripts\python.exe scripts\rebalancing_test.py

Rules, criteria and prediction: docs/research-log.md, 2026-12-26. Harvey,
Mazzoleni & Melone (NBER 33554) replicated from their Appendix B and Section 4,
then judged on the days after their sample ends. Research only - no engine
code uses this. Read-only: US500 daily bars from the MT5 terminal, and the
Federal Reserve's 10-year yield from FRED, held in memory.

The mechanics are tested without any market data in scripts/test_rebalancing.py.
"""
from __future__ import annotations

import sys
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TARGET = 0.60
THRESHOLDS = np.arange(26) / 1000.0  # 0.0% to 2.5% in steps of 0.1%
THRESHOLD_SCALE = 0.015              # the paper's rescaling of the threshold signal
LAST_DAYS = 5                        # "the last week of the month"
REVERSAL_LAG = 4                     # first business day: +sign(calendar signal four days before)
PAPER_SAMPLE_END = date(2023, 3, 17)
REPLICATION_MIN_SHARPE = 0.6
SPREAD_POINTS = 0.5                  # US500, measured 2026-11-17 (research log)
YEAR = 252
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10&cosd=2010-01-01"


def drift(weight, stock: float, bond: float):
    """The stock weight after one day's returns, with no trading."""
    grown = weight * (1.0 + stock)
    return grown / (grown + (1.0 - weight) * (1.0 + bond))


def signals(stock: np.ndarray, bond: np.ndarray, last_day: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(threshold, calendar) at each day's close: the overweight against 60%.
    Day t uses returns up to and including day t, and nothing later."""
    weights = np.full(len(THRESHOLDS), TARGET)
    monthly = TARGET
    threshold, calendar = np.empty(len(stock)), np.empty(len(stock))
    for t in range(len(stock)):
        if t > 0:
            # Put back to 60/40 at yesterday's close if it had strayed too far,
            # or (the monthly one) if yesterday was the last day of the month.
            # The paper sets the NEXT day's weight to 60% - it does not drift.
            stray = np.abs(weights - TARGET) > THRESHOLDS
            weights = np.where(stray, TARGET, drift(weights, stock[t], bond[t]))
            monthly = TARGET if last_day[t - 1] else drift(monthly, stock[t], bond[t])
        else:
            weights, monthly = drift(weights, stock[t], bond[t]), drift(monthly, stock[t], bond[t])
        threshold[t], calendar[t] = weights.mean() - TARGET, monthly - TARGET
    return threshold, calendar


def month_position(days: list[date]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(is last business day, is in the last week, is first business day)."""
    month = np.array([d.year * 12 + d.month for d in days])
    first = np.r_[True, month[1:] != month[:-1]]
    last = np.r_[month[1:] != month[:-1], False]
    left = np.zeros(len(days), int)  # business days left in the month after this one
    for t in range(len(days) - 2, -1, -1):
        left[t] = 0 if last[t] else left[t + 1] + 1
    in_last_week = left < LAST_DAYS
    in_last_week[month == month[-1]] = False  # the final month may be incomplete
    return last, in_last_week, first


def positions(threshold, calendar, in_last_week, first) -> np.ndarray:
    """The share of capital held from each day's close to the next."""
    calendar_part = np.where(in_last_week, -np.sign(calendar), 0.0)
    for t in np.flatnonzero(first):
        calendar_part[t] = np.sign(calendar[t - REVERSAL_LAG]) if t >= REVERSAL_LAG else 0.0
    return 0.5 * (-threshold / THRESHOLD_SCALE + calendar_part)


def bond_returns(yields: np.ndarray, gap_days: np.ndarray) -> np.ndarray:
    """One day's return of a 10-year par bond bought at yesterday's yield:
    its accrued coupon plus the price change to today's (semi-annual)."""
    y0, y1 = yields[:-1] / 100.0, yields[1:] / 100.0
    n = 20
    price = (y0 / 2) * (1 - (1 + y1 / 2) ** -n) / (y1 / 2) + (1 + y1 / 2) ** -n
    return np.r_[0.0, price - 1.0 + y0 * gap_days[1:] / 365.0]


def sharpe(r: np.ndarray) -> float:
    return float(r.mean() / r.std(ddof=1) * np.sqrt(YEAR)) if len(r) > 2 and r.std() > 0 else float("nan")


def month_ci(r: np.ndarray, days: list[date], resamples=10_000, seed=20261226) -> tuple[float, float, int]:
    """95% CI on the mean daily return, resampling whole months."""
    month = np.array([d.year * 12 + d.month for d in days])
    ids = np.unique(month)
    total = np.array([r[month == m].sum() for m in ids])
    count = np.array([(month == m).sum() for m in ids])
    pick = np.random.default_rng(seed).integers(0, len(ids), size=(resamples, len(ids)))
    means = total[pick].sum(1) / count[pick].sum(1)
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5)), len(ids)


def judge(label: str, r: np.ndarray, days: list[date]) -> bool:
    lo, hi, months = month_ci(r, days)
    half = len(r) // 2
    first, second = r[:half].mean(), r[half:].mean()
    ok = lo > 0 and first > 0 and second > 0
    bp = 1e4
    print(f"  {label:44} {len(r):5} days, {months} months  mean {r.mean() * bp:+.2f}bp a day "
          f"[{lo * bp:+.2f}, {hi * bp:+.2f}]  {r.mean() * YEAR * 100:+.1f}% a year, Sharpe {sharpe(r):+.2f}  "
          f"halves {first * bp:+.2f} / {second * bp:+.2f}  {'PASS' if ok else 'FAIL'}")
    return ok


def load_us500() -> tuple[list[date], np.ndarray, object]:
    import MetaTrader5 as mt5

    from engine.config import Settings
    from engine.plugins.brokers.mt5_broker import MT5BrokerAdapter

    MT5BrokerAdapter(Settings()).connect()
    mt5.symbol_select("US500", True)
    rates = mt5.copy_rates_from_pos("US500", mt5.TIMEFRAME_D1, 0, 6000)
    if rates is None or not len(rates):
        raise SystemExit(f"no US500 daily bars: {mt5.last_error()}")
    # A daily bar is stamped with server midnight = 17:00 New York the evening
    # before; its server date is the New York trading date it closes on.
    days = [datetime.fromtimestamp(int(r["time"]), timezone.utc).date() for r in rates]
    return days, rates["close"].astype(float), mt5.symbol_info("US500")


def load_yields() -> dict[date, float]:
    import urllib.request

    with urllib.request.urlopen(FRED_URL, timeout=40) as response:
        lines = response.read().decode("ascii", "strict").splitlines()
    out: dict[date, float] = {}
    for line in lines[1:]:
        day, _, value = line.partition(",")
        try:
            out[date.fromisoformat(day)] = float(value)
        except ValueError:
            continue  # holidays are blank or "."
    return out


def main() -> None:
    from scripts.backtest import swap_terms

    print("rebalancing_test - pre-registered in docs/research-log.md, 2026-12-26.")
    print(f"Started {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC.\n")
    us_days, closes, info = load_us500()
    yields = load_yields()
    today = datetime.now(timezone.utc).date()
    keep = [i for i, d in enumerate(us_days) if d in yields and d < today]
    days = [us_days[i] for i in keep]
    close = closes[keep]
    y = np.array([yields[d] for d in days])
    gap = np.r_[0, np.diff([d.toordinal() for d in days])].astype(float)
    print(f"US500 daily closes and 10-year yields on the same day: {len(days)}, {days[0]} to {days[-1]}")
    if gap.max() > 7:
        i = int(gap.argmax())
        print(f"  WARNING: the longest gap is {gap.max():.0f} days, ending {days[i]}")

    stock = np.r_[0.0, close[1:] / close[:-1] - 1.0]
    bond = bond_returns(y, gap)
    last, in_last_week, first = month_position(days)
    threshold, calendar = signals(stock, bond, last)
    held = positions(threshold, calendar, in_last_week, first)

    # held[t] earns day t+1's return
    earned_days, w = days[1:], held[:-1]
    both_legs = w * (stock[1:] - bond[1:])

    value_per_price = (info.trade_tick_value / info.trade_tick_size) if info.trade_tick_size else 0.0
    long_price, short_price, long_pct, short_pct, known = swap_terms(
        info.swap_mode, info.swap_long, info.swap_short, info.point, value_per_price,
        contract_size=info.trade_contract_size, quoted_in_profit_currency=True)
    nightly_long = long_price / close[-1] + long_pct / 100.0 / 360.0    # share of notional a night, + = received
    nightly_short = short_price / close[-1] + short_pct / 100.0 / 360.0
    turnover = np.abs(np.diff(np.r_[0.0, w]))
    spread_cost = turnover * (SPREAD_POINTS / 2.0) / close[:-1]
    financing = np.where(w > 0, w * nightly_long, -w * nightly_short) * gap[1:]
    one_leg_gross = w * stock[1:]
    one_leg_net = one_leg_gross - spread_cost + financing
    print(f"financing today: long {nightly_long * 360 * 100:+.1f}% a year, short {nightly_short * 360 * 100:+.1f}% a year"
          f"{'' if known else ' (quoted in a way the model cannot price - NOT charged)'}")
    print(f"average |position| {np.abs(w).mean():.2f} of capital; average daily change {turnover.mean():.2f}\n")

    inside = np.array([d <= PAPER_SAMPLE_END for d in earned_days])
    warm = np.arange(len(earned_days)) >= 25  # a full month for the calendar portfolio to have been reset once
    before = inside & warm
    after = ~inside

    print("REPLICATION CHECK - days this data shares with the paper's sample (descriptive)")
    pick = lambda mask: [d for d, m in zip(earned_days, mask) if m]  # noqa: E731
    for name, sig, theirs in (("threshold", threshold[:-1][before], "0.08 / 0.61"), ("calendar", calendar[:-1][before], "0.16 / 0.91")):
        ar1 = np.corrcoef(sig[1:], sig[:-1])[0, 1]
        print(f"  {name} signal: yearly SD / day-to-day correlation {sig.std() * np.sqrt(YEAR):.2f} / {ar1:.2f}  (the paper's Table C.1: {theirs})")
    check_sharpe = sharpe(both_legs[before])
    judge("both legs, gross", both_legs[before], pick(before))
    ok = check_sharpe >= REPLICATION_MIN_SHARPE
    print(f"  Sharpe {check_sharpe:+.2f} against a required {REPLICATION_MIN_SHARPE} (the paper: 1.11 over 1997-2023) "
          f"-> {'replication holds' if ok else 'VOID: the replication does not hold on this data'}\n")

    print(f"THE TEST - after the paper's sample ends ({pick(after)[0]} to {pick(after)[-1]})")
    a = judge("A  both legs, gross (the effect)", both_legs[after], pick(after))
    b = judge("B  US500 leg, net of costs (tradeable here)", one_leg_net[after], pick(after))
    judge("   US500 leg, gross (descriptive)", one_leg_gross[after], pick(after))
    cost = (one_leg_gross - one_leg_net)[after]
    print(f"  costs of B: {cost.mean() * YEAR * 100:.1f}% a year, of which spread {spread_cost[after].mean() * YEAR * 100:.1f}%\n")
    verdict = "VOID" if not ok else "PASS" if a and b else "FAIL"
    print(f"VERDICT: {verdict}" + ("" if verdict != "FAIL" else " - A " + ("passes" if a else "fails") + ", B " + ("passes" if b else "fails")))


if __name__ == "__main__":
    main()
