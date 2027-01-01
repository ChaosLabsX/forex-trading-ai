"""A market that is pure chance, in the broker's own trading hours.

Used by scripts/test_candidates.py: on a fair coin no strategy can earn
anything before costs, so one that does is reading the future - the fault this
repo has found in its own backtest three times.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.core.models import Candle, Timeframe                                  # noqa: E402
from engine.plugins.brokers.mt5_time import server_epoch_to_utc_ny_close          # noqa: E402

STEPS = 24  # price steps inside an hour


def random_market(symbol: str, weeks: int, seed: int, start: float = 1.1, hourly: float = 0.0010,
                  monday: datetime = datetime(2015, 1, 5)) -> dict[Timeframe, list[Candle]]:
    """`weeks` of Monday-to-Friday server time. Volatility changes from day to
    day and by the hour, as it does in life, and weekends gap; direction never
    means anything."""
    rng = np.random.default_rng(seed)
    hours = weeks * 120
    by_hour = 0.6 + 0.8 * np.exp(-((np.arange(24) - 15) / 5.0) ** 2)
    by_day = np.exp(np.convolve(rng.normal(0, 0.35, weeks * 5 + 4), np.ones(5) / 2.2, "valid"))
    size = hourly * np.repeat(by_day, 24) * np.tile(by_hour, weeks * 5)
    steps = rng.standard_normal((hours, STEPS)) * (size / np.sqrt(STEPS))[:, None]
    gaps = np.zeros(hours)
    gaps[120::120] = rng.normal(0, 2.0 * hourly, weeks - 1)
    closes = start + np.cumsum(steps.sum(axis=1) + gaps)
    opens = np.concatenate([[start], closes[:-1]]) + gaps
    path = opens[:, None] + np.cumsum(steps, axis=1)
    highs, lows = np.maximum(opens, path.max(axis=1)), np.minimum(opens, path.min(axis=1))
    epoch0 = monday.replace(tzinfo=timezone.utc).timestamp()
    stamps = [epoch0 + (w * 168 + h) * 3600 for w in range(weeks) for h in range(120)]

    def pooled(n: int, tf: Timeframe) -> list[Candle]:
        return [Candle(symbol, tf, server_epoch_to_utc_ny_close(stamps[i]), float(opens[i]), float(highs[i : i + n].max()),
                       float(lows[i : i + n].min()), float(closes[i + n - 1]), 1.0) for i in range(0, hours, n)]

    return {Timeframe.H1: pooled(1, Timeframe.H1), Timeframe.H4: pooled(4, Timeframe.H4), Timeframe.D1: pooled(24, Timeframe.D1)}


class Replay:
    """Hands a market to the backtest as the terminal would."""

    def __init__(self, market: dict[Timeframe, list[Candle]]) -> None:
        self._market = market

    def get_history(self, symbol: str, timeframe: Timeframe, count: int) -> list[Candle]:
        return self._market[timeframe][-count:]
