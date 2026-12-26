# Going live

**Live trading is ON, for exactly one strategy, on a funded account.** Read the
current state below before touching anything.

This document is the whole procedure. It assumes no memory of the conversation
that produced it - if you are a future reader (human or AI) with no context, this
page plus [`safety-rails.md`](safety-rails.md) is all you need.

> None of this is financial advice. The code can tell you whether an edge is
> statistically demonstrated; it cannot tell you whether to risk your money.

## Current state (2026-09-05)

| | |
|---|---|
| Account | `icmarkets-live`, IC Markets |
| Funded | **$200** |
| Trading | `london_breakout_v1` **only** - every other strategy is `enabled=false` on live |
| Risk | 0.40% to 0.75% a trade, set by the engine from each pair's own record since 2026-12-27 - see "Each pair's risk" below. From 2026-11-19 until then the owner had set seven pairs by hand, from 1-5 live trades each: USDCAD 7%; NZDUSD, USDCHF, USDJPY 6%; GBPJPY, EURJPY, CHFJPY 5% |
| Guard 4 | satisfied by `live_override=true`, **not** by a READY verdict |

**Nothing has ever been READY.** `london_breakout_v1` is `almost_ready`: +0.126R
over 50 demo trades, against a spread of 1.24R. Proving that edge is real would
take roughly 369 trades - about 18 months. This is a deliberate bet taken with
the owner's eyes open, and the $200 is sized as tuition. Do not let anything you
write imply the edge is settled.

The demo lab keeps running regardless, and remains the only thing that can
produce a real READY verdict.

## The four guards

All four are independent. A live order requires **all four** to be open, so no
single mistake, typo or forgotten flag can start live trading.

| # | Guard | Where | Current |
|---|---|---|---|
| 1 | `LIVE_TRADING_ENABLED` master switch | `.env.live` → `Settings.live_trading_enabled` | **on** |
| 2 | `accounts.enabled` for `icmarkets-live` | Supabase | **true** |
| 3 | `strategy_accounts.enabled` per strategy on live | Supabase / dashboard toggle | **true for `london_breakout_v1` only** |
| 4 | `strategies.readiness == 'ready'`, **or** `strategy_accounts.live_override` | Supabase; readiness set only by the evaluator | **override** |

Guard 1 is account-wide and needs no database change, which makes it the fastest
way to disarm everything: set `LIVE_TRADING_ENABLED=false` in `.env.live` and
restart the live engine.

Guard 4's override exists so a human can consciously accept an unproven strategy.
It is the one guard that can be opened without evidence, so treat any request to
set it as a decision, not a config change.

The dashboard shows guard 1's real state on the live account's card, read from
the engine's own heartbeat rather than assumed - `Real orders are armed.` means
the running process has it on.

**`TEST_MODE` is not a guard.** It selects sizing *style*: `true` = the broker's
minimum volume (the lab), `false` = real risk-based sizing. On a live account
`TEST_MODE=true` is the *dangerous* setting - real orders at broker minimum,
ignoring `risk_pct`. The engine refuses to start that way
(`engine/loop.py:run_forever`).

## Sizing (`engine/sizing.py`)

Risk a % of the account's own money per trade, derived from the distance to the stop:

```
capital      = the smaller of balance and equity   (credit and floating profit are not staked)
budget       = capital × risk_pct / 100
loss_per_lot = |entry − stop| × value_per_price_per_lot   (from MT5 symbol_info)
lots         = floor(budget / loss_per_lot / volume_step) × volume_step
```

- **Always rounds down.** Rounding up would exceed the risk budget - the one
  direction it must never err in.
- **Never above the plan at the live price** (since 2026-11-03). The signal is
  priced from the candle close; the market order fills at the live price. Lots
  are the smaller of the size at the signal's price and the size at the live
  price (`broker.market_entry_price`), so a move away from the stop - which
  made the real stop wider and once put 1.4x the setting at risk - can only
  shrink the position. A move toward the stop keeps the planned size rather
  than growing it. A price already past the stop is refused.
- **Refuses rather than guesses**: zero stop distance, sub-minimum lot size,
  unknown symbol, missing tick value, zero equity.
- **Clamped** to the broker's `volume_min` / `volume_max` / `volume_step`, read
  live from MT5 - never hardcoded, because contract specs are the broker's to
  change.
- **Margin-checked** afterwards: sizing bounds the *loss*, not the capital
  committed, so a correctly-sized trade can still be unaffordable. Refused above
  `max_margin_use_pct` of free margin: **100%** since 2026-11-19 (was 25%, then
  75%), at the owner's request that no trade be skipped for margin. The 5-7%
  trades of that time needed up to ~62% each; at 0.40-0.75% a trade needs about
  a tenth of that. So this check refuses only what the broker would refuse
  anyway, and nothing bounds the notional the positions carry - which costs
  more than the stop only if price gaps through it.

Risk varies per strategy and per pair. `strategy_accounts.risk_pct` is the
strategy's risk on that account (`NULL` means `default_risk_pct`, 0.5%);
`strategy_accounts.symbol_risk_pct` (migration 0018) overrides it for the
pairs it lists, e.g. `{"USDCAD": 7}` (`engine/gating.py`; tested by
`scripts/test_symbol_risk.py`). On live the engine fills that column in itself
(next section). Every value is clamped to `max_risk_pct` (7%, raised from 2% on
2026-11-19), so a bad row can never become an outsized bet.

## Each pair's risk (automatic since 2026-12-27)

The more a pair wins, the more its next trade risks; the more it loses, the
less. The live engine works it out from the pair's own closed trades
(`engine/pair_risk.py`) when it starts, after every live trade that closes, and
once more just before it sizes a trade. The result is stored in
`symbol_risk_pct` and shown in ENGINE STARTED, on the dashboard ("Risk of the
next trade"), in the health check, and on each close alert: `next USDCHF trade
risks 0.41%, down from 0.42%`.

| | |
|---|---|
| What counts | The pair's trades in the 16-year backtest (`config/pair_record.json`) and every real one since, live or demo. A signal both accounts took counts once, as live took it. |
| How | By what each trade made, not only whether it won. A trade from three years ago counts half. The pair starts from the average of all pairs, so a short record counts for little. |
| Range | 0.40% (`LIVE_MIN_RISK_PCT`) to the strategy's own `risk_pct`, 0.75%. |
| More than that | Only for a pair with at least 100 trades whose average is above zero beyond chance, and never past 3%. No pair is there, and in eleven replayed years none ever was. |
| One trade | Moves its pair by 0.01 to 0.03 points. Ten wins in a row take most pairs to 0.70% or more, ten losses to 0.51% or less. |

**It is not a prediction.** Three ways of telling a pair's next result from its
past were tested on 4,054 trades, and none did: after 8 or more wins in its last
20 a pair won the next trade 33.6% of the time, after 5 or fewer 32.8%
(research log, 2026-12-27). What this does is replace numbers set by hand with
ones that follow the record, and keep them small.

**To set the risks by hand again:** `LIVE_AUTO_PAIR_RISK=false` in `.env.live`,
restart the live engine, then write the whole row in the Supabase SQL editor
(a pair not listed uses `risk_pct`):

```sql
update strategy_accounts set symbol_risk_pct = '{"USDCAD": 2}'
where account_key = 'icmarkets-live' and strategy_name = 'london_breakout_v1';
```

While it is automatic, a number changed by hand is never traded on: the engine
puts it back and says so on Telegram.

## Loss limits (since 2026-12-26)

Four limits stand between a setting and the account. All are live-only and
all are in `.env.live` if you want to change them (defaults shown).

| Limit | Default | What it does |
|---|---|---|
| `MAX_DAILY_LOSS_PCT` | 3.0 | A **budget, checked before a trade is sized**: lost today + risk still open + this trade's risk must fit in 3% of the smaller of balance and equity. A trade that does not fit is sized down to what is left. |
| `LIVE_LOSS_BUDGET_USD` | 200 | Total realised loss since go-live + open risk. At the limit nothing new opens; raise the number to continue. |
| `LIVE_MAX_COMMISSION_PCT` | 8 | A trade whose commission is this share of its risk, or more, is not taken: the stop is too tight for a fixed fee. Over 16 years those trades lost three times as much each as the rest; in 2026 they are 38% of all trades. 0 switches it off. |
| `MAX_CONCURRENT_TRADES` | 2 | As before. |

**The daily budget and a pair's risk.** Whatever a pair's risk says, its trade
is then fitted to the daily budget: 3% at most, less if something is already
open or lost that day. At 0.40-0.75% that seldom matters. To risk more than 3%
on one trade, raise `MAX_DAILY_LOSS_PCT` deliberately; the engine will no
longer do it by accident. Every refusal and every size-down is written to
`signals.risk_reason` and sent to Telegram.

**What to expect with all of it on.** `scripts/pair_risk_test.py` ran a year on
$585 from each of 120 months (2016 to 2025):

| | Middle year | Years up | Reach the $200 |
|---|---|---|---|
| each pair's record sets its risk (now) | -$57 | 14% | 14% |
| 5-7% set by hand on seven pairs | -$134 | 14% | 74% |

Under the rules before 2026-12-26 the middle year lost $335
(`scripts/replay_limits.py`). The limits and the risk decide how fast this
strategy loses, not whether it does. Replay them before changing any.

## Adding another strategy to live

1. **Prefer waiting for `readiness = 'ready'`.** You get a Telegram promotion
   alert with the statistics behind it. Anything else is an override, and the
   research log records that mining for variants has produced fewer significant
   results than chance predicts.
2. **Set its risk**: `strategy_accounts.risk_pct` for (strategy,
   `icmarkets-live`). Start at the smallest thing that can trade.
3. **Open guard 3** for that one strategy - the dashboard toggle.
4. **Verify on its first real trade.** Watch for the Telegram `OPENED · LIVE`
   alert, check the lot size against `min(balance, equity) × risk_pct / (stop distance × tick
   value)`, and confirm `risk_reason` shows risk-based sizing rather than
   `TEST_MODE`.

## Rolling back

Any one of these stops live trading immediately:

- Dashboard → toggle the strategy off on the live account (guard 3).
- Dashboard → **Pause trading** on the live engine - stops new trades, leaves
  open positions alone; MT5 still enforces their stops server-side. **The
  pause survives restarts** (since 2026-12-26): it is kept in
  `logs/pause-icmarkets-live.json` on the VPS until you press Resume.
- Dashboard → **Emergency close all** on the live engine - closes everything
  now **and pauses the engine**, so the next bar cannot reopen it. Telegram
  reports what closed and names anything that did not. Press Resume to trade
  again.
- `update accounts set enabled = false where key = 'icmarkets-live'` (guard
  2) - now takes effect within about 30 seconds; it used to need a restart.
- `LIVE_TRADING_ENABLED=false` in `.env.live`, then restart the live engine
  (guard 1, account-wide).

An automatic demotion - a READY strategy decaying - does the first one for you
and sends a Telegram alert saying so. That only applies to strategies that earned
READY; one running on `live_override` is not demoted, because the override says a
human decided to ignore the verdict.

## Running the live engine

See [`../infra/vps-setup.md`](../infra/vps-setup.md). In short: the live task
executes python directly with its own env file, so it restarts like the demo lab:

```powershell
Stop-ScheduledTask -TaskName "ForexAI-Engine-Live"; Start-ScheduledTask -TaskName "ForexAI-Engine-Live"
```

`.env.live` is what makes that process the live engine - account key, its own MT5
terminal, live credentials, `TEST_MODE=false`, and guard 1. It layers over `.env`
rather than replacing it, so Supabase, Telegram and Anthropic keys keep coming
from `.env`. See `.env.live.example`.

The engine refuses to start if the live account is not fully pinned (terminal
path, login, password, server) - `mt5.initialize()` attaches to whatever terminal
it is pointed at, so an unpinned engine would trade whatever account that
terminal happens to be showing while labelling everything `icmarkets-live`.
