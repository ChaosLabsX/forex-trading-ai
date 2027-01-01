from __future__ import annotations

from engine.core.models import Timeframe
from engine.indicators import sma, stdev
from engine.plugins.strategies._candidate import LONG, SHORT, LabCandidate, Setup

PERIOD = 120  # four weeks of H4 bars
BAND_SD = 2.0


class CousinFadeStrategy(LabCandidate):
    """Fade a stretch between two currencies of similar economies.

    Mechanism: the Australian, New Zealand and Canadian dollars live off the
    same commodities, and the euro, the pound and the franc off the same
    continent, so their crosses have an anchor that EURUSD has not. AUDCAD is
    the textbook cointegrated pair (Chan, Algorithmic Trading, 2013).
    """

    name = "cousin_fade_v1"
    description = "Two similar currencies (AUD/NZD, AUD/CAD, EUR/CHF) stretched apart: trade them back together."
    instruments = ("AUDNZD", "AUDCAD", "NZDCAD", "EURGBP", "EURCHF")
    required_timeframes = (Timeframe.H4,)
    risk_timeframe = Timeframe.H4
    hours_utc = None

    def setup(self, bars, symbol) -> Setup:
        closes = [b.close for b in bars[Timeframe.H4][-PERIOD - 1 :]]

        def stretch(values: list[float]) -> float:
            width = stdev(values, PERIOD)
            return (values[-1] - sma(values, PERIOD)) / width if width else 0.0

        now = stretch(closes[1:])
        if abs(now) <= BAND_SD:
            return f"{now:+.1f} deviations from its four-week average"
        if abs(stretch(closes[:-1])) > BAND_SD:
            return "already stretched on the bar before"
        return (SHORT if now > 0 else LONG), f"{now:+.1f} deviations from its four-week average"
