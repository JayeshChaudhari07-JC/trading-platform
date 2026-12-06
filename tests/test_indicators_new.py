import pandas as pd
import numpy as np
from app.services.indicators_extra import (
    add_all_indicators, latest_indicators, insufficient_history,
    sma, ema, rsi, macd, bollinger, supertrend, adx, volume_analysis,
)


def _df(n=60):
    rng = np.random.default_rng(42)
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    high = close + rng.uniform(0, 2, n)
    low = close - rng.uniform(0, 2, n)
    open_ = close + rng.normal(0, 0.5, n)
    vol = rng.integers(1000, 5000, n)
    ts = pd.date_range("2024-01-01", periods=n, freq="15min")
    return pd.DataFrame({
        "timestamp": ts, "open": open_, "high": high, "low": low,
        "close": close, "volume": vol,
    })


def test_add_all_indicators_columns():
    df = _df()
    out = add_all_indicators(df)
    for c in ["sma20", "ema20", "rsi14", "macd", "bb_upper", "vwap", "atr14",
              "adx14", "supertrend", "relative_volume", "obv"]:
        assert c in out.columns


def test_latest_indicators_has_values():
    df = _df()
    snap = latest_indicators(df)
    assert snap["close"] is not None
    assert snap["rsi14"] is not None


def test_insufficient_history():
    df = _df(10)
    assert insufficient_history(df, 30) is True
    assert insufficient_history(_df(60), 30) is False


def test_no_lookahead_sma():
    df = _df()
    s = sma(df["close"], 5)
    # first 4 should be NaN
    assert s.iloc[:4].isna().all()
    assert not pd.isna(s.iloc[4])


def test_macd_keys():
    df = _df()
    m = macd(df["close"])
    assert set(m.keys()) == {"macd", "signal", "histogram"}


def test_bollinger_ordering():
    df = _df()
    bb = bollinger(df["close"])
    u = bb["upper"].dropna().iloc[-1]
    l = bb["lower"].dropna().iloc[-1]
    m = bb["middle"].dropna().iloc[-1]
    assert u > m > l


def test_supertrend_direction_values():
    df = _df()
    st = supertrend(df)
    assert set(st["direction"].dropna().unique()).issubset({-1, 1})


def test_volume_analysis():
    df = _df()
    va = volume_analysis(df)
    assert "relative_volume" in va
    assert "obv" in va


def test_rsi_range():
    df = _df()
    r = rsi(df["close"]).dropna()
    assert (r >= 0).all() and (r <= 100).all()
