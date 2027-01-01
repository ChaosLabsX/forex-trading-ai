from __future__ import annotations

import math

from engine.core.models import Timeframe
from engine.plugins.strategies._candidate import LONG, SHORT, LabCandidate, Setup
from engine.plugins.strategies._common import UNIVERSE

FRESH_BARS = 24


def round_unit(symbol: str) -> float:
    """A hundred pips: 1.00 on yen pairs, 0.01 on the rest."""
    return 1.0 if symbol.endswith("JPY") else 0.01


class RoundNumberFadeStrategy(LabCandidate):
    """Trade the bounce off a round number touched for the first time in a day.

    Mechanism: take-profit orders cluster AT round numbers and stop-loss orders
    just beyond them, so a trend tends to turn when it first reaches one
    (Osler, "Currency orders and exchange rate dynamics", Journal of Finance
    2003, on a bank's actual order book).
    """

    name = "round_number_fade_v1"
    description = "First touch of a round price (1.1000, 150.00) in a day, trade the bounce."
    instruments = tuple(s for s in UNIVERSE if s != "XAUUSD")  # the order-book evidence is on currencies

    def setup(self, bars, symbol) -> Setup:
        h1 = bars[Timeframe.H1]
        latest, before = h1[-1], h1[-1 - FRESH_BARS : -1]
        unit = round_unit(symbol)
        lowest, highest = min(b.low for b in before), max(b.high for b in before)
        # The nearest round price strictly outside the last day's range.
        floor = (math.ceil(round(lowest / unit, 6)) - 1) * unit
        ceiling = (math.floor(round(highest / unit, 6)) + 1) * unit
        down = latest.low <= floor < latest.close
        up = latest.high >= ceiling > latest.close
        if down and not up:
            return LONG, f"first touch of {floor:g} from above in {FRESH_BARS} hours, and it held"
        if up and not down:
            return SHORT, f"first touch of {ceiling:g} from below in {FRESH_BARS} hours, and it held"
        return "no first touch of a round number"
