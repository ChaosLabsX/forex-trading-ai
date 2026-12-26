"""Sets each pair's risk on the live account from that pair's own record.

The arithmetic is engine/pair_risk.py. This is what surrounds it: the record a
pair starts from (config/pair_record.json, its 16-year backtest), the real trades
closed since, and strategy_accounts.symbol_risk_pct, where the result is stored so
that the gate, the start message, the health check and the dashboard all show the
number the next trade will use.

Real trades come from BOTH accounts: the demo takes every signal, so a pair's
record moves even when live sat a trade out. A signal both of them traded counts
once, as live traded it.

What cannot be read never makes a trade bigger. No record and no trades is the
floor; a failed read keeps the last numbers, or the starting record's.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

from engine.config import Settings
from engine.pair_risk import TOP_PCT, Outlook, Tally, ceiling_pct, outlook, risk_pct
from engine.supabase_client import SupabaseClient

logger = logging.getLogger("engine.auto_risk")

RECORD_PATH = Path(__file__).resolve().parent.parent / "config" / "pair_record.json"
COLUMNS = "symbol,direction,account_key,opened_at,closed_at,realized_pnl,risk_amount,lot_size,void_reason"
SAME_SIGNAL = timedelta(minutes=30)  # live and demo open the same signal seconds apart
PAGE_ROWS = 1000


@dataclass(frozen=True)
class Start:
    """The record every pair begins with, and which trades are in it."""

    strategy: str
    until: datetime      # trades opened after this are not in it yet
    fee_per_lot: float   # round turn, in account currency
    fee_limit: float     # a trade whose fee is this share of its risk or more was left out
    book: dict[str, Tally]


def load_start(path: Path = RECORD_PATH) -> Start | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        book = {symbol: Tally(**{**kept, "at": datetime.fromisoformat(kept["at"])}) for symbol, kept in raw["pairs"].items()}
        return Start(raw["strategy"], datetime.fromisoformat(raw["until"]), float(raw["fee_per_lot"]), float(raw["fee_limit"]), book)
    except Exception:
        logger.exception("could not read %s - pairs start from real trades alone, at the smallest risk", path)
        return None


def one_per_signal(rows: list[dict], account_key: str) -> list[dict]:
    """The rows without the other account's copy of a trade this account took."""
    mine: dict[tuple, list[datetime]] = {}
    for row in rows:
        if row["account_key"] == account_key:
            mine.setdefault((row["symbol"], row["direction"]), []).append(datetime.fromisoformat(row["opened_at"]))

    def copied(row: dict) -> bool:
        opened = datetime.fromisoformat(row["opened_at"])
        return any(abs(opened - own) <= SAME_SIGNAL for own in mine.get((row["symbol"], row["direction"]), ()))

    return [row for row in rows if row["account_key"] == account_key or not copied(row)]


class AutoRisk:
    def __init__(self, supabase: SupabaseClient, settings: Settings, path: Path = RECORD_PATH) -> None:
        self._supabase = supabase
        self._settings = settings
        self._start = load_start(path)
        self._risks: dict[str, dict[str, float]] = {}      # strategy -> pair -> % of the account
        self._looks: dict[str, dict[str, Outlook]] = {}
        self._stored: dict[str, dict] = {}                 # what this process last wrote to the registry

    def risks(self, strategy: str) -> dict[str, float]:
        return dict(self._risks.get(strategy, {}))

    def risk_pct(self, strategy: str, symbol: str) -> float:
        """What the next trade on this pair may risk; the floor if nothing is known."""
        return self._risks.get(strategy, {}).get(symbol.upper(), self._settings.live_min_risk_pct)

    def refresh(self, strategy: str, symbols: tuple[str, ...], base: float, now: datetime) -> None:
        """Every pair's risk from everything closed so far. `base` is the
        strategy's own risk on this account."""
        start = self._start if self._start is not None and self._start.strategy == strategy else None
        try:
            book = self._book(start, self._closed_since(strategy, start))
        except Exception:
            logger.exception("could not read %s's closed trades - keeping the risks as they were", strategy)
            if strategy in self._risks:
                return
            book = self._book(start, [])

        # Upper case, as the gate reads them back (gating.parse_symbol_risk).
        looks = {symbol.upper(): outlook(book, symbol, now) for symbol in symbols}
        floor = self._settings.live_min_risk_pct
        risks = {symbol: round(risk_pct(look.expected, floor, ceiling_pct(look, base, TOP_PCT)), 2) for symbol, look in looks.items()}
        before = self._risks.get(strategy, {})
        for symbol, now_set in risks.items():
            if before.get(symbol) != now_set:
                was = f"{before[symbol]:.2f}% -> " if symbol in before else ""
                logger.info("pair risk: %s %s %s%.2f%% (%s)", strategy, symbol, was, now_set, describe(looks[symbol]))
        self._risks[strategy], self._looks[strategy] = risks, looks

    @staticmethod
    def _book(start: Start | None, real: list[tuple[datetime, str, float]]) -> dict[str, Tally]:
        book = {symbol: replace(tally) for symbol, tally in start.book.items()} if start else {}
        for ended, symbol, r in real:
            book.setdefault(symbol, Tally()).add(ended, r)
        return book

    def edited(self, strategy: str, in_registry: dict[str, float]) -> bool:
        """Has someone changed the numbers this process put in the registry?"""
        written = self._stored.get(strategy)
        return written is not None and in_registry not in (
            {symbol: pct for symbol, pct in written.items() if symbol != "_record"},
            self._risks[strategy],  # written too, if only the answer was lost
        )

    def store(self, strategy: str, now: datetime, again: bool = False) -> bool:
        """Put the numbers where everything else reads them. True if written.
        `again`: also when nothing changed since the last time (a hand edit)."""
        risks = self._risks.get(strategy)
        if not risks:
            return False
        record = {
            symbol: {"trades": look.trades, "wins": look.wins,
                     "average": None if look.average is None else round(look.average, 3),
                     "expected": None if look.expected is None else round(look.expected, 3)}
            for symbol, look in self._looks[strategy].items()
        }
        row = {**risks, "_record": record}
        if row == self._stored.get(strategy) and not again:
            return False
        self._supabase.update(
            "strategy_accounts",
            {"strategy_name": f"eq.{strategy}", "account_key": f"eq.{self._settings.account_key}"},
            {"symbol_risk_pct": {**row, "_at": now.isoformat(timespec="seconds")}},
        )
        self._stored[strategy] = row
        return True

    def _closed_since(self, strategy: str, start: Start | None) -> list[tuple[datetime, str, float]]:
        """(ended, pair, result in R) of the real trades that are not in the
        starting record, chosen as the record's were."""
        filters = {"strategy_name": f"eq.{strategy}", "status": "eq.CLOSED", "select": COLUMNS, "order": "id.asc", "limit": str(PAGE_ROWS)}
        if start is not None:
            filters["opened_at"] = f"gt.{start.until.isoformat()}"
        rows: list[dict] = []
        while True:
            page = self._supabase.select("trades", {**filters, "offset": str(len(rows))})
            rows += page
            if len(page) < PAGE_ROWS:
                break

        def counts(row: dict) -> bool:
            risk = float(row.get("risk_amount") or 0)
            if row.get("void_reason") or risk <= 0 or row.get("realized_pnl") is None or not row.get("closed_at"):
                return False
            # A trade live would have refused for its fee is not in the record either.
            return start is None or float(row.get("lot_size") or 0) * start.fee_per_lot < start.fee_limit * risk

        return [
            (datetime.fromisoformat(row["closed_at"]), row["symbol"], float(row["realized_pnl"]) / float(row["risk_amount"]))
            for row in one_per_signal([row for row in rows if counts(row)], self._settings.account_key)
        ]


def describe(look: Outlook) -> str:
    if look.average is None:
        return "no trades yet"
    return f"won {look.wins / look.trades:.0%} of {look.trades}, {look.average:+.3f}R lately, {look.expected:+.3f}R expected"
