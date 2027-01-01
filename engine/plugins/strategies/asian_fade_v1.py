from __future__ import annotations

from engine.core.models import Timeframe
from engine.indicators import sma, stdev
from engine.plugins.strategies._candidate import LONG, SHORT, LabCandidate, Setup

PERIOD = 20
BAND_SD = 2.0


class AsianFadeStrategy(LabCandidate):
    """Fade a stretched price in the quiet Asian night, on pairs that sleep then.

    Mechanism: with London and New York shut nobody informed is trading the
    euro, the pound or the franc, so a move is one order in a thin book and
    comes back. The most widely sold idea in retail forex. It trades where the
    spread is widest, so its costs are measured in those hours (`spread_hours`).
    """

    name = "asian_fade_v1"
    description = "A stretched price on a European pair in the quiet Asian night: trade it back, six hours at most."
    instruments = ("EURUSD", "GBPUSD", "USDCHF", "USDCAD", "EURGBP", "EURCHF", "GBPCHF", "EURCAD", "GBPCAD")
    hours_utc = (23, 0, 1, 2, 3)
    spread_hours = (0, 2, 4)
    max_hold_hours = 6

    def setup(self, bars, symbol) -> Setup:
        closes = [b.close for b in bars[Timeframe.H1][-PERIOD - 1 :]]

        def stretch(values: list[float]) -> float:
            width = stdev(values, PERIOD)
            return (values[-1] - sma(values, PERIOD)) / width if width else 0.0

        now, before = stretch(closes[1:]), stretch(closes[:-1])
        if now > BAND_SD >= before:
            return SHORT, f"{now:.1f} deviations above its {PERIOD}-hour average in the Asian night"
        if now < -BAND_SD <= before:
            return LONG, f"{-now:.1f} deviations below its {PERIOD}-hour average in the Asian night"
        return "not freshly outside its bands"
