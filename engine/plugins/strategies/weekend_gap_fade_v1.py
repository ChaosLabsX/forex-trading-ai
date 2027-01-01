from __future__ import annotations

from engine.core.models import Timeframe
from engine.plugins.strategies._candidate import LONG, SHORT, LabCandidate, Setup, atr14, week_start_index

MIN_GAP_ATR = 1.0


class WeekendGapFadeStrategy(LabCandidate):
    """Trade an unfilled weekend gap back toward Friday's close.

    Mechanism: Sunday's first prices are made by a handful of dealers reacting
    to headlines; when Tokyo brings real volume the overreaction is corrected.
    Entered at 01:00 UTC on Monday, when Tokyo is open and spreads are normal
    again - not at the Sunday open, which looks better and cannot be traded.
    """

    name = "weekend_gap_fade_v1"
    description = "The week opened with a gap that has not filled: trade it back toward Friday's close."
    hours_utc = (0,)
    max_hold_hours = 20

    def setup(self, bars, symbol) -> Setup:
        h1 = bars[Timeframe.H1]
        if h1[-1].time.weekday() != 0:
            return "not Monday"
        start = week_start_index(h1)
        if start is None or len(h1) - start > 5:
            return "no weekend just before this bar"
        friday, week = h1[start - 1], h1[start:]
        gap = week[0].open - friday.close
        usual = atr14(h1[:start])
        if not usual or abs(gap) < MIN_GAP_ATR * usual:
            return "no gap worth the name"
        if gap > 0 and min(b.low for b in week) > friday.close:
            return SHORT, f"opened {gap / usual:.1f} ATR above Friday's close and has not filled"
        if gap < 0 and max(b.high for b in week) < friday.close:
            return LONG, f"opened {-gap / usual:.1f} ATR below Friday's close and has not filled"
        return "the gap has already filled"
