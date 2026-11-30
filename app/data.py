
import os
import time
import threading
import requests
import pandas as pd

BASE_URL = "https://api.twelvedata.com/time_series"

# جلوگیری از درخواست تکراری به Twelve Data
CACHE_SECONDS = 240
_cache_lock = threading.Lock()
_cached_df = None
_last_fetch_time = 0


def fetch_gold_bars(interval="5min", outputsize=150):
    global _cached_df, _last_fetch_time

    with _cache_lock:
        now = time.monotonic()

        if (
            _cached_df is not None
            and now - _last_fetch_time < CACHE_SECONDS
        ):
            return _cached_df.copy()

        key = os.getenv("TWELVEDATA_API_KEY")

        if not key:
            raise RuntimeError(
                "کلید TWELVEDATA_API_KEY تنظیم نشده است."
            )

        try:
            response = requests.get(
                BASE_URL,
                params={
                    "symbol": os.getenv("GOLD_SYMBOL", "XAU/USD"),
                    "interval": interval,
                    "outputsize": outputsize,
                    "apikey": key,
                    "format": "JSON",
                    "timezone": "UTC",
                },
                timeout=20,
            )

            response.raise_for_status()
            payload = response.json()

        except requests.RequestException as exc:
            raise RuntimeError(
                f"خطا در اتصال به منبع داده: {exc}"
            ) from exc

        if "values" not in payload:
            message = payload.get(
                "message",
                payload.get("status", "داده کندل دریافت نشد.")
            )
            raise RuntimeError(
                f"خطای Twelve Data: {message}"
            )

        df = pd.DataFrame(payload["values"])

        required = [
            "datetime", "open", "high", "low", "close"
        ]

        if any(col not in df.columns for col in required):
            raise RuntimeError(
                "ساختار اطلاعات دریافتی معتبر نیست."
            )

        for col in ["open", "high", "low", "close"]:
            df[col] = pd.to_numeric(
                df[col], errors="coerce"
            )

        # همه زمان‌ها به UTC تبدیل می‌شوند.
        df["datetime"] = pd.to_datetime(
            df["datetime"],
            utc=True,
            errors="coerce"
        )

        df = df.dropna(
            subset=required
        )

        df = (
            df.sort_values("datetime")
            .drop_duplicates(subset=["datetime"])
            .reset_index(drop=True)
        )

        if df.empty:
            raise RuntimeError(
                "داده معتبر از بازار دریافت نشد."
            )

        _cached_df = df.copy()
        _last_fetch_time = time.monotonic()

        return df.copy()
