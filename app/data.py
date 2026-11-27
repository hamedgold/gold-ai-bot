import os
import requests
import pandas as pd

BASE_URL = "https://api.twelvedata.com/time_series"

def fetch_gold_bars(interval="5min", outputsize=150):
    key = os.getenv("TWELVEDATA_API_KEY")

    if not key:
        raise RuntimeError("کلید TWELVEDATA_API_KEY تنظیم نشده است.")

    response = requests.get(
        BASE_URL,
        params={
            "symbol": os.getenv("GOLD_SYMBOL", "XAU/USD"),
            "interval": interval,
            "outputsize": outputsize,
            "apikey": key,
            "format": "JSON",
        },
        timeout=20,
    )

    response.raise_for_status()
    payload = response.json()

    if "values" not in payload:
        raise RuntimeError(
            payload.get("message", "داده کندل دریافت نشد.")
        )

    df = pd.DataFrame(payload["values"])

    for col in ["open", "high", "low", "close"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df["datetime"] = pd.to_datetime(df["datetime"])

    return df.sort_values("datetime").reset_index(drop=True)
