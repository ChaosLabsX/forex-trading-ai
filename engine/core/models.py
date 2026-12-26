from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class Timeframe(str, Enum):
    M1 = "M1"
    M5 = "M5"
    M15 = "M15"
    M30 = "M30"
    H1 = "H1"
    H4 = "H4"
    D1 = "D1"


# How long one bar lasts. A bar is stamped with its OPEN time, so the moment it
# closed - the moment a strategy's signal is priced from - is that plus this.
TIMEFRAME_SECONDS: dict[Timeframe, int] = {
    Timeframe.M1: 60,
    Timeframe.M5: 300,
    Timeframe.M15: 900,
    Timeframe.M30: 1800,
    Timeframe.H1: 3600,
    Timeframe.H4: 14400,
    Timeframe.D1: 86400,
}


class Direction(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"


class PositionStatus(str, Enum):
    PENDING = "PENDING"
    OPEN = "OPEN"
    PARTIALLY_CLOSED = "PARTIALLY_CLOSED"
    CLOSED = "CLOSED"


@dataclass(frozen=True)
class Candle:
    symbol: str
    timeframe: Timeframe
    time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class Tick:
    symbol: str
    time: datetime
    bid: float
    ask: float


@dataclass(frozen=True)
class Signal:
    strategy_name: str
    symbol: str
    direction: Direction
    timeframe: Timeframe
    entry_price: float
    stop_loss: float
    take_profit: float | None  # None: no target, the stop is the only exit
    reason: str
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ApprovedOrder:
    signal: Signal
    lot_size: float
    approved_by: str


@dataclass(frozen=True)
class RiskDecision:
    approved: bool
    reason: str
    order: ApprovedOrder | None = None


@dataclass
class Position:
    id: str
    symbol: str
    direction: Direction
    lot_size: float
    entry_price: float
    stop_loss: float | None
    take_profit: float | None
    status: PositionStatus
    opened_at: datetime
    closed_at: datetime | None = None
    realized_pnl: float | None = None


@dataclass(frozen=True)
class AccountState:
    balance: float
    equity: float
    margin_used: float
    open_positions_count: int
    daily_pnl: float
    consecutive_stop_losses_today: int
    # What every position open on the ACCOUNT would lose if its current stop
    # were hit, in account currency (0 for a stop already at or past entry).
    # None means it could not be worked out - a position with no stop, or a
    # symbol whose tick value could not be read - and the live risk budget
    # refuses on None rather than assume zero. Filled in by the engine loop
    # just before a live signal is sized (EngineLoop._with_risk_inputs).
    open_risk: float | None = 0.0
    # Realised P&L of every closed trade on this account since it went live,
    # from our own trades table. None = not supplied / could not be read. Only
    # the live loss budget (Settings.live_loss_budget_usd) reads it.
    lifetime_pnl: float | None = None


@dataclass(frozen=True)
class NewsEvent:
    title: str
    time: datetime
    currency: str
    impact: str  # "low" | "medium" | "high"


@dataclass(frozen=True)
class NotificationEvent:
    event_type: str
    message: str
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class AIVerdict:
    approved: bool
    confidence: float
    rationale: str


@dataclass(frozen=True)
class ClosedTradePnl:
    """Realized result of a closed position, split so an alert can show the net
    and name the fees beside it. Commission/swap are the broker's own signed
    values (commission is normally negative; swap can be either)."""

    gross_profit: float  # market P&L only, before any costs
    commission: float
    swap: float
    # How the position ended, from the closing deal (see engine/trade_autopsy.py).
    # Optional: a broker that can't tell still reports the P&L.
    exit_price: float | None = None
    exit_how: str | None = None  # "sl" | "tp" | "client" | "expert" | "stop_out" | "other"
    exit_time: datetime | None = None  # UTC

    @property
    def fees(self) -> float:
        return self.commission + self.swap

    @property
    def net(self) -> float:
        return self.gross_profit + self.commission + self.swap
