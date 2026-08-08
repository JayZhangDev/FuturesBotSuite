r"""
Tournament runner — the CLI entry point that ties everything together.

    1) Discovers strategies: auto-scans strategies/ for StrategyBase
       subclasses (so anything dropped in that folder is picked up with no
       code changes), and statically includes ORB, which intentionally
       stays at the project root as the reference implementation.
    2) Loads param_grids.yaml — a list of configs per strategy NAME.
    3) Runs every (strategy, config) pair against train AND test splits,
       via leaderboard.run_leaderboard() (which itself just wires together
       data_loader, engine, and stats — nothing reimplemented here either).
    4) Updates leaderboard.csv.
    5) Runs the champion-challenger check on the TEST split via champion.py.
    6) Prints the top 10 configs by test Sharpe.

Never touches the holdout split — that stays a manual, once-in-a-while call
to champion.evaluate_on_holdout(), never part of this loop.

findstr verification tag: BACKTESTER-TOURNAMENT-V1-2026-08
"""

import argparse
import csv
import importlib
import inspect
import os
import pkgutil

import yaml

import champion as champion_mod
import leaderboard as lb_mod
import research_log
from engine import BacktestConfig
from strategies.base import StrategyBase
from strategy_orb import ORB

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_GRID_PATH = os.path.join(HERE, "param_grids.yaml")
DEFAULT_LEADERBOARD_CSV = os.path.join(HERE, "leaderboard.csv")
LOG_DIR = os.path.join(HERE, "research_log")


def discover_strategies():
    """Auto-scan strategies/ for StrategyBase subclasses, plus statically
    include ORB (which lives at the project root by design, not inside
    strategies/). Returns {NAME: class}."""
    registry = {"ORB": ORB}

    import strategies as strategies_pkg
    for modinfo in pkgutil.iter_modules(strategies_pkg.__path__):
        if modinfo.name == "base":
            continue
        module = importlib.import_module(f"strategies.{modinfo.name}")
        for _, obj in inspect.getmembers(module, inspect.isclass):
            if issubclass(obj, StrategyBase) and obj is not StrategyBase:
                registry[obj.NAME] = obj
    return registry


def load_param_grid(path=DEFAULT_GRID_PATH):
    with open(path, encoding="utf-8") as f:
        grid = yaml.safe_load(f) or {}
    return grid


def build_pairs(registry, grid):
    """registry: {NAME: class}, grid: {NAME: [config, ...]} -> list of
    (class, config) pairs. Warns (does not crash) on grid entries whose
    strategy isn't registered, or registered strategies with no grid."""
    pairs = []
    for name, configs in grid.items():
        cls = registry.get(name)
        if cls is None:
            print(f"  [warn] param_grids.yaml has {name!r} but no matching "
                  f"strategy is registered — skipping {len(configs)} configs")
            continue
        for cfg in configs:
            pairs.append((cls, cfg))
    missing = set(registry) - set(grid)
    for name in missing:
        print(f"  [warn] strategy {name!r} is registered but has no entry "
              f"in param_grids.yaml — nothing to run for it")
    return pairs


def get_top_rows(csv_path, split="test", n=10):
    if not os.path.exists(csv_path):
        return []
    with open(csv_path, newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["split"] == split]
    rows.sort(key=lambda r: float(r["sharpe"]), reverse=True)
    return rows[:n]


def print_top(top, split="test"):
    if not top:
        print("  (no leaderboard.csv yet)")
        return
    print(f"\n  Top {len(top)} by {split} Sharpe:")
    print(f"  {'strategy':<10} {'hash':<12} {'sharpe':>8} {'trades':>7} "
          f"{'win%':>7} {'avg_r':>7} {'max_dd':>10}")
    for r in top:
        print(f"  {r['strategy_name']:<10} {r['config_hash']:<12} "
              f"{float(r['sharpe']):>8.3f} {r['num_trades']:>7} "
              f"{float(r['win_rate'])*100:>6.1f}% {float(r['avg_r']):>7.3f} "
              f"{float(r['max_drawdown']):>10.2f}")


def main():
    ap = argparse.ArgumentParser(description="Run the strategy tournament: "
                                              "leaderboard + champion check")
    ap.add_argument("--symbol", default="MESF")
    ap.add_argument("--grid", default=DEFAULT_GRID_PATH)
    ap.add_argument("--leaderboard-csv", default=DEFAULT_LEADERBOARD_CSV)
    ap.add_argument("--balance", type=float, default=50000.0)
    ap.add_argument("--rth-start", default="08:30")
    ap.add_argument("--rth-end", default="15:00")

    ap.add_argument("--point-value", type=float, default=5.0)
    ap.add_argument("--tick-size", type=float, default=0.25)
    ap.add_argument("--commission", type=float, default=1.40)
    ap.add_argument("--slippage-ticks", type=int, default=1)
    ap.add_argument("--target-r", type=float, default=2.0)
    ap.add_argument("--risk", type=float, default=250.0)
    ap.add_argument("--max-contracts", type=int, default=5)
    ap.add_argument("--flat-time", default="14:55")

    ap.add_argument("--sharpe-improve-pct", type=float, default=0.10)
    ap.add_argument("--min-trades", type=int, default=30)
    ap.add_argument("--max-dd-multiple", type=float, default=1.5)
    ap.add_argument("--top-n", type=int, default=10)
    ap.add_argument("--no-log", action="store_true",
                    help="don't write a research note for this tournament run")
    args = ap.parse_args()

    registry = discover_strategies()
    print(f"Discovered strategies: {sorted(registry)}")

    grid = load_param_grid(args.grid)
    pairs = build_pairs(registry, grid)
    print(f"Running {len(pairs)} (strategy, config) pairs against train+test "
         f"for symbol={args.symbol}")

    bt_config = BacktestConfig(
        point_value=args.point_value, tick_size=args.tick_size,
        commission_rt=args.commission, slippage_ticks=args.slippage_ticks,
        target_r=args.target_r, risk_dollars=args.risk,
        max_contracts=args.max_contracts, flat_time=args.flat_time,
    )

    run_rows = lb_mod.run_leaderboard(
        pairs, splits=["train", "test"], symbol=args.symbol,
        balance=args.balance, bt_config=bt_config, csv_path=args.leaderboard_csv,
        rth_start=args.rth_start, rth_end=args.rth_end,
    )
    print(f"Leaderboard updated: {args.leaderboard_csv}")

    promotion = champion_mod.run_champion_check(
        args.leaderboard_csv, split="test",
        sharpe_improve_pct=args.sharpe_improve_pct,
        min_trades=args.min_trades, max_dd_multiple=args.max_dd_multiple,
    )
    promoted, reason, challenger = promotion
    verdict = "PROMOTED" if promoted else "not promoted"
    challenger_desc = (f"{challenger['strategy_name']} {challenger['config_hash']}"
                       if challenger else "n/a")
    print(f"\nChampion check: {verdict} — challenger {challenger_desc} — {reason}")

    top_rows = get_top_rows(args.leaderboard_csv, split="test", n=args.top_n)
    print_top(top_rows, split="test")

    if not args.no_log:
        note_path = research_log.write_tournament_note(
            run_rows, top_rows, promotion, LOG_DIR, symbol=args.symbol,
            grid_path=args.grid, splits=["train", "test"])
        research_log.update_index(LOG_DIR)
        print(f"\n  Research note saved: {note_path}")
        print(f"  Index updated:       {os.path.join(LOG_DIR, '_INDEX.md')}")


if __name__ == "__main__":
    main()
