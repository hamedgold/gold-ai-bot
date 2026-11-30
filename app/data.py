
import os
import time
import threading
import requests
import pandas as pd

BASE_URL = "https://api.twelvedata.com/time_series"

# کش داده: جلوگیری از درخواست‌های تکراری
CACHE_SECONDS = 55

# توقف موقت درخواست‌ها پس از محدودیت API
RATE_LIMIT_COOLDOWN = 300

_cache_lock = threading.Lock()
_cached_df = None
_last_fetch_time = 0
_last_cache_key = None
_blocked_until = 0


def fetch_gold_bars(interval="1min", outputsize=150):
    global _cached_df
    global _last_fetch_time
    global _last_cache_key
    global _blocked_until

    key = os.getenv("TWELVEDATA_API_KEY")

    if not key:
        raise RuntimeError(
            "کلید TWELVEDATA_API_KEY تنظیم نشده است."
        )

    symbol = os.getenv("GOLD_SYMBOL", "XAU/USD")
    cache_key = (key, symbol, interval, outputsize)

    with _cache_lock:
        now = time.monotonic()

        # استفاده از کش معتبر
        if (
            _cached_df is not None
            and _last_cache_key == cache_key
            and now - _last_fetch_time < CACHE_SECONDS
        ):
            return _cached_df.copy()

        # جلوگیری از درخواست پشت سر هم پس از محدودیت API
        if now < _blocked_until:
            remaining = int(_blocked_until - now)

            raise RuntimeError(
                f"درخواست API موقتاً متوقف است. "
                f"زمان باقی‌مانده: {remaining} ثانیه."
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

            # تشخیص محدودیت درخواست
            if response.status_code == 429:
                _blocked_until = (
                    time.monotonic() + RATE_LIMIT_COOLDOWN
                )

                raise RuntimeError(
                    "محدودیت درخواست Twelve Data فعال شد. "
                    "درخواست‌ها برای ۵ دقیقه متوقف شدند."
                )

            response.raise_for_status()

        except requests.RequestException as exc:
            if (
                getattr(exc.response, "status_code", None)
                == 429
            ):
                _blocked_until = (
                    time.monotonic() + RATE_LIMIT_COOLDOWN
                )

                raise RuntimeError(
                    "محدودیت API فعال شد؛ درخواست‌ها متوقف شدند."
                ) from exc

            raise RuntimeError(
                f"خطا در اتصال به منبع داده: {exc}"
            ) from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError(
                "پاسخ منبع داده JSON معتبر نیست."
            ) from exc

        # بررسی خطاهای اعلام‌شده توسط Twelve Data
        if (
            not isinstance(payload, dict)
            or "values" not in payload
        ):
            message = (
                payload.get(
                    "message",
                    "داده کندل دریافت نشد."
                )
                if isinstance(payload, dict)
                else "پاسخ نامعتبر از منبع داده."
            )

            lower_message = str(message).lower()

            if any(word in lower_message for word in [
                "rate limit",
                "api credits",
                "credits",
                "too many requests",
            ]):
                _blocked_until = (
                    time.monotonic() + RATE_LIMIT_COOLDOWN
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

        # تبدیل زمان به UTC
        df["datetime"] = pd.to_datetime(
            df["datetime"],
            utc=True,
            errors="coerce"
        )

        # حذف اطلاعات ناقص
        df = df.dropna(subset=required)

        # حذف کندل تکراری و مرتب‌سازی
        df = (
            df.sort_values("datetime")
            .drop_duplicates(
                subset=["datetime"],
                keep="last"
            )
            .reset_index(drop=True)
        )

        if df.empty:
            raise RuntimeError(
                "هیچ کندل معتبری دریافت نشد."
            )

        # بررسی محدوده قیمت‌ها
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

        # ذخیره فقط داده معتبر
        _cached_df = df.copy()
        _last_fetch_time = time.monotonic()
        _last_cache_key = cache_key

        return df.copy()
