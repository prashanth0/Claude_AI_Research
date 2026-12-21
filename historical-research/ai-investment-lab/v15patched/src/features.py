
import pandas as pd
import numpy as np

def normalize_yahoo(df):
    if isinstance(df.columns, pd.MultiIndex):
        if "Close" in df.columns.get_level_values(0):
            df = df.copy()
            df.columns = df.columns.get_level_values(0)
        elif "Close" in df.columns.get_level_values(1):
            df = df.copy()
            df.columns = df.columns.get_level_values(1)

    df = df.copy()
    df.index = pd.to_datetime(df.index)
    df = df.sort_index()

    if "Close" not in df.columns or "Volume" not in df.columns:
        raise ValueError("Missing Close or Volume")

    out = pd.DataFrame(index=df.index)
    out["close"] = pd.to_numeric(df["Close"], errors="coerce")
    out["volume"] = pd.to_numeric(df["Volume"], errors="coerce")
    out["ret_1"] = out["close"].pct_change()
    out["ret_20"] = out["close"].pct_change(20)
    out["ret_60"] = out["close"].pct_change(60)
    out["vol_20"] = out["ret_1"].rolling(20).std()
    out["sma_200"] = out["close"].rolling(200).mean()
    out["sma_200_gap"] = out["close"] / out["sma_200"] - 1
    out["volume_ratio20"] = out["volume"] / out["volume"].rolling(20).mean()
    out["high60_gap"] = out["close"] / out["close"].rolling(60).max() - 1
    return out
