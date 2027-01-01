from __future__ import annotations

from engine.core.models import Timeframe
from engine.plugins.strategies._candidate import LONG, SHORT, LabCandidate, Setup, atr14, new_york_hour, week_start_index

CLOCK_BAR_NEW_YORK = 9  # closes at 10:00, when options expire and Europe goes home
MIN_WEEK_MOVE_OF_DAY = 1.0


class FridayUnwindStrategy(LabCandidate):
    """Trade against the week's move through Friday's New York session.

    Mechanism: traders who may not, or will not, carry a position over the
    weekend close it on Friday afternoon, and after a week that moved one way
    those positions are mostly on one side. Out an hour before the close.
    """

    name = "friday_unwind_v1"
    description = "On Friday, trade against a week that moved one way, as positions are closed for the weekend."
    required_timeframes = (Timeframe.H1, Timeframe.D1)
    hours_utc = (13, 14)
    max_hold_hours = 6

    def setup(self, bars, symbol) -> Setup:
        h1 = bars[Timeframe.H1]
        latest = h1[-1]
        if latest.time.weekday() != 4 or new_york_hour(latest.time) != CLOCK_BAR_NEW_YORK:
            return "not 10:00 in New York on a Friday"
        start = week_start_index(h1)
        if start is None:
            return "the week's first bar is not in view"
        move = latest.close - h1[start].open
        day = atr14(bars[Timeframe.D1])
        if abs(move) < MIN_WEEK_MOVE_OF_DAY * day:
            return f"the week moved only {abs(move) / day:.1f} of a day's range"
        return (SHORT if move > 0 else LONG), f"the week moved {move / day:+.1f} days' range"
