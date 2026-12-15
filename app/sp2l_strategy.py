import pandas as pd

from app.strategy import (
    _prepare_closed_data,
    _add_indicators,
    IRAN_TZ,
)

MIN_SP2L_SCORE = 80

MAX_STOP_ATR = 2.0
MIN_STOP_ATR = 0.20

SESSION_END_BUFFER_MINUTES = 30

MIN_LEG1_ATR = 1.2
MIN_CORRECTION_RATIO = 0.15
MAX_CORRECTION_RATIO = 0.75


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

    return (
        session_1_end - SESSION_END_BUFFER_MINUTES
        <= minutes < session_1_end
        or
        session_2_end - SESSION_END_BUFFER_MINUTES
        <= minutes < session_2_end
    )


def analyze_sp2l(df):
    d = _prepare_closed_data(
        df,
        interval_minutes=5,
    )

    if d is None or len(d) < 75:
        return None

    d = _add_indicators(d)

    last = d.iloc[-1]
    atr = float(last["atr"])

    if pd.isna(atr) or atr <= 0:
        return None

    if _is_late_session(last["datetime"]):
        return None

    recent = d.iloc[-26:-6]

    if len(recent) < 15:
        return None

    range_high = float(recent["high"].max())
    range_low = float(recent["low"].min())

    if range_high <= range_low:
        return None

    impulse = d.iloc[-6:-3]
    correction = d.iloc[-3:-1]
    previous = d.iloc[-2]

    impulse_high = float(impulse["high"].max())
    impulse_low = float(impulse["low"].min())

    first_impulse_open = float(impulse.iloc[0]["open"])

    impulse_bullish = int(
        (impulse["close"] > impulse["open"]).sum()
    )

    impulse_bearish = int(
        (impulse["close"] < impulse["open"]).sum()
    )

    close = float(last["close"])
    op = float(last["open"])

    ema20 = float(last["ema20"])
    ema60 = float(last["ema60"])

    if pd.isna(ema20) or pd.isna(ema60):
        return None

    side = None

    if (
        float(impulse.iloc[-1]["close"]) > range_high
        and impulse_high > range_high
        and impulse_bullish >= 2
        and close > ema20
        and ema20 >= ema60
    ):
        side = "BUY"

    elif (
        float(impulse.iloc[-1]["close"]) < range_low
        and impulse_low < range_low
        and impulse_bearish >= 2
        and close < ema20
        and ema20 <= ema60
    ):
        side = "SELL"

    if side is None:
        return None

    direction = 1 if side == "BUY" else -1

    if side == "BUY":
        leg1_size = impulse_high - first_impulse_open

        correction_low = float(correction["low"].min())
        correction_high = float(correction["high"].max())

        correction_depth = impulse_high - correction_low

        structural_stop = correction_low

        confirmation = (
            close > op
            and close > float(previous["close"])
            and close > correction_high
        )

    else:
        leg1_size = first_impulse_open - impulse_low

        correction_high = float(correction["high"].max())
        correction_low = float(correction["low"].min())

        correction_depth = correction_high - impulse_low

        structural_stop = correction_high

        confirmation = (
            close < op
            and close < float(previous["close"])
            and close < correction_low
        )

    if leg1_size < MIN_LEG1_ATR * atr:
        return None

    correction_ratio = correction_depth / leg1_size

    if not (
        MIN_CORRECTION_RATIO
        <= correction_ratio
        <= MAX_CORRECTION_RATIO
    ):
        return None

    if not confirmation:
        return None

    entry = close

    if side == "BUY":
        leg2_progress = entry - correction_low
        tp1 = correction_low + leg1_size
        stop = structural_stop - 0.12 * atr
        risk = entry - stop
        reward = tp1 - entry

    else:
        leg2_progress = correction_high - entry
        tp1 = correction_high - leg1_size
        stop = structural_stop + 0.12 * atr
        risk = stop - entry
        reward = entry - tp1

    if leg2_progress <= 0:
        return None

    leg2_ratio = leg2_progress / leg1_size

    if leg2_ratio >= 1.0:
        return None

    if risk <= 0 or reward <= 0:
        return None

    risk_atr = risk / atr
    reward_r = reward / risk

    if not MIN_STOP_ATR <= risk_atr <= MAX_STOP_ATR:
        return None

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

    reasons.extend([
        "حد ضرر پشت انتهای ساختاری اصلاح",
        "TP1 بر اساس تصویرسازی AB=CD",
        f"نسبت هدف به ریسک: {reward_r:.2f}R",
    ])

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
