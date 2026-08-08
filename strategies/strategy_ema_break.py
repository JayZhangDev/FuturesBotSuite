r"""
EMA crossover breakout, with a volume-confirmation filter.

IMPORTANT — proxy, not real volume: data_loader.py's Bar only carries
dt/open/high/low/close (that's the exact recorder CSV shape — see
data_loader.py's module docstring). There is no volume column in this
pipeline. orderflow.py computes real volume/delta, but only from raw
trade-level data via a separate resampling path that never touches
Engine's per-bar loop. So "volume confirmation" here is a bar-RANGE proxy:
a break bar with an above-average range is treated as a stand-in for an
above-average-volume bar. It is a heuristic, not a measurement of actual
participation — if you wire in real volume later (e.g. by extending
data_loader.Bar), replace _range_confirmed() with a real volume check.

Mechanics: maintains fast/slow EMAs incrementally (the standard recursive
formula, seeded by the first close of the session), detects a crossover
event, and requires the crossing bar's range to exceed min_range_ratio
times the average range of the prior vol_lookback bars before firing.

All state (EMAs, range history, taken-flags) resets every session, matching
ORB's and BBFade's per-session-independence design.

findstr verification tag: BACKTESTER-EMABREAK-V1-2026-08
"""

from collections import deque

from strategies.base import StrategyBase


class EMABreak(StrategyBase):
    NAME = "EMA_BREAK"

    def __init__(self, config: dict = None):
        config = config or {}
        self.fast_period = config.get("fast_period", 9)
        self.slow_period = config.get("slow_period", 21)
        self.vol_lookback = config.get("vol_lookback", 20)
        self.min_range_ratio = config.get("min_range_ratio", 1.3)
        self.stop_range_mult = config.get("stop_range_mult", 1.5)
        self.tick_size = config.get("tick_size", 0.25)
        self.one_trade_per_side = config.get("one_trade_per_side", True)
        super().__init__(config)
        self.reset_session()

    def reset_session(self):
        self.fast_ema = None
        self.slow_ema = None
        self.prev_fast = None
        self.prev_slow = None
        self._ranges = deque(maxlen=self.vol_lookback)
        self.long_taken = False
        self.short_taken = False

    @staticmethod
    def _ema_step(prev_ema, close, period):
        alpha = 2.0 / (period + 1)
        if prev_ema is None:
            return close
        return alpha * close + (1 - alpha) * prev_ema

    def _range_confirmed(self, bar_range):
        if len(self._ranges) < self.vol_lookback:
            return False  # not enough history to judge "above average" yet
        avg_range = sum(self._ranges) / len(self._ranges)
        if avg_range <= 0:
            return False
        return (bar_range / avg_range) >= self.min_range_ratio

    def on_bar(self, bar):
        close = bar["close"]
        bar_range = bar["high"] - bar["low"]

        self.prev_fast, self.prev_slow = self.fast_ema, self.slow_ema
        self.fast_ema = self._ema_step(self.fast_ema, close, self.fast_period)
        self.slow_ema = self._ema_step(self.slow_ema, close, self.slow_period)

        confirmed = self._range_confirmed(bar_range)
        avg_range = (sum(self._ranges) / len(self._ranges)) if self._ranges else bar_range
        self._ranges.append(bar_range)

        # Need a real previous EMA pair to detect a cross (not the seed bar).
        if self.prev_fast is None or self.prev_slow is None:
            return None

        bullish_cross = self.prev_fast <= self.prev_slow and self.fast_ema > self.slow_ema
        bearish_cross = self.prev_fast >= self.prev_slow and self.fast_ema < self.slow_ema

        if bullish_cross and confirmed and not self.long_taken:
            if self.one_trade_per_side:
                self.long_taken = True
            stop = close - self.stop_range_mult * avg_range
            return {"direction": "long", "entry_ref": close, "stop": stop,
                    "reason": f"EMA{self.fast_period}>EMA{self.slow_period} cross, "
                              f"range {bar_range:.2f} vs avg {avg_range:.2f}"}

        if bearish_cross and confirmed and not self.short_taken:
            if self.one_trade_per_side:
                self.short_taken = True
            stop = close + self.stop_range_mult * avg_range
            return {"direction": "short", "entry_ref": close, "stop": stop,
                    "reason": f"EMA{self.fast_period}<EMA{self.slow_period} cross, "
                              f"range {bar_range:.2f} vs avg {avg_range:.2f}"}

        return None


if __name__ == "__main__":
    from datetime import datetime, timedelta

    strat = EMABreak({"fast_period": 3, "slow_period": 6, "vol_lookback": 4,
                       "min_range_ratio": 1.2, "tick_size": 0.25})
    assert strat.name == "EMA_BREAK"
    assert isinstance(strat, StrategyBase)

    strat.reset_session()
    base_dt = datetime(2026, 8, 8, 9, 0)
    # Flat/quiet bars to build up EMA + range history, then a strong up move
    # with a wide range bar to trigger a confirmed bullish cross.
    closes = [100.0, 100.0, 100.0, 100.0, 100.0, 100.0, 103.0, 106.0]
    signals = []
    for i, c in enumerate(closes):
        rng = 0.5 if i < 6 else 3.0
        bar = {"dt": base_dt + timedelta(minutes=5 * i),
               "open": c - rng / 2, "high": c + rng / 2, "low": c - rng / 2, "close": c}
        signals.append(strat.on_bar(bar))

    fired = [s for s in signals if s]
    assert fired, f"expected a confirmed cross signal, got {signals}"
    assert fired[0]["direction"] == "long", fired[0]
    print("strategies/strategy_ema_break.py smoke test OK —", fired[0])
