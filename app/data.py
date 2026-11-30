
import os
import time
import threading
import requests
import pandas as pd

BASE_URL = "https://api.twelvedata.com/time_series"

# کاهش درخواست‌های تکراری به Twelve Data
CACHE_SECONDS = 240

_cache_lock = threading.Lock()
_cached_df = None
_last_fetch_time = 0
_last_cache_key = None


def fetch_gold_bars(interval="5min", outputsize=150):
    global _cached_df, _last_fetch_time, _last_cache_key

    key = os.getenv("TWELVEDATA_API_KEY")

    if not key:
        raise RuntimeError(
            "کلید TWELVEDATA_API_KEY تنظیم نشده است."
        )

    symbol = os.getenv("GOLD_SYMBOL", "XAU/USD")
    cache_key = (symbol, interval, outputsize)

    with _cache_lock:
        now = time.monotonic()

        # استفاده از داده ذخیره‌شده در صورت معتبر بودن کش
        if (
            _cached_df is not None
            and _last_cache_key == cache_key
            and now - _last_fetch_time < CACHE_SECONDS
        ):
            return _cached_df.copy()

        try:
            response = requests.get(
                BASE_URL,
                params={
                    "symbol": symbol,
                    "interval": interval,
                    "outputsize": outputsize,
                    "apikey": key,
                    "format": "JSON",
                    "timezone": "UTC",
                },
                timeout=20,
            )

            response.raise_for_status()

            try:
                payload = response.json()
            except ValueError as exc:
                raise RuntimeError(
                    "پاسخ منبع داده JSON معتبر نیست."
                ) from exc

        except requests.RequestException as exc:
            raise RuntimeError(
                f"خطا در اتصال به منبع داده: {exc}"
            ) from exc

        if not isinstance(payload, dict) or "values" not in payload:
            message = (
                payload.get("message", "داده کندل دریافت نشد.")
                if isinstance(payload, dict)
                else "پاسخ نامعتبر از منبع داده دریافت شد."
            )

            raise RuntimeError(
                f"خطای Twelve Data: {message}"
            )

        df = pd.DataFrame(payload["values"])

        required = [
            "datetime",
            "open",
            "high",
            "low",
            "close",
        ]

        if any(col not in df.columns for col in required):
            raise RuntimeError(
                "ساختار اطلاعات دریافتی معتبر نیست."
            )

        # تبدیل قیمت‌ها به عدد
        for col in ["open", "high", "low", "close"]:
            df[col] = pd.to_numeric(
                df[col],
                errors="coerce"
            )

        # تبدیل زمان‌ها به UTC
        df["datetime"] = pd.to_datetime(
            df["datetime"],
            utc=True,
            errors="coerce"
        )

        # حذف ردیف‌های ناقص یا نامعتبر
        df = df.dropna(subset=required)

        # حذف کندل‌های تکراری و مرتب‌سازی زمانی
        df = (
            df.sort_values("datetime")
            .drop_duplicates(subset=["datetime"], keep="last")
            .reset_index(drop=True)
        )

        if df.empty:
            raise RuntimeError(
                "هیچ کندل معتبر از بازار دریافت نشد."
            )

        # بررسی اعتبار محدوده قیمت‌ها
        invalid = (
            (df["high"] < df["low"])
            | (df["high"] < df["open"])
            | (df["high"] < df["close"])
            | (df["low"] > df["open"])
            | (df["low"] > df["close"])
        )

        df = df.loc[~invalid].reset_index(drop=True)

        if df.empty:
            raise RuntimeError(
                "تمام کندل‌های دریافتی از نظر قیمت نامعتبر بودند."
            )

        _cached_df = df.copy()
        _last_fetch_time = time.monotonic()
        _last_cache_key = cache_key

        return df.copy()
