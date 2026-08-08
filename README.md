# FuturesBotSuite

A champion-challenger strategy discovery framework for futures backtesting, with train/test/holdout data discipline and auto-strategy discovery.

Built to answer one question honestly: *does this strategy actually have edge, or did I just curve-fit noise?*

---

## Why this exists

Most retail algo traders overfit strategies to backtests, then blow up live. The pattern is always the same: tune parameters until the equity curve looks good, ship it, lose money, blame the market.

This framework enforces the discipline that separates real edge from overfitting:

- **Train / test / holdout split (60/20/20, chronological).** Holdout is the most recent 20% of data and is *never* touched automatically — only reviewed by hand, ideally no more than once per month.
- **Champion-challenger promotion.** New strategy configurations only replace the current champion if they beat it by ≥10% on the test set, with ≥30 trades (sample size guardrail) and a drawdown ≤1.5× the incumbent.
- **No-lookahead backtester.** Bar-by-bar event loop. Strategies see one bar at a time. Entries fill at *next* bar's open, not the signal bar's close. Stops are checked before targets on the same bar. Deliberately not vectorized, because vectorized backtesting subtly leaks future information unless you're extremely careful.
- **Locked interface.** All strategies conform to a `StrategyBase` ABC (`reset_session`, `on_bar` → signal). Adding a new strategy family means one file, no engine changes.

---

## What's inside

```
engine.py              # bar-by-bar backtester with honest fills
data_loader.py         # CSV pipeline with train/test/holdout splits
stats.py               # Sharpe, drawdown, R-multiples, expectancy
strategies/
  base.py              # StrategyBase ABC
  strategy_bb_fade.py  # Bollinger Band mean reversion
  strategy_ema_break.py # EMA crossover w/ volume proxy
strategy_orb.py        # Opening Range Breakout (kept at root, historical)
orderflow.py           # Standalone CVD/absorption module (Databento trade data)
leaderboard.py         # Runs configs through engine + stats, dedupes by config hash
champion.py            # Promotion logic, champion.json state, holdout guard
run_tournament.py      # CLI: discover strategies, run grid, update leaderboard, promote
run_backtest.py        # Single-config CLI runner
research_log.py        # Auto-writes markdown notes per run + index
param_grids.yaml       # Starter param grids per strategy family
```

## How to run

```bash
# Point at your data (5-min OHLC CSV: dt,open,high,low,close)
python run_backtest.py --symbol MESF          # single strategy, single config
python run_tournament.py --symbol MESF        # full grid, all strategies, updates leaderboard + champion
```

**Data goes in `market_data/{SYMBOL}_5m.csv`.** The recorder that produces these lives in a separate project (Databento pull, not published here yet).

## Holdout discipline

The single most important rule in this framework:

**Do not touch holdout data automatically. Ever.**

- The tournament runs strategies on train + test only.
- Champion promotion is decided on test-set performance.
- Holdout is reserved for *final* validation of the champion before considering live deployment.
- Every access to the holdout set is logged to `holdout_access.log` with a timestamp and reason.
- `evaluate_on_holdout()` prints a warning and requires manual invocation.

If you peek at holdout results and re-tune based on them, you've contaminated your validation set and your holdout numbers no longer mean anything. This is the mistake that turns backtests into wishful thinking.

## Design decisions worth defending

- **Bar-by-bar, not vectorized.** Cost: slower backtests. Benefit: it's much harder to accidentally leak future information into signal generation.
- **Configs are dicts, not kwargs.** Enables deterministic config hashing for leaderboard dedup and champion tracking.
- **Volume via range proxy for now.** Current CSV pipeline is OHLC-only; EMA break uses bar-range as a stand-in for participation. Real volume plumbing (from Databento) coming next.
- **Champion never re-promoted against itself.** If the best challenger *is* the current champion, we don't overwrite state. Prevents historical noise in `champion_history.csv`.
- **10% Sharpe threshold + ≥30 trades.** Prevents statistically-flimsy configs from getting crowned. The 30-trade floor is deliberately conservative for futures at 5-minute bars — small sample sizes are how retail algo traders fool themselves.

## Status

Framework complete. Smoke-tested end-to-end against synthetic data. Awaiting real Databento data pull for meaningful backtest results.

## What's NOT included

- Real backtest results. The framework has only been verified on synthetic random-walk data; results on that are noise by construction.
- Live trading integration. This is a research framework, not an execution system.
- LLM-generated strategies. That's a Phase 2 idea — the current framework runs hand-written strategies.

## What I learned building this

- **Vectorized backtesting is a trap for beginners.** Rolling windows can accidentally see the future, and you don't notice until you go live and everything falls apart. Bar-by-bar is slower but harder to cheat.
- **Sample size is the whole game.** A strategy with 12 trades and Sharpe 2.0 is not a good strategy. It's a coincidence. The ≥30 trades gate exists because I've fooled myself with small samples before.
- **Design discipline beats parameter tuning.** The value of this framework isn't the strategies inside it — it's the constraints it enforces on how strategies get evaluated.

---

*Educational build. Not trading advice, not an investment product, not proven profitable. If you use this to trade real money and lose it, that's on you.*
