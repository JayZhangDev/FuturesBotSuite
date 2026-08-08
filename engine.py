r"""
Backtest engine.

The one job that matters: simulate a strategy honestly, never letting it see
the future. Two structural defenses against lookahead:

  1) ENTRY FILL AT NEXT BAR'S OPEN.
     When a strategy signals on bar N (which it can only do once bar N is
     complete, i.e. we know its close), we do NOT fill at bar N's close.
     We fill at bar N+1's OPEN — the first price actually tradeable after the
     decision. This is the single most common backtest lie, fixed by design.

  2) STOP-BEFORE-TARGET on ambiguous bars.
     If a single bar's range touches both the stop and the target, we assume
     the STOP hit first. Pessimistic on purpose — a backtest should round
     against you, not for you.

Costs (commission + slippage) are applied on every fill, both sides.

Strategy contract (same as your FuturesBot strategy.py):
    reset_session()
    on_bar(bar_dict) -> signal | None
        signal = {"direction":"long"|"short", "entry_ref":float, "stop":float,
                  "reason":str}
        or {"skip":True, ...} (logged, no trade)

findstr verification tag: BACKTESTER-ENGINE-V1-2026-08
"""


class BacktestConfig:
    """Everything the engine needs to know about the instrument + costs."""
    def __init__(self, point_value=5.0, tick_size=0.25,
                 commission_rt=1.40, slippage_ticks=1,
                 target_r=2.0, risk_dollars=250.0,
                 max_contracts=5, flat_time="14:55"):
        self.point_value = point_value       # $ per point per contract
        self.tick_size = tick_size
        self.commission_rt = commission_rt    # round-trip $ per contract
        self.slippage_ticks = slippage_ticks  # ticks lost per side
        self.target_r = target_r              # profit target as multiple of risk
        self.risk_dollars = risk_dollars      # $ risked per trade (sizing)
        self.max_contracts = max_contracts
        self.flat_time = flat_time            # force-close time "HH:MM"

    @property
    def slip(self):
        return self.slippage_ticks * self.tick_size


def _time_ge(t, hhmm):
    h, m = (int(x) for x in hhmm.split(":"))
    return (t.hour, t.minute) >= (h, m)


class Engine:
    def __init__(self, strategy, cfg):
        self.strategy = strategy
        self.cfg = cfg
        self.trades = []          # closed trades across the whole run
        self.position = None
        self._pending = None      # signal waiting to fill at next bar's open

    # -- position sizing: how many contracts to risk ~risk_dollars ----------
    def _size(self, entry, stop):
        risk_points = abs(entry - stop)
        if risk_points <= 0:
            return 0
        per_contract_risk = risk_points * self.cfg.point_value
        qty = int(self.cfg.risk_dollars // per_contract_risk)
        return max(0, min(qty, self.cfg.max_contracts))

    # -- fill the entry that was queued last bar ----------------------------
    def _open_from_pending(self, bar):
        sig = self._pending
        self._pending = None
        d = 1 if sig["direction"] == "long" else -1

        # Fill at THIS bar's open (this bar is N+1 relative to the signal).
        entry = bar.open + d * self.cfg.slip     # pay slippage entering
        stop = sig["stop"]
        qty = self._size(entry, stop)
        if qty < 1:
            return  # too small to size — skip, no trade

        risk_points = abs(entry - stop)
        target = entry + d * risk_points * self.cfg.target_r
        self.position = {
            "dir": d, "dir_label": sig["direction"], "qty": qty,
            "entry": entry, "stop": stop, "target": target,
            "entry_dt": bar.dt, "reason": sig.get("reason", ""),
            "risk_dollars": risk_points * self.cfg.point_value * qty,
        }

    # -- check whether an open position exits on this bar -------------------
    def _check_exit(self, bar, force_flat):
        p = self.position
        d = p["dir"]
        if d == 1:
            stop_hit = bar.low <= p["stop"]
            tgt_hit = bar.high >= p["target"]
        else:
            stop_hit = bar.high >= p["stop"]
            tgt_hit = bar.low <= p["target"]

        if stop_hit:                       # pessimistic: stop wins ties
            self._close(bar, p["stop"], "stop")
        elif tgt_hit:
            self._close(bar, p["target"], "target")
        elif force_flat:
            self._close(bar, bar.close, "eod_flat")

    def _close(self, bar, raw_exit, reason):
        p = self.position
        d = p["dir"]
        exit_price = raw_exit - d * self.cfg.slip   # pay slippage exiting
        points = (exit_price - p["entry"]) * d
        gross = points * self.cfg.point_value * p["qty"]
        pnl = gross - self.cfg.commission_rt * p["qty"]
        self.trades.append({
            "dir": p["dir_label"], "qty": p["qty"],
            "entry_dt": p["entry_dt"], "exit_dt": bar.dt,
            "entry": p["entry"], "exit": exit_price,
            "stop": p["stop"], "target": p["target"],
            "pnl": round(pnl, 2), "reason": reason, "note": p["reason"],
        })
        self.position = None

    # -- run one session ----------------------------------------------------
    def run_session(self, bars):
        self.strategy.reset_session()
        self.position = None
        self._pending = None

        for i, bar in enumerate(bars):
            force = _time_ge(bar.dt.time(), self.cfg.flat_time)

            # 1) manage an open position on THIS bar
            if self.position:
                self._check_exit(bar, force_flat=force)

            # 2) a signal queued last bar fills at THIS bar's open
            #    (only if we're now flat and not past flat-time)
            if self.position is None and self._pending and not force:
                self._open_from_pending(bar)

            # 3) ask the strategy about THIS bar -> queue for NEXT bar's open
            if self.position is None and self._pending is None and not force:
                sig = self.strategy.on_bar(bar.as_dict())
                if sig and not sig.get("skip"):
                    self._pending = sig
                # skips are simply ignored here (loader/engine stay quiet);
                # the FuturesBot logger handles skip logging separately.

        # end of session: force-close anything still open at last bar
        if self.position and bars:
            self._close(bars[-1], bars[-1].close, "eod_flat")
        self._pending = None

    # -- run many sessions --------------------------------------------------
    def run(self, sessions):
        for _day, bars in sessions:
            self.run_session(bars)
        return self.trades
