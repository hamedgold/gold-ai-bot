import pandas as pd

from app.strategy import (
    _prepare_closed_data,
    _add_indicators,
    _session_info,
)

MIN_SP2L_SCORE = 80
MAX_STOP_ATR = 2.0
STOP_BUFFER_ATR = 0.12


def analyze_sp2l(df):
    d = _prepare_closed_data(df, interval_minutes=5)

    if d is None or len(d) < 75:
        return None

    d = _add_indicators(d)

    last = d.iloc[-1]
    atr = float(last["atr"])

    if pd.isna(atr) or atr <= 0:
        return None

    base = d.iloc[-31:-7]
    first_leg = d.iloc[-7:-4]
    correction_data = d.iloc[-4:-1]

    if base.empty or first_leg.empty or correction_data.empty:
        return None

    range_high = float(base["high"].max())
    range_low = float(base["low"].min())

    leg_high = float(first_leg["high"].max())
    leg_low = float(first_leg["low"].min())

    close = float(last["close"])
    op = float(last["open"])

    if (
        leg_high > range_high
        and float(first_leg.iloc[-1]["close"]) > range_high
        and close > range_high
        and close > op
    ):
        side = "BUY"
        direction = 1
        leg1 = leg_high - range_high
        correction_anchor = float(correction_data["low"].min())
        correction = leg_high - correction_anchor
        leg2 = close - correction_anchor

    elif (
        leg_low < range_low
        and float(first_leg.iloc[-1]["close"]) < range_low
        and close < range_low
        and close < op
    ):
        side = "SELL"
        direction = -1
        leg1 = range_low - leg_low
        correction_anchor = float(correction_data["high"].max())
        correction = correction_anchor - leg_low
        leg2 = correction_anchor - close

    else:
        return None

    if leg1 <= 0 or correction <= 0 or leg2 <= 0:
        return None

    correction_ratio = correction / leg1
    leg_ratio = leg2 / leg1

    if not 0.15 <= correction_ratio <= 1.50:
        return None

    if not 0.55 <= leg_ratio <= 1.45:
        return None

    if leg2 > 3.2 * atr:
        return None

    if direction == 1:
        stop = correction_anchor - STOP_BUFFER_ATR * atr
    else:
        stop = correction_anchor + STOP_BUFFER_ATR * atr

    entry = close
    risk = abs(entry - stop)
    risk_atr = risk / atr

    if risk <= 0 or risk_atr > MAX_STOP_ATR:
        return None

    score = 80
    reasons = [
        "شکست محدوده",
        "تشکیل اسپایک اولیه",
        "اصلاح پس از موج اول",
        "تشکیل موج دوم",
        "تأیید ادامه حرکت",
    ]

    if 0.75 <= leg_ratio <= 1.25:
        score += 5
        reasons.append("تناسب مناسب موج دوم با موج اول")

    if correction_ratio <= 0.65:
        score += 5
        reasons.append("اصلاح کنترل‌شده")

    if direction == 1 and close > float(last["ema20"]):
        score += 5
        reasons.append("قیمت بالای EMA20")

    if direction == -1 and close < float(last["ema20"]):
        score += 5
        reasons.append("قیمت پایین EMA20")

    score = min(score, 100)

    if score < MIN_SP2L_SCORE:
        return None

    tp1 = entry + direction * risk
    session, preferred = _session_info(last["datetime"])

    reasons.append(f"نسبت موج دوم به اول: {leg_ratio:.2f}")
    reasons.append(f"ریسک حد ضرر: {risk_atr:.2f} ATR")

    return {
        "strategy": "SP2L",
        "side": side,
        "direction": direction,
        "score": score,
        "entry": float(entry),
        "stop": float(stop),
        "risk": float(risk),
        "risk_atr": float(risk_atr),
        "stop_anchor": "پشت محدوده اصلاح",
        "atr": float(atr),
        "tp1": float(tp1),
        "time": str(last["datetime"]),
        "session": session,
        "preferred_session": preferred,
        "reasons": reasons,
    }
