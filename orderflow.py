"""
orderflow.py
Orderflow analysis module for FuturesBotSuite.

Computes Cumulative Volume Delta (CVD), delta divergence, and absorption
signals from trade-level data. Designed to slot into strategy_orb.py as a
confirmation filter for breakout signals.

Expected input DataFrame (from Databento MBP-1 or trades dataset):
    columns: ['ts_event', 'price', 'size', 'side']
    where 'side' is 'B' (buyer aggressor) or 'A' (seller aggressor)
    Databento uses 'action' + 'side' — see load_databento_trades() below.
"""

from __future__ import annotations
import pandas as pd
import numpy as np
from dataclasses import dataclass


# ---------- Data prep ----------

def load_databento_trades(df: pd.DataFrame) -> pd.DataFrame:
    """
    Normalize a Databento trades DataFrame for orderflow analysis.
    Databento 'side' field: 'A' = aggressor sold (hit bid), 'B' = aggressor bought (lifted ask).
    """
    out = df.copy()
    # Signed size: +size for buyer-aggressor, -size for seller-aggressor
    out['signed_size'] = np.where(out['side'] == 'B', out['size'], -out['size'])
    out['ts_event'] = pd.to_datetime(out['ts_event'])
    return out


# ---------- Core metrics ----------

def compute_cvd(trades: pd.DataFrame, resample: str = '1min') -> pd.DataFrame:
    """
    Cumulative Volume Delta — running sum of (buyer-aggressor volume - seller-aggressor volume).
    Positive & rising = buyers in control. Negative & falling = sellers in control.
    Divergence with price = the interesting signal.
    """
    t = trades.set_index('ts_event')
    agg = t.resample(resample).agg(
        open=('price', 'first'),
        high=('price', 'max'),
        low=('price', 'min'),
        close=('price', 'last'),
        volume=('size', 'sum'),
        delta=('signed_size', 'sum'),
    )
    agg['cvd'] = agg['delta'].cumsum()
    return agg.dropna()


def detect_absorption(
    bar: pd.Series,
    volume_percentile: float,
    range_ticks: float,
    tick_size: float = 0.25,
) -> str | None:
    """
    Absorption = huge volume, tiny price range. Someone is eating the orders.
    Returns 'buy_absorption', 'sell_absorption', or None.

    - buy_absorption: heavy sell delta but price didn't drop → buyers absorbing supply (bullish)
    - sell_absorption: heavy buy delta but price didn't rise → sellers absorbing demand (bearish)
    """
    bar_range = (bar['high'] - bar['low']) / tick_size
    if bar['volume'] < volume_percentile or bar_range > range_ticks:
        return None
    if bar['delta'] < 0 and bar['close'] >= bar['open']:
        return 'buy_absorption'
    if bar['delta'] > 0 and bar['close'] <= bar['open']:
        return 'sell_absorption'
    return None


# ---------- Breakout confirmation ----------

@dataclass
class BreakoutConfirmation:
    confirmed: bool
    reason: str
    cvd_at_break: float
    delta_at_break: float
    volume_ratio: float  # break-bar volume / avg volume over lookback


def confirm_breakout(
    bars: pd.DataFrame,
    break_idx: int,
    direction: str,  # 'long' or 'short'
    volume_lookback: int = 20,
    min_volume_ratio: float = 1.5,
    require_cvd_agreement: bool = True,
) -> BreakoutConfirmation:
    """
    Filter for ORB breakouts. Call this from strategy_orb.py before entering.

    Confirms only if:
      1. Break bar volume > min_volume_ratio × average of prior N bars (real participation)
      2. Delta on break bar agrees with direction (buyers pushing on long, sellers on short)
      3. CVD trend agrees with direction (optional but recommended)

    Returns a BreakoutConfirmation object — check .confirmed.
    """
    if break_idx < volume_lookback:
        return BreakoutConfirmation(False, 'insufficient_history', 0.0, 0.0, 0.0)

    bar = bars.iloc[break_idx]
    prior = bars.iloc[break_idx - volume_lookback:break_idx]

    avg_vol = prior['volume'].mean()
    vol_ratio = bar['volume'] / avg_vol if avg_vol > 0 else 0.0

    # Rule 1: volume must be meaningfully above average
    if vol_ratio < min_volume_ratio:
        return BreakoutConfirmation(
            False, f'weak_volume_{vol_ratio:.2f}x', bar['cvd'], bar['delta'], vol_ratio
        )

    # Rule 2: delta must agree
    if direction == 'long' and bar['delta'] <= 0:
        return BreakoutConfirmation(
            False, 'delta_disagrees_long', bar['cvd'], bar['delta'], vol_ratio
        )
    if direction == 'short' and bar['delta'] >= 0:
        return BreakoutConfirmation(
            False, 'delta_disagrees_short', bar['cvd'], bar['delta'], vol_ratio
        )

    # Rule 3: CVD trend agreement
    if require_cvd_agreement:
        cvd_change = bar['cvd'] - prior['cvd'].iloc[0]
        if direction == 'long' and cvd_change <= 0:
            return BreakoutConfirmation(
                False, 'cvd_downtrend_on_long', bar['cvd'], bar['delta'], vol_ratio
            )
        if direction == 'short' and cvd_change >= 0:
            return BreakoutConfirmation(
                False, 'cvd_uptrend_on_short', bar['cvd'], bar['delta'], vol_ratio
            )

    return BreakoutConfirmation(True, 'confirmed', bar['cvd'], bar['delta'], vol_ratio)


# ---------- Divergence detection (for research / stats.py) ----------

def find_cvd_divergences(bars: pd.DataFrame, lookback: int = 20) -> pd.DataFrame:
    """
    Bearish divergence: price makes higher high, CVD makes lower high → weakening rally
    Bullish divergence: price makes lower low, CVD makes higher low → sellers exhausting

    Returns a DataFrame with 'divergence' column: 'bearish', 'bullish', or None.
    Useful for research/regime analysis, not necessarily direct entries.
    """
    df = bars.copy()
    df['price_hh'] = df['high'].rolling(lookback).max() == df['high']
    df['price_ll'] = df['low'].rolling(lookback).min() == df['low']
    df['cvd_hh'] = df['cvd'].rolling(lookback).max() == df['cvd']
    df['cvd_ll'] = df['cvd'].rolling(lookback).min() == df['cvd']

    df['divergence'] = None
    df.loc[df['price_hh'] & ~df['cvd_hh'], 'divergence'] = 'bearish'
    df.loc[df['price_ll'] & ~df['cvd_ll'], 'divergence'] = 'bullish'
    return df[['high', 'low', 'cvd', 'divergence']]


# ---------- Quick smoke test ----------

if __name__ == '__main__':
    # Synthetic test data
    rng = np.random.default_rng(42)
    n = 500
    ts = pd.date_range('2026-08-07 09:30', periods=n, freq='1s')
    price = 5800 + np.cumsum(rng.normal(0, 0.25, n))
    size = rng.integers(1, 10, n)
    side = rng.choice(['B', 'A'], n, p=[0.55, 0.45])  # slight buy bias

    trades = pd.DataFrame({'ts_event': ts, 'price': price, 'size': size, 'side': side})
    trades = load_databento_trades(trades)
    bars = compute_cvd(trades, resample='30s')

    print(bars.tail())
    print(f"\nFinal CVD: {bars['cvd'].iloc[-1]:.0f}")

    # Test breakout confirmation on the last bar as if it were a break
    conf = confirm_breakout(bars, len(bars) - 1, direction='long')
    print(f"\nBreakout check: {conf}")
