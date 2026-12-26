"""How much of the account the next trade on a pair may risk, worked out from
that pair's own closed trades.

The owner's rule: the more a pair wins, the more its next trade risks; the more
it loses, the less. The hard part is luck. This strategy wins about one trade in
three, so three wins in a row on a pair that loses in the long run happen all
the time - the seven pairs raised to 5-7% on 2026-11-19 had been picked on two
to five trades each, and their next twelve trades lost $51. So a pair's record
is read the way an insurer reads one driver's:

  - every closed trade counts, by how much it made and not only whether it won;
    a trade from three years ago counts half as much as one from today;
  - the pair starts from the average of all pairs, and its own record takes over
    as it grows. At about 500 trades the two weigh the same;
  - what comes out is the result to expect from its next trade, in R. At -0.10R
    or worse the trade risks the floor; at break-even or better, the strategy's
    own risk; in between, in proportion;
  - more than the strategy's own risk has to be proven: at least 100 trades whose
    average is above zero beyond chance. Then a quarter of what Kelly's formula
    would stake on the LOW end of that range, and never more than `top`.

Pure: no broker, no database, no clock of its own. scripts/pair_risk_test.py puts
this same code through 16 years of trades (docs/research-log.md, 2026-12-27).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

HALF_LIFE = timedelta(days=1096)  # three years
PAIRS_DIFFER = 0.05               # R: how far apart the pairs' true averages are taken to be
WORST, EVEN = -0.10, 0.0          # R: the expected results the floor and the full risk belong to
PROOF_TRADES = 100                # the count the evaluator asks of a strategy, too
KELLY_SHARE = 0.25
TOP_PCT = 3.0                     # % of the account: the most a proven pair may earn - the daily budget


@dataclass
class Tally:
    """One pair's closed trades, added up with the recent ones counting more."""

    trades: int = 0
    wins: int = 0            # made money after costs
    weight: float = 0.0      # what the trades add up to once the old ones are discounted
    weight_sq: float = 0.0
    total: float = 0.0       # weighted sum of the results, in R
    squares: float = 0.0
    at: datetime | None = None  # the moment the weights are measured from

    def add(self, ended: datetime, r: float) -> None:
        if self.at is None:
            self.at = ended
        elif ended > self.at:
            fade = 0.5 ** ((ended - self.at) / HALF_LIFE)
            self.weight, self.total, self.squares = self.weight * fade, self.total * fade, self.squares * fade
            self.weight_sq *= fade * fade
            self.at = ended
        w = 0.5 ** ((self.at - ended) / HALF_LIFE)  # 1, unless it ended before one already counted
        self.trades += 1
        self.wins += r > 0
        self.weight += w
        self.weight_sq += w * w
        self.total += w * r
        self.squares += w * r * r


@dataclass(frozen=True)
class Outlook:
    """What the record says about a pair's next trade."""

    trades: int
    wins: int
    average: float | None   # R a trade, recent ones counting more; None without trades
    expected: float | None  # that, pulled towards all pairs' average; None if nothing has closed anywhere
    low: float | None       # low end of the 95% range of `average`; None under PROOF_TRADES
    variance: float         # of one trade, in R squared


def outlook(book: dict[str, Tally], symbol: str, now: datetime) -> Outlook:
    """The result to expect from the next trade on `symbol`, given every closed
    trade in `book`."""
    weight = total = squares = 0.0
    for tally in book.values():
        if tally.at is None:
            continue
        fade = 0.5 ** (max(now - tally.at, timedelta(0)) / HALF_LIFE)
        weight, total, squares = weight + tally.weight * fade, total + tally.total * fade, squares + tally.squares * fade
    own = book.get(symbol, Tally())
    if weight <= 0:
        return Outlook(own.trades, own.wins, None, None, None, 0.0)
    everyone = total / weight
    variance = max(squares / weight - everyone**2, 0.0)
    if own.trades == 0:
        return Outlook(0, 0, None, everyone, None, variance)

    average = own.total / own.weight
    counted = own.weight**2 / own.weight_sq  # how many equal trades the weighted ones are worth
    trust = counted / (counted + variance / PAIRS_DIFFER**2) if variance > 0 else 1.0
    low = average - 1.96 * math.sqrt(variance / counted) if own.trades >= PROOF_TRADES else None
    return Outlook(own.trades, own.wins, average, everyone + trust * (average - everyone), low, variance)


def ceiling_pct(look: Outlook, base: float, top: float) -> float:
    """The most a trade on this pair may risk: the strategy's own risk, or more
    once the pair has proven that it makes money."""
    if look.low is None or look.low <= 0 or look.variance <= 0:
        return base
    return max(base, min(top, 100 * KELLY_SHARE * look.low / look.variance))


def risk_pct(expected: float | None, floor: float, ceiling: float) -> float:
    """Where between floor and ceiling a trade expected to make `expected` R
    goes. Nothing known: the floor."""
    floor = min(floor, ceiling)
    if expected is None:
        return floor
    share = min(1.0, max(0.0, (expected - WORST) / (EVEN - WORST)))
    return floor + (ceiling - floor) * share
