from __future__ import annotations

from engine.core.models import Timeframe
from engine.plugins.strategies._candidate import LONG, SHORT, LabCandidate, Setup, atr14

MIN_RANGE_ATR = 3.0
CLOSE_IN_OUTER = 0.25


class BigBarFollowStrategy(LabCandidate):
    """Follow an hour three times its usual size that closed at its extreme.

    Mechanism: a bar like that is news, or a cascade of stop orders; prices
    under-react to the first and the second feeds on itself (Osler 2005). It
    does not stand aside for the calendar, as the others do: the release is
    usually what makes the bar, and it is entered at the hour's end, after it.
    """

    name = "big_bar_follow_v1"
    description = "An hour three times its usual size that closed at its extreme: follow it."
    avoids_news = False

    def setup(self, bars, symbol) -> Setup:
        h1 = bars[Timeframe.H1]
        latest = h1[-1]
        size = latest.high - latest.low
        usual = atr14(h1[:-1])
        if not usual or size < MIN_RANGE_ATR * usual:
            return "an ordinary hour"
        where = (latest.close - latest.low) / size
        if where >= 1 - CLOSE_IN_OUTER:
            return LONG, f"an hour {size / usual:.1f} times its usual range closed at its high"
        if where <= CLOSE_IN_OUTER:
            return SHORT, f"an hour {size / usual:.1f} times its usual range closed at its low"
        return "a big hour that closed away from its extreme"
