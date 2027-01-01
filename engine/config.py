from __future__ import annotations

from pathlib import Path

import yaml
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Secrets and environment-specific values. Loaded from .env, never committed."""

    # utf-8-sig: the VPS .env is saved "UTF-8 with BOM" (PowerShell 5.1 writes
    # one; Notepad keeps it). Read with the default encoding, the BOM glues onto
    # the first name - "﻿TEST_MODE" - so the first line is silently ignored
    # and its setting falls back to the default. utf-8-sig strips a BOM when
    # present and reads plain UTF-8 unchanged. Found 2026-10-09; harmless until
    # then only because the first line happened to equal its own default.
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8-sig", extra="ignore")

    test_mode: bool = True

    supabase_url: str | None = None
    supabase_service_role_key: str | None = None

    mt5_login: str | None = None
    mt5_password: str | None = None
    mt5_server: str | None = None
    mt5_terminal_path: str | None = None

    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None

    anthropic_api_key: str | None = None

    # --- Shadow AI review (engine/plugins/ai/, engine/review_scoring.py) ----
    # The review was previously gated on live_trading_enabled, which meant the
    # track record could not begin accumulating until the day real money was
    # already at stake - the one point at which you most want it to already
    # exist. This switch decouples the two: turn it on to start scoring Claude's
    # judgement against the demo lab's real fills, months before going live.
    #
    # Off by default because it costs an Opus call per reviewed signal and the
    # lab fires a lot of them. On a LIVE account reviews always run regardless of
    # this flag - every real-money signal is worth an opinion.
    ai_review_enabled: bool = False
    # Fraction of demo signals reviewed, so the cost of a track record is a dial
    # rather than a surprise. Sampling is random and therefore unbiased: the
    # scored subset stays representative of all signals, which is the only
    # property the comparison in review_scoring.py actually needs. Ignored on a
    # live account (100% there).
    ai_review_sample_pct: float = 10.0

    # Which account row (public.accounts.key) this engine process IS. One engine
    # process serves exactly one account; the live engine runs with its own .env
    # setting ACCOUNT_KEY=icmarkets-live. Everything this process writes is
    # tagged with it, and its demo/live behaviour is read from that row.
    account_key: str = "icmarkets-demo"

    # --- The live master switch -------------------------------------------
    # THE guard for real-money execution. Off by default, and deliberately NOT
    # derived from "sizing isn't built yet" - a safety property that depends on
    # a feature being missing evaporates the moment the feature lands. This is
    # an explicit switch that stays off until you decide otherwise, and
    # engine/gating.py blocks every strategy on a live account while it is off.
    live_trading_enabled: bool = False

    # --- Live position sizing (engine/sizing.py) ---------------------------
    # Fallback risk per trade when a strategy/account pair has no risk_pct of
    # its own (strategy_accounts.risk_pct). max_risk_pct is a hard ceiling that
    # a per-strategy or per-pair value can never exceed - a fat-fingered 50
    # stays 7. Raised 2 -> 5 -> 7 on 2026-11-19 at the owner's request, for
    # live london_breakout_v1's per-pair risk (USDCAD 7%; see going-live.md).
    default_risk_pct: float = 0.5
    max_risk_pct: float = 7.0
    # Refuse a trade whose margin would eat more than this share of free margin.
    # Raised 25 -> 75 -> 100 on 2026-11-19 at the owner's request, who asked
    # that no trade be skipped for margin. At 25%, 5% risk refused 61% of the
    # 145 past london_breakout_v1 signals. At the per-pair risks (7/6/5/0.75%)
    # one trade needs up to 62% (USDCAD), but two open at once need up to 96%
    # of what the first leaves free (USDJPY, then USDCAD). 100 means this check
    # refuses only what the broker would refuse anyway. Sizing still bounds
    # the loss AT THE STOP; nothing now bounds how much of the account the
    # positions tie up, which matters only if price gaps through a stop.
    max_margin_use_pct: float = 100.0

    # --- Live loss limits (engine/plugins/risk/default_risk_engine.py) -------
    # The daily loss cap, as a BUDGET checked before a trade is sized:
    #   loss already realised today + risk still open + this trade's risk
    # must fit inside this share of the account. Until 2026-12-26 the cap was a
    # constant that looked only at losses already realised, so it could not
    # refuse the trade that broke it: one 7% trade, or 6% + 5% on one bar, went
    # straight through a "3%" cap, which then printed 11.39% (2026-12-07) and
    # 15.41% (2026-12-17) after the money was gone. A trade that does not fit
    # is sized DOWN to what is left, and refused only when what is left cannot
    # buy the broker's minimum lot. Live only, like every loss rail - the lab
    # must record every signal.
    #
    # The consequence, stated plainly: at 3 no single trade can put more than
    # 3% of the account at its stop, whatever risk_pct or symbol_risk_pct ask
    # for. To allow more, raise this deliberately in .env.live.
    max_daily_loss_pct: float = 3.0
    # A ceiling on what the live account may lose in total, in account
    # currency, since it went live: realised losses + risk still open + the
    # trade being sized. The live strategy runs on live_override, so no
    # verdict can ever stop it; this is the stop the override never had.
    # 200 is the figure docs/going-live.md gives for the experiment ("sized as
    # tuition"). When it is reached the engine opens nothing new, and every
    # signal it refuses says so on Telegram; raise it in .env.live
    # (LIVE_LOSS_BUDGET_USD) to go on - a decision, not a drift. 0 or less
    # switches the limit off.
    live_loss_budget_usd: float = 200.0
    # Refuse a live trade whose commission is this share of what it risks, or
    # more, in %. The fee is fixed per lot, so the tighter the stop the more of
    # the trade it is. Over 16 years of london_breakout_v1, trades at 8% or
    # more lost 0.18R to 0.33R each against 0.06R for the rest, in both halves
    # (research-log 2026-12-26). It makes no trade win; it leaves out the ones
    # the fee has all but decided. 8 was written down on 2026-11-03, before
    # either figure was measured, and no other value was tried. Live only: the
    # lab records every signal. 0 switches it off.
    live_max_commission_pct: float = 8.0
    # The live engine sets each pair's risk itself, from the pair's record: up
    # when it wins, down when it loses (engine/pair_risk.py). Between
    # live_min_risk_pct and the strategy's own risk_pct; more than that only for
    # a pair that has proven it makes money. It overwrites symbol_risk_pct,
    # which was set by hand until 2026-12-27. False: the row is used as it is.
    # 0.40 is the least that still buys the smallest lot on 94% of the live
    # account's trades; at 0.25 it is 70%, and the rest would not be placed.
    live_auto_pair_risk: bool = True
    live_min_risk_pct: float = 0.40

    # Refuse a signal whose bar closed longer ago than this. The strategies
    # price their stop and target from a bar's close and the backtest fills at
    # the next bar's open, so an entry minutes later is a different trade: after
    # a restart, a resume or an outage the loop used to act on the last closed
    # bar however old it was - up to an hour late. Applies to the lab too: the
    # criterion is the clock, known before the outcome, so it biases nothing.
    # 0 switches it off.
    max_signal_age_seconds: float = 300.0

    # Cap on simultaneously open positions PER STRATEGY (not per account).
    #
    # Per-strategy is what makes the lab valid: with a shared pool, strategies
    # race for slots and the loser's signal is silently never recorded, biasing
    # its track record by its neighbours' luck. Each strategy is an independent
    # experiment, so each gets its own budget.
    #
    # The default suits the DEMO LAB, where money is fake and the only cost of
    # breadth is broker load. .env.live pins live to 2, where
    # this is a real risk control rather than a data-collection knob - and live
    # runs one Ready strategy anyway, so per-strategy and per-account coincide.
    max_concurrent_trades: int = 4

    # --- Readiness thresholds (engine/evaluator.py) -------------------------
    # A strategy is only READY when a bootstrap 95% CI on its expectancy sits
    # entirely above zero on a large-enough sample. These are deliberately
    # strict: the cost of a false "ready" is real money.
    readiness_min_trades_ready: int = 100
    readiness_min_trades_almost: int = 30
    readiness_min_profit_factor: float = 1.2
    readiness_max_drawdown_r: float = 15.0  # demote if the demo curve bleeds worse than this
    evaluation_interval_minutes: int = 30

    # The daily Telegram summary (DAILY_SUMMARY_ENABLED / _UTC_TIME) was removed
    # on 2026-11-19 at the owner's request; a leftover line in an env file is
    # ignored (extra="ignore"). Market open/close alerts replaced it - sent by
    # the live engine only, no setting (engine/loop.py _maybe_send_market_alert).

    # Trailing-stop management (DefaultExecutionEngine.manage_open_position).
    # Thresholds are in R = the trade's initial risk (|entry - first stop|), so
    # they scale automatically per instrument/ATR instead of a fixed pip value.
    trail_enabled: bool = True
    breakeven_at_r: float = 1.0  # move stop to entry once +this many R in profit
    trail_start_r: float = 2.0  # start trailing once beyond this many R
    trail_distance_r: float = 1.0  # keep the stop this many R behind price while trailing


class PluginConfig(BaseSettings):
    """Which concrete plugin implements each subsystem. Not a secret - safe to
    commit. Will move to the dashboard Settings UI once it exists (Phase 4)."""

    broker: str | None = None
    market_data: str | None = None
    strategies: list[str] = []
    lab_strategies: list[str] = []  # candidates: the demo lab only (registry.lab_strategies)
    risk_engine: str | None = None
    execution_engine: str | None = None
    news_provider: str | None = None
    notifications: list[str] = []
    ai_provider: str | None = None

    @classmethod
    def from_yaml(cls, path: str | Path = "config/plugins.yaml") -> "PluginConfig":
        data = yaml.safe_load(Path(path).read_text()) or {}
        return cls(**data)
