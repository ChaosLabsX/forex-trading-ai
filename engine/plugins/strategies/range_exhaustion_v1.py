from __future__ import annotations

from engine.core.models import Timeframe
from engine.plugins.strategies._candidate import LONG, SHORT, LabCandidate, Setup, since_day_began

AVERAGE_DAYS = 14


class RangeExhaustionStrategy(LabCandidate):
    """Fade a day that has already moved a whole average day's range one way.

    Mechanism claimed: a market has so much movement in it a day, and once that
    is spent the late arrivals are trading against people taking profit. The
    "ADR" rule of most retail day-trading courses. Differs from range_fade_v1
    in the yardstick: a day's distance from its open, not an hour's from its
    average, and with no demand that the market be trendless.
    """

    name = "range_exhaustion_v1"
    description = "Today has already moved a full average day's range one way: trade it back."
    required_timeframes = (Timeframe.H1, Timeframe.D1)

    def setup(self, bars, symbol) -> Setup:
        days = bars[Timeframe.D1][-AVERAGE_DAYS:]
        today = since_day_began(bars[Timeframe.H1], days[-1])
        if not today:
            return "the trading day has only just begun"
        usual = sum(b.high - b.low for b in days) / AVERAGE_DAYS
        opened = today[0].open
        *earlier, latest = today
        move = latest.close - opened
        if abs(move) < usual:
            return f"today has moved {abs(move) / usual:.2f} of an average day's range"
        if any(abs(b.close - opened) >= usual for b in earlier):
            return "today passed its average range on an earlier bar"
        return (SHORT if move > 0 else LONG), f"today has moved {move / usual:+.2f} average days' range"
