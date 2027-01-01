# Research log

What has been tested, and what it returned. Kept so nobody - human or AI -
re-runs a dead end believing it is new ground. Negative results are results.

Every number here is net of modelled costs (live MT5 spread + $7/lot round-turn
commission), entries filled at the next bar's open, and judged by a bootstrap
95% CI on expectancy. "Edge" means that interval sits entirely above zero.

## Verdict so far: no demonstrated edge. Nothing is Ready.

**2026-12-26: the one signal this log called real was a fault in the
backtest.** It never looked at the hour each trade was entered in. Repaired
and re-run, mean reversion at H1 earns nothing before costs: -0.005R on FX
over 6,057 trades (recorded +0.041R), -0.002R on six stock indices over 6,197
(recorded +0.048R). `london_breakout_v1` over 16 years is -0.082R net, CI
[-0.109, -0.055], and -0.008R before costs. No verdict changes, because every
test had failed. What changes is why: there was no edge for costs to eat.
**Every backtest figure dated before 2026-12-26 is from the old backtest.**

**2026-12-26: nine published ideas, each tested once, none passed.** Eight
effects had faded since their papers, or cost more to trade here than they pay.
The ninth, a day-trading system for stock indices, passed on eight markets and
then lost on all seven held back. What did change is what the live strategy's
losses can do to the account (below).

**2026-12-27: a pair's past does not predict its next trade.** Three ways of
setting a pair's risk from its record, 4,054 trades, none better than staking
evenly. After 8 or more wins in 20 the next trade wins 33.6% of the time, after 5
or fewer 32.8%. Live sets each pair's risk from its record all the same, between
0.40% and 0.75%: asked for, automatic, and too small to matter much either way.

**2027-01-01: fifteen new ideas, one version each, none passed.** 119,720
trades. Thirteen lose after costs. Two predicted price before costs - the Asian
night's stretched price, faded, and a very large hour, followed - by about what
it costs to trade them, and less in recent years. All fifteen run on the demo.

As it stood before that:

Six strategies, five mechanisms, ~37,000 simulated trades, 3-12.7 years of real
history per instrument. Not one produced an edge that survives retail costs.
The one funded on live, `london_breakout_v1`, has now been backtested exactly as
it trades, and its CI sits entirely below zero (2026-11-04, below).

A seventh strategy and sixth mechanism - slow trend-following on daily bars,
28 markets, `trend_daily_v1` - failed its pre-registered test on 2026-11-13:
-0.095R over 1,553 trades, CI [-0.161, -0.027], and a coin flip before costs
(below).

`range_fade_index_v1` - the one real signal, moved to commission-free stock
indices - failed its pre-registered test on 2026-11-17: -0.025R over 5,655
trades, CI [-0.055, +0.006]. Its gross, +0.048R with a CI above zero, confirms
the signal on unseen markets, and confirms again that it is smaller than the
toll (below).

`range_fade_gold_v1` - the same signal on gold, the market where this
broker's toll is smallest - failed its pre-registered test on 2026-11-19:
-0.022R over 1,184 trades, CI [-0.088, +0.043]. The toll was half of FX's,
and the gross, +0.010R, was not there to pay it (below).

`gotobi_usdjpy_v1` - long USD/JPY into the Tokyo fix on Japanese payment
days - came closest of anything here, and failed on 2026-11-19. Over 16
years, net +0.025R over 974 trades, CI [+0.008, +0.043], entirely above
zero. But the edge sits in 2010-2018 (+0.054R) and the half since is
-0.004R (below).

Learning does not rescue the live strategy. A filter that learns which
`london_breakout_v1` signals to take - refitted each year on the trades
before it, 2015-2026 out of sample - failed on 2026-12-08:
- the trades it kept made +0.014R over 1,708, CI [-0.041, +0.069];
- it lifted the strategy ~0.06R a trade, in both halves;
- but only to break-even (next).

## 2027-01-01 - Pre-registered: fifteen new strategies, one version each, all of them on the demo

Written and committed before any of them was run on a real price.

**Why, against this log's own rule.** The rule says not to generate strategies
until one passes. The owner has read that and asked, in this session, for as
many new ones as possible on the demo account, "to see if there is something
that might be actually working well". The demo is where that costs nothing. So
the rule's purpose is kept another way: fifteen different mechanisms rather
than fifteen versions of one, each with settings from its source or a round
number, chosen before any result, run once, never adjusted - and a bar that
rises with the number tried.

**The fifteen** (`engine/plugins/strategies/`, each file says where its idea
comes from and why it might work):

| | Strategy | The idea | Markets | Ends |
|---|---|---|---|---|
| 1 | `day_sweep_fade_v1` | a failed break of yesterday's high or low, traded back | 16 | stop/target |
| 2 | `round_number_fade_v1` | the first touch of a round price in a day, traded as a bounce | 15 FX | stop/target |
| 3 | `squeeze_break_v1` | a volatility squeeze ends: follow its direction (H4) | 16 | stop/target |
| 4 | `narrow_day_break_v1` | the break of the narrowest day in seven | 16 | stop/target |
| 5 | `trend_pullback_v1` | RSI(2) extreme against a 200-bar trend, traded with the trend (H4) | 16 | stop/target |
| 6 | `session_momentum_v1` | a big London morning, followed through New York | 16 | 6 h |
| 7 | `asian_fade_v1` | a stretched price in the Asian night, traded back | 9 European and CAD pairs | 6 h |
| 8 | `weekend_gap_fade_v1` | an unfilled weekend gap, traded closed from Monday 01:00 UTC | 16 | 20 h |
| 9 | `engulfing_turn_v1` | an engulfing candle at a 20-bar extreme (H4) | 16 | stop/target |
| 10 | `big_bar_follow_v1` | an hour three times its usual size, followed | 16 | stop/target |
| 11 | `day_run_fade_v1` | four days in a row one way, traded against | 16 | 5 days |
| 12 | `cousin_fade_v1` | two similar currencies stretched apart, traded back (H4) | 5 crosses | stop/target |
| 13 | `friday_unwind_v1` | against the week's move on Friday, as positions are closed | 16 | 6 h |
| 14 | `range_exhaustion_v1` | a day that has moved a whole average day's range, traded back | 16 | stop/target |
| 15 | `fair_value_gap_v1` | the first return to a "fair value gap", with the gap | 16 | stop/target |

**The same for all of them**, so that the idea is the only thing that differs:
stop 1.5 ATR(14) of the timeframe the signal is drawn on, target 1.5 times the
stop, the engine's own stop management. 1.5 rather than `london_breakout_v1`'s
1.0 because commission as a share of the risk falls as the stop grows.

**The test.** `scripts/screen_candidates.py`: the backtest's own walk over all
the hourly history the terminal holds (16 years on most pairs),
after spread, commission and financing. Gold starts in 2016: the terminal
stamps one bar a DAY as hourly before that, and those are cut.
`asian_fade_v1` pays the spread measured at night.

**Pass criteria, all of them.** (1) Net above zero with p < 0.05, one-sided,
AFTER Holm's correction for fifteen, a calendar month counting as one
observation. (2) Both chronological halves positive. (3) Still positive if
every cost is half as high again. A pass sets `status: passed` in
`config/screens.yaml`, which is one of the conditions for READY; it arms
nothing. A fail sets `failed`, and that strategy cannot become READY on demo
results however good they look.

**What happens to them.** All fifteen go on the demo either way, as asked.
Nothing is adjusted after the run: no other threshold, hour, market or exit. A
better idea that occurs to someone while reading the results is a new test.

**Checked before the run.** On a market made of pure chance
(`scripts/candidate_market.py`) the candidates earn nothing before costs, as
they must: none of them can see ahead. The largest early reading,
`fair_value_gap_v1` at t 1.8, was repeated on fresh markets until it was 75,000
trades: +0.007R, t 1.6. Plain coin flips with the same stop and target read
+0.015R (47,703 trades, t 2.7) with managed stops and +0.005R with fixed ones:
**the stop-management model is about 0.01R a trade too kind**, because a stop
moved up inside a bar is not tested against the rest of that bar. Every
managed figure in this log carries it. It is a sixth of the toll; criterion 3
asks for more than that.

**What the engine does not share with the test.** The news blackout (no
calendar history), the spread of the moment, and rejected orders. Each is
small, and the demo measures them.

**Prediction.** At least one of the fifteen passes: 10%. Most likely: nearly all
within 0.03R of zero before costs, and below zero by about their toll after.
On the demo, the best of fifteen after a few weeks will look like a winner by
luck alone: with no edge in any of them, the best average over 50 trades each
is expected near +0.25R (simulated).

### Result: none of the fifteen passed

119,720 simulated trades, run once (`docs/backtest-output/2027-01-01-lab_candidates.txt`):

| | Trades | Before costs | Costs | Net | 95% range | First / second half |
|---|---|---|---|---|---|---|
| `asian_fade_v1` | 2,161 | **+0.072** | 0.045 | +0.027 | -0.016, +0.070 | +0.062 / -0.007 |
| `big_bar_follow_v1` | 9,682 | **+0.060** | 0.047 | +0.012 | -0.020, +0.045 | +0.037 / -0.012 |
| `session_momentum_v1` | 6,475 | +0.027 | 0.041 | -0.013 | -0.047, +0.020 | +0.001 / -0.027 |
| `day_run_fade_v1` | 3,063 | +0.010 | 0.025 | -0.015 | -0.055, +0.025 | -0.046 / +0.016 |
| `trend_pullback_v1` | 12,283 | +0.007 | 0.033 | -0.026 | -0.054, +0.002 | -0.025 / -0.027 |
| `squeeze_break_v1` | 4,285 | +0.003 | 0.032 | -0.030 | -0.070, +0.010 | -0.012 / -0.047 |
| `narrow_day_break_v1` | 3,107 | +0.011 | 0.056 | -0.044 | -0.088, -0.000 | +0.039 / -0.128 |
| `engulfing_turn_v1` | 6,736 | -0.011 | 0.036 | -0.046 | -0.079, -0.014 | -0.065 / -0.028 |
| `friday_unwind_v1` | 4,949 | -0.008 | 0.042 | -0.050 | -0.094, -0.007 | -0.028 / -0.073 |
| `cousin_fade_v1` | 1,295 | -0.017 | 0.043 | -0.061 | -0.127, +0.006 | -0.075 / -0.047 |
| `fair_value_gap_v1` | 36,137 | -0.010 | 0.053 | -0.063 | -0.079, -0.047 | -0.034 / -0.092 |
| `round_number_fade_v1` | 9,194 | -0.050 | 0.048 | -0.098 | -0.124, -0.072 | -0.120 / -0.076 |
| `range_exhaustion_v1` | 8,449 | -0.052 | 0.048 | -0.100 | -0.132, -0.068 | -0.125 / -0.075 |
| `day_sweep_fade_v1` | 10,351 | -0.050 | 0.053 | -0.103 | -0.127, -0.079 | -0.124 / -0.082 |
| `weekend_gap_fade_v1` | 1,553 | -0.087 | 0.038 | -0.126 | -0.221, -0.030 | -0.045 / -0.206 |

**Two of them did predict price, before costs**: fading a stretched price in the
Asian night (+0.072R, range +0.029 to +0.115) and following an hour three times
its usual size (+0.060R, +0.028 to +0.092). Both survive the correction for
fifteen on that measure, which was not the criterion. About 0.01R of each is the
stop model being kind. What is left is close to what it costs to trade, and both
lost after costs in the second half of the history: over the last three years
they are -0.032R and -0.056R. An effect that was real, and has shrunk to less than
the toll, like `gotobi_usdjpy_v1` and the published effects before it. These two
are the ones worth watching on the demo.

**Three popular fades lose before paying anything.** Round numbers, a full day's
range and a swept daily high or low are all about -0.050R before costs, range
wholly below zero. Betting the other way is not the answer: it would earn about
what it costs. Nobody should build it from this table.

**The prediction held.** None passed, and thirteen of fifteen are below zero
after costs. Nine were within 0.03R of zero before costs, fewer than expected.

**What the history did not cover.** The terminal holds USDCAD, AUDJPY, CADJPY,
AUDNZD and AUDCAD from 2025 only, and GBPCHF from 2013. Today's spreads are
charged for every year; they were wider in the early ones, and at night
most of all, which flatters `asian_fade_v1`.

**What happens now.** All fifteen run on the demo, as asked, with `status:
failed` in `config/screens.yaml`, so none can become READY. About 160 trades a
week between them. The busiest have 100 each within weeks; `asian_fade_v1`
needs about six months and `big_bar_follow_v1` about two.

## 2026-12-27 - Pre-registered: can a pair's past set the risk of its next trade?

Written and committed before any of the three rules below had seen a real
result. The question is the owner's: let the system set each pair's risk itself,
more the more the pair wins, less the more it loses.

**Not a search for an edge.** No rule here picks a trade, and nothing here can
make a strategy READY. It decides how the risk is divided between trades that are
taken anyway.

**Three ways to say what the next trade will make**, each from trades that had
ended before it opened:

| Rule | What it reads |
|---|---|
| `last 20` | The owner's, taken literally: how many of the pair's last 20 trades won, turned into R at the average win and the average other result so far. |
| `record` | Every trade the pair has closed, by what it made. Three years old counts half. It starts from the average of all pairs, and the pair's own record takes over as it grows: at about 500 trades the two weigh the same (`engine/pair_risk.py`). |
| `each trade` | The learned filter of 2026-12-08: the same nine facts, model, penalty and yearly refit, now on the repaired backtest, with the pair's record as a tenth fact. |

**One line turns all three into a stake.** 0.40% of the account for a trade
expected to make -0.10R or worse, 0.75% at break-even or better, straight in
between. 0.40% is the least that still buys the smallest lot on 94% of this
account's trades (0.25%: 70%). 0.75% is the risk already set for the strategy.

**More than 0.75% has to be proven**: at least 100 trades on the pair, and an
average whose 95% range is entirely above zero. Then the most it may risk is a
quarter of what Kelly's formula stakes on the low end of that range, never above
3%. Reported on its own, and dropped if the trades it raised lost on average.

Every number in this was set once, by reasoning: that pairs truly differ by about
0.05R (roughly what their costs differ by), three years, -0.10R, a hundred
trades. None will be changed after the run.

**The test, run once** (`scripts/pair_risk_test.py`). The 5,540 trades of
`london_breakout_v1` that live would take (commission under 8% of the risk),
judged from the first January with 1,000 trades behind it.

- Measured: R made per unit of risk, less what the same risk spread evenly makes.
  Betting less is not knowing something, so it earns nothing here.
- Pass: the range is above zero, drawing whole months again and holding all three
  rules to 5% together (98.3% each), and both halves are positive.
- **Built: the rule that passes with the largest gain. If none passes, `record`**,
  because per-pair risk was asked for and it is the one a lucky streak cannot
  move far. Then the log says plainly that a pair's past did not predict.
- Also printed, for the money and not for the verdict: a year on the live account
  under each, next to today's hand-set risks and to 0.40% and 0.75% on every
  trade.

**Checked first, without the real order of results.** 30 of 30 checks on made-up
trades (`scripts/test_pair_risk.py`). With the results dealt out at random, luck
passes one of the three in 2.1% of 240 tries. `record` then averages -0.0012R
rather than zero, since luck a pair has had is luck no longer in its pot; its bar
is that much higher.

**Known beforehand.** These trades make -0.061R each. The learned filter gained
about 0.06R on the trades it kept, on the old, faulty backtest. Each pair's
16-year result was printed on 26 December (`docs/backtest-output/`); no number
above was set from it.

**Prediction.** `last 20` fails (90%), within 0.005R of zero. `record` fails
(85%), between zero and +0.005R: what differs between pairs is mostly cost, and
the 8% limit has already taken the worst of that. `each trade` gains 0.005R to
0.015R and fails (65%). No pair ever proves itself. In money, `record` loses about
$50 in the middle year against $73 at 0.75% on every trade, nearly all of it from
staking less.

### Result (2026-12-27, run once): no. A pair's past does not predict its next trade

Output: `docs/backtest-output/2026-12-27-pair_risk.txt`. Judged on 4,054 trades
from January 2016, which make -0.069R each when staked evenly.

| Rule | R per unit of risk, above staking evenly | Halves | |
|---|---|---|---|
| `last 20` | -0.0009R [-0.0124, +0.0109] | -0.0061 / +0.0044 | FAIL |
| `record` | -0.0037R [-0.0096, +0.0022] | -0.0076 / +0.0002 | FAIL |
| `each trade` | +0.0051R [-0.0047, +0.0153] | +0.0103 / +0.0000 | FAIL |

**A winning run says nothing about the next trade:**

| Of the pair's last 20 trades | Next trades | Won | Made |
|---|---|---|---|
| 5 or fewer won | 1,188 | 32.8% | -0.091R +/- 0.064 |
| 6 or 7 won | 1,359 | 34.3% | -0.045R +/- 0.060 |
| 8 or more won | 1,445 | 33.6% | -0.078R +/- 0.058 |

**No pair ever proved itself**: in eleven years not one trade would have been
allowed more than 0.75%. The learned filter's gain of 2026-12-08 did not survive
the repaired backtest and the fee limit either: what is left of it is in the first
half only.

**What each does to the live account**, a year from $585 started in each of 120
months:

| Risk per trade | Middle year | 95% of years | Years up | Spends the $200 |
|---|---|---|---|---|
| set by hand: 5-7% on seven pairs | -$134 (-23%) | -$135 to +$69 | 14% | 74% |
| 0.75% on every trade | -$89 (-15%) | -$134 to +$100 | 18% | 33% |
| `last 20`, up to 3% for a pair winning 60% | -$134 (-23%) | -$134 to +$457 | 17% | 68% |
| `last 20`, 0.40% to 0.75% | -$66 (-11%) | -$134 to +$83 | 11% | 11% |
| **`record`, 0.40% to 0.75% (built)** | **-$57 (-10%)** | -$134 to +$53 | 14% | 14% |
| `each trade`, 0.40% to 0.75% | -$57 (-10%) | -$134 to +$85 | 19% | 14% |
| 0.40% on every trade | -$41 (-7%) | -$116 to +$47 | 16% | 0% |

**What it means.**
- `record` is built, as registered (`engine/auto_risk.py`, starting from
  `config/pair_record.json`). It does what was asked: each pair's risk is
  set without anyone touching it, up after wins and down after losses. It is not
  a prediction, and what it saves against the hand-set risks it saves by staking
  less.
- **The smallest stake still loses least.** 0.40% on every trade beats all three
  rules, because none of them knows which trades are the better ones.
- Raising the risk of pairs that have been winning, to 3%, is the hand-set result
  over again: -$134 in the middle year.
- Against the prediction: all three failed, no pair proved itself, `last 20` was
  within 0.005R of zero and `each trade` above 0.005R, as written. `record` I had
  between zero and +0.005R; it came out just below zero.

## 2026-12-26 - What the new live limits are worth, and a limit on the fee

Not a search for an edge: nothing here picks a direction. `london_breakout_v1`
earns nothing before costs (-0.008R), so what it loses is what it pays. How much
of that reaches the account depends on size, and on leaving out the trades that
are not worth their fee.

**The fee.** The commission is fixed per lot, so a tighter stop makes it a larger
part of the trade. The split registered on 2026-11-03 as H2 (commission as a
share of the risk, at 8%), over 16 years on the repaired backtest:

| Commission | Trades | Net [95% CI] | Halves |
|---|---|---|---|
| under 8% | 5,540 | -0.061R [-0.091, -0.032] | -0.060 / -0.063 |
| 8% to 12% | 782 | -0.182R [-0.259, -0.103] | -0.145 / -0.220 |
| 12% and over | 145 | -0.327R [-0.501, -0.152] | -0.334 / -0.320 |

One trade in seven, and 36% of everything lost. In 2026 it is 38% of the trades,
and 31 of live's first 74, because stops are tighter now. H2 failed as a way to
make the strategy pay, and still does: the rest loses too. As a limit it needs no
edge, only arithmetic that is known before the trade, so the live engine now
refuses a trade whose commission is 8% of its risk or more
(`live_max_commission_pct`). 8% is the figure registered in November; no other
was tried. Those 31 live trades did worse in R (-0.14 each, the other 43 -0.06)
and still made $13 between them, because the large ones among them won: 31
trades settle nothing. The demo still takes every one, so this stays testable.

**The limits, replayed.** `scripts/replay_limits.py` puts all 6,467 trades through
the real `DefaultRiskEngine`, on $585 with $66 already lost, for a year started in
each of 180 months (2011-2025). Each row adds to the one above
(`docs/backtest-output/2026-12-26-live-limits-replay.txt`):

| | Middle year | 95% of years | Years up | Worst day, middle year | Spends the $200 |
|---|---|---|---|---|---|
| the rules until 2026-12-26 | -$335 (-57%) | -$521 to +$132 | 6% | -12.1% | no limit |
| 3% a day checked before the trade, $200 in all | -$134 (-23%) | -$135 to +$57 | 9% | -3.3% | 71% |
| and no trade at 8% commission or more | -$133 (-23%) | -$135 to +$120 | 17% | -3.2% | 63% |
| and the seven pairs at 0.75% (NOT set; the owner's) | -$73 (-12%) | -$134 to +$97 | 17% | -2.6% | 22% |

The limits cut the loss by more than half. They do not turn it into a gain: five
years in six still lose. The -$134 is the $200 budget doing its job: in most years
it is what stops the trading.

**Is the replay right?** Checked against the live record. 73 of live's 74 trades are
in the backtest, same pair and hour, and end +0.008R +/- 0.079 apart; the demo's
148 all are, +0.020R +/- 0.078 apart. From 19 November to 23 December it takes
the same decision as the live engine on 50 of 52 signals. Left out: margin
refusals; and USDCAD, CADJPY and AUDJPY have prices here only from 2025, so
earlier years are without the pair set to the most risk.

**Seven of the demo's 98 signals since go-live never came up on live** (-1.4R
between them). Not a fault: in the five that can still be looked up the live
engine evaluated all 16 pairs, and its server's slightly different prices put
the setup just the other side of a rule (in four of them, an Asian range 1.50 to
1.57 x ATR wide against a limit of 1.5).

## 2026-12-26 - Pre-registered: the noise area, a published day-trading system on stock indices

Written and committed before any return for it was computed, and after the
eight effects below had failed.

**Why one more, and why this one.** The eight failed mostly on cost: a night's
financing, or a commission larger than the effect. So the question became what
this broker lets one trade almost for free, and the answer is a stock index
bought and sold the same day: no commission, no night, a spread of 0.001 to
0.012 of a day's range (the live strategy pays 0.075R a trade). One published
system is built for exactly that and states every rule: Zarattini, Aziz &
Barbon, "Beat the Market: An Effective Intraday Momentum Strategy for S&P500
ETF (SPY)" (Swiss Finance Institute paper 24-97, first version 10 May 2024;
read in the version of September 2025).

**The rules, theirs** (`scripts/noise_area_test.py`; section 3 of the paper):

- The band at each half hour of the session: the average distance from the
  open at that time of day over the last 14 sessions, drawn above the higher
  of today's open and yesterday's close, and below the lower of the two.
- On every half hour from the first: long if price is above the band AND above
  the day's volume-weighted average price, short if below both, otherwise flat.
  Always flat at the close. Filled at the next bar's open.
- **Ours, one addition:** a stop one daily ATR(14) from the entry, because the
  engine and the account's daily cap need one. It also sets the size and the
  unit: 1R = one daily ATR, which does what their volatility scaling does. It
  was chosen once, for fit, and no other value has been tried.
- **Ours, by necessity:** half-hour bars where they used one-minute ones, and
  ticks for volume. The bars go back to mid-2018 (HK50 2015, AUS200 2025).

Main markets: US500, USTEC, US30, DE40, UK100, JP225, HK50, AUS200, each in its
own exchange's hours. Held back: US2000, F40, STOXX50, ES35, IT40, NETH25,
SWI20. Ends 2026-12-24. Costs: the median spread of each hour of the session.

**What I already know, so nobody mistakes this for blind.**

- Their SPY sample ends April 2024: 19.6% a year, Sharpe 1.33. They keep a
  table since: about +18% from May 2024 to August 2025. September 2025 on is
  unknown to me.
- They say the same rules made money on 31 of 33 futures markets from 2007 to
  September 2024, all 12 stock indices among them, at an average Sharpe near
  0.7 for the indices. What costs that table charges is not stated.
- Against it: its cousin R6 (the last half hour follows the day) has been dead
  since 2020 on these same markets, below. A 2026 study of 14 other intraday
  momentum rules on Nasdaq futures found none tradeable (arXiv 2605.04004); this
  rule was not among them.

**First, is it their system?** On US500, August 2018 to April 2024, this code's
months must correlate at least 0.8 with their published ones. If not, the test
is void and nothing below is read.

**Then the test, run once.** By trade, in R, net, counting each calendar month
as one observation:

1. all years, eight markets: above zero with p < 0.05 / 9 - nine ideas were
   tried today, and this pays for all of them;
2. both chronological halves positive;
3. positive with every cost half as high again;
4. positive since the rules were published (13 May 2024 on);
5. since then on its own: p < 0.05.

**What follows.** Failing any of 1-4 ends it: no other band, lookback, stop,
hour or list of markets. Passing 1-4 earns one look at the held-back markets,
which must be above zero with p < 0.05, and positive since publication. Then it
is written as a strategy and starts on the demo. `screens.yaml` says `passed` -
without which nothing here can ever be called READY - only if 5 holds as well:
every effect below looked fine until its paper came out.

**This is the last idea tested today**, whatever it returns. Trying things
until one passes is how a false one gets through.

**Prediction.** Their system: 85%. Tests 1-4: 40%. All five: 25%.

### Result (2026-12-26, run once, 14:28 UTC): passed where it was tested, failed on the markets held back

Outputs: `docs/backtest-output/2026-12-26-noise_area.txt` and
`...-noise_area-held-back.txt`. **It is their system**: 0.94 correlation with
their published months, 69 months, the same sign in 91% of them.

| | Eight main markets | Seven held back |
|---|---|---|
| Trades | 14,382 | 17,064 |
| Before costs | +0.0148R (t +4.8) | +0.0040R (t +1.2) |
| Costs | 0.0043R | 0.0104R |
| **Net [95% CI]** | **+0.0104R [+0.0043, +0.0165]**, p 0.0005 | **-0.0064R [-0.0131, +0.0003]**, p 0.97 |
| Halves | +0.0148 / +0.0061 | -0.0068 / -0.0060 |
| At 1.5x costs | +0.0082R | -0.0116R |
| Since publication | +0.0069R, p 0.11 | -0.0027R |

Tests 1-4 passed, 5 did not, and the held-back markets, which had to be above
zero, all seven lost money. **So it ends here: not written as a strategy, not
started on the demo.** Of my predictions, the first two came in; all five did
not.

**What to keep from it.**

- Cost is not the whole reason. Before any cost the held-back markets made a
  quarter of what the main ones did. The paper says all twelve stock-index
  futures were positive; here, after costs, nine of these fifteen indices were
  not.
- **US500 (+0.021R) and USTEC (+0.027R) look like the system the paper sells,
  and choosing them now would be choosing winners after the race.** US2000
  trades the same hours by the same rules and lost. The only honest data left
  for that question is years that have not happened.
- **The demo could not settle it soon.** The 31 months since publication measure
  it to about +/-0.011R, the size of the effect itself. Telling it from nothing
  would take the demo about three years.
- Where it passed it made 1.6bp a trade on average: 12 cents on a $743
  position, the smallest US500 one this broker sells.

## 2026-12-26 - Pre-registered: eight published effects, each tested once on the years after its paper

Written and committed before any return for it was computed.

**Why this shape.** Every strategy here so far was a chart pattern on H1 bars,
paying a toll of 0.05-0.10R for an edge that turned out to be zero. The owner
has asked, again, for something that can earn, and wants live to keep trading.
So: effects other people found and published, each with a stated reason to
exist, each judged only on years its authors did not have. That is what
separates this from mining - the choosing was done by them, on other data.

**The rules, one version each** (`scripts/anomaly_screen.py`; server time is
New York + 7h):

| | Rule | From | Tested from | Why it might exist |
|---|---|---|---|---|
| R1 | **index panic**: a stock index closes its cash session in the bottom tenth of the day's range - buy that close, sell the next | Pagonidis 2013 | 2013-05-13 (hourly data here begins 2016) | whoever sells into the close pays for immediacy; index products turned day-to-day index returns negatively related (Baltussen, van Bekkum & Da, *JFE* 2019) |
| R2 | **gold in Asia**: buy 18:00, sell 02:00 New York | Copenhagen Business School thesis, 2019 | 2019-01-01 | Chinese and Indian buyers pay up in their own hours |
| R3 | dollars bought into the ECB fix: sell EUR, GBP 02:00-08:00 New York | Krohn, Mueller & Whelan, *JF* 2024 | 2020-01-01 | dealers hedge the dollars customers want at the fix |
| R4 | ...and sold after the London fix: buy EUR, GBP 11:00-16:00 | same | 2020-01-01 | the reversal |
| R5 | ...and after Tokyo's: buy EUR, GBP, JPY until 02:00 | same | 2020-01-01 | the reversal |
| R6 | the last half hour of a stock session follows the day so far | Baltussen, Da, Lammers & Martens, *JFE* 2021 | 2020-06-01 | option dealers hedge in the direction of the move |
| R7 | bitcoin 21:00-23:00 UTC | Quantpedia, 2022 | 2022-02-04 | the hours when no major exchange is open |
| R8 | turn of the month: indices, last trading day and the next three | McConnell & Xu, *FAJ* 2008 | 2006-01-01 (2016 here) | month-end money arriving |

Markets: R1, R6, R8 on US500, USTEC, US30, DE40, UK100, JP225, HK50, AUS200;
R2 XAUUSD; R3-R4 EURUSD, GBPUSD; R5 those and USDJPY; R7 BTCUSD. Every test
ends 2026-12-24.

**Left out, and why.** The 2-3 a.m. "overnight drift" in US index futures: its
own authors report it flat since 2021 (New York Fed, July 2026). Short-side R1:
dead since 2013 (below). Trend following, month-end rebalancing, breakouts and
H1 mean reversion: already tested here. Carry and value: the broker keeps them.

**What I already know, so nobody mistakes this for blind.** Quantpedia re-ran
R1 on 15-16 US-listed ETFs for 2013-2026 (read today): the long side made 5.0%
a year at a Sharpe of 1.1 without costs, invested about a tenth of the time -
roughly 0.2% a trade - and the short side stopped working. Those are the same
years and some of the same markets. A pass here is therefore NOT a second
discovery. It answers a different question: does it survive on this broker's
prices, at hours one can trade, after spread and overnight financing. A sales
blog also claims gold's 2021-2026 rise came mostly in Asian hours (R2).

**Costs.** Median spread from real ticks in the first five minutes of the hour
each rule trades at (12 weekdays to 2026-12-18), $7 a lot on FX and metals, and
today's overnight financing, three nights on the day the broker charges three.
Today's costs on every year: what would it make now.

**Pass criteria, all of them.** (1) Mean net return a trade above zero with p <
0.05, one-sided, AFTER Holm's correction for eight rules, counting each
calendar month as one observation because indices fall together. (2) Positive
in both chronological halves. (3) Still positive if every cost is half as high
again. (4) For the rules that only ever buy (R1, R2, R7, R8): beats simply
holding the same market for as long, p < 0.05 - otherwise it is a bull market
with extra steps.

**If something passes.** It is run once more, unchanged, on markets held back
until then (for R1 fourteen smaller indices, for R2 silver, for R7 ether), and
must be positive there with p < 0.05. R1 must also survive with a stop of
2 x ATR(14, daily) under it, because the engine and the account's 3% daily cap
need one: 95% CI of that version entirely above zero. Then, and only then, it
is written as a strategy and starts on demo. Nothing that fails is adjusted:
no other threshold, hour, holding time or market list.

**Prediction.** R1 passes: 45%. R2: 30%. R7, R8: 10-15% each. R3-R6: 5-10% each.

### Result (2026-12-26, run once, 14:15 UTC): none of the eight passed

Output: `docs/backtest-output/2026-12-26-published_effects.txt`. Basis points
a trade.

| | Trades | Before costs | Costs | Net [95% CI] | t | p, corrected | Halves | Fails on |
|---|---|---|---|---|---|---|---|---|
| R1 index panic | 1,836 | +9.97 | 4.44 | +5.54 [-2.02, +13.10] | +1.45 | 0.45 | +8.1 / +3.0 | significance; no better than holding |
| R2 gold in Asia | 2,060 | +2.81 | 0.44 | +2.37 [+0.16, +4.59] | +2.12 | 0.15 | +0.5 / +4.2 | the correction; no better than holding |
| R3 into the ECB fix | 3,621 | +0.91 | 0.72 | +0.18 [-0.91, +1.28] | +0.33 | 1.00 | +0.6 / -0.2 | everything |
| R4 after the London fix | 3,614 | -0.01 | 0.72 | -0.74 [-1.51, +0.03] | -1.90 | 1.00 | -0.3 / -1.2 | everything |
| R5 after the Tokyo fix | 5,434 | +0.09 | 0.74 | -0.65 [-1.38, +0.08] | -1.76 | 1.00 | -0.1 / -1.2 | everything |
| R6 last half hour | 12,022 | +0.05 | 0.60 | -0.56 [-1.11, 0.00] | -1.98 | 1.00 | +0.4 / -1.5 | everything |
| R7 bitcoin 21-23 UTC | 1,752 | +7.47 | 3.06 | +4.41 [+0.33, +8.50] | +2.14 | 0.15 | +7.6 / +1.3 | the correction only |
| R8 turn of the month | 950 | +18.63 | 16.20 | +2.43 [-27.95, +32.81] | +0.16 | 1.00 | +2.6 / +2.3 | everything but its halves |

**The code could see them.** The same rules on the authors' own years
(`--control`, added afterwards; it can pass nothing), before costs:

| | The authors' years | Since |
|---|---|---|
| R2 | +5.44 (t 4.0) | +2.81 (t 2.5) |
| R3 | +2.20 (t 4.2) | +0.91 (t 1.6) |
| R4 | +1.23 (t 2.9) | -0.01 |
| R5 | +0.94 (t 3.8) | +0.09 |
| R6 | +2.31 (t 1.5) | +0.05 |
| R7 | +18.42 (t 4.6) | +7.47 (t 3.8) |

All six were there, and all six have at least halved since, three of them to
nothing. "Published and real" is not "still paying".

**What to keep from it.**

- **Holding overnight is what an index trade cannot afford here.** The broker
  charges a long index position 2.7bp a night, 10% a year, three nights on a
  Friday. It took nearly half of R1's gross and all of R8's.
- **R7 came nearest**: it fails only on the correction for having tried eight
  things, which is what the correction is for. At the same size it needs about
  two more years; 2026 is -7.0 so far. No other hour, no "summer only" (its
  winter hours pay a night's financing) - that would be fitting the noise.
- **What R1 has left is all in New York**: USTEC +29.9, US500 +14.1, US30 +9.5,
  the other five nothing. Quantpedia's funds all close in New York too, so
  that is a fair question for years that have not happened yet. It is not a
  result.
- The held-back markets were not looked at. Five of the fourteen could not have
  been: CA60, SE30, MidDE50, NOR25 and SA40 stop trading with their exchange or
  soon after, so too few hourly bars survive the data filter.

## 2026-12-26 - Pre-registered: does month-end rebalancing still move US500 since the paper's data ended?

Written before any price or yield for this test has been loaded.

**Why this one.** The owner asked for the best-evidenced opportunity to be
found and tested. Of everything read, this has the strongest combination of
what the log asks for: information that is not a price pattern on the traded
instrument, a named counterparty who must keep trading, and - rare - years of
data the authors never saw.

- Harvey, Mazzoleni & Melone, "The Unintended Consequences of Rebalancing"
  (NBER working paper 33554, 2025; read in the version EDHEC hosts). Pension
  and target-date funds hold fixed weights, so after stocks beat bonds they
  must sell stocks and buy bonds, most of them near month-end. From 1997-09-10
  to 2023-03-17 stocks fell ~17bp against bonds the day after a
  one-standard-deviation overweight, and a strategy trading ahead of the flow
  earned 10.2% a year at 9.2% volatility: Sharpe 1.11, before costs.
- **Their sample ends 2023-03-17.** No published result on later data was
  found, for or against. 2023-03-20 to today is out of sample for everyone.
- Against it: the paper has been public since March 2025 and is widely
  written up, the trade is easy, and two crises supply much of the return
  (Sharpe 0.90 without them). Published anomalies lose about a quarter of
  their size out of sample and more than half after publication (McLean &
  Pontiff, *Journal of Finance* 2016).

**The rules, theirs, fixed now** (Appendix B and Section 4;
`scripts/rebalancing_test.py`):

- A 60/40 portfolio of S&P 500 and 10-year notes whose stock weight drifts
  with the day's returns. **Threshold** signal: the overweight against 60% of
  a portfolio put back to 60/40 the day after it strays more than d, averaged
  over d = 0.0%, 0.1% ... 2.5%. **Calendar** signal: the same for one put back
  only on the last business day of each month.
- Position held over the NEXT day, as a share of capital: the average of
  (a) -Threshold / 1.5% and (b) in the last five business days of a month,
  -sign(Calendar); on the first business day of the next, +sign(Calendar four
  days before), for the reversal; zero otherwise.
- Return: position x (S&P 500 return - 10-year note return).

**The data.** US500 daily closes from this broker (17:00 New York). The
10-year note from the Federal Reserve's daily constant-maturity yield (FRED
DGS10), as the return of a par bond held one day - the authors use the same
source for their own pre-1997 test.

**The replication check, before the test is read.** On the years this data
shares with the paper's sample, the strategy's Sharpe must be at least 0.6. If
it is not, the replication is wrong or this data cannot carry it, and the
out-of-sample number is void rather than a verdict.

**The test: 2023-03-20 to 2026-12-24, run once.** Two versions, both on the
same days:

- **A, the effect:** the paper's strategy, both legs, before costs.
- **B, what could be traded here:** the US500 leg alone (this broker has no
  continuous 10-year note), net of a 0.5-point spread (as measured
  2026-11-17) on every change of position and of this broker's overnight
  financing at today's swap rates.

**Pass criteria.** Mean daily return with a 95% CI entirely above zero -
resampling whole MONTHS, because one month-end is one bet - AND positive in
both chronological halves. A alone passing means a real effect that cannot be
reached from here. Only A and B together make a candidate for the demo lab.
Anything less is a fail, recorded and not adjusted: no other threshold grid,
no "last three days", no "calendar part only", no start year.

**Prediction.** At the published Sharpe, 3.75 years give an expected t of 2.1,
so an undecayed effect passes A only about half the time. With ordinary decay
the Sharpe is 0.5-0.8 and A passes 15-35% of the time. I put A at about 25%
and B at about 10%: financing on an index CFD is what sank
`trend_daily_v1`, and the bond leg is where part of the paper's return is.

**What a pass would and would not mean.** Work, not a trade: the engine cannot
hold a position whose size changes daily, or exit on a date. The demo would
come first, and at twelve month-ends a year it would take years to confirm.

### Result (2026-12-25, run once, 21:19 UTC): VOID by its own check - and nowhere near a pass

Output: `docs/backtest-output/2026-12-26-rebalancing_us500.txt`. A first
attempt at 21:18 stopped while downloading the yields, before anything was
computed.

| | Days | Mean a day | 95% CI (by month) | A year | Sharpe | Halves |
|---|---|---|---|---|---|---|
| replication, 2012-09 to 2023-03, both legs | 2,627 | +1.55bp | [-0.38, +3.80] | +3.9% | **+0.54** | +0.63 / +2.47 |
| **A: the effect, 2023-03-20 on** | 940 | +0.58bp | [-1.18, +2.30] | +1.5% | +0.27 | +1.21 / -0.05 |
| **B: tradeable here, net** | 940 | +0.15bp | [-1.65, +1.90] | +0.4% | +0.08 | -0.02 / +0.33 |

- **The replication check required 0.60 and got 0.54, so the out-of-sample
  figure is void, not a verdict.** That was the rule, and the miss is recorded
  as a miss. What the check was for looks sound: the signals have the paper's
  own fingerprint (yearly SD 0.07 and 0.15 against its 0.08 and 0.16; day-to-day
  correlation of the calendar signal 0.91 against 0.91). The likelier reading
  is that 2012-2023 was simply a leaner stretch than 1997-2023: the paper says
  2008-09 and March 2020 carried much of the return, and this data has only
  the second.
- **Void or not, nothing here is a candidate.** Had the check passed, A and B
  would both have failed on every criterion. The effect since the paper's data
  ended is about a quarter of its published size, and its later half is zero.
- **What it says about trading any of this here:** this broker charges about
  10% a year to hold US500 long, and about 1% to hold it short.

Not adjusted, not re-run. The script stays in `scripts/` as a record.

## 2026-12-26 - The opportunity survey: what else was read, and why none of it was built

The owner asked for the best opportunities to be searched for everywhere. What
the evidence says about the ideas people reach for first - sources read as
abstracts or summaries unless marked (full text):

| Idea | For | Against | Reachable here? |
|---|---|---|---|
| Month-end rebalancing | Harvey, Mazzoleni & Melone 2025 (full text): Sharpe 1.11, 1997-2023 | tested above: Sharpe 0.27 since | no |
| Technical rules in FX | Hsu, Taylor & Wang, *J. Int. Economics* 2016: predictability in 30 currencies over 45 years, robust to data snooping | Kuang, Schroeder & Wang: "illusory" in emerging markets once snooping is counted; Abbey & Doukas 2012: individual traders who use technical analysis do worse; six mechanisms in this log | tested here: no |
| Carry, momentum, value in FX | Bartram, Djuranovik, Garratt & Xu, *JFQA* 2025: profitable in real time | the same paper: risk-adjusted profits fall once the research is published; Hsu et al. on carry: in-sample winners are generally not profitable out of sample | no: needs 30-70 currencies held for months, and the broker keeps most of the carry (2026-11-14) |
| Trend following | SG Trend Index: ~4.9% a year since 2000 at ~13% volatility (Meketa 2025) | worst 12 months in its history to April 2025 (-18.7%); +2.4% in 2025 | not at this size or financing (`trend_daily_v1`, 2026-11-13) |
| Machine learning on FX prices | preprints report single- to double-digit returns after costs | a 2025 Brunel audit found no FX forecasting paper meeting all seven of its standards; costs erase short-horizon gains (*Forecasting* 2025) | tested on this strategy (2026-12-08): break-even at best |
| Trading as an individual | Abbey & Doukas 2015: 428 FX accounts beat their benchmark, 2004-2009 | ASIC: 68% of Australian retail CFD clients lost money in the year to June 2024; Chague et al.: of Brazilian futures day traders, 1.1% earned more than the minimum wage | - |

**What this adds.** Nothing read offers an account of this size, at this
broker, a positive expectation after costs that this log has not already
measured or that its own authors do not report as fading. That is a statement
about reach, not about markets: the surviving effects need dozens of
instruments, futures-grade costs and years of patience. The most valuable
levers found were not signals. They were the size of the bets and the honesty
of the measurement, and both are repaired as of today.

## 2026-12-26 - Every backtest so far skipped the hour a trade was entered in

Written before any re-run. A fault in the measurement, like the clock
(2026-11-03) and the three of 2026-11-13.

**What was wrong.** A signal on bar i is filled at bar i+1's open. The walk
that decides the trade's fate began at bar i+2 (`future = entry_all[i + 2 :]`).
So for its whole first hour a trade could not be stopped out, could not reach
its target, and could not have its stop moved to entry. The 2026-11-13 entry
recorded this as "a trade's first bar after entry is not walked, so a stop
touched inside it is seen one bar late". It is not seen late:

- A stop pierced in the first hour and recovered from is never booked. The
  trade is carried on, sometimes to its target.
- A target touched in the first hour and lost again is never booked either.

**Which way it leans: optimistic.** The stop is 1R away and the target 1.5R,
so the first hour reaches the stop more often than the target, and each missed
stop-out is a full loss turned into something better. Simulated on driftless
one-minute paths with this geometry (`scripts/sim_entry_bar_bias.py`, 120,000
trades a case, no market data):

| The entry hour is... | Old walk reads too good by | Repaired walk vs minute-level truth |
|---|---|---|
| as volatile as any other | +0.010R a trade | 0.000R |
| 1.5x as volatile (a session open) | +0.039R | 0.000R |
| 2x as volatile | +0.068R | -0.002R |

The middle and bottom rows are `london_breakout_v1`: it enters into the first
London hours on a stop sized from the quiet hours before them. Three
independent simulations in the 2026-12-24 audit landed in the same range.

**The fix.** `future = entry_all[i + 1 :]`; the one-position-per-symbol
bookkeeping moved with it; the hold limit is still counted from the bar after
entry, so `gotobi_usdjpy_v1`'s 01:00 UTC mark-out does not move.
`scripts/test_backtest_entry_bar.py` (8/8) drives the real
`run_backtest_for_symbol` on hand-built bars, and five of its checks fail on
the old walk. No existing test could have noticed: all 179 checks in the
backtest's other test files pass on both versions, which is how this survived
three earlier repairs of the same function.

**What it does to this log.**
- Every R printed by `scripts/backtest.py` before today is too good by an
  amount in that range, net and gross alike. That includes the live strategy
  (-0.074R over 3.3 years, -0.039R over 16) and the learned filter, which was
  fitted and scored on the same walk.
- No verdict is expected to change: every test here failed, and the error ran
  in each one's favour.
- What may change is the sentence this log leans on most: "the mean-reversion
  signal is real, and smaller than the toll". Its gross is +0.041R on FX and
  +0.048R on indices - the size of the error. If the repaired gross is about
  zero, the toll was never what stood in the way, and "a cheaper venue" stops
  being a question worth asking.
- The managed-versus-fixed stop comparison (2026-10-12) scored the same trades
  both ways and should stand.
- Demo and live results are real fills and are not affected.

**The re-runs: once each, as repaired measurements, criteria unchanged.**

```
python scripts/backtest.py london_breakout_v1                (3.3 years, as on 2026-11-04)
python scripts/backtest.py london_breakout_v1 --bars 99999   (16 years, as on 2026-12-08)
python scripts/backtest.py range_fade_v1
python scripts/backtest.py range_fade_index_v1
```

**One change to the cost model, made before any of them ran.** Every earlier
run charged all its trades the single spread quoted when it started. These are
made on the Saturday after Christmas, when EURUSD shows 70 points against its
usual 0 to 2, and that number would have swamped the result and thrown out
most trades as "stop inside the spread". `typical_spread` now takes the median
of real ticks over fifteen ordinary weekday hours (08, 10 and 14 UTC), which is
what a trade pays and does not depend on when the run is made. Gross figures
do not depend on it. Commission and financing are as before.

**Prediction, before any of them.**
- `london_breakout_v1`, 16 years: net between -0.11R and -0.06R (recorded
  -0.039R); gross between -0.04R and +0.01R (recorded +0.028R), its CI no
  longer clear of zero.
- `range_fade_v1` on FX: gross between 0.00R and +0.03R (recorded +0.041R);
  net below the recorded -0.042R.
- `range_fade_index_v1`: gross between +0.01R and +0.04R (recorded +0.048R).
- Trade counts within 2% of those recorded: the only change to the trade set
  is that a trade ending inside its entry bar frees the symbol one bar sooner.
- No verdict changes.

A fail on any of these is recorded and not adjusted. If the fade's gross
survives - CI still above zero on both markets - the log's central finding
stands on a cleaner measurement, as it did after the 2026-11-13 repair.

### Result of the re-runs (2026-12-25/26): nothing here predicts price

Outputs: `docs/backtest-output/2026-12-26-*.txt`. Net and gross R a trade, 95% CI:

| | Recorded | Repaired |
|---|---|---|
| `london_breakout_v1`, 3.3 years | 1,302: gross +0.009, net -0.074 | 1,302: gross +0.006 [-0.056, +0.067], **net -0.082 [-0.144, -0.021]** |
| `london_breakout_v1`, 16 years | 6,413: gross +0.028 [+0.000, +0.057], net -0.039 | 6,467: gross -0.008 [-0.035, +0.019], **net -0.082 [-0.109, -0.055]**, halves -0.065 / -0.099 |
| `range_fade_v1` | 5,567: **gross +0.041 [+0.011, +0.071]**, net -0.042 | 6,057: **gross -0.005 [-0.032, +0.024]**, net -0.085 [-0.113, -0.057] |
| `range_fade_index_v1` | 5,655: **gross +0.048 [+0.018, +0.078]**, net -0.025 | 6,197: **gross -0.002 [-0.030, +0.027]**, net -0.077 [-0.105, -0.048] |

- **A second, small fault, found the same day:** a bar that opened beyond the
  stop was booked as if it had filled at the stop. It now fills at that open.
  It cost `london_breakout_v1` 0.001R a trade over 16 years (its row above has
  it); the other rows predate it, and it can only lower them.
- **The error, measured rather than simulated:** the same 6,467 London
  signals, scored both ways, read +0.038R too good on the old walk (standard
  error 0.006). On the last 3.3 years alone it is +0.013R (0.012) - too few
  trades to have shown it.
- **The log's central finding is withdrawn.** "Mean reversion at H1 predicts
  price by about 0.04R a trade" held on two asset classes because both were
  measured with the same broken instrument. A replication on new data checks
  luck, not the ruler. The 2026-11-13 repair re-measured that edge and
  confirmed it, with this fault still inside.
- **So "costs are the whole story" is wrong too**, and with it any case for
  chasing the same signal on a cheaper venue. There is nothing to carry there.
- **What survives:** `gotobi_usdjpy_v1` ends by time and reached its stop 7
  times in 974, so its result barely depends on this: a real effect, gone
  since 2018. The learned filter (2026-12-08) was trained and scored on the
  old walk; its break-even is too good by an unknown part of the same error.
- **Not one clean run each.** The first launch stopped at the clock check: the
  market was shut, and there was no live tick to confirm the broker's offset.
  The proof now also works from the bars (`confirm_clock`: 831 of 835 weeks
  open Monday 00:00 server time, and 56 of the 56 in which US and European
  clocks disagree). Then an independent review found a leftover check that
  dropped a signal arriving on the bar right after an entry, so the two fades
  were run again: on FX, 5,617 trades at gross -0.003 / net -0.084 became the
  6,057 above. The London runs are not affected.

**The predictions, scored.** Right: `london_breakout_v1` over 16 years, net and
gross both inside the range; no verdict changes. Wrong: the fades - I expected
a smaller edge (0.00 to +0.03R on FX, +0.01 to +0.04R on indices), not none;
and trade counts, 9-10% up on the fades rather than within 2%, because a trade
that ends inside its first hour frees the symbol sooner than I allowed for.

**Two corrections to this log's own arithmetic, from the same audit.**
- "3 strategies x 16 symbols = 48 tests ... noise alone is expected to
  manufacture ~2.4 false positives" counts both tails. An interval entirely
  ABOVE zero has a 2.5% chance under no edge: 1.2 expected, and one was found.
  The gold result was still noise - the three checks that killed it stand -
  but "fewer than chance predicts" was not right.
- READY is a fixed-sample 95% test applied at every look. Simulated on the
  demo's own trade shape (bootstrap of its 148 R-multiples, re-centred), a
  strategy with no edge is called READY at some point in its first 400 trades
  about 10% of the time, not 2.5%; at a true -0.046R, about 3%. Since today
  READY also needs a passed backtest screen (`config/screens.yaml`), which
  closes the practical hole. The sequential rule itself is unchanged.

**What the audit found about the live account** (no strategy, threshold or
parameter changed):

| `london_breakout_v1` | Trades | Net | 95% CI | Net P&L |
|---|---|---|---|---|
| live, all | 74 | -0.095R | [-0.359, +0.181] | -$66.00 |
| live, to 2026-11-19 (0.75% a trade) | 38 | -0.086R | [-0.446, +0.297] | -$3.46 |
| live, from 2026-11-19 (per-pair 5-7%) | 36 | -0.104R | [-0.481, +0.286] | -$62.54 |
| demo | 148 | +0.034R | [-0.164, +0.240] | |

- **The strategy did not change in December; the stake did.** In R the two
  periods are the same. The same 36 trades at a flat 0.75% lose about $22.
  The 12 trades on boosted pairs moved 79% of all dollars in the period and
  made -$51.31.
- **The seven boosted pairs were chosen on 2-5 trades each.** At -0.046R a
  trade, about 6.5 of 14 pairs show a positive sum on samples that small by
  chance; the standard error of a pair's mean on three trades is 0.7R.
- **Execution is still not the problem.** Entry slippage: median +0.006R. 73
  of 74 live trades have a demo twin, and live minus demo is +0.011R a trade.
- One year simulated from the live record (day blocks kept together, pair
  identity uninformative, true edge -0.046R): at the per-pair sizing the
  median outcome is -45% with an 85% chance of a 50% drawdown on the way; at a
  flat 0.75%, -9% and about 0%.

What this does NOT license, by the standing rule: a different set of pairs,
"the pairs that worked since", or any other selection by result.

## 2026-12-08 - Pre-registered: a filter that learns from `london_breakout_v1`'s own trades

Written before the test has been run.

**Why this one.** The owner asked whether the app learns from its wins and
losses, and how it could. Today it grades and stops there:
- The evaluator reads every closed trade and calls the strategy `not_ready`.
  On live, `live_override` stands in for that verdict.
- The Claude reviewer sees every live signal and blocks none. Its record so
  far is the reverse of skill:

  | Account | Approved | Rejected |
  |---|---|---|
  | live | −0.50R over 19 | +0.17R over 25 |
  | demo | −0.23R over 42 | −0.06R over 65 |

Changing the rules after each loss is fitting noise. The honest version is
meta-labelling: a model learns from trades that have closed and judges each
later trade when it fires, refitted as trades accumulate. This tests whether
that works for `london_breakout_v1`, on all the history the broker serves.

**What it learns from.** `london_breakout_v1` with its rules untouched,
replayed by `scripts/backtest.py`'s own `run_backtest_for_symbol`: next-bar
fills, a live spread snapshot plus $7/lot, and managed stops.
- Each of the 16 symbols it trades gets up to 99,999 H1 bars, starting where
  its real hourly history starts.
- Only 2023-07 to 2026-11 has been looked at before: −0.074R over 1,302
  trades, plus the hour and commission slices (2026-11-04).
- Earlier years have never been run for this strategy.

**The nine facts.** Each is known when the breakout bar closes
(`scripts/learned_filter.py`):

| Fact | What | Why it might matter |
|---|---|---|
| `range_atr` | Asian range / ATR(14) | how tightly coiled: the premise |
| `break_atr` | how far the bar closed past the range / ATR | a decisive break vs a poke |
| `bar_atr` | the breakout bar's high-low / ATR | momentum, or a move already spent |
| `trend_atr` | the 120-hour move in the trade's direction / ATR | with or against the week |
| `vol_ratio` | ATR(14) / mean true range of the 300-bar window | volatility rising or falling |
| `hour` | hours after 07:00 UTC (0-3) | later breaks fail more (H1; failed alone) |
| `monday`, `friday` | 1 on those days | weekend flows |
| `cost_r` | spread + commission / the signal's own risk | the toll (H2; failed alone) |

The symbol is not a fact. Picking pairs by their past is what the per-pair
live risk did on 2-5 trades each, and that is not learning.

**The model, fixed now.**
- Ridge regression of net R on the nine facts.
- Facts standardised with the training sample's mean and spread.
- Penalty: 5% of the training sample size. Nothing is tuned.
- A trade is kept only if its predicted net R is above zero.

**The test: walk-forward, run once.**
- For each calendar year, fit on trades entered at least 14 days before
  1 January, so none is still open when the year starts.
- Predict every trade of that year.
- The first year tested is the first with 1,000 earlier trades. Every later
  year is tested too.
- No model is ever fitted on the year it judges. This is how a live filter
  would learn: refitted as history grows, never shown the future.

**Pass criteria.** The kept out-of-sample trades must meet all three:
- at least 100 trades;
- net expectancy with a 95% CI entirely above zero;
- positive in both chronological halves.

That is the same bar, and the same function (`subset_stats`), as every filter
here. Anything less is a fail, recorded and not adjusted. There will be no
other model, fact, penalty, threshold, symbol set or start year, and no
"kept trades on the cheap pairs".

**Mechanics tested first.** `scripts/test_learned_filter.py`, 28/28, no
market data:
- The facts, computed through the real strategy, long and short.
- The join and no look-ahead, through the real backtest loop: a different
  future changes the result, not the facts.
- Ridge equals least squares at zero penalty, and shrinks by exactly 1/1.05
  on orthogonal facts.
- Each year is fitted only on trades from 14+ days before it.
- The verdict is computed through `subset_stats`.

**Prediction.**
- About 397 trades a year if every symbol reaches back as far as USDJPY
  (2010-10): ~6,000 in all, ~5,000 out of sample.
- Unfiltered: near −0.07R.
- A pass needs the kept trades at about +0.07R or better. With ~1,000 kept
  and ~1.1R of spread per trade, the CI is about ±0.07R wide. That means
  lifting the gross by ~0.15R on a strategy whose gross is a coin flip.
- `cost_r` alone guarantees a little lift, since net is gross minus cost (as
  H2 showed). The two hand-made filters and the AI reviewer found nothing
  more.

**I expect FAIL: kept trades between −0.06R and +0.02R, with a CI that
includes zero.** I put a pass at about 1 in 10.

**What a pass would and would not mean.**
- A pass makes `london_breakout_learned_v1` a candidate for the demo lab: the
  same strategy, with the model refitted on all history to date deciding
  which signals to take, and refitted on a fixed schedule. The demo would
  then have to confirm it. It would not go live.
- A fail says the facts available when a London breakout fires carry
  nothing usable about how it ends. No amount of retraining on its wins and
  losses could teach it to avoid the losses. For this strategy, the app's
  learning would remain the verdict it already gives.

### Result (2026-12-08, run once, 12:44-12:51 UTC): FAIL - it learned something, not enough

Output: `docs/backtest-output/2026-12-08-learned_filter.txt`.

**A repaired run, not a second look.**
- The first attempt (12:32 UTC) stopped while reading NZDUSD: the local
  terminal was still downloading history, and USDCAD read differently
  minutes apart. Nothing but bar counts had printed.
- A check that each symbol's history has stopped changing was added
  (`settled_history`; tests now 34/34), and the run was made once.
- On this demo server USDCAD, AUDJPY and CADJPY begin on 2025-01-02 on every
  timeframe, daily included. As pre-registered ("from where its real hourly
  history starts"), they join from 2025.
- Gold joins from 2016; before that it has daily bars only.
- 6,413 trades from 2010-11. The first year with 1,000 earlier trades is 2015.

| Out of sample, 2015-2026 | Trades | Net | 95% CI | Halves |
|---|---|---|---|---|
| every trade (reference) | 5,308 | -0.046R | [-0.077, -0.016] | -0.043 / -0.049 |
| **kept by the learned filter** | **1,708 (32%)** | **+0.014R** | **[-0.041, +0.069]** | +0.016 / +0.012 |
| kept, gross (descriptive) | 1,708 | +0.067R | [+0.013, +0.122] | |

**The CI includes zero: fail.** Not adjusted, not re-run.

**What it shows.**
- **The filter learned something real.** Out of sample it lifted the strategy
  ~0.06R a trade, in both halves. Its picks beat the ~3,600 trades it skipped
  (about -0.075R) by ~0.09R, roughly 2.6 standard errors (descriptive, post
  hoc).
- **Not enough.** The best third breaks even after costs. The bar is a profit
  that clears its own noise, and costs average 0.068R a trade: the picks'
  gross, +0.067R, pays the toll once and no more.
- **What it leaned on** (model fitted on all trades, net R per standard
  deviation):
  - Fridays: -0.038R
  - cost: -0.037R
  - rising volatility: +0.033R
  - a bigger breakout bar: +0.030R
  - closing far past the range: -0.028R
  - hour, trend, Mondays and how tight the Asian range was: about zero. The
    strategy's own premise, the tight coil, carries nothing.
- **Sixteen years, unfiltered:** net -0.039R [-0.067, -0.010], gross +0.028R
  [+0.000, +0.057]. The idea predicts price, barely, and the toll is 2.4x
  what it predicts. Of the years tested, 2022 and 2023 were the worst
  (-0.101R, -0.125R).
- **Against the prediction:**
  - Trades: 6,413 in all (~6,000 predicted) and 5,308 out of sample (~5,000).
  - Unfiltered out of sample: -0.046R (I said near -0.07R).
  - Kept: +0.014R with a CI that includes zero (I said -0.06R to +0.02R) - the
    top of the range.

**What it means.** For `london_breakout_v1`, learning from its own wins and
losses can make it lose less, not win. No `london_breakout_learned_v1` goes
to the demo lab. The kept trades of 2025 and 2026 - +0.154R over 82 and
+0.256R over 52 - are exactly the recent slice this log does not chase: the
per-pair live risk was set on a slice like that.

## 2026-11-19 - Pre-registered: `gotobi_usdjpy_v1`, Japanese importers' dollar buying

Written before the backtest that tests it has been run.

**Why this one.** The owner asked for the search to continue, for strategies
to try on demo. This is information the log has not used: **the calendar of
a known group of buyers**. Japanese importers settle payments on dates
divisible by five ("gotobi") and buy their dollars at the 09:55 Tokyo fix,
so dollar demand that morning is predictable from the date alone.

- Ito & Yamada (*Journal of International Economics* 109, 2017; data to
  ~2015): order flow before the Tokyo fix leans predictably toward buying
  dollars, and the fix is biased toward dollar strength. They put it down
  to institutional features and corporate hedging needs - a structure, not
  a pattern.
- Bessho, Sugimoto & Suzuki (arXiv 2301.13204, 2023; one-minute EBS data,
  2018-2020): USD/JPY rises from about 03:00 Tokyo to the fix on gotobi
  days, Tuesday to Friday. Long 03:00 to 09:55 with no filter: 185 trades,
  profit factor 1.46, 60% winners, net of spread. The same window on other
  days loses. Their filtered version (a moving-average cross) is fitted to
  its own sample and is not used here.
- Against it: a preprint, three in-sample years, no persistence test, and no
  re-test since 2020 was found. If the custom fades, so does the effect.

It clears the two limits the 2026-11-14 entry set. ~61 independent mornings
a year for 16 years. Financing is one night, and is excluded from the verdict
anyway (below). Cost: a stop of one daily ATR puts the round trip at
~0.014R. Measured today: spread 1 point, $7/lot, by year 0.008-0.022R.

**The rules, fixed now** (`engine/plugins/strategies/gotobi_usdjpy_v1.py`,
asserted in `scripts/test_gotobi_usdjpy.py`, 19/19, through the real backtest
path):

- A Tokyo date is gotobi if divisible by five; a gotobi Saturday or Sunday
  moves to the Friday before. Mondays are left out, as in the paper.
  Japanese public holidays are not modelled.
- Long USD/JPY at the close of the H1 bar ending 18:00 UTC (03:00 Tokyo;
  Japan has no daylight saving). The backtest fills at the next bar's open.
- Exit by time: marked out at the close of the 00:00-01:00 UTC bar, i.e.
  10:00 Tokyo, the fix plus five minutes. Hourly bars cannot end at 09:55.
- Stop one ATR(14) on daily bars below entry, as a disaster stop; no target.
  The engine's stop management applies, as in every test here.

**The test.** `scripts/backtest.py gotobi_usdjpy_v1`, run once: 99,999 H1
bars (real hourly history from 2010-10-13), 977 gotobi mornings in the span
(counted from the calendar, before any price was read). Spread is a live
snapshot; commission is $7/lot. Financing at today's swap (long +8.276
points a night) is charged by the model. But USD/JPY's rate gap was near
zero for most of 2010-2021, so a credit at today's rate would flatter it.
**The verdict excludes financing**: `scripts/backtest.py` now prints `net
w/o financing` with its own CI for exactly this.

**Pass criteria.** Net expectancy without financing, with a 95% CI entirely
above zero, AND positive in both chronological halves (split near
2018-11). The second half holds the paper's 2018-2020 years and everything
since it was published. Anything less is a fail, recorded and not adjusted
- no other entry hour, exit hour, stop, day rule, pair, or "Fridays only".

**Prediction.** 940-980 trades. Cost 0.010-0.018R at the median. Spread
between trades: a 7-hour move is ~0.3 of a daily ATR, so the 95% CI is
about +/-0.02R wide. Drift: USD/JPY went 88 to 159 over the span, about
+0.002R per 7-hour hold - negligible. Gross +0.02R to +0.04R if the effect
holds across 16 years at the paper's size (about 2-3 pips on a ~100-pip R);
~0 if it was a 2018-2020 feature or is lost at hourly resolution. Net without
financing: -0.015R to +0.03R. **A pass needs a gross of roughly +0.035R or
more: about a coin flip if the effect is as published and stable, a fail if
not.**

**What a pass would and would not mean.** Not a demo strategy yet. Three
things first:

1. The engine has no timed exit. It would hold this trade until its stop.
   One would have to be built and tested, and it touches live execution code.
2. A control: the same window on non-gotobi Tuesday-Friday mornings, run
   once. Gotobi must beat it, or what was measured is the hour, not the
   calendar.
3. The arithmetic of READY. At ~+0.03R and ~0.3R spread, a CI above zero
   needs ~400 trades: ~6.5 years at 61 a year. The demo lab could watch it,
   but could not certify it soon.

### Result (2026-11-19, run once, 07:51-07:52 UTC): FAIL - real, and gone since 2018

Output: `docs/backtest-output/2026-11-19-gotobi_usdjpy_v1.txt`.

| Net w/o financing (the verdict) | Trades | Gross | Gross CI | Net | Net CI |
|---|---|---|---|---|---|
| **all, 2010-11 to 2026-11** | **974** | **+0.039R** | **[+0.021, +0.057]** | **+0.025R** | **[+0.008, +0.043]** |
| first half (to 2018-11) | 487 | +0.069R | [+0.044, +0.095] | +0.054R | [+0.029, +0.081] |
| second half (from 2018-11) | 487 | +0.009R | [-0.014, +0.031] | **-0.004R** | [-0.027, +0.018] |

With the modelled financing, net is +0.035R overall, +0.065R and +0.005R by
half. Seven of 974 trades reached the stop; the rest ended by time.

**The net CI is entirely above zero - the first full sample in this log
where that is true - and the second half is negative: fail.** The stability
criterion exists for exactly this shape. Not adjusted, not re-run.

Against the prediction: 974 trades (940-980), cost 0.013R at the median
(0.010-0.018), CI +/-0.018R wide (+/-0.02). The gross, +0.039R, sits at the
top of the "effect holds" branch overall. But it is not stable: +0.069R for
eight years, then +0.009R for eight.

**What it adds.** A real effect, measured: a calendar of known buyers moved
USD/JPY by ~0.07R a morning from 2010 to 2018, more than clearing costs - the
first edge in this log not made of price patterns. The second half spans
the paper's own 2018-2020 sample and everything since its publication, and
holds nothing an hourly bar can reach. Two readings fit, and this test
cannot choose between them:

- The custom faded, or was arbitraged once known.
- The rise now ends nearer 09:55, and the 09:55-10:00 drop (sharp on gotobi
  days, per the paper) eats it.

Testing an earlier exit, Fridays, or the post-fix short would be the
variant search this log forbids. It would be run on the same 16 years that
already produced this answer.

`gotobi_usdjpy_v1` is not promoted. It stays registered for
`scripts/backtest.py`; it is not in `config/plugins.yaml`, and no timed exit
is built for it.

## 2026-11-19 - Pre-registered: `range_fade_gold_v1`, the one real signal on gold

Written before the backtest that tests it has been run.

**Why this one.** The owner asked for a strategy built for gold, since
`london_breakout_v1` never trades it (gold's Asian range is never under 1.5
ATR). Four candidates were weighed; three died before any code:

- **Gold trend-following.** Already run twice on this gold history:
  `donchian_breakout_v1` (+0.089R, the noise finding below) and
  `trend_daily_v1` (+0.418R over 59, a part of a failed test). A third run on
  the same bars re-tosses the same coin.
- **Gold's time-of-day pattern** (up in Asian hours, down for the rest of the
  day). The one direct study found is a master's thesis (Copenhagen Business
  School): an effect before costs only, tied by its authors to the London Fix
  before its 2015 reform - and the data here starts in 2016. It also needs an
  exit at a set hour, which the engine does not have, so it could not be
  traded as tested.
- **Continuation after the 8:30 ET US data hour.** News surprises were
  rejected 2026-11-14 (no forecast history; the widest-spread minutes). The
  intraday-momentum work on gold futures is mixed - in China the predictive
  half-hour moved when the session hours changed - and hourly bars cannot
  isolate the minutes it lives in.

**The fourth is built:** `range_fade_v1`, unchanged, on XAUUSD alone. This
log's one replicated signal - +0.041R gross on FX, +0.048R on six stock
indices - lost both times to a ~0.07R toll. Gold is where the toll here is
smallest, and it shrinks as gold rises: spread and commission are fixed in
dollars while the hourly range grew with the price. Measured today with
`scripts/backtest.py`'s own cost model (today's 8-point spread, $7/lot) at
each year's median H1 ATR(14), before any run:

| Year | Price | H1 ATR | Cost of a 1-ATR stop |
|---|---|---|---|
| 2016-2019 | ~1,260-1,400 | 2.3-3.4 | 0.044-0.066R |
| 2020-2024 | ~1,780-2,380 | 4.0-5.8 | 0.026-0.037R |
| 2025 | ~3,350 | 9.8 | 0.015R |
| 2026 | ~4,430 | 19.1 | 0.008R |

**What has already seen this data - said before the run, not after.**
XAUUSD is in `range_fade_v1`'s 16-symbol universe, so its last ~3.2 years
(signals from 2023-08-23) were inside the 2026-11-14 run. That run's XAUUSD
line is in `docs/backtest-output/2026-11-14-range_fade_v1-corrected.txt`; it
was not read for this registration, and this log's only note on it is that
USDCHF was the run's one significant symbol. Gold was not picked for a
result: the owner asked for gold, and the reason is the cost table above.
The demo lab also traded `range_fade_v1` on gold until its retirement
(2026-09-16, CI entirely below zero over 271 trades, all symbols); those gold
trades were not looked at either.

**The rules, fixed now.** `evaluate()` is `range_fade_v1`'s own function
object (asserted in `scripts/test_range_fade_gold.py`, 14/14): fade an H1
close 1.5 ATR(14) beyond EMA(20) when H4 ADX(14) < 20, stop 1 ATR, target 1.5
ATR, 07-20 UTC only, the engine's stop management.

**The test.** `scripts/backtest.py range_fade_gold_v1`, run once: 99,999 H1
bars requested. The terminal serves 69,028 from 1998, daily-only before
2016-01-03, so the test runs 2016-01 to now. Net of a live spread snapshot,
$7/lot commission, and financing at today's swap: long -51.52 points
(-$0.52/oz a night), short +35.00 (+$0.35). Applied to every year, that
overstates what a long paid in 2016-2019, when the price was a third of
today's, and over-credits shorts. Across both sides it roughly cancels, so
the long/short split is not readable here and is not judged.

**Pass criteria** - the same as the last two tests. Over every trade: net
expectancy with a 95% CI entirely above zero AND positive in both
chronological halves. The first half falls entirely before 2023-08-23, so
the years no run has touched must be positive on their own. Anything less is
a fail, recorded and not adjusted - no other band, stop, session, ADX
ceiling or start year. A pass in a part ("2024-2026", "shorts only") is NOT
a pass.

**Prediction.** 800-1,500 trades (`range_fade_v1` fired ~105 a market a year
on FX and indices). Cost at the median 0.025-0.045R: the 2016-2019 years
cost what FX costs, the last two cost almost nothing. Financing -0.02R to
0.00R a trade. Gross +0.02R to +0.05R if the signal is general (it has held
on two asset classes), about zero if not. Whole test: net between -0.05R and
+0.03R.

**The power, stated in advance.** At ~1,150 trades and ~1.1R of spread
between trades, the 95% CI is about +/-0.065R wide. A pass needs a net of
roughly +0.065R or more - beyond anything this signal has shown on any
market. **The expected result is a fail even if the signal is real on
gold.** The test is still worth its few minutes: it says whether the signal
replicates on a third asset class, and whether gold holds anything much
larger than expected.

**What a pass would and would not mean.** A candidate for the demo lab, on
XAUUSD only, never for live directly. Two limits stand even then. READY
needs a CI above zero over 100+ trades. At +0.065R that takes ~1,300 trades,
and gold alone yields ~105 a year: one market cannot certify an edge this
size in any useful time. Live cannot size it either: one 0.01 lot with a
1-ATR stop risks ~$17-19 today, above 5% of the ~$223 live equity, until
that equity is roughly $350-400.

### Result (2026-11-19, run once, 06:23-06:25 UTC): FAIL - and the signal did not replicate on gold

Output: `docs/backtest-output/2026-11-19-range_fade_gold_v1.txt`.

| | Trades | Gross | Gross CI | Net | Net CI |
|---|---|---|---|---|---|
| **XAUUSD, 2016-01 to 2026-11** | **1,184** | **+0.010R** | **[-0.055, +0.076]** | **-0.022R** | **[-0.088, +0.043]** |
| first half (no run had touched it) | 592 | -0.031R | [-0.121, +0.063] | -0.070R | [-0.160, +0.022] |
| second half | 592 | +0.052R | [-0.042, +0.144] | +0.025R | [-0.069, +0.118] |

The net CI includes zero and the first half is negative: **fail** on both
criteria. Not adjusted, not re-run.

Against the prediction: 1,184 trades (800-1,500), cost 0.030R at the median
(0.025-0.045), financing 0.000R (-0.02 to 0.00), net -0.022R (-0.05 to
+0.03), CI +/-0.065R wide (as stated). The gross, +0.010R, fell in the
"about zero" branch, not the "general effect" one (+0.02 to +0.05).

**What it adds.** The cheaper toll was real - 0.030R at the median, under
half of FX's - and the signal was not there to collect it. In the years no
run had touched, the gross is -0.031R. The second half's +0.052R gross is a
part, includes the ~3 years already seen, and its CI spans zero. Reading it
as "gold works since 2021" is the search this log forbids. So the one real
signal holds on FX and indices and not, on this evidence, on gold.

**What this means for gold.** No gold strategy goes to the demo lab. Gold's
low cost in 2025-2026 stays true. But any test confined to those years is a
part, and a forward demo test of a ~+0.05R signal would need ~1,300 trades -
twelve years of gold alone - to reach a verdict. `range_fade_gold_v1` stays
registered for `scripts/backtest.py` and is not in `config/plugins.yaml`.

## 2026-11-17 - Pre-registered: `range_fade_index_v1`, the one real signal on cheaper markets

Written before the backtest that tests it has been run on any symbol.

**Why this one.** The owner asked for more strategies to test, so that one that
works can go live. Three candidates were checked against the literature first;
two died there, before any code:

- **Market intraday momentum** (Gao, Han, Li & Zhou, *JFE* 2018: the first
  half-hour of the US session predicts the last). Out-of-sample work is mixed -
  one global study finds the predictability gone out of sample, another finds
  the US sign reversed - and a 2026 retest on 1,085 SPX sessions of the
  0DTE-options era finds it flat in every year since 2022. That retest is a
  blog post, not peer-reviewed, but nothing here argues the other way, and
  this broker's hourly bars could not isolate a half-hour anyway.
- **The dollar's pattern around the FX fixes** (Krohn, Mueller & Whelan, *JF*
  2024: it strengthens into each fix and weakens after). The authors' own
  finding is that clients cannot arbitrage it - returns after transaction
  costs are significantly negative; only dealers, who earn the spread, profit.
  At ~2 bp a day against ~1 bp of cost per FX round trip here, they are right.

**The third is built:** `range_fade_v1`, unchanged, on stock indices. It is the
only signal this log has measured to predict price before costs - +0.041R a
trade gross, CI [+0.011, +0.071], 5,567 FX trades (2026-11-14) - and it loses
only because FX costs ~0.07R a trade, most of it the $7/lot commission. Stock
index CFDs here carry no commission. This is the kind of variant the standing
rule permits: the same mechanism aimed at data it has never seen, with a
prediction, like `donchian_trending_v1`. It is one test, so no
multiple-comparison correction is needed; testing several ideas and keeping the
best would need one.

**The rules, fixed now.** `evaluate()` is `range_fade_v1`'s own function
object (asserted in `scripts/test_range_fade_index.py`, 14/14): fade an H1 close
1.5 ATR(14) beyond EMA(20) when H4 ADX(14) < 20, stop 1 ATR, target 1.5 ATR, 07-20
UTC only, the engine's stop management (to entry at +1R, trailing 1R past +2R).

**The six markets, by a rule already on record:** one stock index per region,
the list `trend_daily_v1` fixed on 2026-11-13 - US500, DE40, UK100, JP225,
AUS200, HK50. Not chosen for this test. The Asian three trade their futures'
night session inside 07-20 UTC; that is kept, not filtered.

**The test.** `scripts/backtest.py range_fade_index_v1`, run once: 99,999 H1 bars
a symbol (the terminal's cap; probed today: real hourly history from 2016 for
five, from 2025-01-02 for AUS200, the known gap on this server), each market
starting at its first year of real intraday bars. Net of spread (a live
snapshot at run time: US500 0.5, DE40 0.5, UK100 0.9, JP225 4.0, AUS200 1.2,
HK50 5.0 points when probed), no commission, and overnight financing at today's
swap rates.

**Pass criteria** - the same as `trend_daily_v1`'s. Over every trade together:
net expectancy with a 95% CI entirely above zero AND positive in both
chronological halves. Anything less is a fail, recorded and not adjusted - no
other band, stop, session, ADX ceiling or market list. Per-market lines are
printed to be read; a pass in a part ("US500 only") is NOT a pass.

**Prediction.** 3,000-6,000 trades. Cost at the median 0.02-0.05R, higher in the
early years, when index levels were lower and today's spread was a larger share
of the stop. Financing -0.01R to -0.03R a trade: most fades resolve within the
day, and indices charge both sides. Gross: if the signal is a general effect,
+0.02R to +0.05R; if it was FX-specific or luck, about zero. Whole test: net
between -0.05R and +0.03R. More likely a fail than a pass - the honest reading
of a +0.04R signal against a cost that is lower here, not gone.

**What a pass would and would not mean.** A candidate for the demo lab, never
for live directly. The demo would need ~100 trades - two to three months at
this rate - and two things first: the news blackout has no currency mapping for
indices (`ALL_CURRENCIES`), and the AI reviewer has never seen an index trade.

### Result (2026-11-17, run once, 15:55-16:03 UTC): FAIL - and the signal replicated

Output: `docs/backtest-output/2026-11-17-range_fade_index_v1.txt`.

| | Trades | Gross | Gross CI | Net | Net CI |
|---|---|---|---|---|---|
| **all six** | **5,655** | **+0.048R** | **[+0.018, +0.078]** | **-0.025R** | **[-0.055, +0.006]** |
| first half | 2,827 | +0.065R | [+0.023, +0.107] | -0.022R | [-0.065, +0.020] |
| second half | 2,828 | +0.031R | [-0.011, +0.073] | -0.027R | [-0.069, +0.015] |

The net CI includes zero and both halves are negative: **fail** on both
criteria. Not adjusted, not re-run.

Every number landed inside its prediction: 5,655 trades (3,000-6,000), spread
0.042R at the median (0.02-0.05), financing -0.027R (-0.01 to -0.03), gross
+0.048R (the "general effect" branch, +0.02 to +0.05), net -0.025R (-0.05 to
+0.03).

**What it adds, and it is the most solid finding in this log:** the
mean-reversion signal predicted price on six markets it had never seen, by
almost exactly the amount it did on FX (+0.048R vs +0.041R), across ~10 years.
It is real, and it is not an FX artefact. And again it is smaller than the toll:
no commission here, but spread (0.042R) plus financing (0.027R) come to the same
~0.07R FX charged. **Removing financing does not rescue it:** -0.025R + 0.027R
= +0.002R, which is zero. So "close before the rollover" is not worth a test.
Neither is a market subset: AUS200 is positive net (+0.154R, CI [+0.002,
+0.304]) over 219 trades and two years - one of six, a part, the gold pattern
again - and UK100's gross is significant while its net is not.

`range_fade_index_v1` is not promoted to the lab. It stays registered for
`scripts/backtest.py` and is not in `config/plugins.yaml`.

**What this means for the next search.** Two asset classes now say the same
thing: this broker's round-trip toll (spread + commission + financing) is
~0.07R on a 1-ATR H1 stop, and the best signal found here is worth ~0.045R. The
gap, ~0.025R, does not close by moving the same signal to another market at
this broker.

## 2026-11-13 - Pre-registered: `trend_daily_v1`, slow trend-following, tested once

Written before the backtest that tests it has been run on any symbol.

**Why this one.** It is the "slow momentum" this log has listed as untested
since the start, requested by the owner. It is a new claim, not a variant: every
strategy so far carried ~0.08R of cost because its stop was 10-20 pips, and its
signal was worth about zero before that cost. Here the stop is two DAILY ATRs -
100+ pips - so the same spread and commission come to about 0.01R. Cost cannot
be what decides this test. What is left is the question: does a price that
closes out of a multi-month range keep going?

**The rules, fixed now.** All from the published Turtle "System 2" (1983), none
fitted here.

| | |
|---|---|
| Signal | a closed daily bar closes above the high (long) or below the low (short) of the 55 daily bars before it |
| Stop | 2 x ATR(20, daily) from that close |
| Target | none |
| Exit | the engine's own stop management, unchanged: to entry at +1R, then trailing 1R behind price past +2R |
| When | once per closed day, at the close of the first H4 bar of the new day (04:00 broker time) - not at the daily close, which is the rollover minute the risk engine refuses |
| Positions | one per symbol; a new breakout while one is open is ignored |

**The 28 markets, chosen by rule before any result:** the lab's standing 16
(15 FX pairs and gold), plus every continuous, non-expiring market the broker
lists that is not an echo of one already in: silver, platinum, palladium; WTI
crude and natural gas (Brent is WTI's echo); bitcoin (other coins are its echo
at this horizon); and one stock index per region - US500, DE40, UK100, JP225,
AUS200, HK50. Dated futures (bonds, softs) are out: no continuous history.

**The test.** `scripts/backtest.py trend_daily_v1`, run once: 20,000 H4 bars a
symbol (~12.8 years where the broker has them), stops managed as the engine
manages them, net of spread, commission AND overnight financing.

**Pass criteria.** Over every trade together: net expectancy with a 95% CI
entirely above zero AND positive in both chronological halves. Anything less is
a fail, recorded and not adjusted - no other channel length, stop multiple,
exit or market list. Asset-class and long/short breakdowns are printed to be
read; a pass in a part ("indices only", "longs only") is NOT a pass.

**Prediction.** 1,500-2,500 trades. Spread and commission under 0.02R a trade
at the median; financing a further -0.02R to -0.08R a trade, heaviest on long
indices, gold and bitcoin. About half the trades full losses, a fifth scratched
at entry, the return in a minority of long runs. FX about zero. Indices, gold
and bitcoin positive long and negative short - 2014-2026 was a rising market in
all three, which is drift, not timing, and the long/short split is there to
show it. Whole test: between -0.05R and +0.15R net, more likely a fail than a
pass. If it passes on longs in rising markets alone, that is recorded as what
it is.

**What a pass would and would not mean.** A candidate for the demo lab, never
for live directly. Even then three things stand in the way, known now: the
lab's cap of 4 concurrent trades would cut a 28-market trend-follower short;
the AI reviewer's prompt assumes a target; and a two-daily-ATR stop costs
$10-$120 at the broker's minimum lot, so at 0.75% risk the live account (~$223)
could not size a single one of these trades.

**Three faults in the backtest itself, found while preparing this, fixed before
the run.** None is specific to this strategy; all change what re-runs of older
strategies would print.

1. **A look-ahead in every two-timeframe backtest.** Bars are stamped with their
   open time, and the slower timeframe was sliced as "every bar opened by now" -
   which includes the one still forming. An H4 bar opened at 08:00 was handed to
   an evaluation made at 10:00 carrying its high, low and close up to 12:00.
   The engine reads closed bars only and never sees this. It reached
   `ema_trend_v1`, `range_fade_v1` (H1 + an H4 regime filter, up to 3 hours
   ahead) and `range_fade_h4_v1` (H4 + D1, up to 20 hours). Their verdicts
   stand a fortiori - all lost even with the peek - but **`range_fade_v1`'s
   "real gross edge" (+0.044R, the finding this log calls the one that matters)
   was measured through a filter that could see the next few hours**, and a
   fade's worst trades are exactly the ones a peek at the coming range would
   remove. The demo, which cannot peek, returned -0.080R gross over 272. That
   made the edge suspect; **re-measured below, it stands.**
2. **No position was ever open.** Every strategy declines a symbol it already
   holds; the backtest showed it an empty book on every bar, so a signal that
   repeated during an open trade was counted again. Now one position per
   symbol, as traded.
3. **Commission was charged on markets that have none.** 2,060 of the demo
   account's own deals: $3.50 a lot a side on FX and metals; **zero on indices,
   energies and crypto** (XNGUSD, BTCUSD, IT40, MidDE50: $0.00 over 178 deals).
   The model charged $7 a lot on everything - on a small-contract index that is
   most of the risk. It explains the 4-43x gap between modelled and realised
   cost recorded on 2026-08-30 for IT40, MidDE50, BTCUSD and XNGUSD, and it
   means `donchian_trending_v1`'s backtest figures for those symbols carried a
   toll that does not exist. Its retirement rests on the demo result (-0.324R,
   CI below zero), which was charged real costs, and is unchanged.

Also new: overnight financing is charged per night held, from the broker's
swap quote (today's rates applied to every year - crude, and stated in the
output). A known simplification left as it is: a trade's first bar after entry
is not walked, so a stop touched inside it is seen one bar late.

**Amendment, still before the run: what history the broker actually has.**
Downloading the 28 markets' bars (bars only; no strategy was run on them)
showed two things the plan above did not know.

- **Before 2016-2018 the non-FX markets have one bar a day.** The broker serves
  its older years as a single daily bar on every intraday timeframe: gold,
  silver and the stock indices until 2016, platinum and palladium until 2017,
  bitcoin until 2018. A strategy clocked on H4 bars cannot be tested as it
  trades on a day that has one of them. So each market is tested from its first
  year of real intraday bars, found mechanically and without reference to
  prices (`first_intraday_index`: bars per calendar day at least two-thirds of
  the market's densest year). FX from 2014-01; gold, silver, US500, DE40,
  UK100, JP225, HK50 from 2016-01; WTI 2016-06; natural gas 2016-08; platinum,
  palladium 2017-01; bitcoin 2018-01.
- **Four markets have under two years of history on this server:** USDCAD,
  AUDJPY, CADJPY and AUS200 begin on 2025-01-02, and a clean re-download gives
  the same. They stay in the test and contribute what they have. This also
  means every earlier "16 symbols, 12.7 years" H4 backtest in this log
  (`range_fade_h4_v1`) very likely ran those three FX pairs on far less than
  12.7 years without saying so; the backtest now prints each symbol's span.

So the sample is smaller than predicted - nearer 10 years than 12.8 outside
FX - and the trade-count prediction is revised down to 1,000-1,800. Nothing
else in the pre-registration changes.

**Result (2026-11-13, run once, on the owner's machine; output kept in
`docs/backtest-output/2026-11-13-trend_daily_v1.txt`): FAIL.** 28 markets, 1,553 trades,
2014-03 to 2026-11 (122 a year), managed stops, net R:

| | Trades | Net | 95% CI | Halves | |
|---|---|---|---|---|---|
| every trade | 1,553 | **-0.095R** | **[-0.161, -0.027]** | -0.032 / -0.158 | fail |

| Per trade | |
|---|---|
| before any cost | +0.008R, CI [-0.057, +0.075] |
| spread + commission | -0.012R (median 0.005R) |
| overnight financing | -0.092R |

- **The question was answered, and the answer is no.** Cost was taken out of
  the way as designed - a hundredth of the risk - and what was left is a coin
  flip: +0.008R a trade before any cost. A daily close out of a 55-day range
  does not keep going, on these markets, over these years.
- **Financing is the toll at this horizon, and it is larger than spread ever
  was.** 142.5R of the 160.6R in costs. 104R of it fell on the six stock
  indices (US500 alone: -45R over 63 trades). Today's swap rates applied to
  every year overstate 2016-2021, when rates were near zero, and the dividend
  credit to longs is not modelled - but the indices made +0.5R over 300 trades
  before any cost, so at zero financing they are still nothing.
- **Read, not judged:**

  | Group | Trades | Net | 95% CI | Halves |
  |---|---|---|---|---|
  | FX (15 pairs) | 855 | -0.113R | [-0.199, -0.026] | -0.025 / -0.201 |
  | stock indices | 300 | -0.348R | [-0.479, -0.209] | -0.402 / -0.294 |
  | metals | 235 | +0.080R | [-0.090, +0.262] | +0.117 / +0.044 |
  | energies | 100 | +0.184R | [-0.201, +0.593] | +0.164 / +0.204 |
  | crypto | 63 | +0.266R | [-0.079, +0.638] | +0.500 / +0.040 |
  | long | 867 | -0.056R | [-0.148, +0.036] | -0.075 / -0.036 |
  | short | 686 | -0.144R | [-0.240, -0.042] | +0.018 / -0.306 |

  FX loses before costs too (-0.078R gross): breakouts in FX revert at this
  horizon as they did at H1.
- **The prediction, scored.** Trade count (revised) and cost held. Half the
  trades were full losses (784, 50.5%), as predicted. Financing came in a
  little worse than the range given (-0.092R against -0.02R to -0.08R). Two
  calls were wrong: FX is not "about zero" but negative, and the stock indices
  are not "positive long" but the worst group in the test. The whole landed
  below the predicted range, on the "more likely" side: a fail.
- Max drawdown 184.6R; 18 losses in a row. The "stops held fixed" block the
  backtest prints means nothing for a strategy with no target (unmanaged, a
  trade can only end in a full loss or the one-year limit) and is not a result.
- **What this does not license: "commodities and crypto only".** Gold (+0.418R
  over 59), bitcoin (+0.266R over 63) and oil (+0.248R over 50) are the
  positive names, and three positive groups of five, none with a CI above
  zero, picked after the result, is the gold finding of this log over again -
  the one that was noise, from the hypothesis that then failed 0 for 8. By the
  rule written above before the run, a pass in a part is not a pass.

`trend_daily_v1` is not promoted to the lab. It stays registered for
`scripts/backtest.py` and is not in `config/plugins.yaml`.

**`range_fade_v1`, re-measured on the corrected backtest (2026-11-14): its
gross edge stands, and the suspicion in fault 1 above was wrong.** No
look-ahead, one position per symbol, financing charged; output in
`docs/backtest-output/2026-11-14-range_fade_v1-corrected.txt`:

| | Trades | Gross | Gross CI | Net | Net CI |
|---|---|---|---|---|---|
| as recorded | 6,033 | +0.044R | [+0.013, +0.074] | -0.032R | [-0.063, -0.001] |
| corrected | 5,567 | **+0.041R** | **[+0.011, +0.071]** | -0.042R | [-0.072, -0.012] |

The look-ahead was real, but it did not make this result: with the filter
blind to the forming bar the signal is the same size. Halves as before - first
+0.025R (CI spans zero), second +0.057R (above it). So this log's central
finding is unchanged and now rests on a cleaner measurement: mean reversion at
H1 predicts price by about 0.04R a trade, and costs of about 0.07R a trade
exceed it. (Run on a Saturday, so the spread is the last quote; gross does not
depend on it.) The demo's -0.080R gross over 272 trades remains the open
disagreement with it, at under two standard errors.

## 2026-11-13 - Full audit: live is now net negative, and the cap did not bind on one bar

A whole-system audit against the accounts' own records. No strategy, threshold
or parameter was changed; nothing here is a variant.

| `london_breakout_v1` | Trades | Net | 95% CI | PF | Net P&L |
|---|---|---|---|---|---|
| live | 35 | **-0.132R** | [-0.503, +0.250] | 0.78 | **-$5.50** |
| demo (after the void below) | 91 | **-0.011R** | [-0.253, +0.235] | 0.98 | |
| backtest, as traded | 1,302 | -0.074R | [-0.135, -0.013] | 0.87 | |

- **The "+$2.30 over 27" has gone.** Eight more live trades took it to -$5.50.
  Live, demo and backtest now agree in sign, and both account intervals still
  contain -0.074R. Live gross is -0.045R a trade and commission a median 0.083R
  - the backtest's cost figure, measured on real fills.
- **Execution is not the problem.** Entry slippage: median +0.012R live (p90
  +0.087R), +0.007R demo. Stops return about -1.1R and targets +1.4R on both
  accounts. Both engines evaluated every open-market hour from 2026-09-15 to
  2026-11-15: 1,030 of 1,030, read from `signals` (this line first said "no
  heartbeat gap in 30 days", but heartbeats are kept only 7 days). A live
  signal reaches an open position in 0.24s at the median. There is no
  execution fix that turns a gross of about zero into an edge.
- **The demo's one spurious trade was still being counted.** The 2026-09-09
  01:00 EURUSD +1.78R - recorded below as fired on a 7-hours-wrong clock, with
  the instruction to exclude it from the verdict - had never been voided. It is
  now (`void_reason`, trade 873). Without it the demo expectancy is negative and
  the verdict is `not_ready`, not `almost_ready`: that one trade was the whole
  of the strategy's standing in the lab.
- **`max_concurrent_trades` did not bind inside a pass** - a bug, fixed
  (`docs/safety-rails.md`, `scripts/test_concurrent_cap.py`). On 2026-11-10
  08:00 the live account, capped at 2, opened four correlated longs on one bar;
  all four stopped out, -4.4R and 2.6% of equity in an hour. With the cap
  working, two of them (-$3.27) are refused. This is a risk fix, not an edge:
  the same rule would have refused winners on another morning.
- **Sizing is at the broker's floor.** Live equity is ~$223 (it was ~$450 until
  early November), so 0.75% is ~$1.67 and most trades are the 0.01-lot minimum.
  Rounding down means the money at risk now varies from about 0.4% to 0.7% a trade,
  and a setup whose stop costs more than $1.67 at 0.01 lots is refused outright.

What the audit does NOT license, by the standing rule: dropping EURGBP (live
-0.56R over 11, demo -0.34R over 22) or any symbol by its results, another hour,
another exit. H2 already tested the cost mechanism behind EURGBP and failed.

## 2026-11-04 - `london_breakout_v1`, tested exactly as it trades: it loses after costs

The corrected re-run (VPS, `scripts/backtest.py london_breakout_v1`, output kept
there in `logs/backtest-lbo-corrected.txt`) is the first backtest of this
strategy on the right hours - each bar on the clock in force when it formed -
with the engine's own stop management. 16 symbols, **1,302 trades**, 2023-07-24
to 2026-11-03 (397 a year):

| Stops | Net | 95% CI | Halves | Gross |
|---|---|---|---|---|
| managed (as traded) | **-0.074R** | **[-0.135, -0.013]** | -0.080 / -0.068 | +0.009R, CI [-0.052, +0.070] |
| fixed | -0.077R | [-0.143, -0.010] | | +0.006R |

- **Before costs it is a coin flip; costs make it a loser.** Gross +0.009R a
  trade with a CI straddling zero: no signal. Spread and commission take 108R
  over the run - 0.083R a trade - and push the net CI entirely below zero.
  Profit factor 0.87, max drawdown 121R, and both halves lose by about the same.
- **Both pre-registered filters fail** (the 2026-11-03 pre-registration, below).
  Nothing inside the strategy rescues it.
- **The demo and live accounts agree with it, inside their noise.** Demo +0.098R
  over 81 trades (CI [-0.158, +0.362]); live +0.062R over 27 (CI [-0.377,
  +0.506]), +$2.30. Both intervals contain -0.074R. Four months above a 3.3-year
  average is what noise does at these sizes: for live results alone to show a
  -0.074R edge is not zero would take roughly 900 trades - over five years at
  the live pace.
- **No version of the clock gave it an edge.** The summer run said -0.060R over
  1,070, the void winter run -0.092R over 1,895; the right hours land between.

What this means for live is the owner's decision, recorded here when made. What
it does not license is trying other hours, thresholds or exits until some slice
would have worked. The 10:00 bar's +0.024R (174 trades, halves +0.147 / -0.098)
is exactly such a slice, and the standing rule exists because of them.

## 2026-11-03 - Every backtest so far ran part of each year an hour off

**What was wrong.** MT5 stamps every bar in the broker's server time, and the
code converted all of it to UTC with ONE offset - the one measured at run time.
This broker's server runs on the New York close: UTC+3 while New York is on
daylight time, UTC+2 otherwise. Its own deal records show it
(`scripts/diagnose_clock_history.py`): +3.00h every week from 2026-07-16 to
2026-10-26, +2.00h from 2026-11-02 - the US switch on 1 Nov, not Europe's on
25 Oct. So every conversion labelled the other season's bars an hour off.

**What it did.**
- **Every `london_breakout` backtest tested a partly different strategy.** Its
  rules ARE hours (Asian range 00:00-07:00, breakouts 07:00-10:00 UTC). The
  runs made in summer (2026-08-30: -0.088R; 2026-09-16: v1 -0.060R, crosses
  -0.132R, wide -0.052R) moved the winter months - about a third of the history
  - an hour early. The 2026-11-03 run, made in winter, moved the summer months -
  about two thirds - an hour late. That is why it found 1,895 trades where the
  September run found 1,070 on the same code. Strategies that read only bar
  sequences (EMAs, channels, ADX) are barely touched; session strategies are not.
- **The 2026-11-03 autopsy recompute measured the hour before each pre-switch
  trade.** The 13-Oct GBPJPY live short read "+3.1R best". On the real minute
  bars it peaked at +0.94R (bid) - under the +1R that moves a stop to entry, so
  the live engine was right to leave it, and the two demo trades on the same
  setup moved theirs only because their entries put +1R closer. No stop-
  management fault; a measurement one.
- **The live engine and the demo lab were never affected:** they convert recent
  bars with the offset measured now, which is right for recent bars, and every
  signal and trade timestamp comes from the VPS clock (within 0.4s of the
  database's).

**The fix.** `MarketDataProvider.get_history()` stamps each bar with the offset
in force when it formed (`mt5_time.server_epoch_to_utc_ny_close`), after
checking that the New-York-close rule agrees with the offset measured now -
refusing otherwise. The backtest, the engine's trade autopsy and the backfill
read history through it; the backtest stops before running if the rule and the
clock disagree. `scripts/test_clock_history.py` (17/17) replays the broker's 17
measured weeks, 2023-2027's switch dates, and the real 13-Oct GBPJPY bars.

**What it voids.** The 2026-11-03 filter test (below) and its -0.092R headline:
a broken measurement, not a result - the test is re-run ONCE on corrected
hours, same criteria. Every earlier london-breakout backtest figure in this log
was measured on partly shifted sessions and should be read as such until the
corrected re-run replaces it. The managed-vs-fixed stop comparison still stands:
it scores the same trades both ways. **Re-run 2026-11-04** (the entry above):
`london_breakout_v1` -0.074R over 1,302, both filters fail. The retired London
variants (crosses, wide) were not re-run; their figures stay shifted.

**The autopsy, recomputed 2026-11-04** on per-bar offsets: 950 demo and 27 live
trades. The 13-Oct GBPJPY live short now reads "full stop, best was +0.9R", and
the two demo trades on that setup "stop at entry, best +1.6R / +1.5R". Full
stops claiming a best beyond +1.2R - impossible when the stop moves at +1R -
are down to 10 of 702 stop and scratch exits, none since September: mostly
July-August, where minute history no longer reaches and 5-minute bars stand in.

## 2026-11-03 - Pre-registered: two filters for `london_breakout_v1`, tested once

Written before the backtest that tests them has been run.

**Where they come from.** Slicing the demo lab's london breakout trades
(`london_breakout_v1` plus `london_breakout_wide_v1`, one count per setup: 115
trades) and the live account's fee records turned up two patterns, each with a
mechanism behind it:

| Hypothesis | Demo evidence | Mechanism |
|---|---|---|
| **H1 - first London hour.** Breakouts on the bar that opens 07:00 UTC beat later ones | 07:00 +0.144R (51), 08:00 -0.130R (25), 09:00 -0.224R (22), 10:00 +0.045R (16) | the premise itself: the Asian coil releases at the open; a break hours later is more often a false one |
| **H2 - cheap trades.** Trades whose commission is under 8% of the risk beat the rest | < 0.08R +0.185R (38), 0.08-0.12R -0.319R (29), >= 0.12R -0.232R (22) | a fixed per-lot fee eats more of R when the stop is tight - EURGBP's ~4.6-pip stop is the extreme (-0.365R over 26) |

Slicing 115 trades five ways guarantees some slice looks good by chance, so these
are hypotheses, not findings. They get ONE test each, here, on data they did not
come from.

**The test.** `scripts/backtest.py london_breakout_v1`: 16 symbols, up to 12.7
years, stops managed as the engine manages them (the 2026-10-12 fix), run once.
The breakdowns it prints:
- H1: by the hour (UTC) the breakout bar opened - 07, 08, 09, 10.
- H2: by modelled commission ($7/lot round trip) as a share of the trade's risk -
  the same quantity the demo measured (spread excluded) - split at 0.08R.

**Pass criteria, fixed now.** A rule passes only if the trades it keeps have a net
expectancy whose 95% CI lies entirely above zero AND is positive in both
chronological halves. Judged three ways: H1 alone ("07:00 bar only"), H2 alone
("commission < 0.08R only"), and both together. Anything less is a fail, recorded
here and not adjusted: no other hour, no other threshold, no second look.

**What a pass would and would not mean.** A pass makes ONE rule a candidate for the
demo lab, not for live - the demo then has to confirm it on trades it has not
seen. A fail says the demo pattern was the noise five slices of 115 trades produce.

**Prediction.** H2's gradient is partly mechanical: net R is gross minus cost, so
cheaper trades net more by construction. Whether what survives is a positive
edge is the open question, and against a whole-strategy result of -0.060R
(gross +0.018R) I expect neither rule to clear the CI bar on its own. H1 is the
better bet, because it is the strategy's own premise rather than an accident of
cost.

**First run, 2026-11-03 - VOID: run on mislabelled hours (see the entry above).**
Kept for the record; NOT a verdict. 1,895 trades,
2023-07-07 to 2026-11-03, managed stops, net R:

| Rule | Trades | Net | 95% CI | Halves |
|---|---|---|---|---|
| H1: 07:00 bar only | 773 | -0.150R | [-0.227, -0.072] | -0.250 / -0.051 |
| H2: commission < 0.08R only | 1,331 | -0.039R | [-0.099, +0.022] | -0.085 / +0.007 |
| H1 + H2 | 519 | -0.109R | [-0.205, -0.010] | -0.256 / +0.038 |
| every trade | 1,895 | -0.092R | [-0.144, -0.041] | -0.123 / -0.060 |

By hour: 07:00 -0.150R (773), 08:00 -0.025R (512), 09:00 -0.128R (344), 10:00
-0.003R (266). By commission: < 0.08R -0.039R (1,331), 0.08-0.12R -0.221R (492),
>= 0.12R -0.179R (72). H1's premise is contradicted outright (the first hour is
the WORST); H2's gradient appears, as the cost model guarantees, and stops short
of an edge.

Why on hold rather than final: reading the same day's autopsy recompute exposed
that every bar time is converted to UTC with ONE offset - the one measured at
run time. If this broker's server clock switches between summer and winter
time, this run labelled one half of its history an hour off, which voids H1 and
shifts the London session the backtest simulated for those months. It also
fits an unexplained fact: this run produced 1,895 trades where the 2026-09-16
run (in summer) produced 1,070. `scripts/diagnose_clock_history.py` reads the
broker's offset history from its own deal records. If the offset never changed,
these results stand as recorded. If it did, the labels get fixed and the test is
run ONCE more with the same criteria - a repaired measurement, not a second
look. **It did** (+3h to 26 Oct, +2h from 2 Nov): void.

**Corrected run, 2026-11-04 - the verdict: all three FAIL.** Same code, same
criteria, each bar on the clock in force when it formed. 1,302 trades,
2023-07-24 to 2026-11-03, managed stops, net R:

| Rule | Trades | Net | 95% CI | Halves | |
|---|---|---|---|---|---|
| H1: 07:00 bar only | 584 | -0.084R | [-0.173, +0.006] | -0.137 / -0.031 | fail |
| H2: commission < 0.08R only | 966 | -0.036R | [-0.106, +0.034] | -0.055 / -0.017 | fail |
| H1 + H2 | 438 | -0.038R | [-0.142, +0.072] | -0.104 / +0.028 | fail |
| every trade | 1,302 | -0.074R | [-0.135, -0.013] | -0.080 / -0.068 | |

By hour: 07:00 -0.084R (584), 08:00 -0.109R (312), 09:00 -0.077R (232), 10:00
+0.024R (174, halves +0.147 / -0.098). By commission: < 0.08R -0.036R (966),
0.08-0.12R -0.198R (303), >= 0.12R -0.049R (33).

Against the prediction: neither rule cleared the bar, as expected, but H1 was
not the better bet. The first London hour does no better than the session as a
whole (-0.084R against -0.074R), so the premise H1 rested on is not in the data.
H2 came closer only for the reason the prediction gave - net is gross minus
cost, so the cheapest trades lose least - and even they lose. Recorded, not
adjusted: no other hour, no other threshold. The demo pattern was the noise
that five slices of 115 trades produce.

## 2026-11-03 - `london_breakout_wide_v1` retired

Its month-long demo test (2026-09-16 pre-registration, above) is over: **58
trades, -0.099R, CI [-0.395, +0.202]**, against `london_breakout_v1`'s +0.056R
over 78 on the same weeks. It did what its backtest said (-0.052R over 2,129):
about twice the trades, and the extra ones lose. Loosening the compression filter
buys frequency, not edge. Marked `retired = true` and removed from
`config/plugins.yaml`; still registered for backtests. Its open demo positions
close normally.

## 2026-10-12 - The backtest now manages stops like the engine. Prediction, before the run

Written before the corrected backtest has been run on real history.

**What was wrong.** The engine moves a stop to entry once a trade is +1R in
profit (`breakeven_at_r`), and trails it past +2R. `scripts/backtest.py` held
every stop fixed. So every backtest number in this log measured exits that no
live or demo trade has had. On demo, 9 of `london_breakout_v1`'s 63 trades (14%)
ended at a stop moved to entry - an outcome the backtest could not produce.
Found when a live CHFJPY short reached +1R, came back, and closed at entry.

**The fix.** `simulate_outcome()` now drives the engine's own
`DefaultExecutionEngine` bar by bar: the stop is managed once per H1 bar, after
the bar's worst price, and a bar that closes beyond the new stop exits there.
The fixed model is kept and printed beside it on the same signals, so the
results above stay comparable; it is identical to the old function on
20,000/20,000 random paths. `scripts/test_backtest_exits.py` pins both.

**This is a measurement fix, not a variant.** Nothing about any strategy or
the engine changes. It makes the screen describe what actually trades. Exit
variants (closing half at +1R, a stop at +0.5R, ...) are still barred by the
standing rule until a strategy passes its screen.

**What to expect from bar order alone.** On a no-edge random walk with a 1.5R
target, fixed scores -0.009R and managed -0.029R: the conservative bar order
(worst price first) costs the managed model ~0.02R by itself. In continuous
time a stop moved on a no-edge path changes nothing in expectation, so ~-0.02R
is the noise line. A gap far from it means the price paths after +1R are not
random.

**Prediction for `london_breakout_v1`** (last fixed run: -0.060R over 1,070):
- the same signals, so the same trade count under both models;
- 10-20% of trades end at the moved stop (demo 14%, random walk 19%);
- managed expectancy = fixed - 0.02R, within +/-0.03R;
- fewer full losses and a smaller max drawdown under managed;
- the verdict does not change: no edge, CI not above zero.

If managed comes in clearly above fixed - 0.02R, prices tend to fall back after
+1R and the move to entry is worth keeping. Clearly below, they tend to carry
on, and the move is costing winners. Either result is recorded here; neither
licenses tuning `breakeven_at_r` until the strategy itself passes.

**Result (run 2026-11-03 on the VPS, same signals both ways): every prediction
held.**

| Prediction | Result |
|---|---|
| same trade count under both models | 1,895 and 1,895 |
| 10-20% of trades end at the moved stop | 14.4% (272) |
| managed = fixed - 0.02R, +/- 0.03R | -0.092R vs -0.090R: **-0.002R** |
| fewer full losses, smaller max drawdown | 972 vs 1,134 losses; 200.4R vs 203.7R |
| no edge either way | net CI [-0.144, -0.041] managed, [-0.145, -0.035] fixed |

The move to entry at +1R neither helps nor hurts this strategy: it trades full
losses for scratches and some winners for scratches in roughly equal measure,
as a stop moved on a path with no memory should. Nothing to tune, and nothing
to remove. The managed model is now the headline for every backtest.

This comparison held whatever the clock turned out to be (the same trades are
scored both ways), and the corrected-hours re-run (2026-11-04) repeats it:
managed -0.074R vs fixed -0.077R (+0.003R), 202 of 1,302 trades (15.5%) at the
moved stop, 655 vs 778 full losses, drawdown 121.0R vs 128.6R.

## 2026-09-16 - Pre-registered: two `london_breakout_v1` extensions, demo only

Written before either strategy produced a single trade or a backtest.

**Why.** The owner wants `london_breakout_v1` to trade more often without
trading riskier. It averages ~1.1 trades a day and fired nothing from 09-14 to
09-16. Both extensions run on the demo lab only. Plugins load on both engines,
but a new strategy is linked to the live account with `enabled=false`, so guard
3 blocks them there. `london_breakout_v1` itself is unchanged: 0 differences in
226,573 evaluations on stored candles, before vs after the refactor that made
the limit overridable.

Each extension moves exactly one thing, so a result can be pinned on it.

| Strategy | Changes | Keeps |
|---|---|---|
| `london_breakout_crosses_v1` | pairs: EURCHF, GBPCHF, EURCAD, GBPCAD, CADCHF | everything, including 1.5x |
| `london_breakout_wide_v1` | compression limit 1.75x instead of 1.5x | the 16 symbols, everything else |

**What the choices were based on: frequency only, no outcomes.** Over 28 clean
demo days, the 1.5x check passed on 9.2% of symbol-days. EURGBP passed on 9 days,
GBPUSD 8, EURUSD 5, USDCAD 4 and USDCHF 3; AUDUSD, EURAUD, USDJPY and XAUUSD
never passed. So the crosses are the remaining pairs whose two currencies are
both quiet in Asia; no AUD, NZD or JPY pair qualifies. The limit 1.75x doubles
the pass rate to 19.4% (2.0x would give 31.7%, 2.5x 58.5%).

**Honest status against the standing rule.** The crosses test qualifies: it is
the same mechanism aimed at unseen data, with pairs picked by a rule. The wide
test does not fully qualify. It loosens the mechanism's own filter, which makes
it a parameter variant. It is run at the owner's request on that understanding,
and is allowed only because it is ONE value, declared here, and never tuned.

**Predictions.**
- `london_breakout_crosses_v1`: 0.5-0.8 trades a day. Backtest expectancy no
  better than v1's -0.088R. Realised cost at or above v1's +0.100R, because
  crosses have wider spreads.
- `london_breakout_wide_v1`: about twice v1's trades. A replay on stored candles
  gave 138 fires against v1's 73, and every v1 fire was also a wide fire.
  Per-trade expectancy will be BELOW v1's, in the backtest and on demo, because
  the added setups come from less-compressed nights. The informative sample is
  the trades v1 did not take; read those, not the headline.

**Stop rules, fixed now.**
- If a backtest comes in below v1's -0.088R, that extension has failed its
  screen. Record it here; do not adjust it.
- No second value of the limit (2.0x, 2.25x ...). No dropping individual pairs
  or symbols by their results. Either move turns a test into a search.
- The READY bar is unchanged: 30 trades for `almost_ready`, 100 for `ready`.

**What the planned one-month demo (to ~2026-10-16) can and cannot show.** It can
show real trade frequency, realised cost per trade, and that both run correctly.
At the predicted rates that is ~40 trades for wide and ~15 for crosses, which is
too few to read an edge from: v1's own CI was 1.24R wide at 50 trades. Any
decision about live rests on the backtest and a larger demo sample, not the
month alone.

**Backtest results (2026-09-16, run on the VPS the same day as the demo launch).**
v1 was re-run alongside the two extensions so all three share one spread snapshot.
Net of costs:

| Strategy | Trades | Expectancy | 95% CI | Gross | Median cost | Halves |
|---|---|---|---|---|---|---|
| `london_breakout_v1` (re-run) | 1,070 | -0.060R | [-0.133, +0.015] | +0.018R | 0.074R | -0.057 / -0.063 |
| `london_breakout_wide_v1` | 2,129 | -0.052R | [-0.104, +0.000] | +0.032R | 0.074R | -0.078 / -0.026 |
| `london_breakout_crosses_v1` | 1,171 | **-0.132R** | **[-0.202, -0.060]** | -0.031R | 0.095R | -0.076 / **-0.189** |

- **Crosses: FAILED its screen.** -0.132R is below both v1's recorded -0.088R and
  the same-day -0.060R. The CI sits entirely below zero, the second half is worse
  than the first, and even the gross signal is negative, so no cost assumption
  rescues it. Its predictions held: no better than v1, and a higher cost (0.095R
  against 0.074R). By the stop rule above, it is not to be adjusted. **Retired
  2026-09-16** at the owner's instruction, before it placed a single demo trade.
- **Wide: passed its screen, and its per-trade prediction was WRONG.** Trade count
  came in at 2.0x v1's, as predicted. The per-trade result was not lower: -0.052R
  against v1's -0.060R. The added setups alone come to roughly 1,059 trades at
  -0.044R net and +0.046R gross, which is no worse than v1's own trades. The gap
  is well inside the noise, though, and the conclusion that matters is unchanged:
  **neither version has an edge after costs.** Loosening did not damage the
  strategy, and it did not create an edge either. More trades of a
  slightly-negative strategy means proportionally more expected loss.

**Demo review** is due ~2026-10-16.

## 2026-08-30 - The demo lab's first out-of-sample read on the backtests

739 closed demo trades (2026-07-16 to 08-30) are now the first live check on the
numbers below. They were produced by the real engine against the real broker, so
they carry execution the backtest only models. Comparison, all in R:

| Strategy | Backtest | n | Demo | n | Demo 95% CI | Delta |
|---|---|---|---|---|---|---|
| `ema_trend_v1` | ~0 | 61 | -0.286 | 10 | [-0.859, +0.376] | unjudgeable |
| `london_breakout_v1` | -0.088 | 1,148 | **+0.137** | 43 | [-0.216, +0.499] | +0.225 |
| `range_fade_v1` | -0.027 | 6,033 | -0.114 | 204 | [-0.272, +0.045] | -0.087 |
| `range_fade_h4_v1` | -0.042 | 5,715 | -0.090 | 49 | [-0.393, +0.216] | -0.048 |
| `donchian_breakout_v1` | -0.090 | 15,024 | **-0.376** | 261 | [-0.511, -0.236] | -0.286 |
| `donchian_trending_v1` | -0.122 | 8,856 | **-0.324** | 172 | [-0.486, -0.155] | -0.202 |

**The sign never flipped in the direction that matters.** Every strategy the
backtest called negative came back negative, and the two channel-momentum
strategies came back 2-4x worse than modelled, with demo CIs entirely below zero
and drawdowns (101.6R and 58.2R) many times the 15R demote threshold.

**Do not over-read the size of the deltas.** The demo window is **six weeks -
one regime**, against backtests spanning 3-12.7 years. A momentum-hostile six
weeks explains the donchian gap as well as any execution story does, and nothing
here separates the two. What the window *can* support is the sign, which agrees
with the backtest everywhere it has the sample to speak.

### `london_breakout_v1` is the only positive, and it is thin

Demo +0.137R over 43 trades, PF 1.285, max drawdown **3.45R** - by far the
best-behaved equity curve in the lab, and the reason it is the only strategy the
evaluator has ever rated `almost_ready`. Both halves are positive (+0.181R,
+0.095R). It is also, on the same data:

- **outlier-carried** - dropping its single best trade gives +0.090R, dropping
  the best three gives **-0.005R**. Three trades out of 43 is the whole result.
- **median-negative** (-0.108R): most of its trades lose.
- **contradicted by 27x more data.** The backtest said -0.088R over 1,148
  trades. A true value of -0.088 is comfortably inside the demo CI
  [-0.216, +0.499]. Nothing here is inconsistent with the backtest being right
  and this being a lucky run.

The honest reading is that it has not shown anything yet, which is exactly what
`almost_ready` means and why the 100-trade bar exists. At its observed ~1.16
trades/day it reaches 100 around **mid-October 2026**. There is no legitimate way
to shorten that: the FX strategies already run the full 16-symbol `UNIVERSE`, so
the data-rate lever used on `ema_trend_v1` has already been pulled.

### Realised execution cost, measured without a cost model

`risk_amount` is `|entry - stop| x value_per_lot x lots` - the loss a stop-out
produces if it fills exactly at the stop and costs nothing. So a stopped-out trade
should return exactly **-1.000R**, and whatever sits below that is spread +
commission + slippage, in R, with no model in the way. Over 417 identified
stop-outs (-1.6R <= R <= -0.85R, a band narrow enough to exclude gaps):

**median +0.060R, mean +0.082R per trade.**

| Strategy | n | Median realised cost |
|---|---|---|
| `london_breakout_v1` | 22 | **+0.100R** |
| `range_fade_v1` | 111 | +0.098R |
| `donchian_breakout_v1` | 141 | +0.066R |
| `range_fade_h4_v1` | 30 | +0.046R |
| `ema_trend_v1` | 6 | +0.030R |
| `donchian_trending_v1` | 107 | +0.013R |

On FX majors this runs 0.05-0.10R, which sits comfortably around the 0.066R the
backtest models for `range_fade_v1` at H1. **On the non-FX symbols it does not:**

| Symbol | Realised | Modelled | Ratio |
|---|---|---|---|
| IT40 | +0.002R | 0.099R | 43x |
| XPTUSD | +0.012R | 0.315R | 27x |
| XPDUSD | +0.021R | 0.357R | 17x |
| XAGUSD | +0.014R | 0.186R | 13x |
| MidDE50 | +0.016R | 0.148R | 9x |
| BTCUSD | +0.004R | 0.023R | 6x |
| XNGUSD | +0.019R | 0.070R | 4x |

**Two readings, and this data cannot separate them.**

1. *The model overstates cost on wide-stop instruments.* Consistent with the
   hyperbola already recorded here (`cost = commission / (risk x value)` explodes
   as the stop shrinks) and with `diagnose_costs.py` existing at all. If so, the
   trending-asset verdicts were judged against an inflated toll.
2. *The demo account does not charge live commission.* Then this measures spread
   alone, live cost is higher by the commission term, and the FX agreement above
   is a coincidence of two errors.

**This does not reopen `donchian_trending_v1`.** Its realised cost was the lowest
in the lab (+0.013R) and its demo expectancy was still -0.324R with a CI entirely
below zero. Cheap execution did not save it; the signal is simply bad. The
retirement stands on live results, not on modelled costs.

**What it does change is how `london_breakout_v1` should be read.** It carries the
*highest* realised cost of any strategy at +0.100R, and its +0.137R demo
expectancy is already net of that - so its gross is ~+0.237R and costs eat 42% of
it. Adding a live commission term of ~0.05R would take it to ~+0.087R; a term
matching $7/lot round-turn on its typical stop would erase it. Which of those is
true is not knowable from demo fills, and is the single most useful thing a small
live account could measure.

### The AI shadow reviewer shows no skill, and cannot reach a verdict from here

`review_scoring.py` exists to answer one falsifiable question: does Claude's
approval predict outcome? Joining all 189 `ai_reviews` through
`signals` -> `trades.signal_id` to realised R:

| Arm | n | Expectancy | 95% CI | Win rate |
|---|---|---|---|---|
| Approved | 38 | -0.164R | [-0.502, +0.200] | 29% |
| Rejected | 17 | -0.197R | [-0.666, +0.350] | 18% |

**Difference +0.033R, 95% CI [-0.600, +0.631].** No skill demonstrated. Both arms
lose, and the gap between them is a rounding error inside an interval 1.2R wide.
Approval rate is 69%; mean confidence is *higher* when rejecting (0.63) than when
approving (0.58).

The correct reading is not "the reviewer is useless" but **"this cannot be
answered yet, and will not be soon."** The rejected arm has 17 trades against
`MIN_ARM_FOR_ESTIMATE = 30`, so by the module's own standard no estimate should
be quoted at all. Worse, the arithmetic of getting there is discouraging:

- Only 55 of 189 reviews (29%) ever joined a closed trade with usable risk.
- Reviews accrue at ~4/day, so scoreable *rejections* accrue at ~0.36/day. Thirty
  rejections is ~5 more weeks; detecting an effect the size of a real edge
  (~0.1R against a per-trade SD near 1R) needs several hundred per arm, which is
  years.
- **Retiring the two donchians on 2026-08-30 removes 33 of the 55 scored reviews'
  source (60%)**, cutting that rate further. That is a real cost of the
  retirement, recorded here rather than discovered later.

So the reviewer is not a near-term route to anything. Raising
`ai_review_sample_pct` (currently 10) would accelerate the record at the price of
Opus calls per signal; leaving it alone means the experiment runs indefinitely
without concluding. Either is defensible; pretending the current record says
something is not.

### Retired

`donchian_breakout_v1` and `donchian_trending_v1` were marked
`strategies.retired = true` on 2026-08-30. Both were negative in backtest before
this, `donchian_trending_v1` was already recorded here as falsified 0-for-8 out
of sample, and the demo run put both CIs entirely below zero over 261 and 172
trades. They were 59% of all lab trades and were no longer buying information.
Reversible in one field if that judgement is ever revisited.

Three more were retired on **2026-09-16**, and all five retired strategies were
removed from `config/plugins.yaml`. They are still in `engine/registry.py`, so
`scripts/backtest.py` can re-run any of them, and their trades stay in the
database. Neither position management nor reconciliation depends on that list,
so their open demo positions still close normally.

| Strategy | Demo at retirement | Backtest | Why |
|---|---|---|---|
| `range_fade_v1` | 271 trades, -0.144R, CI [-0.278, -0.008], drawdown 54.8R | net CI entirely below zero | both CIs below zero, the donchian standard |
| `range_fade_h4_v1` | 76 trades, -0.200R, CI [-0.432, +0.048], drawdown 21.5R | CI [-0.074, -0.010] over 5,715 trades | a 12.7-year negative backtest that 76 demo trades cannot overturn, and a demo drawdown past the 15R limit. Its demo CI does NOT yet sit entirely below zero, so this rests on the backtest |
| `london_breakout_crosses_v1` | 0 trades | -0.132R, CI [-0.202, -0.060] | failed its pre-registered screen |
| `london_breakout_wide_v1` (2026-11-03) | 58 trades, -0.099R, CI [-0.395, +0.202] | -0.052R over 2,129 | its month-long test ended as its backtest predicted: twice the trades, no edge |

`ema_trend_v1` was kept deliberately. It stands at -0.417R, but on 12 trades,
which is noise in either direction, and retiring on that would be judging a
coin by three flips. Retiring `range_fade_v1` also removes most of the AI
reviewer's remaining source of scoreable reviews (see above); that experiment
was already not converging.

## The strategies

| Strategy | Mechanism | Trades | Net expectancy | Verdict |
|---|---|---|---|---|
| `ema_trend_v1` | MA-crossover trend-following | 61 | ~0 | no edge (also far too rare to judge: ~19/yr) |
| `london_breakout_v1` | Compressed Asian range breaks at London open | 1,148 | −0.088R | **negative** |
| `range_fade_v1` | Mean reversion, ADX < 20 | 6,033 | −0.027R | zero (retired 2026-09-16: demo CI below zero) |
| `donchian_breakout_v1` | 20-bar price-channel momentum, FX | 15,024 | −0.090R | **negative** |
| `donchian_trending_v1` | Same logic, trending assets | 8,856 | −0.122R | **negative** |
| `range_fade_h4_v1` | Same logic as `range_fade_v1`, at H4 | 5,715 | −0.042R | **negative** (retired 2026-09-16) |
| `london_breakout_crosses_v1` | Same logic as `london_breakout_v1`, 5 EUR/GBP/CHF/CAD crosses | 1,171 | −0.132R | **negative** (CI entirely below zero; failed its pre-registered screen; retired 2026-09-16) |
| `london_breakout_wide_v1` | `london_breakout_v1` with a 1.75x compression limit | 2,129 | −0.052R | zero (v1 re-run same day: −0.060R over 1,070); retired 2026-11-03 after -0.099R over 58 demo trades |
| `trend_daily_v1` | Slow trend-following: daily close out of a 55-day range, 28 markets | 1,553 | −0.095R | **negative** (CI entirely below zero; gross +0.008R; failed its pre-registered test 2026-11-13; never in the lab) |
| `range_fade_index_v1` | Same logic as `range_fade_v1`, six stock indices (no commission) | 5,655 | −0.025R | zero (CI [-0.055, +0.006], both halves negative; **gross +0.048R, CI above zero**; failed its pre-registered test 2026-11-17; never in the lab) |

Six strategies, five mechanisms: `range_fade_h4_v1` and `donchian_trending_v1`
are not new ideas, they are the *same* mechanism aimed at unseen data - which is
the only kind of variant this log permits (see the standing rule at the bottom).

## The two findings that actually matter

### 1. Costs are the whole story, and they are not fixable

> **Withdrawn 2026-12-26.** The gross edge described here was the backtest
> skipping each trade's first hour. Repaired: -0.005R. Kept as written, because
> how it survived two re-measurements is worth remembering.

`range_fade_v1` produced **+263.91R gross** across 6,033 trades. Measured, not
inferred: **gross expectancy +0.044R/trade, bootstrap 95% CI [+0.013, +0.074] →
signal POSITIVE.** The strategy genuinely predicts price. Costs then took 456.67R
of it: **net -0.032R/trade, CI [-0.063, -0.001] → negative.** The inefficiency is
real and smaller than the toll to reach it. The gap is **0.029R**.

**Two caveats that cut against reading this as encouragement:**

- **It is not stable across time.** First half gross +0.031R, CI [-0.013,
  +0.075] - *not* significant. Second half +0.057R, CI [+0.013, +0.101] -
  significant. The full-sample result is carried by the recent half, so the edge
  may be regime-dependent or fading rather than a permanent feature.
- **Closing the gap barely helps.** Commission $7 → $4 (IBKR at 1 lot, or a
  volume tier) reaches roughly break-even, not profit. Futures-grade cost
  (~$2/round-turn ≈ 0.030R) would yield ~+0.014R/trade - but the edge was
  measured on FX, and there is no evidence it exists in the instruments where
  those costs live. Chasing it there is a new research project, not a port.

Per-symbol gross results are noise: USDCHF shows GROSS +0.140R, CI [+0.025,
+0.255] POSITIVE - 1 significant result in 16 tests, where chance alone yields
~0.8. Do not build on it.

This is not a bug to fix or a parameter to tune. It is the seat at the table.
Every strategy here shows the same shape: gross hovering around zero, net
pushed below it by costs.

### 2. The gold result was noise, and the arithmetic said so before the test did

`donchian_breakout_v1` on XAUUSD returned +0.089R with CI [+0.003, +0.176] -
the only positive across **3 strategies x 16 symbols = 48 tests**. At 95%
confidence, noise alone is expected to manufacture ~2.4 false positives. Finding
**one** is *fewer* than chance predicts.

Three independent checks then killed it:

- **The CI flipped on a spread snapshot.** Re-running the identical 1,043 trades
  minutes later moved it to [−0.003, +0.170] - not significant - purely because
  `resolve_costs()` sampled the live spread at a different instant. Any result
  whose significance depends on *what second you measured* is sitting on zero.
- **Neither half of its own sample cleared zero** (first: [−0.070, +0.174],
  second: [−0.011, +0.242]).
- **The out-of-sample test failed 0 for 8** (below).

## The out-of-sample test (the one that settled it)

The 48-test pattern - gold positive, 15 FX negative - suggested a *mechanism*
rather than a fluke: momentum works on assets that trend (persistent macro/supply
flows), and fails on FX majors (relative prices between similar economies, which
mean-revert). That explains every result at once **and predicts** momentum should
work on other trending assets.

`donchian_trending_v1` tested exactly that, on eight instruments never examined.
It **subclasses** `donchian_breakout_v1` so the logic is provably identical -
`evaluate()` is the same function object, zero new parameters, nothing tunable.
Deliberately excluded: XAUEUR/XAUGBP/XAUJPY/XAUCHF/XAUAUD/GCQ26, which look cheap
(~0.005R) but **are gold** in another currency - testing them would re-run the
same coin flip and call the echo confirmation.

| Symbol | Cost (median) | Expectancy | Verdict |
|---|---|---|---|
| XAGUSD | 0.186R | −0.153R | negative |
| XPTUSD | 0.315R | −0.411R | negative |
| XPDUSD | 0.357R | −0.599R | negative |
| MidDE50 | 0.148R | −0.214R | negative |
| MidDE60 | 0.220R | −0.163R | negative |
| XNGUSD | 0.070R | −0.030R | zero |
| **BTCUSD** | **0.023R** | −0.060R | zero |
| IT40 | 0.099R | −0.055R | zero |

**0 of 8 positive.** And it cannot be blamed on costs: BTCUSD (0.023R) and
XNGUSD (0.070R) are cheap, clean and large-sampled, and both fail. The
hypothesis died on its best ground. **Falsified.**

## The scale test: why the one real edge cannot be reached

`range_fade_v1` has a genuine gross edge (+0.044R/trade) that its 0.066R costs
consume. Cost-in-R is `commission / (stop x value)`, so it shrinks as the stop
grows: the identical signal on a bigger bar should carry less drag. That is
arithmetic, not a hope, and it makes a clean prediction - if the edge is
scale-invariant, H4 halves the cost and the net turns positive.

`range_fade_h4_v1` tested it. Identical logic (asserted: `evaluate()` is the same
function object), only the timeframes moved. **The prediction split in two:**

| | H1 | H4 |
|---|---|---|
| Cost / trade | 0.066R | **0.031R** - halved, exactly as predicted |
| **Gross / trade** | **+0.044R** | **-0.008R** - gone |

Net -0.042R, CI [-0.074, -0.010] → **negative**, over **12.7 years** (H4 history
reaches 2013 - a *longer* sample than the H1 run), across 5,715 trades.

An earlier version of this section claimed the H4 result was "negative in both
halves". **That was wrong**, and two independent re-runs say so: the first half
is negative (CI [-0.102, -0.009]) but the second half straddles zero (CI
[-0.072, +0.017]) - i.e. *not* distinguishable from zero, not negative. The
verdict is unchanged, because it never rested on the halves: the full-sample net
CI is entirely below zero and the full-sample **gross** CI [-0.039, +0.025]
contains zero, which is the actual finding. Corrected rather than quietly
dropped - a log that overstates in the pessimistic direction is still a log that
overstates.

**The cost model is trustworthy. Scale-invariance was wrong.** The edge lives at
one hour and is absent at four.

### The finding that matters

Mean reversion at H1 is a short-term order-flow imbalance correcting itself; by
H4 it has already played out. It is a *fast* effect - and fast effects are
exactly where costs dominate, because the same toll is charged against a much
smaller move.

> **The edge survives only at the timescale where it is too expensive to trade.**

That is not bad luck. It is *why it still exists*. An effect this cheap to
capture would have been arbitraged away long ago; the cost barrier is what
preserves it. Retail costs do not merely reduce this edge - they are the reason
there is anything left to find.

Do not read "there is a real gross edge" as encouragement. Read it as: the
market is efficient *net of costs*, which is the only sense in which efficiency
was ever claimed.

## Incidental findings worth not rediscovering

- **Some instruments are structurally untradeable, and only the broker says so.**
  Platinum/palladium: the broker minimum stop distance (XPTUSD: 14.92) *exceeds*
  typical ATR - 816 signals were unplaceable, so volatility-scaled stops cannot
  work there. MidDE50 (2026-07-17) hit the same wall twice: it first rejected the
  lab's hardcoded 0.01 lot (retcode 10014 - index CFDs carry a larger
  `volume_min`; fixed by sizing to the broker's minimum), and behind that
  rejected the ATR stop as too tight (retcode 10016) - the XPTUSD trap again. So
  `donchian_trending_v1` has never recorded a trade on any of its three index
  CFDs. That changes nothing about its verdict (already falsified, 0-for-8), but
  the **shape** matters: *a signal fires, the order silently cannot be placed,
  and no trade is ever recorded* - a strategy's real universe can be quietly
  smaller than its declared one. Note the asymmetry that hides it: the backtest
  floors out stops that could never have been placed, while the live engine
  attempts them, so this only ever surfaces as a failed order.
  **The subtle risk, for any future strategy:** an ATR stop falls below the
  broker minimum precisely when volatility is *low*. If an instrument's minimum
  always exceeds its ATR the instrument is simply absent (harmless). If it is
  *marginal*, only the high-volatility trades survive to be recorded - selection
  on a variable plausibly correlated with outcome, which is a real bias, not
  merely a smaller sample.
- **Execution cost is paid at ENTRY too, and the stop-out method cannot see it.**
  The realised-cost table above measures what a stop-out gives up beyond
  -1.000R. That captures the exit only. Comparing each fill against the price
  its own signal asked for (`signals.entry_price` vs `trades.entry_price`,
  scaled by intended risk) measures the entry, and the two disagree sharply:

  | Symbol | Entry slippage (median) | Stop-out cost | 
  |---|---|---|
  | XPDUSD | **+0.358R** | - |
  | XPTUSD | **+0.189R** | - |
  | MidDE50 | +0.128R | - |
  | IT40 | +0.074R | - |
  | FX majors | +0.000 to +0.023R | - |

  `donchian_trending_v1` was recorded above as having *the lowest* realised cost
  in the lab (+0.013R) and the note concluded "cheap execution did not save it".
  The premise was wrong: its execution was the most expensive, at a median
  +0.066R and mean +0.104R given up before the trade even started, on
  instruments where the entry alone can cost a third of the risk budget. The
  retirement verdict is unchanged - -0.324R with a CI entirely below zero is not
  rescued by any cost story - but **the cost table understates wide-stop
  instruments, and any future test on them must measure entry slippage too.**
  Fill latency is not the cause: median 0.4s from signal row to open position.

- **The broker's daily rollover is the single most expensive minute to trade.**
  Grouping every fill by the UTC hour of its signal, entries in the 21:00 block
  (00:00-00:01 *server* time, the day boundary) gave up a median **+0.709R** of
  intended risk, against **+0.015R** in every other hour - a 47x difference,
  n=5. Realised P&L over those five is noise and is not the argument; the cost
  is mechanical and certain, and it exceeds every edge in this log.
  **Fixed** in `DefaultRiskEngine`: entries are refused within 10 minutes of the
  broker's midnight, read from the broker's own clock rather than a fixed UTC
  hour, because rollover moves with DST. It applies to the demo lab as well as
  live - it is an execution-cost rule, not capital protection, and the criterion
  is the clock rather than the outcome, so it censors nothing.

- **A wrong clock is the quietest way to invalidate a result.** MT5 reports every
  timestamp in the broker's server time, and the engine measured the UTC offset
  as `last tick - now`. That is only the offset if the tick is *current*. The
  demo engine restarted on Sunday 2026-09-06, measured against a 31-hour-old
  tick, and spent three days stamping bars **31 hours** into the future - 7
  hours once reduced mod 24, which moved `london_breakout_v1`'s 07:00-11:00 UTC
  window to **00:00-04:00**, so the lab
  traded the *Asian session* while labelling it the London open. It also wrote
  future-dated rows into `candles`. Nothing errored; every log line looked
  ordinary. Found only by pairing the live engine's evaluations against the
  demo's and noticing they disagreed about what hour it was.
  **Affected data.** A day-level flag over the drifted days is too coarse: what
  matters is whether a trade opened inside the window its strategy declares.
  Checked that way - a bar labelled hour H closes at H+1, so `london_breakout_v1`'s
  bar hours 07-10 admit opens at 08:00-11:00 UTC - exactly **one** of its 51 demo
  trades is inadmissible: `2026-09-09 01:00 EURUSD, +1.78R`, fired while the demo
  believed 01:00 was the London open.

  One trade, but it was a large winner on a 51-trade sample: it moved the headline
  from **+0.1260R (n=50)** to **+0.1585R (n=51)** - **20% of the measured edge,
  from a setup the strategy would never have taken.** The live engine, whose clock
  was correct, declined the same signal at the same second: "outside the
  London-open trigger window (bar hour 00:00 UTC)". That pairing is what proves
  the trade was spurious rather than lucky. Exclude it from the 100-trade
  verdict. The live account was unaffected throughout.
  **Fixed** by establishing tick freshness before measuring, refusing rather
  than falling back to 0.0 (which was itself a 3-hour error), and re-measuring
  periodically; `scripts/check_engine_health.py` now reports drift directly.
- **Trade frequency is a first-class design constraint.** `ema_trend_v1` trades
  ~19/yr on 4 symbols, so the lab's 100-trade bar sat ~5 years away and no
  verdict could ever arrive. A strategy that cannot be judged in a useful
  timeframe is unusable regardless of its merit. Widening to 16 symbols fixed
  the rate (327-4,650/yr); it did not create an edge.
- **Cost is a hyperbola in stop size.** `cost = commission / (risk x value)`, so
  as a stop shrinks the modelled cost explodes. Holiday sessions collapse ATR,
  ATR-multiple stops collapse with it, and a handful of sub-pip "trades" at tens
  of R each once made costs read 1.2R/trade (~20x reality). Fixed by flooring
  out stops that could never have been placed. Any future cost model must be
  checked at the *distribution*, not the average.

## Candidates rejected before any code (2026-09-16)

Looking for a replacement for the retired strategies, the two best-documented
mechanisms not yet tried were checked against the literature first. Both failed
the check, so neither was built.

- **The overnight drift.** Boyarchenko, Larsen & Whelan (NY Fed Staff Report 917;
  RFS 2023) found that US equity index futures earned their largest returns
  between 2 and 3 a.m. ET, as European markets open: ~3.6% annualised over
  1998-2019, strongest after US-session selloffs, explained by dealer inventory
  risk. It was structural, specific and intraday (no swap). But the same authors'
  follow-up, "The Disappearing Overnight Drift" (Liberty Street Economics, July
  2026), reports that the window has **averaged close to zero since 2021**. Dead
  after publication.
- **Daily reversal in US equity indices** (the "buy the short-term dip" family,
  e.g. RSI(2)). arXiv 2606.29591 (2026) finds SPY's lag-1 autocorrelation (-0.081,
  z = -7.4) is **driven by magnitude, not direction**: the sign test gives p = 0.11,
  consistent with bid-ask bounce and stale constituent prices. That is a
  measurement artefact, not a tradeable direction, and a CFD priced off futures
  lacks the stale-constituent part entirely. Its one directional result (lag 3,
  p = 0.02) is a single test among many. Blog backtests showing high win rates on
  SPY do not survive that decomposition.

**The lesson for the next search:** a published anomaly is the most likely kind
to have been traded away. Before building one, look for the authors' own
follow-up and for a sign-versus-magnitude decomposition.

## Candidates rejected before any code (2026-11-14): information that is not price

The owner asked for one idea built on a different KIND of information than
price patterns, tested like `trend_daily_v1`. Four were weighed; none was built.

- **The pick: the turn-of-the-month effect in stock indices** - hold the last
  trading day of a month and the first three of the next. Chosen because the
  information is the calendar, the mechanism is real (month-end pension and
  salary flows), it needs no outside data, and index CFDs carry no commission.
  Rejected on the literature check this log requires, and on arithmetic:
  - Han, Han & Tian, "The disappearing turn-of-month effect" (*Finance Research
    Letters* 71, 2025): once highly significant, it disappears entirely after
    2001, which they put down to cheaper trading letting it be arbitraged. A
    2025 practitioner re-test on ~30 ETFs agrees for the classic window: no
    significant effect in US equities in recent data.
  - The test could not have seen it anyway. Real intraday index history here
    starts in 2016: ~131 month-ends, and the six indices move together, so that
    is ~131 observations, not 786. Against a same-length mid-month control, a
    difference under roughly 0.4% a month would not clear a 95% interval (my
    estimate, from ~1.8% for a four-day index move) - and this broker's
    financing takes ~0.13% of each five-night hold first.
- **Interest-rate differences (carry).** The broker keeps most of it: on today's
  swap table only the yen and franc pairs pay the holder more than ~1.5% a year
  (USDJPY, GBPJPY, AUDJPY, USDCHF), and GBPUSD and GBPAUD charge both sides. A
  test of "hold what pays" is therefore one or two bets - short the yen, short
  the franc - repeated monthly, and a bootstrap would read one macro regime as
  hundreds of independent trades. It also needs rate history from outside, and
  an engine that can hold and rebalance, which this one cannot.
- **Trader positioning (the weekly CFTC reports).** Two opposite readings are
  both defended - extremes reverse, extremes continue - so choosing one after
  seeing the data is the search this log forbids, and the thresholds are free
  knobs. Needs outside data and a new provider.
- **News surprises (result against forecast).** No usable history of forecasts
  is available to test on, and the trade is at the moment spreads are widest -
  the fast, expensive kind this log has already measured to lose.

**What this adds to the lesson above:** the binding limits here are not ideas
but (1) how few independent observations ten years of one broker's history
holds for anything slower than hourly, and (2) what the broker charges to hold
a position overnight. An idea has to clear both before it is worth code.

## Candidates rejected before any code (2026-11-19): more trades a week

The owner asked for more trades a week - from `london_breakout_v1`, a new
strategy, or anything else. First, where live trades are lost. Since
2026-09-05 live `london_breakout_v1` fired 42 times in 11 weeks and 38 became
trades. The risk engine refused 4: two at the concurrency cap, two at the
circuit breaker. The count is set by the strategy's own filter, not by the
rails. The two ways to get more out of it are both tested and retired: a
looser compression filter (`london_breakout_wide_v1`) and more pairs
(`london_breakout_crosses_v1`).

Three mechanisms that would trade more often were checked; none was built.

- **Opening-range breakout at an index's cash open** (Zarattini, Barbon &
  Aziz, 2023-24: US stocks, 5-minute ranges). A 2026 replication on five
  index CFDs, 2015-2026, reproduces the gross result and finds the net
  indistinguishable from zero, four of five negative. That is a blog, not
  peer-reviewed, and nothing found argues the other way. And this engine's
  hourly bars cannot draw a 5-minute range; the US cash open falls mid-bar.
- **Bitcoin's hour of day** (buy 21:00, sell 23:00 UTC; Quantpedia). Reported
  gross, costs "not reported". Baur, Cahill, Godfrey & Liu (*Finance Research
  Letters* 31, 2019), on seven exchanges, find time-of-day anomalies that
  are not persistent; trading volume has stable patterns, returns do not. It
  also needs an exit at a set hour, which the engine does not have.
- **Currencies weakening in their own trading hours** (Breedon & Ranaldo,
  *JMCB* 2013). The same family as the dollar's pattern around the fixes,
  rejected on 2026-11-17 for cost: a few basis points a day against ~1 bp a
  round trip. It too needs a timed exit.

**What this adds:** more trades means faster bars or more markets. Faster
bars shrink the stop, and cost-in-R is a hyperbola in the stop, so the toll
grows exactly where the trades are added. More markets only multiply an edge,
and the one gross edge found here (+0.045R) has now lost net on FX, stock
indices and gold. Until something has a positive net edge, trade frequency is
not a lever on profit; it sets how fast a negative one is paid.

## What has NOT been tested

- **Slow momentum - now tested once (2026-11-13, `trend_daily_v1`): fail.**
  That was a 55-day breakout on this broker's CFDs. It is not the literature's
  12-month return-sign rule in futures, which stays untested here - and the
  financing this broker charges on a position held for weeks (0.09R a trade,
  most of it on stock indices) would be charged on that too.
- **Non-price edges** (carry, positioning, fundamentals). Different data, not a
  different indicator.

## The standing rule

Do not respond to these results by generating more strategy variants until one
passes. Across 48+ tests we found fewer "significant" results than chance
predicts; mining harder finds noise, and that false positive is the one that
would take real money. New tests need a *prior mechanism* and a prediction about
unseen data - the standard `donchian_trending_v1` met, and failed honestly.
