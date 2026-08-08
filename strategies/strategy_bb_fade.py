r"""
Bollinger Band mean-reversion ("fade the extremes") strategy.

Tracks a rolling window of closes per session. Once the window is full,
computes a mean and standard deviation and fades price when it closes
outside the resulting bands: short when close breaks above the upper band
(betting on reversion down), long when close breaks below the lower band
(betting on reversion up). This is the opposite bet from a breakout
strategy like ORB — it assumes the extreme won't hold.

The stop sits further out beyond the band (stop_std_mult additional
standard deviations past the entry), so a fade that keeps running against
you gets cut. Target is handled by the engine via BacktestConfig.target_r,
same as every other strategy in this suite.

Rolling state resets every session (reset_session), matching ORB's
per-session-independence design — a Bollinger window built from yesterday's
closes would be lookahead-adjacent noise bleeding across sessions.

findstr verification tag: BACKTESTER-BBFADE-V1-2026-08
"""

from collections import deque

from strategies.base import StrategyBase


class BBFade(StrategyBase):
    NAME = "BB_FADE"

    def __init__(self, config: dict = None):
        config = config or {}
        self.period = config.get("period", 20)
        self.num_std = config.get("num_std", 2.0)
        self.stop_std_mult = config.get("stop_std_mult", 1.0)
        self.tick_size = config.get("tick_size", 0.25)
        self.one_trade_per_side = config.get("one_trade_per_side", True)
        super().__init__(config)
        self.reset_session()

    def reset_session(self):
        self._closes = deque(maxlen=self.period)
        self.long_taken = False
        self.short_taken = False

    @staticmethod
    def _mean_std(values):
        n = len(values)
        mean = sum(values) / n
        var = sum((v - mean) ** 2 for v in values) / n
        return mean, var ** 0.5

    def on_bar(self, bar):
        close = bar["close"]
        self._closes.append(close)

        if len(self._closes) < self.period:
            return None  # not enough history yet this session

        mean, std = self._mean_std(self._closes)
        if std <= 0:
            return None  # flat/degenerate window — nothing to fade

        upper = mean + self.num_std * std
        lower = mean - self.num_std * std

        if close > upper + self.tick_size and not self.short_taken:
            if self.one_trade_per_side:
                self.short_taken = True
            stop = close + self.stop_std_mult * std
            return {"direction": "short", "entry_ref": close, "stop": stop,
                    "reason": f"fade above upper band {upper:.2f} (mean {mean:.2f})"}

        if close < lower - self.tick_size and not self.long_taken:
            if self.one_trade_per_side:
                self.long_taken = True
            stop = close - self.stop_std_mult * std
            return {"direction": "long", "entry_ref": close, "stop": stop,
                    "reason": f"fade below lower band {lower:.2f} (mean {mean:.2f})"}

        return None


if __name__ == "__main__":
    from datetime import datetime, timedelta

    strat = BBFade({"period": 5, "num_std": 1.0, "stop_std_mult": 1.0, "tick_size": 0.25})
    assert strat.name == "BB_FADE"
    assert isinstance(strat, StrategyBase)

    strat.reset_session()
    base_dt = datetime(2026, 8, 8, 9, 0)
    closes = [100.0, 100.2, 99.9, 100.1, 100.0, 108.0]  # last bar spikes hard above band
    signals = []
    for i, c in enumerate(closes):
        bar = {"dt": base_dt + timedelta(minutes=5 * i), "open": c, "high": c + 0.5,
               "low": c - 0.5, "close": c}
        signals.append(strat.on_bar(bar))

    fired = [s for s in signals if s]
    assert fired, f"expected a fade signal on the spike bar, got {signals}"
    assert fired[0]["direction"] == "short", fired[0]
    print("strategies/strategy_bb_fade.py smoke test OK —", fired[0])
