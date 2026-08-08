r"""
Performance stats for the backtester.

Takes the list of closed trades the engine produces and computes the numbers
that tell you whether a strategy is real. Every metric here has a plain-English
meaning noted next to it, because a stat you don't understand is a stat that
will fool you.

The single most important output is trade_count. Every other number is only as
trustworthy as the sample behind it. A Sharpe of 3.0 on 12 trades is noise; a
Sharpe of 1.0 on 400 trades is a business.

findstr verification tag: BACKTESTER-STATS-V1-2026-08
"""

import math


def compute(trades, starting_balance):
    """
    trades: list of dicts, each with at least "pnl" (dollars, net of costs).
            Order matters — they should be in the sequence they closed.
    Returns a dict of metrics.
    """
    n = len(trades)
    if n == 0:
        return {"trade_count": 0, "note": "no trades — nothing to measure"}

    pnls = [t["pnl"] for t in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    scratches = [p for p in pnls if p == 0]

    total_pnl = sum(pnls)
    win_rate = len(wins) / n

    avg_win = sum(wins) / len(wins) if wins else 0.0
    avg_loss = sum(losses) / len(losses) if losses else 0.0  # negative

    gross_win = sum(wins)
    gross_loss = -sum(losses)  # positive magnitude
    profit_factor = (gross_win / gross_loss) if gross_loss > 0 else float("inf")

    # Expectancy = average dollars you make per trade, warts and all.
    expectancy = total_pnl / n

    # Equity curve + max drawdown (peak-to-trough on running balance).
    equity = [starting_balance]
    bal = starting_balance
    for p in pnls:
        bal += p
        equity.append(bal)
    peak = equity[0]
    max_dd = 0.0
    max_dd_pct = 0.0
    for e in equity:
        peak = max(peak, e)
        dd = peak - e
        if dd > max_dd:
            max_dd = dd
            max_dd_pct = (dd / peak) * 100 if peak else 0.0

    # Sharpe on per-trade returns (not annualized — trade-level, honest and
    # simple). Mean return over std of returns. Needs >1 trade to have a std.
    if n > 1:
        mean = sum(pnls) / n
        var = sum((p - mean) ** 2 for p in pnls) / (n - 1)
        sd = math.sqrt(var)
        sharpe_per_trade = (mean / sd) if sd > 0 else 0.0
    else:
        sharpe_per_trade = 0.0

    # Longest losing streak — the thing that actually breaks people.
    streak = worst_streak = 0
    for p in pnls:
        if p < 0:
            streak += 1
            worst_streak = max(worst_streak, streak)
        else:
            streak = 0

    return {
        "trade_count": n,                        # sample size — read this FIRST
        "wins": len(wins),
        "losses": len(losses),
        "scratches": len(scratches),
        "win_rate": win_rate,                    # fraction of trades that won
        "total_pnl": total_pnl,                  # net dollars over the whole run
        "return_pct": (total_pnl / starting_balance) * 100,
        "expectancy": expectancy,                # avg $ per trade
        "avg_win": avg_win,
        "avg_loss": avg_loss,                    # negative number
        "profit_factor": profit_factor,          # gross win / gross loss; >1 = profitable
        "max_drawdown": max_dd,                  # worst peak-to-trough in $
        "max_drawdown_pct": max_dd_pct,
        "sharpe_per_trade": sharpe_per_trade,    # reward per unit of variability
        "worst_losing_streak": worst_streak,
        "final_balance": starting_balance + total_pnl,
        "equity_curve": equity,
    }


def _bar(label, value, width=22):
    return f"  {label:<{width}} {value}"


def report(metrics):
    """Pretty-print the metrics dict to the terminal."""
    if metrics.get("trade_count", 0) == 0:
        print("\n  No trades — nothing to measure.\n")
        return

    m = metrics
    print("\n" + "=" * 46)
    print("  BACKTEST RESULTS")
    print("=" * 46)
    print(_bar("Trades", m["trade_count"]))
    print(_bar("  wins / losses", f'{m["wins"]} / {m["losses"]}'
               + (f' (+{m["scratches"]} scratch)' if m["scratches"] else "")))
    print(_bar("Win rate", f'{m["win_rate"]*100:.1f}%'))
    print(_bar("Total P&L", f'${m["total_pnl"]:,.2f}'))
    print(_bar("Return", f'{m["return_pct"]:+.2f}%'))
    print(_bar("Expectancy / trade", f'${m["expectancy"]:+.2f}'))
    print(_bar("Avg win", f'${m["avg_win"]:,.2f}'))
    print(_bar("Avg loss", f'${m["avg_loss"]:,.2f}'))
    pf = m["profit_factor"]
    print(_bar("Profit factor", "inf" if pf == float("inf") else f"{pf:.2f}"))
    print(_bar("Max drawdown", f'${m["max_drawdown"]:,.2f} '
               f'({m["max_drawdown_pct"]:.1f}%)'))
    print(_bar("Sharpe (per trade)", f'{m["sharpe_per_trade"]:.3f}'))
    print(_bar("Worst losing streak", m["worst_losing_streak"]))
    print(_bar("Final balance", f'${m["final_balance"]:,.2f}'))
    print("=" * 46)

    # The honesty footer — always tell the user how much to trust this.
    n = m["trade_count"]
    if n < 30:
        verdict = ("TINY sample. These numbers are basically noise. "
                   "Do not trust any of them.")
    elif n < 100:
        verdict = ("Small sample. Directional at best. A good-looking result "
                   "here could easily be luck.")
    elif n < 300:
        verdict = ("Usable for rough judgement. Real edge starts to show, "
                   "but 300+ is where you start believing it.")
    else:
        verdict = "Solid sample. Now stress-test it (walk-forward, out-of-sample)."
    print(f"\n  Sample check ({n} trades): {verdict}\n")
