from __future__ import annotations

import logging
from dataclasses import replace

from engine.config import Settings
from engine.core.interfaces.broker import BrokerAdapter
from engine.core.interfaces.risk import RiskEngine
from engine.core.models import (
    AccountState, ApprovedOrder, Direction, Position, PositionStatus, RiskDecision, Signal,
)
from engine.sizing import commission_share, size_position, smallest_placeable_lots

logger = logging.getLogger("engine.risk")

MAX_CONSECUTIVE_STOP_LOSSES = 3
# The daily loss cap is Settings.max_daily_loss_pct (3.0 by default). It was a
# constant here until 2026-12-26; it is a setting now because it is also the
# size of the pre-trade risk budget (_risk_room), and the two must be one number.

# Minutes either side of the broker's midnight to refuse entries in. The
# strategies evaluate once per closed bar, so in practice this catches the
# 00:00-00:01 server evaluation - the one that fills into the rollover.
ROLLOVER_BLACKOUT_MINUTES = 10


class DefaultRiskEngine(RiskEngine):
    """Safety rails plus sizing.

    Rails first: the per-strategy max-concurrent-trades cap always applies, but
    the two LOSS circuit breakers - consecutive losing trades, and max-daily-loss
    % - run only when live trading is enabled. They exist to protect real
    capital; on the demo lab they would corrupt the very data the lab collects
    (see validate_signal). Both are computed from real MT5 deal history, not
    estimates.

    The daily cap is also a BUDGET, checked before a live trade is sized: what
    was lost today, plus what is still at risk in open positions, plus this
    trade's own risk must fit inside it (_risk_room). A breaker that reads only
    realised losses can refuse the trade AFTER the one that broke the cap, and
    nothing else; with 5-7% a trade and two positions allowed, that let 15.41%
    go on a "3%" day (2026-12-17). The same room is bounded by the live loss
    budget (Settings.live_loss_budget_usd) - the total the live account may
    lose while it trades on live_override. And a live trade whose commission is
    too large a part of its risk is not taken (Settings.live_max_commission_pct).

    Then sizing, which depends on TEST_MODE:
      * TEST_MODE=true  -> the broker's minimum volume for that symbol, for the
        demo lab. Deliberately ignores equity: the lab measures a strategy's
        edge in R, which is invariant to lot size, so size need only be
        PLACEABLE. Per-symbol, not a fixed 0.01 - that is an FX convention and
        index CFDs reject it (retcode 10014). See _size_test_mode.
      * TEST_MODE=false -> risk-based sizing from stop distance (engine/sizing.py),
        clamped to the broker's contract specs and checked against free margin.

    TEST_MODE is NOT a safety guard for live trading - Settings.live_trading_enabled
    is (enforced in engine/gating.py, before a signal ever reaches this class).
    See docs/going-live.md.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def validate_signal(
        self,
        signal: Signal,
        account_state: AccountState,
        open_positions: list[Position],
        broker: BrokerAdapter,
        risk_pct: float | None = None,
        max_open: int | None = None,
    ) -> RiskDecision:
        cap = self._settings.max_concurrent_trades
        # A lab candidate brings its own cap: its backtest had none, and with
        # the ordinary one a signal is dropped for where its pair stands in the
        # list. Never on live, whatever the caller asks for.
        if max_open is not None and not self._settings.live_trading_enabled:
            cap = max_open
        open_count = sum(1 for p in open_positions if p.status == PositionStatus.OPEN)
        if open_count >= cap:
            return RiskDecision(approved=False, reason=f"max concurrent trades reached ({cap})")

        # DAILY ROLLOVER. At the broker's day boundary liquidity is withdrawn
        # and spreads widen enormously for a few minutes. Measured on this
        # account's own fills, entries there gave up a median +0.709R of the
        # intended risk against +0.015R in every other hour - 47x - which
        # destroys any edge these strategies have before the trade begins.
        #
        # Read from the BROKER's clock, not a fixed UTC hour: rollover is 00:00
        # server time, so it sits at 21:00 UTC while the server is UTC+3 and an
        # hour later once DST ends. A hardcoded hour would be right for half the
        # year and silently wrong for the other half.
        #
        # Unlike the loss breakers below, this DOES apply on the demo lab, and
        # must. It is an execution-cost rule rather than a capital-protection
        # one, so exempting the lab would have it measure a strategy nobody can
        # actually trade. It censors nothing either: the criterion is the clock,
        # known before the outcome, so it cannot bias measured expectancy the
        # way blocking during losing streaks would.
        # CLOCK REMEMBERED, NOT MEASURED. The offset in use was read from disk
        # at startup and no live tick has confirmed it - which means the
        # reference symbol has not ticked since this process began, so the
        # market is shut and this order would be rejected anyway (retcode
        # 10018). Refusing here records a reason in `signals` instead of
        # producing a failed-order alert.
        #
        # It also closes the only case where a cached offset can be wrong: a DST
        # transition, which happens on a Sunday while the market is closed and
        # the cache is exactly what is in use. Reading data on a remembered
        # clock is fine; committing real money to one is not.
        #
        # Self-clearing, and checked BEFORE the rollover rule below because that
        # rule reads the very clock in question: the first live tick confirms
        # the offset within a minute of the open.
        if broker.clock_is_provisional():
            return RiskDecision(
                approved=False,
                reason="broker clock is remembered, not yet confirmed by a live tick "
                       "(market closed?) - no entry until it is",
            )

        server_now = broker.server_now()
        if server_now is not None:
            minutes = server_now.hour * 60 + server_now.minute
            if min(minutes, 24 * 60 - minutes) <= ROLLOVER_BLACKOUT_MINUTES:
                return RiskDecision(
                    approved=False,
                    reason=f"daily rollover blackout ({server_now:%H:%M} server time) - "
                           "spreads widen here and entries cost ~0.7R",
                )

        # LOSS circuit breakers - live only. They protect real capital, so they
        # run only when live trading is actually enabled. On the demo lab they
        # would corrupt the data the lab exists to produce: a blocked signal is
        # never recorded as a trade, and these breakers block precisely during
        # losing streaks - censoring losers (biasing measured expectancy UP) and
        # freezing account-wide accumulation toward the 100-trade readiness bar.
        # The lab must see an unbiased, unthrottled sample of every signal.
        #
        # Gated on live_trading_enabled - the explicit real-money switch, which
        # is only ever true on a live engine cleared to trade (engine/gating.py).
        # NOT gated on test_mode: test_mode selects sizing style and is expressly
        # not a safety signal (docs/going-live.md). A live account left on
        # test_mode is the *dangerous* config, and it must keep its breakers.
        if self._settings.live_trading_enabled:
            if account_state.consecutive_stop_losses_today >= MAX_CONSECUTIVE_STOP_LOSSES:
                return RiskDecision(
                    approved=False,
                    reason=(
                        f"circuit breaker: {account_state.consecutive_stop_losses_today} consecutive "
                        f"losing trades today (limit {MAX_CONSECUTIVE_STOP_LOSSES})"
                    ),
                )

            cap_pct = self._settings.max_daily_loss_pct
            if cap_pct > 0 and account_state.balance > 0:
                daily_loss_pct = -account_state.daily_pnl / account_state.balance * 100
                if daily_loss_pct >= cap_pct:
                    return RiskDecision(
                        approved=False,
                        reason=f"circuit breaker: daily loss {daily_loss_pct:.2f}% >= cap {cap_pct}%",
                    )

        if self._settings.test_mode:
            return self._size_test_mode(signal, broker)

        return self._size_live(signal, account_state, broker, risk_pct)

    def _size_test_mode(self, signal: Signal, broker: BrokerAdapter) -> RiskDecision:
        """Demo lab: the smallest volume the BROKER accepts for this symbol.

        Deliberately ignores equity - the lab measures edge in R, and R is
        invariant to lot size, so the only thing size must do here is be
        placeable.

        This used to send a hardcoded 0.01 for every instrument, which is an FX
        convention: index CFDs carry a bigger volume_min and MT5 rejected the
        order outright (retcode 10014 INVALID_VOLUME). Those instruments fired
        signals that could never become trades, silently shrinking a strategy's
        real universe below its declared one - found live on MidDE50, and the
        same class of defect as the XPTUSD stop-distance finding in
        docs/research-log.md. The live path always respected the broker's
        contract specs; now the lab does too."""
        try:
            limits = broker.get_symbol_limits(signal.symbol)
        except Exception:
            logger.exception("failed to read symbol limits for %s", signal.symbol)
            return RiskDecision(approved=False, reason="could not read contract specs - refusing to size blind")
        if limits is None:
            return RiskDecision(approved=False, reason=f"broker knows no symbol {signal.symbol}")

        result = smallest_placeable_lots(limits)
        if result.lots is None:
            return RiskDecision(approved=False, reason=f"not sized: {result.reason}")

        order = ApprovedOrder(signal=signal, lot_size=result.lots, approved_by="default_risk_engine")
        return RiskDecision(approved=True, reason=f"within risk limits (TEST_MODE, {result.reason})", order=order)

    def _risk_room(self, account_state: AccountState) -> tuple[float | None, str, str | None]:
        """How much more the live account may put at risk right now.

        Returns (room, label, refusal). `room` is in account currency; None
        means no limit applies (not a live engine, or both limits switched
        off). `label` names the limit that binds, for the decision's reason.
        `refusal` is set when nothing may be opened at all.

        Two limits, the tighter one wins:

          daily   capital x max_daily_loss_pct  - lost today - open risk
          total   live_loss_budget_usd + P&L since go-live - open risk

        Every input is known before this trade's outcome, and the rule runs on
        live only, so the lab still records every signal - the same split as
        the loss breakers above. `capital` is the smaller of balance and
        equity (so broker credit and unrealised profit are not staked) plus
        what was lost today (so the budget does not shrink as it is used).

        Fails closed: if the open risk or the live record could not be read,
        the answer is "no trade", never "no limit".
        """
        if not self._settings.live_trading_enabled:
            return None, "", None
        daily_pct = self._settings.max_daily_loss_pct
        total_budget = self._settings.live_loss_budget_usd
        if daily_pct <= 0 and total_budget <= 0:
            return None, "", None

        open_risk = account_state.open_risk
        if open_risk is None:
            return None, "", (
                "risk budget: the risk already open on the account could not be worked out "
                "(a position without a stop, or an unreadable tick value) - not adding to it"
            )

        rooms: list[tuple[float, str]] = []
        if daily_pct > 0:
            lost_today = max(0.0, -account_state.daily_pnl)
            capital = min(account_state.balance, account_state.equity) + lost_today
            budget = capital * daily_pct / 100.0
            rooms.append((
                budget - lost_today - open_risk,
                f"daily risk budget {daily_pct:g}% (${budget:,.2f}): "
                f"${lost_today:,.2f} lost today + ${open_risk:,.2f} open",
            ))
        if total_budget > 0:
            lifetime = account_state.lifetime_pnl
            if lifetime is None:
                return None, "", (
                    "live loss budget: the live record could not be read or is missing a trade, so "
                    "the total lost so far is unknown - refusing to trade blind"
                )
            rooms.append((
                total_budget + lifetime - open_risk,
                f"live loss budget ${total_budget:,.2f}: {lifetime:+,.2f} since go-live "
                f"+ ${open_risk:,.2f} open",
            ))

        room, label = min(rooms, key=lambda item: item[0])
        if room <= 0:
            hint = (
                " - raise LIVE_LOSS_BUDGET_USD in .env.live to continue"
                if label.startswith("live loss budget") else ""
            )
            return room, label, f"{label} - nothing left, no new trade{hint}"
        return room, label, None

    def _size_live(
        self, signal: Signal, account_state: AccountState, broker: BrokerAdapter, risk_pct: float | None
    ) -> RiskDecision:
        room, room_label, refusal = self._risk_room(account_state)
        if refusal is not None:
            return RiskDecision(approved=False, reason=refusal)

        # A per-strategy override can lower risk but never raise it past the
        # account-wide ceiling - one bad row must not become an outsized bet.
        effective = risk_pct if risk_pct is not None else self._settings.default_risk_pct
        if effective > self._settings.max_risk_pct:
            logger.warning(
                "risk_pct %.2f exceeds max_risk_pct %.2f - clamping", effective, self._settings.max_risk_pct
            )
            effective = self._settings.max_risk_pct

        try:
            limits = broker.get_symbol_limits(signal.symbol)
        except Exception:
            logger.exception("failed to read symbol limits for %s", signal.symbol)
            return RiskDecision(approved=False, reason="could not read contract specs - refusing to size blind")
        if limits is None:
            return RiskDecision(approved=False, reason=f"broker knows no symbol {signal.symbol}")

        dear = self._settings.live_max_commission_pct
        share = commission_share(signal.entry_price, signal.stop_loss, limits) * 100
        if 0 < dear <= share:
            return RiskDecision(
                approved=False,
                reason=f"commission would be {share:.1f}% of what this trade risks (limit {dear:g}%) - "
                       "the stop is too tight for the fee",
            )

        # THE ACCOUNT'S OWN MONEY. Equity also holds broker credit and floating
        # profit; neither is the owner's to lose. The live account's logged
        # figures only reconcile if about $170 of its ~$760 equity in December
        # was credit, so "7%" was nearer 10% of real money. Same base as the
        # daily budget (_risk_room).
        capital = min(account_state.balance, account_state.equity)
        result = size_position(
            equity=capital,
            risk_pct=effective,
            entry_price=signal.entry_price,
            stop_loss=signal.stop_loss,
            limits=limits,
        )
        if result.lots is None:
            return RiskDecision(approved=False, reason=f"not sized: {result.reason}")

        # SIZE FROM THE PRICE THE ORDER WILL GET, NEVER ABOVE THE PLAN. The
        # signal is priced from the candle close; the market order fills at
        # whatever the price is now. If it has moved AWAY from the stop, the
        # stop is further than planned and the planned lots would risk more
        # than risk_pct - measured on this account at up to 1.4x (2026-11-03).
        # So the lots are the SMALLER of the plan and the live-price size: the
        # money at risk can only come out at or below the setting, never above.
        # If the price has moved TOWARD the stop, the plan is kept - more lots
        # on a tighter stop would be a bigger position on a distorted trade.
        live = None
        try:
            live = broker.market_entry_price(signal.symbol, signal.direction)
        except Exception:
            logger.exception("could not read the live price for %s - sizing from the signal", signal.symbol)
        if live is not None:
            is_long = signal.direction == Direction.LONG
            if (live <= signal.stop_loss) if is_long else (live >= signal.stop_loss):
                return RiskDecision(
                    approved=False,
                    reason=f"price {live} is already past the stop {signal.stop_loss:.5f} - not entering",
                )
            at_live = size_position(
                equity=capital,
                risk_pct=effective,
                entry_price=live,
                stop_loss=signal.stop_loss,
                limits=limits,
            )
            if at_live.lots is None:
                return RiskDecision(
                    approved=False,
                    reason=f"not sized at the live price {live}: {at_live.reason}",
                )
            if at_live.lots < result.lots:
                result = replace(
                    at_live,
                    reason=f"{at_live.reason} - sized from the live price {live}, "
                           f"not the signal's {signal.entry_price}",
                )

        # FIT THE RISK BUDGET. The trade is sized; now it has to fit in what the
        # daily cap and the live loss budget leave (_risk_room). Sized DOWN to
        # fit rather than refused, so a signal is skipped only when what is left
        # cannot buy the broker's minimum lot. Measured on the wider of the two
        # stop distances (signal price, live price), so the fitted size can
        # only err small. This can only ever shrink a position.
        distance = abs(signal.entry_price - signal.stop_loss)
        if live is not None:
            distance = max(distance, abs(live - signal.stop_loss))
        worst_risk = result.lots * distance * limits.value_per_price_per_lot
        if room is not None and worst_risk > room:
            fitted = size_position(
                equity=room,
                risk_pct=100.0,
                entry_price=signal.stop_loss + distance,
                stop_loss=signal.stop_loss,
                limits=limits,
            )
            if fitted.lots is None or fitted.lots <= 0:
                return RiskDecision(
                    approved=False,
                    reason=f"{room_label} leaves ${room:,.2f} - less than the minimum lot "
                           f"risks on this stop, no trade",
                )
            if fitted.lots < result.lots:
                result = replace(
                    fitted,
                    reason=f"{room_label} leaves ${room:,.2f} - sized down from {result.lots} to "
                           f"{fitted.lots} lots (${fitted.risk_amount:,.2f} at risk)",
                )

        # Margin check: sizing bounds the LOSS, not the capital committed. A
        # correctly-sized trade can still be unaffordable.
        try:
            margin = broker.calc_margin(signal.symbol, signal.direction, result.lots, signal.entry_price)
        except Exception:
            logger.exception("margin calculation failed for %s", signal.symbol)
            margin = None
        if margin is None:
            return RiskDecision(approved=False, reason="could not calculate margin - refusing to trade blind")

        free_margin = account_state.equity - account_state.margin_used
        cap = free_margin * self._settings.max_margin_use_pct / 100.0
        if margin > cap:
            return RiskDecision(
                approved=False,
                reason=(
                    f"margin ${margin:,.2f} for {result.lots} lots exceeds {self._settings.max_margin_use_pct:.0f}% "
                    f"of free margin (${cap:,.2f})"
                ),
            )

        order = ApprovedOrder(signal=signal, lot_size=result.lots, approved_by="default_risk_engine")
        return RiskDecision(approved=True, reason=result.reason, order=order)
