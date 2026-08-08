r"""
Strategy interface — the contract every strategy in this suite must honor.

This formalizes what strategy_orb.py already does; it does not invent a new
shape. Engine.run_session() (see engine.py) drives strategies exactly like
this:

    strategy.reset_session()                  # once per session/day
    for bar in session_bars:
        signal = strategy.on_bar(bar.as_dict())
        # signal is None (no action), {"skip": True, ...} (logged, no trade),
        # or {"direction": "long"|"short", "entry_ref": float, "stop": float,
        #     "reason": str}

Strategies are called ONE BAR AT A TIME, in order, with no visibility into
future bars — that's the engine's core lookahead defense (see engine.py's
module docstring). Any strategy that wants rolling indicators (EMA, Bollinger
Bands, etc.) must maintain that state incrementally across on_bar() calls
and reset it in reset_session(), the same way strategy_orb.ORB tracks
or_high/or_low/long_taken/short_taken per session.

A DataFrame-in/DataFrame-out vectorized interface was considered and rejected
for this base class: it doesn't match how Engine actually calls strategies,
and building an adapter was out of scope for Phase 1.

findstr verification tag: BACKTESTER-STRATEGYBASE-V1-2026-08
"""

from abc import ABC, abstractmethod


class StrategyBase(ABC):
    """
    Base class for all strategies.

    Subclasses must:
      - set a class attribute NAME (str)
      - implement reset_session() and on_bar(bar)
      - call super().__init__(config) from their own __init__, after they've
        parsed config into their own attributes (see strategy_orb.ORB for
        the reference pattern)
    """

    NAME = None

    def __init__(self, config: dict):
        if self.NAME is None:
            raise NotImplementedError(
                f"{type(self).__name__} must set a class attribute NAME")
        self._config = dict(config) if config else {}

    @property
    def name(self) -> str:
        """Strategy family name, used for logging/leaderboard grouping."""
        return self.NAME

    @property
    def config(self) -> dict:
        """A copy of the hyperparameters this instance was built with."""
        return dict(self._config)

    @abstractmethod
    def reset_session(self):
        """Called once at the start of each session/day. Clear all state."""
        raise NotImplementedError

    @abstractmethod
    def on_bar(self, bar: dict) -> dict | None:
        """
        Called once per bar, in chronological order, within a session.

        bar: dict with keys dt, open, high, low, close (see data_loader.Bar).
        Returns None (no action), {"skip": True, "reason": str, ...} to log
        a considered-but-declined setup, or a signal dict:
            {"direction": "long"|"short", "entry_ref": float,
             "stop": float, "reason": str}
        """
        raise NotImplementedError


if __name__ == "__main__":
    # Smoke test: a minimal conforming strategy that always skips.
    class _Noop(StrategyBase):
        NAME = "NOOP"

        def __init__(self, config):
            super().__init__(config)
            self.reset_session()

        def reset_session(self):
            self.seen = 0

        def on_bar(self, bar):
            self.seen += 1
            return None

    s = _Noop({"foo": 1})
    assert s.name == "NOOP"
    assert s.config == {"foo": 1}
    s.reset_session()
    assert s.on_bar({"dt": None, "open": 1, "high": 1, "low": 1, "close": 1}) is None
    assert s.seen == 1

    class _Unnamed(StrategyBase):
        def reset_session(self):
            pass

        def on_bar(self, bar):
            return None

    try:
        _Unnamed({})
    except NotImplementedError:
        pass
    else:
        raise AssertionError("subclass without NAME should have raised")

    try:
        class _Bad(StrategyBase):
            NAME = "BAD"
        _Bad({})
    except TypeError:
        pass  # ABC correctly refuses instantiation without on_bar/reset_session
    else:
        raise AssertionError("incomplete subclass should not be instantiable")

    print("strategies/base.py smoke test OK")
