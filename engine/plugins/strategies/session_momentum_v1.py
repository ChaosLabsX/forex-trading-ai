from __future__ import annotations

from datetime import timedelta

from engine.core.models import Timeframe
from engine.plugins.strategies._candidate import LONG, SHORT, LabCandidate, Setup, atr14, new_york_hour

MORNING_BARS = 5  # 03:00-08:00 in New York, which is London's morning
LAST_MORNING_BAR = 7
MIN_MOVE_OF_DAY = 0.5


class SessionMomentumStrategy(LabCandidate):
    """When London's morning made a big move, follow it through New York.

    Mechanism: traders who must act on the same news arrive in turn, and
    dealers left holding the morning's flow hedge it later in the day. Intraday
    momentum is documented in stock indices (Gao, Han, Li & Zhou, JFE 2018);
    that it carries from London to New York in currencies is the claim here.
    """

    name = "session_momentum_v1"
    description = "London's morning moved half a day's range: follow it for six hours in New York."
    required_timeframes = (Timeframe.H1, Timeframe.D1)
    hours_utc = (11, 12)  # the 07:00 New York bar, in summer and in winter
    max_hold_hours = 6

    def setup(self, bars, symbol) -> Setup:
        morning = bars[Timeframe.H1][-MORNING_BARS:]
        latest = morning[-1]
        if new_york_hour(latest.time) != LAST_MORNING_BAR:
            return "not the last hour of London's morning"
        if latest.time - morning[0].time != timedelta(hours=MORNING_BARS - 1):
            return "the morning has bars missing"
        move = latest.close - morning[0].open
        day = atr14(bars[Timeframe.D1])
        if abs(move) < MIN_MOVE_OF_DAY * day:
            return f"London's morning moved {abs(move) / day:.2f} of a day's range (needs {MIN_MOVE_OF_DAY})"
        return (LONG if move > 0 else SHORT), f"London's morning moved {abs(move) / day:.2f} of a day's range"
