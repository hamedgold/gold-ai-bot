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

    range_high = float(recent["high"].max())
    range_low = float(recent["low"].min())
    range_width = range_high - range_low

    if range_width <= 0:
        return None

    impulse = d.iloc[-5:-2]
    impulse_high = float(impulse["high"].max())
    impulse_low = float(impulse["low"].min())
    impulse_size = impulse_high - impulse_low

    if impulse_size < 1.2 * atr:
        return None

    close = float(last["close"])
    op = float(last["open"])

    ema20 = float(last["ema20"])
    ema60 = float(last["ema60"])

    if pd.isna(ema20) or pd.isna(ema60):
        return None

    side = None

    if impulse_high > range_high and close > ema20 and ema20 >= ema60:
        side = "BUY"

    elif impulse_low < range_low and close < ema20 and ema20 <= ema60:
        side = "SELL"

    if side is None:
        return None

    direction = 1 if side == "BUY" else -1

    impulse_bullish = int((impulse["close"] > impulse["open"]).sum())
    impulse_bearish = int((impulse["close"] < impulse["open"]).sum())

    if side == "BUY" and impulse_bullish < 2:
        return None

    if side == "SELL" and impulse_bearish < 2:
        return None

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

    if not 0.15 <= correction_ratio <= 0.75:
        return None

    if not confirmation:
        return None

    entry = close

    if side == "BUY":
        leg2_progress = entry - correction_low
    else:
        leg2_progress = correction_high - entry

    if leg2_progress <= 0:
        return None

    leg2_ratio = leg2_progress / leg1_size

    if leg2_ratio > 1.45:
        return None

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
    }
