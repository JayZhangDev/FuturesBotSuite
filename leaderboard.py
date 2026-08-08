r"""
Leaderboard — runs (strategy, config) pairs through the existing engine and
stats pipeline, and records the results in leaderboard.csv.

Deliberately thin: this module does NOT reimplement backtest simulation or
performance metrics. It wires together things you already have —
data_loader.load_split(), engine.Engine, and stats.compute() — and adds the
one thing none of them do: a durable, deduplicated table of every
(strategy, config, split) result, keyed by a deterministic hash of the
config so re-running the same config overwrites its row instead of piling
up duplicates.

avg_r is the one metric not already in stats.py (which only tracks dollar
P&L, not R-multiples). It's derived here directly from each trade's
entry/stop/exit/dir — fields engine.py already puts on every trade dict —
not from re-deriving Sharpe/drawdown/win-rate, which come straight out of
stats.compute().

findstr verification tag: BACKTESTER-LEADERBOARD-V1-2026-08
"""

import csv
import hashlib
import json
import os
from datetime import datetime

from data_loader import load_split
from engine import Engine, BacktestConfig
import stats as stats_mod

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CSV = os.path.join(HERE, "leaderboard.csv")

FIELDNAMES = [
    "strategy_name", "config_hash", "config_json", "split",
    "sharpe", "total_return", "max_drawdown", "num_trades",
    "win_rate", "avg_r", "timestamp",
]


def config_hash(config: dict) -> str:
    """Deterministic hash of a config dict — same config, same hash, every
    run, regardless of key insertion order."""
    blob = json.dumps(config, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def _avg_r(trades):
    """Average R-multiple across trades: (exit-entry)/risk, signed by
    direction. Not in stats.py — derived here from fields engine.py already
    puts on every trade dict (entry, stop, exit, dir)."""
    if not trades:
        return 0.0
    rs = []
    for t in trades:
        risk = abs(t["entry"] - t["stop"])
        if risk <= 0:
            continue
        d = 1 if t["dir"] == "long" else -1
        rs.append((t["exit"] - t["entry"]) * d / risk)
    return sum(rs) / len(rs) if rs else 0.0


def run_one(strategy_cls, config, split, symbol="MESF", balance=50000.0,
            bt_config=None, rth_start="08:30", rth_end="15:00", min_bars=10):
    """Run a single (strategy, config) pair against one data split.
    Returns a leaderboard row dict (not yet written to disk)."""
    sessions = load_split(symbol, split=split, rth_start=rth_start,
                          rth_end=rth_end, min_bars=min_bars)
    strat = strategy_cls(config)
    cfg = bt_config or BacktestConfig()
    eng = Engine(strat, cfg)
    trades = eng.run(sessions)
    metrics = stats_mod.compute(trades, balance)

    row = {
        "strategy_name": strat.name,
        "config_hash": config_hash(config),
        "config_json": json.dumps(config, sort_keys=True, default=str),
        "split": split,
        "sharpe": metrics.get("sharpe_per_trade", 0.0),
        "total_return": metrics.get("return_pct", 0.0),
        "max_drawdown": metrics.get("max_drawdown", 0.0),
        "num_trades": metrics.get("trade_count", 0),
        "win_rate": metrics.get("win_rate", 0.0),
        "avg_r": _avg_r(trades),
        "timestamp": datetime.now().isoformat(timespec="seconds"),
    }
    return row


def _read_existing(csv_path):
    if not os.path.exists(csv_path):
        return {}
    rows = {}
    with open(csv_path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows[(r["config_hash"], r["split"])] = r
    return rows


def upsert_rows(rows, csv_path=DEFAULT_CSV):
    """Write rows into leaderboard.csv, keyed by (config_hash, split) —
    a re-run of the same config on the same split overwrites its row
    instead of appending a duplicate."""
    existing = _read_existing(csv_path)
    for row in rows:
        existing[(row["config_hash"], row["split"])] = row

    # Stable order: strategy, then config_hash, then split — deterministic
    # file content regardless of run order.
    ordered = sorted(existing.values(),
                      key=lambda r: (r["strategy_name"], r["config_hash"], r["split"]))
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDNAMES)
        w.writeheader()
        for r in ordered:
            w.writerow({k: r.get(k, "") for k in FIELDNAMES})
    return csv_path


def run_leaderboard(pairs, splits, symbol="MESF", balance=50000.0,
                    bt_config=None, csv_path=DEFAULT_CSV, **split_kwargs):
    """
    pairs: list of (strategy_cls, config_dict)
    splits: iterable of split names to run each pair against, e.g. ["train", "test"]
    Runs every (pair, split) combo, upserts leaderboard.csv, and returns the
    rows produced by this call.
    """
    rows = []
    for strategy_cls, config in pairs:
        for split in splits:
            row = run_one(strategy_cls, config, split, symbol=symbol,
                          balance=balance, bt_config=bt_config, **split_kwargs)
            rows.append(row)
    upsert_rows(rows, csv_path=csv_path)
    return rows


if __name__ == "__main__":
    from strategy_orb import ORB

    configs = [
        {"or_minutes": 15, "max_or_points": 45.0, "stop_mode": "or_mid",
         "max_stop_points": 22.0, "tick_size": 0.25},
        {"or_minutes": 30, "max_or_points": 45.0, "stop_mode": "or_mid",
         "max_stop_points": 22.0, "tick_size": 0.25},
    ]
    pairs = [(ORB, c) for c in configs]

    test_csv = os.path.join(HERE, "leaderboard.csv")
    rows = run_leaderboard(pairs, splits=["train", "test"], symbol="MESF",
                           csv_path=test_csv)
    assert len(rows) == len(pairs) * 2, "expected one row per (config, split) combo"

    # Re-run the exact same configs — should overwrite, not duplicate.
    rows2 = run_leaderboard(pairs, splits=["train", "test"], symbol="MESF",
                            csv_path=test_csv)
    with open(test_csv, newline="", encoding="utf-8") as f:
        all_rows = list(csv.DictReader(f))
    expected_keys = {(config_hash(c), s) for c in configs for s in ("train", "test")}
    actual_keys = {(r["config_hash"], r["split"]) for r in all_rows}
    assert actual_keys == expected_keys, "re-run should overwrite, not duplicate rows"

    print(f"leaderboard.py smoke test OK — {len(all_rows)} rows in {test_csv}")
    for r in all_rows:
        print(f"  {r['strategy_name']:10s} {r['split']:6s} sharpe={float(r['sharpe']):+.3f} "
              f"trades={r['num_trades']} avg_r={float(r['avg_r']):+.3f}")
