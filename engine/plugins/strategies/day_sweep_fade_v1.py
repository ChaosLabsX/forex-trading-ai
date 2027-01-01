from __future__ import annotations

from engine.core.models import Timeframe
from engine.plugins.strategies._candidate import LONG, SHORT, LabCandidate, Setup, since_day_began


class DaySweepFadeStrategy(LabCandidate):
    """Fade a false break of yesterday's high or low.

    Mechanism: stop orders gather just beyond the previous day's extremes
    (Osler, "Stop-loss orders and price cascades in currency markets", 2005).
    When price takes them out and cannot stay there, the buying or selling was
    forced, not informed, and there is nothing behind it. The pattern is
    Connors and Raschke's "turtle soup" (Street Smarts, 1995), hourly.
    """

    name = "day_sweep_fade_v1"
    description = "Price breaks yesterday's high or low, fails to stay there, trade back the other way."
    required_timeframes = (Timeframe.H1, Timeframe.D1)

    def setup(self, bars, symbol) -> Setup:
        day = bars[Timeframe.D1][-1]
        today = since_day_began(bars[Timeframe.H1], day)
        if not today:
            return "the trading day has only just begun"
        *earlier, latest = today
        above = latest.high > day.high and latest.close < day.high and all(b.high <= day.high for b in earlier)
        below = latest.low < day.low and latest.close > day.low and all(b.low >= day.low for b in earlier)
        if above and not below:
            return SHORT, f"swept yesterday's high {day.high:g} and closed back under it"
        if below and not above:
            return LONG, f"swept yesterday's low {day.low:g} and closed back over it"
        return "no first failed break of yesterday's high or low"
