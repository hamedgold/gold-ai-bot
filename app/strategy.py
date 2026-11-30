
import pandas as pd
from zoneinfo import ZoneInfo

ATR_PERIOD = 14
SWING_LOOKBACK = 7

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


def _ema(series, period):
    return series.ewm(span=period, adjust=False).mean()


def _prepare_closed_data(df):
    if df is None or len(df) < 72:
        return None

    d = df.copy()

    required = ["open", "high", "low", "close", "datetime"]
    if any(c not in d.columns for c in required):
        return None

    d["datetime"] = pd.to_datetime(
        d["datetime"], utc=True, errors="coerce"
    )

    for c in ["open", "high", "low", "close"]:
        d[c] = pd.to_numeric(d[c], errors="coerce")

    d = d.dropna(subset=required)
    d = d.sort_values("datetime").reset_index(drop=True)

    # حذف کندل در حال تشکیل
    d = d.iloc[:-1].copy().reset_index(drop=True)

    if len(d) < 70:
        return None

    return d


def _add_indicators(df):
    d = df.copy()

    d["ema20"] = _ema(d["close"], 20)
    d["ema60"] = _ema(d["close"], 60)

    prev_close = d["close"].shift(1)

    tr = pd.concat([
        d["high"] - d["low"],
        (d["high"] - prev_close).abs(),
        (d["low"] - prev_close).abs()
    ], axis=1).max(axis=1)

    d["atr"] = tr.rolling(ATR_PERIOD).mean()

    return d


def _session_info(timestamp):
    local_time = timestamp.tz_convert(IRAN_TZ)
    hour = local_time.hour
    minute = local_time.minute
    current = hour * 60 + minute

    # پنجره‌های منتخب پورصمدی به وقت ایران
    preferred = (
        10 * 60 + 30 <= current < 13 * 60 + 30
        or 16 * 60 <= current < 18 * 60 + 30
    )

    if 3 * 60 + 30 <= current < 12 * 60 + 30:
        session = "آسیا"
    elif 11 * 60 + 30 <= current < 20 * 60 + 30:
        session = "لندن"
    else:
        session = "نیویورک"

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
        anchor_type = "کف کندل تأیید و ساختار"

    else:
        anchor = max(
            float(signal["high"]),
            float(recent["high"].max())
        )
        stop = anchor + buffer
        risk = stop - entry
        anchor_type = "سقف کندل تأیید و ساختار"

    if risk <= 0:
        return None

    risk_atr = risk / atr

    if risk_atr < MIN_STOP_ATR or risk_atr > MAX_STOP_ATR:
        return None

    return {
        "stop": float(stop),
        "risk": float(risk),
        "risk_atr": float(risk_atr),
        "stop_anchor": anchor_type
    }


def _calculate_targets(entry, direction, risk):
    return {
        name: float(entry + direction * risk * multiple)
        for name, multiple in TP_R_MULTIPLES.items()
    }


def _range_info(d, atr):
    recent = d.iloc[-21:-1]

    high = float(recent["high"].max())
    low = float(recent["low"].min())

    width = high - low
    near_distance = max(0.35 * atr, 0.0)

    close = float(d.iloc[-1]["close"])

    near_high = high - near_distance <= close <= high + near_distance
    near_low = low - near_distance <= close <= low + near_distance

    return {
        "high": high,
        "low": low,
        "near_high": near_high,
        "near_low": near_low,
        "width": width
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
            "message": "قیمت به سقف محدوده نزدیک شده؛ احتمال شکست صعودی را زیر نظر بگیر."
        }

    if r["near_low"]:
        return {
            "side": "SELL",
            "level": r["low"],
            "time": str(last["datetime"]),
            "message": "قیمت به کف محدوده نزدیک شده؛ احتمال شکست نزولی را زیر نظر بگیر."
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

    score_buy = 0
    score_sell = 0
    reasons_buy = []
    reasons_sell = []

    # روند میانگین‌ها: عامل کمکی
    if ema20 > ema60:
        score_buy += 10
        reasons_buy.append("چیدمان صعودی EMA20 و EMA60")
    elif ema20 < ema60:
        score_sell += 10
        reasons_sell.append("چیدمان نزولی EMA20 و EMA60")

    # شیب EMA20
    if last["ema20"] > prev["ema20"]:
        score_buy += 8
        reasons_buy.append("شیب صعودی EMA20")
    elif last["ema20"] < prev["ema20"]:
        score_sell += 8
        reasons_sell.append("شیب نزولی EMA20")

    # ساختار سقف و کف
    if last["high"] > prev["high"] and last["low"] > prev["low"]:
        score_buy += 12
        reasons_buy.append("ساختار سقف و کف بالاتر")

    if last["high"] < prev["high"] and last["low"] < prev["low"]:
        score_sell += 12
        reasons_sell.append("ساختار سقف و کف پایین‌تر")

    # شکست محدوده 20 کندل
    recent = d.iloc[-21:-1]
    range_high = float(recent["high"].max())
    range_low = float(recent["low"].min())

    body = abs(close - op)
    bullish = close > op
    bearish = close < op

    upper_wick = high - max(close, op)
    lower_wick = min(close, op) - low

    if close > range_high:
        score_buy += 28
        reasons_buy.append("شکست سقف محدوده")

    elif high > range_high and close <= range_high:
        score_sell += 8
        reasons_sell.append("احتمال شکست کاذب سقف")

    if close < range_low:
        score_sell += 28
        reasons_sell.append("شکست کف محدوده")

    elif low < range_low and close >= range_low:
        score_buy += 8
        reasons_buy.append("احتمال شکست کاذب کف")

    # کندل قدرتمند
    if bullish and body >= 0.45 * atr:
        score_buy += 18
        reasons_buy.append("کندل صعودی قدرتمند")

    if bearish and body >= 0.45 * atr:
        score_sell += 18
        reasons_sell.append("کندل نزولی قدرتمند")

    # پولبک EMA20
    if (
        close > ema20
        and float(last["low"]) <= ema20
        and bullish
    ):
        score_buy += 22
        reasons_buy.append("پولبک و برگشت از EMA20")

    if (
        close < ema20
        and float(last["high"]) >= ema20
        and bearish
    ):
        score_sell += 22
        reasons_sell.append("پولبک و برگشت از EMA20")

    # پولبک EMA60، فقط در صورت واکنش معتبر
    if (
        float(last["low"]) <= ema60
        and close > ema60
        and bullish
        and ema20 > ema60
    ):
        score_buy += 16
        reasons_buy.append("واکنش صعودی از EMA60")

    if (
        float(last["high"]) >= ema60
        and close < ema60
        and bearish
        and ema20 < ema60
    ):
        score_sell += 16
        reasons_sell.append("واکنش نزولی از EMA60")

    # پولبک ساختاری مستقل از EMA60
    if (
        last["low"] > prev2["low"]
        and close > prev["high"]
        and bullish
    ):
        score_buy += 15
        reasons_buy.append("برگشت صعودی از ساختار قیمت")

    if (
        last["high"] < prev2["high"]
        and close < prev["low"]
        and bearish
    ):
        score_sell += 15
        reasons_sell.append("برگشت نزولی از ساختار قیمت")

    # ورود دوم ساده High 2 / Low 2
    if (
        bullish
        and close > prev["high"]
        and prev["close"] < prev["open"]
        and prev2["close"] < prev2["open"]
    ):
        score_buy += 12
        reasons_buy.append("نشانه ورود دوم صعودی")

    if (
        bearish
        and close < prev["low"]
        and prev["close"] > prev["open"]
        and prev2["close"] > prev2["open"]
    ):
        score_sell += 12
        reasons_sell.append("نشانه ورود دوم نزولی")

    # سطوح روز قبل و هفته قبل
    local = d.copy()
    local["iran_date"] = local["datetime"].dt.tz_convert(
        IRAN_TZ
    ).dt.date

    today = local.iloc[-1]["iran_date"]
    today_data = local[local["iran_date"] == today]
    previous_days = local[local["iran_date"] < today]

    if not today_data.empty and not previous_days.empty:
        yesterday = previous_days[
            previous_days["iran_date"] ==
            previous_days["iran_date"].max()
        ]

        if not yesterday.empty:
            y_high = float(yesterday["high"].max())
            y_low = float(yesterday["low"].min())

            if close > y_high:
                score_buy += 8
                reasons_buy.append("عبور از سقف روز قبل")

            if close < y_low:
                score_sell += 8
                reasons_sell.append("عبور از کف روز قبل")

    session, preferred = _session_info(last["datetime"])

    if preferred:
        if score_buy > score_sell:
            score_buy += 5
            reasons_buy.append("قرارگیری در ساعت معاملاتی منتخب")

        elif score_sell > score_buy:
            score_sell += 5
            reasons_sell.append("قرارگیری در ساعت معاملاتی منتخب")

    # انتخاب جهت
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

    # حداقل امتیاز منعطف؛ 60 امتیاز به معنی احتمال برد 60 درصد نیست.
    if score < 55:
        return None

    entry = close
    direction = 1 if side == "BUY" else -1

    risk_data = _calculate_risk_levels(
        d, side, entry, atr
    )

    if risk_data is None:
        return None

    risk = risk_data["risk"]
    targets = _calculate_targets(entry, direction, risk)

    reasons = list(reasons)
    reasons.append(f"سشن: {session}")
    reasons.append(f"ریسک: {risk_data['risk_atr']:.2f} ATR")
    reasons.append("نسبت هدف‌ها از ۱:۱ تا ۱:۴")

    return {
        "side": side,
        "score": min(score, 100),
        "entry": entry,
        "stop": risk_data["stop"],
        "risk": risk,
        "risk_atr": risk_data["risk_atr"],
        "stop_anchor": risk_data["stop_anchor"],
        "atr": atr,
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
        return (
            last["close"] > last["open"]
            and last["close"] >= prev["close"]
            and body >= 0.35 * atr
        )

    return (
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
