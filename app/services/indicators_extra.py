"""Extended technical indicators.

All functions are pure (no I/O, no look-ahead) and operate on a DataFrame
with columns: timestamp, open, high, low, close, volume. Each indicator
returns either a Series aligned to the input index or a dict of scalars.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from ta.trend import EMAIndicator, MACD, ADXIndicator, SMAIndicator
from ta.momentum import RSIIndicator
from ta.volatility import BollingerBands, AverageTrueRange
from ta.volume import VolumeWeightedAveragePrice


def _ensure(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    for c in ("open", "high", "low", "close", "volume"):
        if c not in d.columns:
            raise ValueError(f"missing column: {c}")
    return d


def sma(series: pd.Series, window: int) -> pd.Series:
    return series.rolling(window=window, min_periods=window).mean()


def ema(series: pd.Series, window: int) -> pd.Series:
    return EMAIndicator(close=series, window=window).ema_indicator()


def rsi(close: pd.Series, window: int = 14) -> pd.Series:
    return RSIIndicator(close=close, window=window).rsi()


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> dict:
    m = MACD(close=close, window_fast=fast, window_slow=slow, window_sign=signal)
    return {
        "macd": m.macd(),
        "signal": m.macd_signal(),
        "histogram": m.macd_diff(),
    }


def bollinger(close: pd.Series, window: int = 20, std: float = 2.0) -> dict:
    bb = BollingerBands(close=close, window=window, window_dev=std)
    return {
        "upper": bb.bollinger_hband(),
        "middle": bb.bollinger_mavg(),
        "lower": bb.bollinger_lband(),
        "width": bb.bollinger_wband(),
        "pct_b": bb.bollinger_pband(),
    }


def vwap(df: pd.DataFrame) -> pd.Series:
    # Session-resetting VWAP
    d = _ensure(df)
    d["_date"] = pd.to_datetime(d["timestamp"]).dt.date
    tp = (d["high"] + d["low"] + d["close"]) / 3
    tpv = tp * d["volume"]
    cum_tpv = tpv.groupby(d["_date"]).cumsum()
    cum_vol = d["volume"].groupby(d["_date"]).cumsum().replace(0, np.nan)
    return cum_tpv / cum_vol


def atr(df: pd.DataFrame, window: int = 14) -> pd.Series:
    d = _ensure(df)
    return AverageTrueRange(high=d["high"], low=d["low"], close=d["close"], window=window).average_true_range()


def adx(df: pd.DataFrame, window: int = 14) -> dict:
    d = _ensure(df)
    a = ADXIndicator(high=d["high"], low=d["low"], close=d["close"], window=window)
    return {
        "adx": a.adx(),
        "plus_di": a.adx_pos(),
        "minus_di": a.adx_neg(),
    }


def supertrend(df: pd.DataFrame, period: int = 10, multiplier: float = 3.0) -> dict:
    """Supertrend (no look-ahead): uses ATR of ``period`` and HL2 basis."""
    d = _ensure(df)
    atr_s = atr(d, window=period)
    hl2 = (d["high"] + d["low"]) / 2
    upper_band = hl2 + multiplier * atr_s
    lower_band = hl2 - multiplier * atr_s

    st = pd.Series(index=d.index, dtype=float)
    direction = pd.Series(index=d.index, dtype=int)  # 1 up, -1 down

    # iterative, causal
    prev_upper = None
    prev_lower = None
    prev_st = None
    prev_dir = 1
    for i in range(len(d)):
        ub = upper_band.iloc[i]
        lb = lower_band.iloc[i]
        close = d["close"].iloc[i]
        if prev_upper is None:
            cur_upper = ub
            cur_lower = lb
        else:
            cur_upper = min(ub, prev_upper) if close <= prev_upper else ub
            cur_lower = max(lb, prev_lower) if close >= prev_lower else lb
        if prev_st is None:
            dir_ = 1 if close > cur_lower else -1
        else:
            if prev_dir == 1:
                dir_ = -1 if close < cur_lower else 1
            else:
                dir_ = 1 if close > cur_upper else -1
        st_val = cur_lower if dir_ == 1 else cur_upper
        st.iloc[i] = st_val
        direction.iloc[i] = dir_
        prev_upper = cur_upper
        prev_lower = cur_lower
        prev_st = st_val
        prev_dir = dir_

    return {"supertrend": st, "direction": direction}


def volume_analysis(df: pd.DataFrame, window: int = 20) -> dict:
    d = _ensure(df)
    vol = d["volume"].astype(float)
    avg = vol.rolling(window=window, min_periods=window).mean()
    rel = vol / avg.replace(0, np.nan)
    # OBV
    obv = (np.sign(d["close"].diff().fillna(0)) * vol).cumsum()
    return {
        "avg_volume": avg,
        "relative_volume": rel,
        "obv": obv,
    }


def add_all_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy of df with all indicator columns appended (no look-ahead)."""
    d = _ensure(df).copy()
    close = d["close"]
    d["sma20"] = sma(close, 20)
    d["sma50"] = sma(close, 50)
    d["ema20"] = ema(close, 20)
    d["ema50"] = ema(close, 50)
    d["rsi14"] = rsi(close, 14)
    m = macd(close)
    d["macd"] = m["macd"]
    d["macd_signal"] = m["signal"]
    d["macd_hist"] = m["histogram"]
    bb = bollinger(close)
    d["bb_upper"] = bb["upper"]
    d["bb_middle"] = bb["middle"]
    d["bb_lower"] = bb["lower"]
    d["bb_width"] = bb["width"]
    d["bb_pct_b"] = bb["pct_b"]
    d["vwap"] = vwap(d)
    d["atr14"] = atr(d, 14)
    ad = adx(d, 14)
    d["adx14"] = ad["adx"]
    d["plus_di"] = ad["plus_di"]
    d["minus_di"] = ad["minus_di"]
    st = supertrend(d, 10, 3.0)
    d["supertrend"] = st["supertrend"]
    d["supertrend_dir"] = st["direction"]
    va = volume_analysis(d, 20)
    d["avg_volume_20"] = va["avg_volume"]
    d["relative_volume"] = va["relative_volume"]
    d["obv"] = va["obv"]
    return d


def latest_indicators(df: pd.DataFrame) -> dict:
    """Latest (last row) indicator snapshot, NaN -> None."""
    if df is None or len(df) == 0:
        return {}
    d = add_all_indicators(df)
    last = d.iloc[-1]

    def _v(col):
        val = last.get(col)
        if val is None:
            return None
        try:
            if pd.isna(val):
                return None
        except (TypeError, ValueError):
            pass
        if isinstance(val, (np.integer,)):
            return int(val)
        if isinstance(val, (np.floating,)):
            return round(float(val), 4)
        return val

    return {
        "sma20": _v("sma20"),
        "sma50": _v("sma50"),
        "ema20": _v("ema20"),
        "ema50": _v("ema50"),
        "rsi14": _v("rsi14"),
        "macd": _v("macd"),
        "macd_signal": _v("macd_signal"),
        "macd_hist": _v("macd_hist"),
        "bb_upper": _v("bb_upper"),
        "bb_middle": _v("bb_middle"),
        "bb_lower": _v("bb_lower"),
        "bb_width": _v("bb_width"),
        "bb_pct_b": _v("bb_pct_b"),
        "vwap": _v("vwap"),
        "atr14": _v("atr14"),
        "adx14": _v("adx14"),
        "plus_di": _v("plus_di"),
        "minus_di": _v("minus_di"),
        "supertrend": _v("supertrend"),
        "supertrend_dir": _v("supertrend_dir"),
        "avg_volume_20": _v("avg_volume_20"),
        "relative_volume": _v("relative_volume"),
        "obv": _v("obv"),
        "close": _v("close"),
        "timestamp": str(last.get("timestamp")) if last.get("timestamp") is not None else None,
    }


def insufficient_history(df: pd.DataFrame, min_rows: int = 30) -> bool:
    return df is None or len(df) < min_rows
