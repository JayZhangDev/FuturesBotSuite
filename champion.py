r"""
Champion-challenger promotion logic.

Reads the current champion (champion.json, or None if no champion exists
yet), compares it against a challenger's TEST-split leaderboard row, and
promotes only if the challenger clears all three bars:

    a) TEST Sharpe beats the champion's TEST Sharpe by >= sharpe_improve_pct
       (default 10%) — not just "better", meaningfully better.
    b) >= min_trades on test (default 30) — enough sample to not be a
       lucky fluke (stats.py's own honesty footer draws this same line).
    c) max_drawdown no worse than max_dd_multiple x the champion's (default
       1.5x) — a Sharpe win bought with blown-out drawdown doesn't count.

On promotion: overwrite champion.json and append a row to
champion_history.csv (so every promotion, and its reasoning, is permanent).

HOLDOUT DISCIPLINE: nothing in this module ever calls split="holdout".
evaluate_on_holdout() exists as a manual, deliberately loud, one-at-a-time
gate — it is never invoked by run_champion_check() or any automated loop.

findstr verification tag: BACKTESTER-CHAMPION-V1-2026-08
"""

import csv
import json
import os
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
CHAMPION_JSON = os.path.join(HERE, "champion.json")
CHAMPION_HISTORY_CSV = os.path.join(HERE, "champion_history.csv")

HISTORY_FIELDNAMES = [
    "timestamp", "promoted_strategy", "promoted_config_hash", "promoted_sharpe",
    "promoted_num_trades", "promoted_max_drawdown",
    "prev_champion_strategy", "prev_champion_config_hash", "prev_champion_sharpe",
    "reason",
]


def load_champion(path=CHAMPION_JSON):
    """Returns the champion row dict, or None if there is no champion yet."""
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data or None


def save_champion(row, path=CHAMPION_JSON):
    payload = dict(row)
    payload["promoted_at"] = datetime.now().isoformat(timespec="seconds")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, sort_keys=True)
    return path


def append_history(entry, path=CHAMPION_HISTORY_CSV):
    file_exists = os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=HISTORY_FIELDNAMES)
        if not file_exists:
            w.writeheader()
        w.writerow({k: entry.get(k, "") for k in HISTORY_FIELDNAMES})
    return path


def evaluate_challenger(challenger_row, champion_row,
                        sharpe_improve_pct=0.10, min_trades=30,
                        max_dd_multiple=1.5):
    """
    Returns (promote: bool, reason: str).

    challenger_row / champion_row: leaderboard rows (dicts) for the TEST
    split — sharpe / num_trades / max_drawdown must be present (as floats
    or numeric strings; leaderboard.csv round-trips them as strings, so
    this coerces defensively).
    """
    def f(row, key):
        return float(row[key])

    def i(row, key):
        return int(float(row[key]))

    if champion_row is None:
        return True, "no champion yet — bootstrapping with this challenger"

    challenger_sharpe = f(challenger_row, "sharpe")
    champion_sharpe = f(champion_row, "sharpe")
    challenger_trades = i(challenger_row, "num_trades")
    challenger_dd = f(challenger_row, "max_drawdown")
    champion_dd = f(champion_row, "max_drawdown")

    if challenger_trades < min_trades:
        return False, (f"only {challenger_trades} test trades, need >= {min_trades} "
                       f"(sample too small to trust)")

    required_sharpe = champion_sharpe * (1 + sharpe_improve_pct) if champion_sharpe > 0 \
        else champion_sharpe + abs(champion_sharpe) * sharpe_improve_pct + 1e-9
    if challenger_sharpe < required_sharpe:
        return False, (f"test sharpe {challenger_sharpe:.3f} does not beat champion "
                       f"{champion_sharpe:.3f} by >= {sharpe_improve_pct*100:.0f}% "
                       f"(needs >= {required_sharpe:.3f})")

    allowed_dd = champion_dd * max_dd_multiple
    if champion_dd > 0 and challenger_dd > allowed_dd:
        return False, (f"max drawdown {challenger_dd:.2f} exceeds "
                       f"{max_dd_multiple}x champion's {champion_dd:.2f} "
                       f"(limit {allowed_dd:.2f})")
    if champion_dd == 0 and challenger_dd > 0:
        return False, "champion has zero drawdown; challenger does not"

    return True, (f"test sharpe {challenger_sharpe:.3f} beats champion "
                  f"{champion_sharpe:.3f} by >= {sharpe_improve_pct*100:.0f}%, "
                  f"{challenger_trades} trades, drawdown within {max_dd_multiple}x")


def promote(challenger_row, reason, champion_row=None,
           json_path=CHAMPION_JSON, history_path=CHAMPION_HISTORY_CSV):
    save_champion(challenger_row, path=json_path)
    entry = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "promoted_strategy": challenger_row.get("strategy_name", ""),
        "promoted_config_hash": challenger_row.get("config_hash", ""),
        "promoted_sharpe": challenger_row.get("sharpe", ""),
        "promoted_num_trades": challenger_row.get("num_trades", ""),
        "promoted_max_drawdown": challenger_row.get("max_drawdown", ""),
        "prev_champion_strategy": (champion_row or {}).get("strategy_name", ""),
        "prev_champion_config_hash": (champion_row or {}).get("config_hash", ""),
        "prev_champion_sharpe": (champion_row or {}).get("sharpe", ""),
        "reason": reason,
    }
    append_history(entry, path=history_path)
    return entry


def run_champion_check(leaderboard_csv, split="test", sharpe_improve_pct=0.10,
                       min_trades=30, max_dd_multiple=1.5,
                       json_path=CHAMPION_JSON, history_path=CHAMPION_HISTORY_CSV):
    """
    Reads leaderboard_csv, takes the best-by-sharpe row on `split` as the
    challenger, compares to the current champion, and promotes if it clears
    the bar. Returns (promoted: bool, reason: str, challenger_row: dict|None).
    """
    if not os.path.exists(leaderboard_csv):
        return False, "leaderboard.csv does not exist yet", None

    with open(leaderboard_csv, newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["split"] == split]
    if not rows:
        return False, f"no rows for split={split!r} in leaderboard", None

    challenger = max(rows, key=lambda r: float(r["sharpe"]))
    champion = load_champion(json_path)

    if champion is not None and champion.get("config_hash") == challenger.get("config_hash"):
        return False, "current champion is already the best challenger", challenger

    do_promote, reason = evaluate_challenger(
        challenger, champion, sharpe_improve_pct=sharpe_improve_pct,
        min_trades=min_trades, max_dd_multiple=max_dd_multiple)

    if do_promote:
        promote(challenger, reason, champion_row=champion,
               json_path=json_path, history_path=history_path)
    return do_promote, reason, challenger


def evaluate_on_holdout(config, strategy_cls=None, symbol="MESF",
                        reason=None, balance=50000.0, bt_config=None):
    """
    PLACEHOLDER — manual holdout evaluation. Never called automatically by
    run_champion_check() or run_tournament.py.

    Touching the holdout should be rare and deliberate (~once a month, by
    hand). This function exists so that when you DO decide to do it, it's
    one obvious call site, loudly flagged, rather than something wired
    into a loop where it could silently run every time.
    """
    print("\n" + "#" * 70)
    print("  MANUAL HOLDOUT EVALUATION REQUESTED")
    print("  You are about to spend one of your holdout looks. This should be")
    print("  rare, deliberate, and reviewed after the fact — never automated.")
    print("#" * 70 + "\n")

    if strategy_cls is None:
        print("  (no strategy_cls given — this is a placeholder call; "
              "pass strategy_cls to actually run the holdout evaluation.)")
        return None

    import leaderboard as lb
    return lb.run_one(strategy_cls, config, split="holdout", symbol=symbol,
                      balance=balance, bt_config=bt_config,
                      )


if __name__ == "__main__":
    import tempfile

    tmpdir = tempfile.mkdtemp()
    json_path = os.path.join(tmpdir, "champion.json")
    hist_path = os.path.join(tmpdir, "champion_history.csv")

    assert load_champion(json_path) is None

    weak = {"strategy_name": "ORB", "config_hash": "aaa111", "sharpe": "0.20",
           "num_trades": "40", "max_drawdown": "500.0"}
    strong = {"strategy_name": "ORB", "config_hash": "bbb222", "sharpe": "0.50",
             "num_trades": "40", "max_drawdown": "550.0"}
    too_few_trades = {"strategy_name": "ORB", "config_hash": "ccc333", "sharpe": "1.0",
                      "num_trades": "5", "max_drawdown": "100.0"}
    blown_dd = {"strategy_name": "ORB", "config_hash": "ddd444", "sharpe": "1.0",
               "num_trades": "40", "max_drawdown": "5000.0"}

    ok, reason = evaluate_challenger(weak, None)
    assert ok, "first-ever challenger should bootstrap as champion"
    promote(weak, reason, champion_row=None, json_path=json_path, history_path=hist_path)
    champ = load_champion(json_path)
    assert champ["config_hash"] == "aaa111"

    ok, reason = evaluate_challenger(strong, champ)
    assert ok, reason
    promote(strong, reason, champion_row=champ, json_path=json_path, history_path=hist_path)
    champ = load_champion(json_path)
    assert champ["config_hash"] == "bbb222"

    ok, reason = evaluate_challenger(too_few_trades, champ)
    assert not ok and "trades" in reason, reason

    ok, reason = evaluate_challenger(blown_dd, champ)
    assert not ok and "drawdown" in reason, reason

    with open(hist_path, newline="", encoding="utf-8") as f:
        hist_rows = list(csv.DictReader(f))
    assert len(hist_rows) == 2, "expected two promotions logged to history"

    evaluate_on_holdout({}, strategy_cls=None)  # just checks it prints & returns None safely

    print("champion.py smoke test OK")
