import os
import time
import threading

import pandas as pd
import requests

BASE_URL = "https://api.twelvedata.com/time_series"

CACHE_SECONDS = int(os.getenv("DATA_CACHE_SECONDS", "55"))
RATE_LIMIT_COOLDOWN = 300

_cache_lock = threading.Lock()
_cache = {}
_blocked_until = 0


def fetch_gold_bars(interval="5min", outputsize=150):
    global _blocked_until

    key = os.getenv("TWELVEDATA_API_KEY")

    if not key:
        raise RuntimeError(
            "کلید TWELVEDATA_API_KEY تنظیم نشده است."
        )

    symbol = os.getenv("GOLD_SYMBOL", "XAU/USD")
    cache_key = (symbol, interval, outputsize)

    with _cache_lock:
        now = time.monotonic()
        cached = _cache.get(cache_key)

        if cached and now - cached["time"] < CACHE_SECONDS:
            return cached["data"].copy()

        if now < _blocked_until:
            remaining = max(1, int(_blocked_until - now))
            raise RuntimeError(
                f"محدودیت درخواست فعال است؛ {remaining} ثانیه باقی مانده."
            )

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

        if response.status_code == 429:
            with _cache_lock:
                _blocked_until = (
                    time.monotonic() + RATE_LIMIT_COOLDOWN
                )

            raise RuntimeError(
                "محدودیت درخواست Twelve Data فعال شد؛ "
                "درخواست‌ها برای ۵ دقیقه متوقف شدند."
            )

        response.raise_for_status()

    except requests.RequestException as exc:
        if getattr(exc.response, "status_code", None) == 429:
            with _cache_lock:
                _blocked_until = (
                    time.monotonic() + RATE_LIMIT_COOLDOWN
                )

        raise RuntimeError(
            f"خطا در اتصال به منبع داده: {exc}"
        ) from exc

    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError(
            "پاسخ JSON منبع داده معتبر نیست."
        ) from exc

    if not isinstance(payload, dict) or "values" not in payload:
        message = (
            payload.get("message", "داده کندل دریافت نشد.")
            if isinstance(payload, dict)
            else "پاسخ نامعتبر از منبع داده."
        )

        lower_message = str(message).lower()

        if any(
            word in lower_message
            for word in (
                "rate limit",
                "api credits",
                "credits",
                "too many requests",
            )
        ):
            with _cache_lock:
                _blocked_until = (
                    time.monotonic() + RATE_LIMIT_COOLDOWN
                )

        raise RuntimeError(f"خطای Twelve Data: {message}")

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

    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(
            df[col],
            errors="coerce",
        )

    if "volume" in df.columns:
        df["volume"] = pd.to_numeric(
            df["volume"],
            errors="coerce",
        )

    df["datetime"] = pd.to_datetime(
        df["datetime"],
        utc=True,
        errors="coerce",
    )

    df = df.dropna(subset=required)

    df = (
        df.sort_values("datetime")
        .drop_duplicates(
            subset=["datetime"],
            keep="last",
        )
        .reset_index(drop=True)
    )

    if df.empty:
        raise RuntimeError(
            "هیچ کندل معتبری دریافت نشد."
        )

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
            "تمام کندل‌های دریافتی نامعتبر بودند."
        )

    with _cache_lock:
        _cache[cache_key] = {
            "data": df.copy(),
            "time": time.monotonic(),
        }

    return df.copy()
