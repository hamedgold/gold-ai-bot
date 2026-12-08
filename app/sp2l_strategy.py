import pandas as pd

from app.strategy import (
    _prepare_closed_data,
    _add_indicators,
    IRAN_TZ,
)


MIN_SP2L_SCORE = 80
MAX_STOP_ATR = 2.0
MIN_STOP_ATR = 0.20

# جلوگیری از ورود در ۳۰ دقیقه پایانی بازه‌های منتخب تهران
SESSION_END_BUFFER_MINUTES = 30


def _is_late_session(timestamp):
    timestamp = pd.Timestamp(timestamp)

    if timestamp.tzinfo is None:
        timestamp = timestamp.tz_localize("UTC")
    else:
        timestamp = timestamp.tz_convert("UTC")

    iran_time = timestamp.tz_convert(IRAN_TZ)
    minutes = iran_time.hour * 60 + iran_time.minute

    session_1_end = 13 * 60 + 30
    session_2_end = 18 * 60 + 30

    late_session_1 = (
        session_1_end - SESSION_END_BUFFER_MINUTES
        <= minutes < session_1_end
    )

    late_session_2 = (
        session_2_end - SESSION_END_BUFFER_MINUTES
        <= minutes < session_2_end
    )

    return late_session_1 or late_session_2


def analyze_sp2l(df):
    """
    نسخه آزمایشی SP2L بر اساس ساختار:
    Range -> Spike/Breakout -> Correction -> Confirmation -> Leg 2.

    حد ضرر پشت انتهای اصلاح قرار می‌گیرد.
    TP1 با تصویرسازی AB=CD محاسبه می‌شود.
    این پیاده‌سازی معادل قطعی تمام جزئیات آموزش نیست.
    """

    d = _prepare_closed_data(df, interval_minutes=5)

    if d is None or len(d) < 75:
        return None

    d = _add_indicators(d)

    last = d.iloc[-1]
    atr = float(last["atr"])

    if pd.isna(atr) or atr <= 0:
        return None

    if _is_late_session(last["datetime"]):
        return None

    # محدوده قبل از حرکت اولیه
    recent = d.iloc[-26:-6]

    if len(recent) < 15:
        return None

    range_high = float(recent["high"].max())
    range_low = float(recent["low"].min())
    range_width = range_high - range_low

    if range_width <= 0:
        return None

    # سه کندل حرکت اولیه
    impulse = d.iloc[-6:-3]

    # دو کندل اصلاح
    correction = d.iloc[-3:-1]

    # کندل آخر، کندل تأیید
    previous = d.iloc[-2]

    impulse_high = float(impulse["high"].max())
    impulse_low = float(impulse["low"].min())
    leg1_size = impulse_high - impulse_low

    if leg1_size < 1.2 * atr:
        return None

    close = float(last["close"])
    op = float(last["open"])

    ema20 = float(last["ema20"])
    ema60 = float(last["ema60"])

    if pd.isna(ema20) or pd.isna(ema60):
        return None

    impulse_bullish = int(
        (impulse["close"] > impulse["open"]).sum()
    )

    impulse_bearish = int(
        (impulse["close"] < impulse["open"]).sum()
    )

    side = None

    # شکست صعودی باید با بسته‌شدن کندل حرکت اولیه بالای محدوده همراه باشد.
    if (
        float(impulse.iloc[-1]["close"]) > range_high
        and impulse_high > range_high
        and close > ema20
        and ema20 >= ema60
        and impulse_bullish >= 2
    ):
        side = "BUY"

    # شکست نزولی
    elif (
        float(impulse.iloc[-1]["close"]) < range_low
        and impulse_low < range_low
        and close < ema20
        and ema20 <= ema60
        and impulse_bearish >= 2
    ):
        side = "SELL"

    if side is None:
        return None

    direction = 1 if side == "BUY" else -1

    if side == "BUY":
        correction_low = float(correction["low"].min())
        correction_high = float(correction["high"].max())

        correction_depth = impulse_high - correction_low

        confirmation = (
            close > op
            and close > float(previous["close"])
        )

        structural_stop = correction_low

    else:
        correction_high = float(correction["high"].max())
        correction_low = float(correction["low"].min())

        correction_depth = correction_high - impulse_low

        confirmation = (
            close < op
            and close < float(previous["close"])
        )

        structural_stop = correction_high

    correction_ratio = correction_depth / leg1_size

    if not 0.15 <= correction_ratio <= 0.75:
        return None

    if not confirmation:
        return None

    entry = close

    # بررسی میزان پیشروی Leg 2 از انتهای اصلاح
    if side == "BUY":
        leg2_progress = entry - correction_low
    else:
        leg2_progress = correction_high - entry

    if leg2_progress <= 0:
        return None

    leg2_ratio = leg2_progress / leg1_size

    # جلوگیری از ورود پس از کشیدگی بیش از حد Leg 2
    if leg2_ratio >= 1.0:
        return None

    buffer = 0.12 * atr

    if side == "BUY":
        stop = structural_stop - buffer
        risk = entry - stop
        tp1 = correction_low + leg1_size
        reward = tp1 - entry

    else:
        stop = structural_stop + buffer
        risk = stop - entry
        tp1 = correction_high - leg1_size
        reward = entry - tp1

    if risk <= 0 or reward <= 0:
        return None

    risk_atr = risk / atr
    reward_r = reward / risk

    if not MIN_STOP_ATR <= risk_atr <= MAX_STOP_ATR:
        return None

    # هدف باید از نظر ساختاری ارزش ورود داشته باشد.
    if not 0.75 <= reward_r <= 4.5:
        return None

    score = 0
    reasons = []

    score += 20
    reasons.append("حرکت اولیه شارپ پس از محدوده")

    score += 15
    reasons.append("شکست محدوده با بسته‌شدن کندل خارج از آن")

    score += 15
    reasons.append("ساختار EMA20 و EMA60 هم‌جهت")

    score += 15
    reasons.append("اصلاح قیمت پس از حرکت اولیه")

    score += 15
    reasons.append("تأیید ادامه حرکت در جهت Leg 2")

    if 0.35 <= correction_ratio <= 0.65:
        score += 10
        reasons.append("عمق اصلاح در محدوده مناسب")

    if leg2_ratio < 0.75:
        score += 10
        reasons.append("ورود پیش از کشیدگی زیاد حرکت دوم")

    if score < MIN_SP2L_SCORE:
        return None

    reasons.append("حد ضرر پشت انتهای ساختاری اصلاح")
    reasons.append("TP1 بر اساس تصویرسازی AB=CD")
    reasons.append(f"نسبت هدف به ریسک: {reward_r:.2f}R")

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
        "stop_anchor": "پشت انتهای ساختاری اصلاح",
        "tp1": float(tp1),
        "time": str(last["datetime"]),
        "reasons": reasons,
        "leg1_size": float(leg1_size),
        "correction_ratio": float(correction_ratio),
        "leg2_ratio": float(leg2_ratio),
        "reward_r": float(reward_r),
    }
