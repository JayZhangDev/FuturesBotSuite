r"""
Backtest runner — wires loader -> strategy -> engine -> stats -> research_log.
findstr verification tag: BACKTESTER-RUNNER-V2-2026-08
"""

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from data_loader import load_sessions
from engine import Engine, BacktestConfig
from strategy_orb import ORB
import stats as stats_mod
import research_log


def main():
    ap = argparse.ArgumentParser(description="Run ORB backtest on a CSV")
    ap.add_argument("--csv", required=True, help="recorder-format CSV path")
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
    ap.add_argument("--or-minutes", type=int, default=30)
    ap.add_argument("--max-or-points", type=float, default=45.0)
    ap.add_argument("--stop-mode", default="or_mid",
                    choices=["or_mid", "or_opposite"])
    ap.add_argument("--max-stop-points", type=float, default=22.0)
    ap.add_argument("--flat-time", default="14:55")

    ap.add_argument("--no-log", action="store_true",
                    help="don't write a research note for this run")
    args = ap.parse_args()

    sessions = load_sessions(args.csv, rth_start=args.rth_start,
                             rth_end=args.rth_end)
    if not sessions:
        print("No sessions loaded - check the CSV path and format.")
        return
    total_bars = sum(len(b) for _d, b in sessions)
    span = f"{sessions[0][0]} -> {sessions[-1][0]}"
    print(f"Loaded {len(sessions)} sessions ({total_bars:,} bars) {span}")

    strat = ORB({
        "or_minutes": args.or_minutes,
        "max_or_points": args.max_or_points,
        "stop_mode": args.stop_mode,
        "max_stop_points": args.max_stop_points,
        "tick_size": args.tick_size,
    })
    cfg = BacktestConfig(point_value=args.point_value, tick_size=args.tick_size,
                         commission_rt=args.commission,
                         slippage_ticks=args.slippage_ticks,
                         target_r=args.target_r, risk_dollars=args.risk,
                         max_contracts=args.max_contracts,
                         flat_time=args.flat_time)

    eng = Engine(strat, cfg)
    trades = eng.run(sessions)
    metrics = stats_mod.compute(trades, args.balance)
    stats_mod.report(metrics)

    if not args.no_log:
        params = {
            "strategy": strat.NAME,
            "csv": os.path.basename(args.csv),
            "sessions": len(sessions),
            "target_r": args.target_r,
            "risk_dollars": args.risk,
            "max_contracts": args.max_contracts,
            "or_minutes": args.or_minutes,
            "max_or_points": args.max_or_points,
            "stop_mode": args.stop_mode,
            "max_stop_points": args.max_stop_points,
            "commission_rt": args.commission,
            "slippage_ticks": args.slippage_ticks,
            "flat_time": args.flat_time,
        }
        log_dir = os.path.join(HERE, "research_log")
        note_path = research_log.write_note(
            metrics, params, log_dir, data_span=span, strategy_name=strat.NAME)
        research_log.update_index(log_dir)
        print(f"  Research note saved: {note_path}")
        print(f"  Index updated:       {os.path.join(log_dir, '_INDEX.md')}")


if __name__ == "__main__":
    main()