import pandas as pd

from app.strategy import _prepare_closed_data, _add_indicators


MIN_SP2L_SCORE = 80
MAX_STOP_ATR = 2.0
MIN_STOP_ATR = 0.20


def analyze_sp2l(df):
    """
    تشخیص آزمایشی SP2L بر اساس مفاهیم استخراج‌شده از آموزش‌ها:
    Spike، شکست، ادامه حرکت، اصلاح و تلاش برای تشکیل Leg 2.

    معیارهای دقیق P-Gap و E-Gap هنوز به‌صورت قطعی تعریف نشده‌اند؛
    بنابراین این نسخه آن‌ها را قانون قطعی فرض نمی‌کند.
    """

    d = _prepare_closed_data(df, interval_minutes=5)

    if d is None or len(d) < 75:
        return None

    d = _add_indicators(d)

    last = d.iloc[-1]
    prev = d.iloc[-2]

    atr = float(last["atr"])
    if pd.isna(atr) or atr <= 0:
        return None

    recent = d.iloc[-25:-5]
    if len(recent) < 15:
        return None

    # محدوده پیش از اسپایک
    range_high = float(recent["high"].max())
    range_low = float(recent["low"].min())
    range_width = range_high - range_low

    if range_width <= 0:
        return None

    # کندل‌های حرکت اولیه
    impulse = d.iloc[-5:-2]
    impulse_high = float(impulse["high"].max())
    impulse_low = float(impulse["low"].min())
    impulse_size = impulse_high - impulse_low

    if impulse_size < 1.2 * atr:
        return None

    close = float(last["close"])
    op = float(last["open"])
    high = float(last["high"])
    low = float(last["low"])

    ema20 = float(last["ema20"])
    ema60 = float(last["ema60"])

    if pd.isna(ema20) or pd.isna(ema60):
        return None

    # تشخیص جهت اسپایک از شکست محدوده
    side = None

    if impulse_high > range_high and close > ema20 and ema20 >= ema60:
        side = "BUY"

    elif impulse_low < range_low and close < ema20 and ema20 <= ema60:
        side = "SELL"

    if side is None:
        return None

    direction = 1 if side == "BUY" else -1

    # سنجش قدرت کندل‌های حرکت اولیه
    impulse_bullish = int((impulse["close"] > impulse["open"]).sum())
    impulse_bearish = int((impulse["close"] < impulse["open"]).sum())

    if side == "BUY" and impulse_bullish < 2:
        return None

    if side == "SELL" and impulse_bearish < 2:
        return None

    # بررسی اصلاح پس از حرکت اولیه
    if side == "BUY":
        correction_low = float(d.iloc[-2]["low"])
        correction_depth = impulse_high - correction_low
        leg1_size = impulse_high - impulse_low
        confirmation = close > op and close >= float(prev["close"])
        structural_stop = correction_low

    else:
        correction_high = float(d.iloc[-2]["high"])
        correction_depth = correction_high - impulse_low
        leg1_size = impulse_high - impulse_low
        confirmation = close < op and close <= float(prev["close"])
        structural_stop = correction_high

    if leg1_size <= 0:
        return None

    correction_ratio = correction_depth / leg1_size

    # اصلاح خیلی کم یا بیش از حد، برای این نسخه پذیرفته نیست.
    if not 0.15 <= correction_ratio <= 0.75:
        return None

    if not confirmation:
        return None

    # اندازه احتمالی Leg 2 نسبت به Leg 1
    entry = close

    if side == "BUY":
        leg2_progress = entry - correction_low
    else:
        leg2_progress = correction_high - entry

    if leg2_progress <= 0:
        return None

    leg2_ratio = leg2_progress / leg1_size

    # جلوگیری از ورود بسیار دیرهنگام و حرکت بیش از حد کشیده
    if leg2_ratio > 1.45:
        return None

    # حد ضرر پشت نقطه اصلاح
    buffer = 0.12 * atr

    if side == "BUY":
        stop = structural_stop - buffer
        risk = entry - stop
    else:
        stop = structural_stop + buffer
        risk = stop - entry

    if risk <= 0:
        return None

    risk_atr = risk / atr

    if not MIN_STOP_ATR <= risk_atr <= MAX_STOP_ATR:
        return None

    # امتیاز کیفیت
    score = 0
    reasons = []

    score += 20
    reasons.append("حرکت اولیه شارپ پس از محدوده")

    score += 15
    reasons.append("شکست محدوده در جهت اسپایک")

    score += 15
    reasons.append("ساختار EMA20 و EMA60 هم‌جهت")

    score += 15
    reasons.append("اصلاح قیمت پس از حرکت اولیه")

    score += 15
    reasons.append("تأیید ادامه حرکت در جهت Leg 2")

    if 0.35 <= correction_ratio <= 0.65:
        score += 10
        reasons.append("عمق اصلاح در محدوده مناسب")

    if leg2_ratio <= 1.0:
        score += 10
        reasons.append("ورود پیش از کشیدگی زیاد حرکت دوم")

    if score < MIN_SP2L_SCORE:
        return None

    tp1 = entry + direction * risk

    return {
        "strategy": "SP2L",
        "side": side,
        "direction": direction,
        "score": min(int(score), 100),
        "entry": float(entry),
        "stop": float(stop),
        "risk": float(risk),
        "risk_atr": float(risk_atr),
        "atr": float(atr),
        "stop_anchor": "پشت انتهای اصلاح قیمت",
        "tp1": float(tp1),
        "time": str(last["datetime"]),
        "reasons": reasons,
        "leg1_size": float(leg1_size),
        "correction_ratio": float(correction_ratio),
        "leg2_ratio": float(leg2_ratio),
    }import pandas as pd
from zoneinfo import ZoneInfo


ATR_PERIOD = 14
SWING_LOOKBACK = 12
CANDLE_MINUTES = 5

MIN_SCORE = 60

STOP_BUFFER_ATR = 0.12
MIN_STOP_ATR = 0.20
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


def _prepare_closed_data(df, interval_minutes=CANDLE_MINUTES):
    if df is None or len(df) < 70:
        return None

    d = df.copy()

    required = ["open", "high", "low", "close", "datetime"]
    if any(col not in d.columns for col in required):
        return None

    d["datetime"] = pd.to_datetime(
        d["datetime"],
        utc=True,
        errors="coerce",
    )

    for col in ("open", "high", "low", "close"):
        d[col] = pd.to_numeric(d[col], errors="coerce")

    d = d.dropna(subset=required)
    d = (
        d.sort_values("datetime")
        .drop_duplicates(subset=["datetime"], keep="last")
        .reset_index(drop=True)
    )

    now = pd.Timestamp.now(tz="UTC")
    candle_end = d["datetime"] + pd.Timedelta(
        minutes=interval_minutes
    )
    d = d.loc[candle_end <= now].reset_index(drop=True)

    invalid = (
        (d["high"] < d["low"])
        | (d["high"] < d["open"])
        | (d["high"] < d["close"])
        | (d["low"] > d["open"])
        | (d["low"] > d["close"])
    )

    d = d.loc[~invalid].reset_index(drop=True)

    return d if len(d) >= 70 else None


def _add_indicators(df):
    d = df.copy()

    d["ema20"] = _ema(d["close"], 20)
    d["ema60"] = _ema(d["close"], 60)

    previous_close = d["close"].shift(1)

    true_range = pd.concat(
        [
            d["high"] - d["low"],
            (d["high"] - previous_close).abs(),
            (d["low"] - previous_close).abs(),
        ],
        axis=1,
    ).max(axis=1)

    d["atr"] = true_range.rolling(ATR_PERIOD).mean()

    return d


def _session_info(timestamp):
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

    active = []

    if 9 <= tokyo.hour < 18:
        active.append("آسیا")

    if 8 <= london.hour < 17:
        active.append("لندن")

    if 8 <= new_york.hour < 17:
        active.append("نیویورک")

    session = (
        " + ".join(active)
        if active
        else "خارج از ساعات اصلی سشن‌ها"
    )

    return session, preferred


def _find_swing_anchors(d, side):
    window = (
        d.iloc[-(SWING_LOOKBACK + 1):-1]
        .reset_index(drop=True)
    )

    if len(window) < 5:
        return []

    anchors = []

    for i in range(2, len(window) - 2):
        if side == "BUY":
            value = float(window.iloc[i]["low"])
            left = window.iloc[i - 2:i]["low"]
            right = window.iloc[i + 1:i + 3]["low"]

            if (
                value <= float(left.min())
                and value < float(right.min())
            ):
                anchors.append(value)

        else:
            value = float(window.iloc[i]["high"])
            left = window.iloc[i - 2:i]["high"]
            right = window.iloc[i + 1:i + 3]["high"]

            if (
                value >= float(left.max())
                and value > float(right.max())
            ):
                anchors.append(value)

    return anchors


def _calculate_risk_levels(d, side, entry, atr):
    if pd.isna(atr) or atr <= 0:
        return None

    buffer = STOP_BUFFER_ATR * atr
    anchors = _find_swing_anchors(d, side)

    # سوئینگ‌های معتبر و نزدیک به ساختار فعلی در اولویت هستند.
    if side == "BUY":
        fallback = float(
            d.iloc[-(SWING_LOOKBACK + 1):]["low"].min()
        )
        signal_anchor = float(d.iloc[-1]["low"])

        anchors = sorted(
            [a for a in anchors if a < entry],
            reverse=True,
        )

        if signal_anchor < entry:
            anchors.insert(0, signal_anchor)

        anchors.append(fallback)

    else:
        fallback = float(
            d.iloc[-(SWING_LOOKBACK + 1):]["high"].max()
        )
        signal_anchor = float(d.iloc[-1]["high"])

        anchors = sorted(
            [a for a in anchors if a > entry]
        )

        if signal_anchor > entry:
            anchors.insert(0, signal_anchor)

        anchors.append(fallback)

    checked = set()

    for anchor in anchors:
        anchor = float(anchor)

        if anchor in checked:
            continue

        checked.add(anchor)

        if side == "BUY":
            stop = anchor - buffer
            risk = entry - stop
            anchor_type = "پشت کف سوئینگ یا کندل تأیید"
        else:
            stop = anchor + buffer
            risk = stop - entry
            anchor_type = "پشت سقف سوئینگ یا کندل تأیید"

        if risk <= 0:
            continue

        risk_atr = risk / atr

        if MIN_STOP_ATR <= risk_atr <= MAX_STOP_ATR:
            return {
                "stop": float(stop),
                "risk": float(risk),
                "risk_atr": float(risk_atr),
                "stop_anchor": anchor_type,
            }

    return None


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
    close = float(d.iloc[-1]["close"])
    distance = 0.35 * atr

    return {
        "high": high,
        "low": low,
        "width": width,
        "near_high": abs(close - high) <= distance,
        "near_low": abs(close - low) <= distance,
    }


def range_alert(df):
    d = _prepare_closed_data(df, 5)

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


def _retracement_bonus(d, side, atr):
    recent = d.iloc[-13:-1]

    swing_high = float(recent["high"].max())
    swing_low = float(recent["low"].min())
    swing_size = swing_high - swing_low

    if swing_size < 1.2 * atr:
        return 0, None

    last = d.iloc[-1]
    prev = d.iloc[-2]

    close = float(last["close"])
    bullish = close > float(last["open"])
    bearish = close < float(last["open"])

    if side == "BUY":
        if not bullish or close <= float(prev["close"]):
            return 0, None

        retracement = (swing_high - close) / swing_size

    else:
        if not bearish or close >= float(prev["close"]):
            return 0, None

        retracement = (close - swing_low) / swing_size

    if 0.35 <= retracement <= 0.65:
        return 6, "عمق پولبک در محدوده مناسب"

    if 0.25 <= retracement <= 0.75:
        return 3, "عمق پولبک قابل قبول"

    return 0, None


def analyze(df):
    d = _prepare_closed_data(df, 5)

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

    bullish = close > op
    bearish = close < op
    body = abs(close - op)

    upper_wick = high - max(close, op)
    lower_wick = min(close, op) - low

    if ema20 > ema60:
        score_buy += 6
        reasons_buy.append("چیدمان صعودی EMA20 و EMA60")

    elif ema20 < ema60:
        score_sell += 6
        reasons_sell.append("چیدمان نزولی EMA20 و EMA60")

    if last["ema20"] > prev["ema20"]:
        score_buy += 6
        reasons_buy.append("شیب صعودی EMA20")

    elif last["ema20"] < prev["ema20"]:
        score_sell += 6
        reasons_sell.append("شیب نزولی EMA20")

    if last["high"] > prev["high"] and last["low"] > prev["low"]:
        score_buy += 10
        reasons_buy.append("ساختار سقف و کف بالاتر")

    if last["high"] < prev["high"] and last["low"] < prev["low"]:
        score_sell += 10
        reasons_sell.append("ساختار سقف و کف پایین‌تر")

    recent = d.iloc[-21:-1]
    range_high = float(recent["high"].max())
    range_low = float(recent["low"].min())

    if close > range_high:
        score_buy += 25
        reasons_buy.append("بسته‌شدن کندل بالای سقف محدوده")

        if bullish and body >= 0.40 * atr:
            score_buy += 10
            reasons_buy.append("کندل شکست دارای بدنه مناسب است")

    elif high > range_high and close <= range_high:
        if upper_wick >= max(body * 0.6, 0.10 * atr):
            score_sell += 18
            reasons_sell.append(
                "نفوذ به سقف و برگشت داخل محدوده؛ "
                "احتمال شکست کاذب"
            )

    if close < range_low:
        score_sell += 25
        reasons_sell.append("بسته‌شدن کندل زیر کف محدوده")

        if bearish and body >= 0.40 * atr:
            score_sell += 10
            reasons_sell.append("کندل شکست دارای بدنه مناسب است")

    elif low < range_low and close >= range_low:
        if lower_wick >= max(body * 0.6, 0.10 * atr):
            score_buy += 18
            reasons_buy.append(
                "نفوذ به کف و برگشت داخل محدوده؛ "
                "احتمال شکست کاذب"
            )

    if bullish and body >= 0.45 * atr:
        score_buy += 15
        reasons_buy.append("کندل صعودی قدرتمند")

    if bearish and body >= 0.45 * atr:
        score_sell += 15
        reasons_sell.append("کندل نزولی قدرتمند")

    if close > ema20 and low <= ema20 and bullish:
        score_buy += 15
        reasons_buy.append("پولبک و واکنش صعودی به EMA20")

    if close < ema20 and high >= ema20 and bearish:
        score_sell += 15
        reasons_sell.append("پولبک و واکنش نزولی به EMA20")

    if low <= ema60 and close > ema60 and bullish:
        score_buy += 5
        reasons_buy.append("واکنش صعودی به EMA60")

    if high >= ema60 and close < ema60 and bearish:
        score_sell += 5
        reasons_sell.append("واکنش نزولی به EMA60")

    if low > prev2["low"] and close > prev["high"] and bullish:
        score_buy += 15
        reasons_buy.append("برگشت صعودی از ساختار قیمت")

    if high < prev2["high"] and close < prev["low"] and bearish:
        score_sell += 15
        reasons_sell.append("برگشت نزولی از ساختار قیمت")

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

    bonus, reason = _retracement_bonus(d, "BUY", atr)
    score_buy += bonus

    if reason:
        reasons_buy.append(reason)

    bonus, reason = _retracement_bonus(d, "SELL", atr)
    score_sell += bonus

    if reason:
        reasons_sell.append(reason)

    session, preferred = _session_info(last["datetime"])

    if preferred:
        if score_buy > score_sell:
            score_buy += 5
            reasons_buy.append("۵ امتیاز تشویقی ساعت منتخب تهران")

        elif score_sell > score_buy:
            score_sell += 5
            reasons_sell.append("۵ امتیاز تشویقی ساعت منتخب تهران")

    if score_buy > score_sell:
        side, score, reasons = "BUY", score_buy, reasons_buy

    elif score_sell > score_buy:
        side, score, reasons = "SELL", score_sell, reasons_sell

    else:
        return None

    if score < MIN_SCORE:
        return None

    entry = close
    direction = 1 if side == "BUY" else -1

    risk_data = _calculate_risk_levels(
        d,
        side,
        entry,
        atr,
    )

    if risk_data is None:
        return None

    targets = _calculate_targets(
        entry,
        direction,
        risk_data["risk"],
    )

    reasons = list(reasons)
    reasons.append(f"سشن: {session}")
    reasons.append(
        f"ریسک حد ضرر: {risk_data['risk_atr']:.2f} ATR"
    )
    reasons.append("اهداف بر اساس نسبت ریسک به بازده ۱ تا ۴")

    return {
        "strategy": "استراتژی اصلی",
        "side": side,
        "score": min(int(score), 100),
        "entry": float(entry),
        "stop": risk_data["stop"],
        "risk": risk_data["risk"],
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
    d = _prepare_closed_data(df, 5)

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
    d = _prepare_closed_data(df, 5)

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
