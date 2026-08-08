
r"""
Research logger — turns every backtest into a permanent, searchable note.
findstr verification tag: BACKTESTER-RESEARCHLOG-V1-2026-08
"""

import os
from datetime import datetime


def _fmt_pf(pf):
    return "inf" if pf == float("inf") else f"{pf:.2f}"


def write_note(metrics, params, log_dir, data_span=None, strategy_name="ORB"):
    os.makedirs(log_dir, exist_ok=True)
    now = datetime.now()
    stamp = now.strftime("%Y-%m-%d_%H%M%S")
    fname = f"{stamp}_{strategy_name}.md"
    path = os.path.join(log_dir, fname)

    m = metrics
    n = m.get("trade_count", 0)

    fm = ["---",
          f"date: {now:%Y-%m-%d}",
          f"time: {now:%H:%M:%S}",
          f"strategy: {strategy_name}",
          f"trades: {n}"]
    if n:
        fm += [f"win_rate: {m['win_rate']*100:.1f}",
               f"total_pnl: {m['total_pnl']:.2f}",
               f"profit_factor: {_fmt_pf(m['profit_factor'])}",
               f"sharpe_per_trade: {m['sharpe_per_trade']:.3f}",
               f"max_drawdown: {m['max_drawdown']:.2f}"]
    if data_span:
        fm.append(f'data_span: "{data_span}"')
    fm.append("---")

    note = "\n".join(fm) + "\n\n"
    note += f"# Backtest - {strategy_name} - {now:%Y-%m-%d %H:%M}\n\n"

    note += "## Parameters\n\n"
    for k in sorted(params):
        note += f"- **{k}**: {params[k]}\n"
    if data_span:
        note += f"- **data_span**: {data_span}\n"
    note += "\n"

    note += "## Results\n\n"
    if n == 0:
        note += "No trades - nothing to measure.\n\n"
    else:
        note += "| Metric | Value |\n|---|---|\n"
        note += f"| Trades | {n} ({m['wins']}W / {m['losses']}L) |\n"
        note += f"| Win rate | {m['win_rate']*100:.1f}% |\n"
        note += f"| Total P&L | ${m['total_pnl']:,.2f} |\n"
        note += f"| Return | {m['return_pct']:+.2f}% |\n"
        note += f"| Expectancy/trade | ${m['expectancy']:+.2f} |\n"
        note += f"| Avg win | ${m['avg_win']:,.2f} |\n"
        note += f"| Avg loss | ${m['avg_loss']:,.2f} |\n"
        note += f"| Profit factor | {_fmt_pf(m['profit_factor'])} |\n"
        note += f"| Max drawdown | ${m['max_drawdown']:,.2f} ({m['max_drawdown_pct']:.1f}%) |\n"
        note += f"| Sharpe (per trade) | {m['sharpe_per_trade']:.3f} |\n"
        note += f"| Worst losing streak | {m['worst_losing_streak']} |\n"
        note += f"| Final balance | ${m['final_balance']:,.2f} |\n\n"

    if n:
        if n < 30:
            v = "TINY sample. Basically noise. Do not trust these numbers."
        elif n < 100:
            v = "Small sample. Directional at best. Could easily be luck."
        elif n < 300:
            v = "Usable for rough judgement. 300+ is where you start believing it."
        else:
            v = "Solid sample. Stress-test it next (walk-forward, out-of-sample)."
        note += f"## Sample check\n\n**{n} trades** - {v}\n\n"

    note += "## My notes\n\n"
    note += "_What was the hypothesis? Did this confirm or kill it? What to try next?_\n\n"

    with open(path, "w", encoding="utf-8") as f:
        f.write(note)
    return path


def write_tournament_note(rows, top_rows, promotion, log_dir, symbol="MESF",
                          grid_path=None, splits=("train", "test")):
    """
    One summary note per run_tournament.py invocation — NOT one note per
    (strategy, config) pair. A 20-40-config sweep would otherwise bury the
    one-note-per-deliberate-backtest pattern write_note() is built around;
    leaderboard.csv already has the full per-config detail, so this note is
    just the sweep's headline: what ran, and what the champion check decided.

    rows: all leaderboard rows produced by this tournament run (across all
          splits) — used only for a pair/row count.
    top_rows: the top-N-by-test-Sharpe rows already selected by the caller.
    promotion: (promoted: bool, reason: str, challenger_row: dict|None)
               as returned by champion.run_champion_check().
    """
    os.makedirs(log_dir, exist_ok=True)
    now = datetime.now()
    stamp = now.strftime("%Y-%m-%d_%H%M%S")
    fname = f"{stamp}_TOURNAMENT.md"
    path = os.path.join(log_dir, fname)

    promoted, reason, challenger = promotion
    num_pairs = len({(r["strategy_name"], r["config_hash"]) for r in rows})

    fm = ["---",
          f"date: {now:%Y-%m-%d}",
          f"time: {now:%H:%M:%S}",
          "strategy: TOURNAMENT",
          f"trades: {num_pairs}",
          f"symbol: {symbol}",
          f"promoted: {promoted}"]
    if grid_path:
        fm.append(f"grid: {os.path.basename(grid_path)}")
    fm.append("---")

    note = "\n".join(fm) + "\n\n"
    note += f"# Tournament run - {symbol} - {now:%Y-%m-%d %H:%M}\n\n"

    note += "## Setup\n\n"
    note += f"- **symbol**: {symbol}\n"
    note += f"- **splits run**: {', '.join(splits)}\n"
    note += f"- **strategy/config pairs**: {num_pairs}\n"
    if grid_path:
        note += f"- **param grid**: {grid_path}\n"
    note += "\n"

    note += "## Champion decision\n\n"
    note += f"- **Promoted**: {'YES' if promoted else 'no'}\n"
    if challenger:
        note += (f"- **Challenger**: {challenger['strategy_name']} "
                 f"`{challenger['config_hash']}` "
                 f"(test sharpe {float(challenger['sharpe']):.3f}, "
                 f"{challenger['num_trades']} trades)\n")
    note += f"- **Reason**: {reason}\n\n"

    note += f"## Top {len(top_rows)} by test Sharpe\n\n"
    if top_rows:
        note += "| Strategy | Config hash | Sharpe | Trades | Win% | Avg R | Max DD |\n"
        note += "|---|---|---|---|---|---|---|\n"
        for r in top_rows:
            note += (f"| {r['strategy_name']} | `{r['config_hash']}` | "
                     f"{float(r['sharpe']):.3f} | {r['num_trades']} | "
                     f"{float(r['win_rate'])*100:.1f}% | {float(r['avg_r']):+.3f} | "
                     f"{float(r['max_drawdown']):,.2f} |\n")
    else:
        note += "No rows for this split.\n"
    note += "\n"

    note += "## My notes\n\n"
    note += "_Which strategy family is pulling ahead? Any grid region worth narrowing into next?_\n\n"

    with open(path, "w", encoding="utf-8") as f:
        f.write(note)
    return path


def update_index(log_dir):
    if not os.path.isdir(log_dir):
        return None
    rows = []
    for fn in sorted(os.listdir(log_dir), reverse=True):
        if not fn.endswith(".md") or fn.startswith("_"):
            continue
        meta = {}
        try:
            with open(os.path.join(log_dir, fn), encoding="utf-8") as f:
                inside = False
                for line in f:
                    s = line.strip()
                    if s == "---":
                        if inside:
                            break
                        inside = True
                        continue
                    if inside and ":" in s:
                        k, _, val = s.partition(":")
                        meta[k.strip()] = val.strip()
        except OSError:
            continue
        rows.append((fn, meta))

    out = ["# Research log index", "",
           f"_{len(rows)} runs. Newest first. Rebuilt {datetime.now():%Y-%m-%d %H:%M}._", "",
           "| Date | Strategy | Trades | Win% | P&L | PF | Sharpe | Note |",
           "|---|---|---|---|---|---|---|---|"]
    for fn, m in rows:
        out.append("| {date} | {strat} | {tr} | {wr} | {pnl} | {pf} | {sh} | [[{link}]] |".format(
            date=m.get("date", "?"), strat=m.get("strategy", "?"),
            tr=m.get("trades", "?"), wr=m.get("win_rate", "?"),
            pnl=m.get("total_pnl", "?"), pf=m.get("profit_factor", "?"),
            sh=m.get("sharpe_per_trade", "?"), link=fn[:-3]))
    path = os.path.join(log_dir, "_INDEX.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    return path