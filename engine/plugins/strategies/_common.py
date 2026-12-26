"""Shared building blocks for strategy plugins.

The instrument universe and the news blackout are identical across strategies
and have no business being copy-pasted: a currency added here must apply
everywhere, and a blackout bug fixed once must be fixed everywhere.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from engine.core.interfaces.strategy import StrategyContext
from engine.core.models import TIMEFRAME_SECONDS, Candle, PositionStatus

# 16 FX majors/crosses + gold. Breadth is a data-rate decision, not an edge
# claim: the lab needs ~100 closed trades before it will render a verdict, so a
# strategy watching 4 symbols waits years to be judged.
#
# These are NOT independent samples - EURUSD, GBPUSD and EURGBP share drivers,
# so correlated signals inflate the apparent sample size and the bootstrap CI
# (which assumes independence) reads slightly tighter than reality. A real
# limitation, and still far better than being unjudgeable.
INSTRUMENT_CURRENCIES: dict[str, tuple[str, ...]] = {
    "EURUSD": ("EUR", "USD"),
    "GBPUSD": ("GBP", "USD"),
    "USDJPY": ("USD", "JPY"),
    "XAUUSD": ("USD",),
    "AUDUSD": ("AUD", "USD"),
    "USDCAD": ("USD", "CAD"),
    "USDCHF": ("USD", "CHF"),
    "NZDUSD": ("NZD", "USD"),
    "EURJPY": ("EUR", "JPY"),
    "GBPJPY": ("GBP", "JPY"),
    "EURGBP": ("EUR", "GBP"),
    "AUDJPY": ("AUD", "JPY"),
    "EURAUD": ("EUR", "AUD"),
    "GBPAUD": ("GBP", "AUD"),
    "CADJPY": ("CAD", "JPY"),
    "CHFJPY": ("CHF", "JPY"),
}

UNIVERSE: tuple[str, ...] = tuple(INSTRUMENT_CURRENCIES)

# --- trending assets --------------------------------------------------------
#
# The hypothesis these exist to test: momentum works on assets that TREND and
# fails on FX majors, which are relative prices between two similar economies
# and therefore mean-revert. That single mechanism explains all 48 backtest
# results at once (XAUUSD positive, 15 FX pairs negative) - and, crucially, it
# predicts momentum should also work HERE, on data never examined. A hypothesis
# that only explains the past is a story; one that predicts unseen data is
# testable.
#
# Selected on two criteria, both decided before looking at any result:
#   1. a structural reason to trend (persistent macro/supply flows, not a
#      relative price between similar economies);
#   2. cost <= ~0.04R, measured by scripts/list_symbols.py. Cost is what killed
#      range_fade's real +264R gross signal, so anything expensive is answered
#      before testing begins.
#
# DELIBERATELY EXCLUDED despite temptingly cheap costs (~0.005R): XAUEUR,
# XAUGBP, XAUJPY, XAUCHF, XAUAUD, GCQ26 - every one of them IS gold, merely
# quoted in another currency. Testing them would re-run the same coin flip and
# call the echo a confirmation. SIU26_CFD is likewise silver's future.
TRENDING_CURRENCIES: dict[str, tuple[str, ...]] = {
    "XAGUSD": ("USD",),   # silver     - different metal, own supply/demand
    "XPTUSD": ("USD",),   # platinum   - industrial, distinct cycle
    "XPDUSD": ("USD",),   # palladium  - industrial, distinct cycle
    "XNGUSD": ("USD",),   # natural gas - weather/storage driven
    "BTCUSD": ("USD",),   # bitcoin    - wholly independent of the metals complex
    "MidDE50": ("EUR",),  # German mid-cap index
    "MidDE60": ("EUR",),  # German mid-cap index
    "IT40": ("EUR",),     # Italian index
}

# Gold sits here because it genuinely belongs in a trending-asset strategy - but
# it is the IN-SAMPLE origin of the hypothesis, so its result proves nothing.
# Read the eight symbols above; gold is the control, not the evidence.
TRENDING_UNIVERSE: tuple[str, ...] = tuple(TRENDING_CURRENCIES) + ("XAUUSD",)

# --- London-open crosses ------------------------------------------------------
#
# The FX crosses UNIVERSE lacks whose BOTH currencies are quiet in the Asian
# session - the only pairs london_breakout's premise (a thin overnight range
# released at the London open) applies to. Chosen by that rule, before any result
# on these pairs was seen. The rule is supported by trade FREQUENCY, not outcome:
# over 28 clean demo days, london_breakout_v1's 1.5x compression check passed on
# EURGBP 9 days, GBPUSD 8, EURUSD 5, USDCAD 4, USDCHF 3 - and on AUDUSD, EURAUD,
# USDJPY and XAUUSD never, because Asia is when JPY/AUD/NZD are busy.
#
# DELIBERATELY EXCLUDED: every AUD/NZD/JPY cross. By the same rule they would
# almost never compress, so they would add symbols without adding trades.
LONDON_CROSS_CURRENCIES: dict[str, tuple[str, ...]] = {
    "EURCHF": ("EUR", "CHF"),
    "GBPCHF": ("GBP", "CHF"),
    "EURCAD": ("EUR", "CAD"),
    "GBPCAD": ("GBP", "CAD"),
    "CADCHF": ("CAD", "CHF"),
}
LONDON_CROSSES: tuple[str, ...] = tuple(LONDON_CROSS_CURRENCIES)

# --- slow trend-following (trend_daily_v1) ------------------------------------
#
# Chosen by rule before any result (docs/research-log.md, 2026-11-13): the lab's
# standing 16, plus every continuous (non-expiring) market the broker lists that
# is not an echo of one already in. Brent is WTI's echo; the other coins are
# bitcoin's at this horizon; one stock index per region. Dated futures (bonds,
# softs) have no continuous history and are out.
TREND_DAILY_GROUPS: dict[str, tuple[str, ...]] = {
    "FX (15 pairs)": tuple(s for s in UNIVERSE if s != "XAUUSD"),
    "metals": ("XAUUSD", "XAGUSD", "XPTUSD", "XPDUSD"),
    "energies": ("XTIUSD", "XNGUSD"),
    "crypto": ("BTCUSD",),
    "stock indices": ("US500", "DE40", "UK100", "JP225", "AUS200", "HK50"),
}
TREND_DAILY_UNIVERSE: tuple[str, ...] = UNIVERSE + tuple(
    s for group in TREND_DAILY_GROUPS.values() for s in group if s not in UNIVERSE
)

# One lookup for the blackout, so a symbol added to any universe is covered.
ALL_CURRENCIES: dict[str, tuple[str, ...]] = {
    **INSTRUMENT_CURRENCIES, **TRENDING_CURRENCIES, **LONDON_CROSS_CURRENCIES,
}

NEWS_BLACKOUT_MINUTES = 30


def news_blackout(
    context: StrategyContext, bar: Candle, minutes: int = NEWS_BLACKOUT_MINUTES
) -> str | None:
    """Reason string if a high-impact event in one of this symbol's currencies
    falls within `minutes` either side of the ENTRY a signal from `bar` would
    make; None if clear.

    The entry is the bar's CLOSE. A bar is stamped with its open, and until
    2026-12-26 this took that stamp as the moment - so on hourly bars it was an
    hour early: it refused trades 30 to 90 minutes after a release and never
    one entered minutes before it, which is the one the rule is for. It takes
    the bar now, not a time, so no caller can hand it the wrong one."""
    entry = bar.time + timedelta(seconds=TIMEFRAME_SECONDS[bar.timeframe])
    relevant = ALL_CURRENCIES.get(context.symbol, ())
    for event in context.upcoming_news:
        if event.currency not in relevant or event.impact != "high":
            continue
        if abs((event.time - entry).total_seconds()) / 60 <= minutes:
            return f"news blackout: {event.currency} '{event.title}' within {minutes}min"
    return None


def has_open_position(context: StrategyContext) -> bool:
    return any(
        p.symbol == context.symbol and p.status == PositionStatus.OPEN
        for p in context.open_positions
    )


def bars_today(candles: list[Candle], as_of: datetime, before_hour: int) -> list[Candle]:
    """Candles from as_of's UTC date with hour < before_hour."""
    return [c for c in candles if c.time.date() == as_of.date() and c.time.hour < before_hour]
