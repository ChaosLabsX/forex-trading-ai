# Engine

The persistent Python process that does the actual work. Entry point:
`scripts/run_engine.py`, which builds the plugin composition (`engine.registry.build_engine`)
and hands it to `engine.loop.EngineLoop.run_forever()`.

## The loop (`engine/loop.py`)

A single `while True` loop, `POLL_INTERVAL_SECONDS = 2`:

1. **`_ensure_connected()`** - checks `broker.is_connected()`; if not, attempts
   `broker.connect()` with exponential-ish backoff (5s/10s/30s/60s, capped).
   Notifies (console + Telegram) on every connect/disconnect transition, not
   every tick.
2. **`_process_commands()`** - polls the `commands` table for `status=pending`
   rows, handles `pause`/`resume`/`emergency_close_all`, marks each row
   `processed`. Once connected: every 2s on a live account holding a position,
   every 10s on a flat live account, every 15s on the demo lab
   (`command_poll_interval`). "Flat" is believed only when a position read came
   back empty; a failed read counts as holding.
3. **`_send_heartbeat()`** - every 60s, inserts a row into `engine_heartbeats`
   (status, broker_connected). The dashboard's "Engine Health" card considers a
   heartbeat older than 3 minutes stale.
4. **`_refresh_market_data_and_evaluate()`** - once a minute, 3s after the
   minute turns (`candle_pass_due`), so an hourly close is acted on within
   seconds rather than up to a minute later - the late fill used to shift the
   real stop away from the one the strategy priced. Fetches H1/H4/D1 candles
   for each configured instrument and runs strategy evaluation. AI reviews of
   the pass's signals run after it (`_run_pending_reviews`), so a ~12s review of
   one symbol no longer delays the next symbol's order. The
   demo lab alone then stores the newly CLOSED bars in `candles`, all of a
   pass's in one upsert (idempotent on `symbol,timeframe,time`) - normally one
   request an hour. Nothing reads `candles` back; it is an archive. It used to
   be one upsert per symbol and timeframe every minute on both engines, the
   still-forming bar included: ~140,000 requests a day.

### Why candles are trimmed before indicators ever see them

`MetaTrader5.copy_rates_from_pos(..., 0, ...)` includes the **currently
forming** bar. Indicators must never see it - a crossover reading would
flip-flop as price moves within the hour. `_closed_only()` drops the last
candle before anything touches it. Combined with a per-`(strategy, symbol)`
dedupe on the latest closed bar's timestamp, each closed bar gets evaluated
and logged exactly once, no matter how many 60s cycles pass before the next
bar closes.

### Strategy evaluation → risk → execution → AI review

For each configured `StrategyPlugin`, for each instrument in its
`.instruments`:

1. `strategy.evaluate(context)` → `StrategyEvaluation(signal, reason)`. Every
   evaluation gets logged to `signals` (fired or not, with why; only the fired
   ones for the demo's candidates, [`strategy-lab.md`](strategy-lab.md)) -
   `_log_signal()` uses `SupabaseClient.insert(..., returning=True)` to get the
   new row's id back, since later steps need to link to it.
2. If a signal fired: `risk_engine.validate_signal(...)` → `RiskDecision`. On
   live the % it may risk is the pair's own, worked out just before from every
   trade closed so far (`EngineLoop._risk_pct_for`, `engine/auto_risk.py`). If
   approved, `_open_trade()` calls `execution_engine.execute(order, broker)`,
   which places the order and inserts a `trades` row with `status=OPEN`.
3. Either way, `ai_provider.review_signal(signal, context, track_record)` runs
   (shadow mode - this happens regardless of the risk decision, so the
   `ai_reviews` table lets you compare "what the rules did" vs. "what Claude
   would have done" after the fact). Logged to `ai_reviews`, linked to the
   signal's id.

   Whether it runs at all is `_should_review()`: always on a live account, and on
   the demo lab only when `AI_REVIEW_ENABLED=true`, for a random
   `AI_REVIEW_SAMPLE_PCT` of signals. `track_record` is
   `engine/review_scoring.py`'s code-computed summary of how Claude's *own* past
   verdicts turned out - refreshed on the evaluation cadence, not per signal.
   See [`safety-rails.md`](safety-rails.md#ai-review-is-shadow-mode-only) for why
   both arms of that comparison are observable and why that stops being true the
   moment the reviewer is allowed to gate.

### Reconciling closed trades

Every refresh cycle, `_reconcile_closed_trades()` diffs `trades` rows with
`status=OPEN` against `broker.get_open_positions()`. Anything in the DB but no
longer open at the broker has closed (stop, target, or manual) -
`broker.get_closed_position_breakdown()` fetches the real realized P&L from
MT5's deal history, the row gets updated to `CLOSED`, and a Telegram alert fires
with the actual number.

The same update records the trade's autopsy (migration 0017,
`engine/trade_autopsy.py`): `exit_reason` from MT5's own closing deal (target,
full stop, stop at entry, trailing stop, by hand, ...), `exit_price`, and how
far the trade went for and against us (`max_favorable_r` / `max_adverse_r`, from
1-minute bars). The alert says it too - "full stop, best was +0.6R". It costs
no extra Supabase request, and it can never block the close: if writing it
fails, the trade is closed without it. `scripts/backfill_trade_autopsy.py`
fills older trades from MT5 history; `scripts/trade_autopsy_report.py` reads
it all back ("do our losers never go our way, or reverse from +0.8R?"). Its
patterns are hypotheses for the backtest, never live changes on their own.

### Circuit breakers

`RiskEngine.validate_signal()` checks, in order: max concurrent open trades
(`Settings.max_concurrent_trades`; 12 on the demo lab for data collection, 2 on
live where it is a real risk control), consecutive losing trades today (3), and
max daily loss % (3%). On live the 3% is also a budget checked before sizing
(lost today + open risk + this trade), and a total loss budget sits beside it
- see "The rails added after the 2026-12-24 audit" in safety-rails.md. The
two breakers are computed from **real** MT5 deal history
(`MT5BrokerAdapter._daily_stats()`), not estimated - this matters, since a
fake/stale number here would make the safety rail meaningless. See
[`docs/safety-rails.md`](safety-rails.md).

## The reference strategy (`engine/plugins/strategies/ema_trend_v1.py`)

Multi-timeframe trend-following - the first `StrategyPlugin` implementation,
used to build and verify the rest of the platform. Not what the engine is
designed around; a different strategy is a new file + a config change (see
`docs/plugin-system.md`).

- **Regime (H4):** EMA(50) vs EMA(200) sets allowed direction; ADX(14) < 20
  blocks entry (flat/choppy market - the classic trend-following failure mode).
- **Entry (H1):** EMA(20)/EMA(50) crossover in the regime's direction.
- **Stop/target:** ATR(14)-based, 1.5x/2.0x - risk scales per-instrument
  automatically instead of a fixed pip value.
- **Filters:** London/NY session overlap only (12:00-16:00 UTC); news blackout
  within 30 min of a high-impact event in a traded currency, from the free
  ForexFactory calendar (`forexfactory` `NewsProvider`, fails open - see
  [`safety-rails.md`](safety-rails.md)).
- Configured instruments: 16 FX majors/crosses + `XAUUSD` (widened from 4 purely
  for data rate - the lab needs ~100 trades for a verdict, and 4 symbols yielded
  only ~19 trades/year). Correlated pairs are NOT independent samples; the
  bootstrap CI assumes independence and so reads slightly tighter than reality.

Sanity-checked via `scripts/backtest.py ema_trend_v1`, which replays real
historical MT5 candles through the exact same logic and window sizes the live
loop uses, then simulates each signal forward to see whether the stop or
target would have hit first. This is a "logic isn't obviously broken" check,
not a statistically rigorous validation - sample sizes from a single backtest
run are small.

## Config and secrets

- `.env` (repo root, gitignored): all secrets - `TEST_MODE`, Supabase URL +
  service-role key, MT5 login (optional - see below), Telegram, Anthropic.
- `config/plugins.yaml` (committed, not secret): which plugin key backs each
  subsystem.
- MT5 credentials deliberately stay **out** of `.env` by default -
  `mt5.initialize()` attaches to an already-running, already-logged-in
  terminal with no login/password needed in code. Only fill in
  `MT5_LOGIN`/`MT5_PASSWORD` for unattended/headless startup (relevant once
  running as a Phase 6 service).

## Running it

```
python scripts/smoke_test_registry.py    # no external calls - just proves the registry wires up
python scripts/run_tests.py              # every test, a few at a time; GitHub runs the same on push
python scripts/run_engine.py             # the real loop - needs MT5 terminal open + logged in
```

Locally, still run as a detached background process (`Start-Process`, not
tied to any shell session). On the VPS (Phase 6), it runs via a Task
Scheduler "at logon" trigger instead of a Windows service - MT5's Python
bridge needs an interactive desktop session, which a Session-0 service can't
provide; see `infra/vps-setup.md`. Either way, logs go to
`logs/engine-<ACCOUNT_KEY>.log` (one file per account - the demo and live
engines are separate processes and `RotatingFileHandler` is not safe across
processes, so they must never share a file)
(rotating file handler, `scripts/run_engine.py`) - both Python's own logging
and every `NotificationProvider` event (`ConsoleNotifier` logs rather than
`print()`s, specifically so it's captured under Task Scheduler, which has no
attached console to redirect).
