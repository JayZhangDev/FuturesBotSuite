r"""
Opening Range Breakout strategy — standalone version for the backtester.

Same logic and same interface as your FuturesBot strategy.py, but its
parameters are passed in at construction instead of read from a global config.
That decoupling is the whole point of a reusable engine: the strategy carries
its own knobs, so you can run ten parameter sets side by side without editing
files.

Conforms to strategies.base.StrategyBase — this is the reference
implementation that interface was extracted from. Behavior is unchanged from
the original version; only the constructor now takes a single config dict
(as StrategyBase requires) instead of individual keyword arguments.

findstr verification tag: BACKTESTER-ORB-V1-2026-08
"""

from datetime import timedelta

from strategies.base import StrategyBase


class ORB(StrategyBase):
    NAME = "ORB"

    def __init__(self, config: dict = None):
        config = config or {}
        self.or_minutes = config.get("or_minutes", 30)
        self.entry_start = config.get("entry_start", "09:00")
        self.entry_cutoff = config.get("entry_cutoff", "14:00")
        self.max_or_points = config.get("max_or_points", 45.0)
        self.stop_mode = config.get("stop_mode", "or_mid")
        self.max_stop_points = config.get("max_stop_points", 22.0)
        self.tick_size = config.get("tick_size", 0.25)
        self.one_trade_per_side = config.get("one_trade_per_side", True)
        super().__init__(config)
        self.reset_session()

    def reset_session(self):
        self.or_high = None
        self.or_low = None
        self.or_done = False
        self.or_end_dt = None
        self.long_taken = False
        self.short_taken = False
        self.range_skipped = False

    def _in_entry_window(self, t):
        sh, sm = (int(x) for x in self.entry_start.split(":"))
        eh, em = (int(x) for x in self.entry_cutoff.split(":"))
        mins = t.hour * 60 + t.minute
        return sh * 60 + sm <= mins <= eh * 60 + em

    def on_bar(self, bar):
        dt = bar["dt"]
        if self.or_end_dt is None:
            self.or_end_dt = dt + timedelta(minutes=self.or_minutes)

        # Phase 1: build the opening range.
        if dt < self.or_end_dt:
            self.or_high = bar["high"] if self.or_high is None else max(self.or_high, bar["high"])
            self.or_low = bar["low"] if self.or_low is None else min(self.or_low, bar["low"])
            return None

        # Validate the range once.
        if not self.or_done:
            self.or_done = True
            if self.or_high is None or self.or_low is None:
                self.range_skipped = True
            elif (self.or_high - self.or_low) > self.max_or_points:
                self.range_skipped = True
                return {"skip": True, "direction": "both",
                        "reason": f"OR too wide {self.or_high - self.or_low:.2f}"}

        if self.range_skipped or not self._in_entry_window(dt.time()):
            return None

        close = bar["close"]
        or_mid = (self.or_high + self.or_low) / 2.0

        if close > self.or_high + self.tick_size and not self.long_taken:
            if self.one_trade_per_side:
                self.long_taken = True
            stop = or_mid if self.stop_mode == "or_mid" else self.or_low
            if close - stop > self.max_stop_points:
                return {"skip": True, "direction": "long", "reason": "stop too wide"}
            return {"direction": "long", "entry_ref": close, "stop": stop,
                    "reason": f"break above OR high {self.or_high:.2f}"}

        if close < self.or_low - self.tick_size and not self.short_taken:
            if self.one_trade_per_side:
                self.short_taken = True
            stop = or_mid if self.stop_mode == "or_mid" else self.or_high
            if stop - close > self.max_stop_points:
                return {"skip": True, "direction": "short", "reason": "stop too wide"}
            return {"direction": "short", "entry_ref": close, "stop": stop,
                    "reason": f"break below OR low {self.or_low:.2f}"}

        return None


if __name__ == "__main__":
    # Smoke test: confirm the refactor to StrategyBase didn't change behavior.
    from datetime import datetime, timedelta

    strat = ORB({"or_minutes": 15, "max_or_points": 45.0, "tick_size": 0.25})
    assert strat.name == "ORB"
    assert strat.config["or_minutes"] == 15
    assert isinstance(strat, StrategyBase)

    strat.reset_session()
    base_dt = datetime(2026, 8, 8, 9, 0)
    bars = [
        {"dt": base_dt, "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5},
        {"dt": base_dt + timedelta(minutes=5), "open": 100.5, "high": 102.0, "low": 100.0, "close": 101.5},
        {"dt": base_dt + timedelta(minutes=10), "open": 101.5, "high": 103.0, "low": 101.0, "close": 102.5},
        {"dt": base_dt + timedelta(minutes=15), "open": 103.0, "high": 106.0, "low": 102.5, "close": 105.5},
    ]
    signals = [strat.on_bar(b) for b in bars]
    breakout = [s for s in signals if s and not s.get("skip")]
    assert breakout, f"expected a breakout signal, got {signals}"
    assert breakout[0]["direction"] == "long"
    print("strategy_orb.py smoke test OK —", breakout[0])
