r"""
Data loader for the backtester.

Reads the SAME csv shape data_recorder.py writes:
    dt,open,high,low,close
    2026-05-31 08:30:00,5900.25,5902.50,5899.00,5901.75
    ...

Groups bars into trading sessions (one per calendar day) and, optionally,
filters each session to regular trading hours. Yields sessions in date order.

Design note: the loader NEVER hands the engine more than one bar at a time
through the iterator. It physically cannot leak future bars into a decision,
because the engine only ever holds the bars it has already been given.

findstr verification tag: BACKTESTER-LOADER-V1-2026-08
"""

import csv
import os
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
HOLDOUT_LOG_PATH = os.path.join(HERE, "holdout_access.log")


class Bar:
    """One price bar. Plain attributes, cheap to make, easy to read."""
    __slots__ = ("dt", "open", "high", "low", "close")

    def __init__(self, dt, o, h, l, c):
        self.dt = dt
        self.open = o
        self.high = h
        self.low = l
        self.close = c

    def as_dict(self):
        return {"dt": self.dt, "open": self.open, "high": self.high,
                "low": self.low, "close": self.close}

    def __repr__(self):
        return (f"Bar({self.dt:%Y-%m-%d %H:%M} "
                f"O{self.open:.2f} H{self.high:.2f} "
                f"L{self.low:.2f} C{self.close:.2f})")


def _parse_dt(s):
    # Recorder writes ISO with a space separator: "2026-05-31 08:30:00"
    s = s.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    raise ValueError(f"can't parse datetime: {s!r}")


def _in_window(t, start_hhmm, end_hhmm):
    if start_hhmm is None or end_hhmm is None:
        return True
    sh, sm = (int(x) for x in start_hhmm.split(":"))
    eh, em = (int(x) for x in end_hhmm.split(":"))
    mins = t.hour * 60 + t.minute
    return sh * 60 + sm <= mins < eh * 60 + em


def load_sessions(csv_path, rth_start=None, rth_end=None, min_bars=10):
    """
    Read a recorder CSV and return a list of (date_str, [Bar, ...]) in order.

    rth_start / rth_end: optional "HH:MM" strings. If given, only bars whose
    time is in [start, end) are kept (regular-hours filtering).
    min_bars: sessions with fewer bars than this are dropped (junk guard).
    """
    if not os.path.exists(csv_path):
        raise FileNotFoundError(f"no data file at {csv_path}")

    by_day = {}
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        needed = {"dt", "open", "high", "low", "close"}
        if not needed.issubset(set(reader.fieldnames or [])):
            raise ValueError(
                f"csv must have columns {sorted(needed)}, "
                f"got {reader.fieldnames}")
        for row in reader:
            try:
                dt = _parse_dt(row["dt"])
                o = float(row["open"]); h = float(row["high"])
                l = float(row["low"]);  c = float(row["close"])
            except (ValueError, KeyError, TypeError):
                continue  # skip malformed rows rather than crash
            if any(v != v for v in (o, h, l, c)):
                continue  # NaN guard
            if not _in_window(dt.time(), rth_start, rth_end):
                continue
            by_day.setdefault(dt.date().isoformat(), []).append(
                Bar(dt, o, h, l, c))

    sessions = []
    for day in sorted(by_day):
        bars = sorted(by_day[day], key=lambda b: b.dt)
        if len(bars) >= min_bars:
            sessions.append((day, bars))
    return sessions


def _resolve_csv_path(symbol_or_path):
    """A bare symbol resolves to market_data/{symbol}_5m.csv; anything that
    looks like a path (has a slash or a .csv extension) is used as-is."""
    s = str(symbol_or_path)
    if s.lower().endswith(".csv") or "/" in s or "\\" in s:
        return s
    return os.path.join(HERE, "market_data", f"{s}_5m.csv")


def _log_holdout_access(symbol_or_path, path, n_holdout_sessions, reason):
    now = datetime.now()
    line = (f"{now:%Y-%m-%d %H:%M:%S} | symbol_or_path={symbol_or_path} | "
            f"csv={path} | holdout_sessions={n_holdout_sessions} | reason={reason}\n")
    with open(HOLDOUT_LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line)


def load_split(symbol, split="train", rth_start=None, rth_end=None, min_bars=10,
               train_ratio=0.6, test_ratio=0.2, reason=None):
    """
    Load one chronological slice of a symbol's sessions:
        'train'   — oldest train_ratio fraction (default 60%)
        'test'    — next test_ratio fraction (default 20%)
        'holdout' — everything left over, i.e. the MOST RECENT ~20%

    No shuffling. This is time series — splitting any other way lets the
    future leak into training, and the holdout losing its "most recent"
    property defeats the entire point of having one.

    symbol: a bare symbol ("MESF") resolving to market_data/{symbol}_5m.csv,
            or a full/relative csv path.
    reason: discipline note for 'holdout' access — logged with a timestamp
            to holdout_access.log so every holdout look can be reviewed
            after the fact. Holdout access should be rare (~once a month,
            by hand) and never automated into a tuning loop.
    """
    if split not in ("train", "test", "holdout"):
        raise ValueError(f"split must be 'train', 'test', or 'holdout', got {split!r}")
    if train_ratio + test_ratio >= 1.0:
        raise ValueError("train_ratio + test_ratio must leave room for a holdout slice")

    path = _resolve_csv_path(symbol)
    sessions = load_sessions(path, rth_start=rth_start, rth_end=rth_end, min_bars=min_bars)

    n = len(sessions)
    n_train = min(int(round(n * train_ratio)), n)
    n_test = min(int(round(n * test_ratio)), n - n_train)

    train = sessions[:n_train]
    test = sessions[n_train:n_train + n_test]
    holdout = sessions[n_train + n_test:]  # most recent sessions, always

    if split == "train":
        return train
    if split == "test":
        return test

    # split == "holdout" — discipline gate: loud warning + permanent log.
    reason = reason or "no reason given"
    banner = "!" * 70
    print(f"\n{banner}\n"
          f"  HOLDOUT DATA ACCESS — {symbol} ({len(holdout)} sessions)\n"
          f"  This should happen ~once a month, by hand, and be reviewed after\n"
          f"  the fact. If you're seeing this from an automated tuning loop,\n"
          f"  STOP — that defeats the purpose of a holdout.\n"
          f"  Reason: {reason}\n"
          f"{banner}\n")
    _log_holdout_access(symbol, path, len(holdout), reason)
    return holdout


if __name__ == "__main__":
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else "market_data/MESF_5m.csv"
    sess = load_sessions(path, rth_start="08:30", rth_end="15:00")
    print(f"loaded {len(sess)} sessions from {path}")
    if sess:
        d, bars = sess[0]
        print(f"first session {d}: {len(bars)} bars, first {bars[0]}")
        d, bars = sess[-1]
        print(f"last  session {d}: {len(bars)} bars, last  {bars[-1]}")

    # --- load_split smoke test ---------------------------------------------
    train = load_split("MESF", split="train", rth_start="08:30", rth_end="15:00")
    test = load_split("MESF", split="test", rth_start="08:30", rth_end="15:00")
    holdout = load_split("MESF", split="holdout", rth_start="08:30", rth_end="15:00",
                          reason="smoke test — verifying split boundaries")

    n = len(train) + len(test) + len(holdout)
    print(f"\nsplit sizes: train={len(train)} test={len(test)} holdout={len(holdout)} "
          f"(total {n})")
    assert n == len(sess), "train+test+holdout should account for every session"
    assert train[-1][0] < test[0][0], "train must end before test begins"
    assert test[-1][0] < holdout[0][0], "test must end before holdout begins"
    assert holdout[-1][0] == sess[-1][0], "holdout must end on the most recent session"
    assert os.path.exists(HOLDOUT_LOG_PATH), "holdout access should have been logged"

    try:
        load_split("MESF", split="bogus")
    except ValueError:
        pass
    else:
        raise AssertionError("invalid split name should have raised")

    print("data_loader.py load_split smoke test OK")
