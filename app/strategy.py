
import pandas as pd
from zoneinfo import ZoneInfo

ATR_PERIOD = 14
SWING_LOOKBACK = 7
CANDLE_MINUTES = 5

STOP_BUFFER_ATR = 0.15
MIN_STOP_ATR = 0.25
MAX_STOP_ATR = 2.00

TP_R_MULTIPLES = {
    "tp1": 1.0,
    "tp2": 2.0,
    "tp3": 3.0,
    "tp4": 4.0,
}

IRAN_TZ = ZoneInfo("Asia/Tehran")
LONDON_TZ = ZoneInfo("Europe/London")
NEW_YORK_TZ = ZoneInfo("America/New_York")
TOKYO_TZ = ZoneInfo("Asia/Tokyo")


def _ema(series, period):
    return series.ewm(span=period, adjust=False).mean()


def _prepare_closed_data(df):
    """
    فقط کندل‌هایی را نگه می‌دارد که زمان پایانشان گذشته باشد.
    زمان دریافتی Twelve Data به‌عنوان زمان شروع کندل در نظر گرفته می‌شود.
    """

    if df is None or len(df) < 70:
        return None

    d = df.copy()

    required = ["open", "high", "low", "close", "datetime"]

    if any(col not in d.columns for col in required):
        return None

    d["datetime"] = pd.to_datetime(
        d["datetime"],
        utc=True,
        errors="coerce"
    )

    for col in ["open", "high", "low", "close"]:
        d[col] = pd.to_numeric(
            d[col],
            errors="coerce"
        )

    d = d.dropna(subset=required)

    d = (
        d.sort_values("datetime")
        .drop_duplicates(subset=["datetime"], keep="last")
        .reset_index(drop=True)
    )

    # حذف فقط کندل واقعاً در حال تشکیل
    now = pd.Timestamp.now(tz="UTC")

    candle_end = (
        d["datetime"]
        + pd.Timedelta(minutes=CANDLE_MINUTES)
    )

    d = d.loc[candle_end <= now].reset_index(drop=True)

    if len(d) < 70:
        return None

    # حذف کندل‌های دارای محدوده قیمت نامعتبر
    invalid = (
        (d["high"] < d["low"])
        | (d["high"] < d["open"])
        | (d["high"] < d["close"])
        | (d["low"] > d["open"])
        | (d["low"] > d["close"])
    )

    d = d.loc[~invalid].reset_index(drop=True)

    if len(d) < 70:
        return None

    return d


def _add_indicators(df):
    d = df.copy()

    d["ema20"] = _ema(d["close"], 20)
    d["ema60"] = _ema(d["close"], 60)

    prev_close = d["close"].shift(1)

    tr = pd.concat(
        [
            d["high"] - d["low"],
            (d["high"] - prev_close).abs(),
            (d["low"] - prev_close).abs(),
        ],
        axis=1
    ).max(axis=1)

    d["atr"] = tr.rolling(ATR_PERIOD).mean()

    return d


def _session_info(timestamp):
    """
    تشخیص سشن‌ها با ساعت محلی هر بازار.
    تغییر ساعت تابستانی لندن و نیویورک خودکار اعمال می‌شود.
    """

    timestamp = pd.Timestamp(timestamp)

    if timestamp.tzinfo is None:
        timestamp = timestamp.tz_localize("UTC")
    else:
        timestamp = timestamp.tz_convert("UTC")

    iran_time = timestamp.tz_convert(IRAN_TZ)
    iran_minutes = iran_time.hour * 60 + iran_time.minute

    preferred = (
        10 * 60 + 30 <= iran_minutes < 13 * 60 + 30
        or 16 * 60 <= iran_minutes < 18 * 60 + 30
    )

    tokyo = timestamp.tz_convert(TOKYO_TZ)
    london = timestamp.tz_convert(LONDON_TZ)
    new_york = timestamp.tz_convert(NEW_YORK_TZ)

    tokyo_active = 9 <= tokyo.hour < 18
    london_active = 8 <= london.hour < 17
    new_york_active = 8 <= new_york.hour < 17

    active = []

    if tokyo_active:
        active.append("آسیا")

    if london_active:
        active.append("لندن")

    if new_york_active:
        active.append("نیویورک")

    if not active:
        session = "خارج از ساعات اصلی سشن‌ها"
    else:
        session = " + ".join(active)

    return session, preferred


def _calculate_risk_levels(d, side, entry, atr):
    recent = d.iloc[-SWING_LOOKBACK:]
    signal = d.iloc[-1]

    buffer = STOP_BUFFER_ATR * atr

    if side == "BUY":
        anchor = min(
            float(signal["low"]),
            float(recent["low"].min())
        )

        stop = anchor - buffer
        risk = entry - stop

        anchor_type = "پشت کف کندل تأیید و ساختار اخیر"

    else:
        anchor = max(
            float(signal["high"]),
            float(recent["high"].max())
        )

        stop = anchor + buffer
        risk = stop - entry

        anchor_type = "پشت سقف کندل تأیید و ساختار اخیر"

    if risk <= 0 or atr <= 0:
        return None

    risk_atr = risk / atr

    # حد ضرر بیش از حد کوچک یا بزرگ پذیرفته نمی‌شود.
    if risk_atr < MIN_STOP_ATR:
        return None

    if risk_atr > MAX_STOP_ATR:
        return None

    return {
        "stop": float(stop),
        "risk": float(risk),
        "risk_atr": float(risk_atr),
        "stop_anchor": anchor_type,
    }


def _calculate_targets(entry, direction, risk):
    return {
        name: float(
            entry + direction * risk * multiple
        )
        for name, multiple in TP_R_MULTIPLES.items()
    }


def _range_info(d, atr):
    recent = d.iloc[-21:-1]

    high = float(recent["high"].max())
    low = float(recent["low"].min())

    width = high - low
    near_distance = 0.35 * atr

    close = float(d.iloc[-1]["close"])

    return {
        "high": high,
        "low": low,
        "near_high": high - near_distance <= close <= high + near_distance,
        "near_low": low - near_distance <= close <= low + near_distance,
        "width": width,
    }


def range_alert(df):
    d = _prepare_closed_data(df)

    if d is None:
        return None

    d = _add_indicators(d)

    last = d.iloc[-1]
    atr = float(last["atr"])

    if pd.isna(atr) or atr <= 0:
        return None

    r = _range_info(d, atr)

    if r["width"] < 0.7 * atr:
        return None

    if r["near_high"]:
        return {
            "side": "BUY",
            "level": r["high"],
            "time": str(last["datetime"]),
            "message": (
                "قیمت به سقف محدوده نزدیک شده؛ "
                "احتمال شکست صعودی را زیر نظر بگیر."
            ),
        }

    if r["near_low"]:
        return {
            "side": "SELL",
            "level": r["low"],
            "time": str(last["datetime"]),
            "message": (
                "قیمت به کف محدوده نزدیک شده؛ "
                "احتمال شکست نزولی را زیر نظر بگیر."
            ),
        }

    return None


def analyze(df):
    d = _prepare_closed_data(df)

    if d is None:
        return None

    d = _add_indicators(d)

    last = d.iloc[-1]
    prev = d.iloc[-2]
    prev2 = d.iloc[-3]

    atr = float(last["atr"])

    if pd.isna(atr) or atr <= 0:
        return None

    close = float(last["close"])
    op = float(last["open"])
    high = float(last["high"])
    low = float(last["low"])

    ema20 = float(last["ema20"])
    ema60 = float(last["ema60"])

    if pd.isna(ema20) or pd.isna(ema60):
        return None

    score_buy = 0
    score_sell = 0

    reasons_buy = []
    reasons_sell = []

    # 1. چیدمان EMAها؛ فقط عامل کمکی
    if ema20 > ema60:
        score_buy += 8
        reasons_buy.append("چیدمان صعودی EMA20 و EMA60")

    elif ema20 < ema60:
        score_sell += 8
        reasons_sell.append("چیدمان نزولی EMA20 و EMA60")

    # 2. شیب EMA20
    if last["ema20"] > prev["ema20"]:
        score_buy += 8
        reasons_buy.append("شیب صعودی EMA20")

    elif last["ema20"] < prev["ema20"]:
        score_sell += 8
        reasons_sell.append("شیب نزولی EMA20")

    # 3. ساختار سقف و کف
    if (
        last["high"] > prev["high"]
        and last["low"] > prev["low"]
    ):
        score_buy += 12
        reasons_buy.append("تشکیل سقف و کف بالاتر")

    if (
        last["high"] < prev["high"]
        and last["low"] < prev["low"]
    ):
        score_sell += 12
        reasons_sell.append("تشکیل سقف و کف پایین‌تر")

    # 4. محدوده بیست کندل قبلی
    recent = d.iloc[-21:-1]

    range_high = float(recent["high"].max())
    range_low = float(recent["low"].min())

    body = abs(close - op)
    bullish = close > op
    bearish = close < op

    upper_wick = high - max(close, op)
    lower_wick = min(close, op) - low

    # شکست سقف
    if close > range_high:
        score_buy += 25
        reasons_buy.append("شکست و بسته‌شدن بالای سقف محدوده")

    # شکست کاذب سقف
    elif (
        high > range_high
        and close <= range_high
        and upper_wick >= max(body * 0.7, 0.10 * atr)
    ):
        score_sell += 12
        reasons_sell.append("رد قیمت از سقف؛ احتمال شکست کاذب")

    # شکست کف
    if close < range_low:
        score_sell += 25
        reasons_sell.append("شکست و بسته‌شدن زیر کف محدوده")

    # شکست کاذب کف
    elif (
        low < range_low
        and close >= range_low
        and lower_wick >= max(body * 0.7, 0.10 * atr)
    ):
        score_buy += 12
        reasons_buy.append("رد قیمت از کف؛ احتمال شکست کاذب")

    # 5. کندل قدرتمند
    if bullish and body >= 0.45 * atr:
        score_buy += 16
        reasons_buy.append("کندل صعودی قدرتمند")

    if bearish and body >= 0.45 * atr:
        score_sell += 16
        reasons_sell.append("کندل نزولی قدرتمند")

    # 6. پولبک و برگشت EMA20
    if (
        close > ema20
        and low <= ema20
        and bullish
    ):
        score_buy += 20
        reasons_buy.append("پولبک و واکنش صعودی به EMA20")

    if (
        close < ema20
        and high >= ema20
        and bearish
    ):
        score_sell += 20
        reasons_sell.append("پولبک و واکنش نزولی به EMA20")

    # 7. واکنش EMA60؛ امتیاز کمکی، نه شرط ورود
    if (
        low <= ema60
        and close > ema60
        and bullish
    ):
        score_buy += 12
        reasons_buy.append("واکنش صعودی قیمت به EMA60")

    if (
        high >= ema60
        and close < ema60
        and bearish
    ):
        score_sell += 12
        reasons_sell.append("واکنش نزولی قیمت به EMA60")

    # 8. برگشت ساختاری مستقل از EMAها
    if (
        low > prev2["low"]
        and close > prev["high"]
        and bullish
    ):
        score_buy += 15
        reasons_buy.append("برگشت صعودی از ساختار قیمت")

    if (
        high < prev2["high"]
        and close < prev["low"]
        and bearish
    ):
        score_sell += 15
        reasons_sell.append("برگشت نزولی از ساختار قیمت")

    # 9. شکست حرکت قبلی پس از دو کندل مخالف
    if (
        bullish
        and close > prev["high"]
        and prev["close"] < prev["open"]
        and prev2["close"] < prev2["open"]
    ):
        score_buy += 10
        reasons_buy.append("بازگشت صعودی پس از دو کندل مخالف")

    if (
        bearish
        and close < prev["low"]
        and prev["close"] > prev["open"]
        and prev2["close"] > prev2["open"]
    ):
        score_sell += 10
        reasons_sell.append("بازگشت نزولی پس از دو کندل مخالف")

    # 10. زمان و سشن
    session, preferred = _session_info(last["datetime"])

    if preferred:
        if score_buy > score_sell:
            score_buy += 5
            reasons_buy.append("قرارگیری در ساعت معاملاتی منتخب")

        elif score_sell > score_buy:
            score_sell += 5
            reasons_sell.append("قرارگیری در ساعت معاملاتی منتخب")

    # انتخاب جهت قوی‌تر
    if score_buy > score_sell:
        side = "BUY"
        score = score_buy
        reasons = reasons_buy

    elif score_sell > score_buy:
        side = "SELL"
        score = score_sell
        reasons = reasons_sell

    else:
        return None

    # امتیاز کیفیت، احتمال برد نیست.
    if score < 55:
        return None

    entry = close
    direction = 1 if side == "BUY" else -1

    risk_data = _calculate_risk_levels(
        d,
        side,
        entry,
        atr
    )

    if risk_data is None:
        return None

    risk = risk_data["risk"]

    targets = _calculate_targets(
        entry,
        direction,
        risk
    )

    reasons = list(reasons)

    reasons.append(f"سشن: {session}")
    reasons.append(
        f"فاصله حد ضرر: {risk_data['risk_atr']:.2f} ATR"
    )
    reasons.append("اهداف بر اساس نسبت ریسک به بازده ۱ تا ۴")

    return {
        "side": side,
        "score": min(score, 100),
        "entry": float(entry),
        "stop": risk_data["stop"],
        "risk": float(risk),
        "risk_atr": risk_data["risk_atr"],
        "stop_anchor": risk_data["stop_anchor"],
        "atr": float(atr),
        "direction": direction,
        "reasons": reasons,
        "time": str(last["datetime"]),
        "session": session,
        "preferred_session": preferred,
        "tp1": targets["tp1"],
        "tp2": targets["tp2"],
        "tp3": targets["tp3"],
        "tp4": targets["tp4"],
    }


def continuation_strength(df, trade):
    d = _prepare_closed_data(df)

    if d is None or not trade:
        return False

    d = _add_indicators(d)

    last = d.iloc[-1]
    prev = d.iloc[-2]

    direction = int(trade["direction"])

    body = abs(float(last["close"] - last["open"]))
    atr = float(last["atr"])

    if pd.isna(atr) or atr <= 0:
        return False

    if direction == 1:
        return bool(
            last["close"] > last["open"]
            and last["close"] >= prev["close"]
            and body >= 0.35 * atr
        )

    return bool(
        last["close"] < last["open"]
        and last["close"] <= prev["close"]
        and body >= 0.35 * atr
    )


def reversal_level(df, trade):
    d = _prepare_closed_data(df)

    if d is None or not trade:
        return 0

    d = _add_indicators(d)

    last = d.iloc[-1]
    prev = d.iloc[-2]

    direction = int(trade["direction"])
    against = 0

    if direction == 1:
        if last["close"] < last["ema20"]:
            against += 1

        if last["ema20"] < prev["ema20"]:
            against += 1

        if last["close"] < d.iloc[-6:-1]["low"].min():
            against += 1

        if last["close"] < last["ema60"]:
            against += 1

    else:
        if last["close"] > last["ema20"]:
            against += 1

        if last["ema20"] > prev["ema20"]:
            against += 1

        if last["close"] > d.iloc[-6:-1]["high"].max():
            against += 1

        if last["close"] > last["ema60"]:
            against += 1

    return min(against, 4)
