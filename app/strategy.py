import pandas as pd

from app.strategy import (
    _prepare_closed_data,
    _add_indicators,
    _calculate_risk_levels,
    _calculate_targets,
    _session_info,
)

MIN_BARS = 70
RANGE_BARS = 8
MAX_PATTERN_BARS = 24
MAX_STOP_ATR = 2.0


def _entry_session_allowed(timestamp):
    ts = pd.Timestamp(timestamp)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")

    sessions = [
        (ts.tz_convert("Asia/Tokyo"), 9, 18),
        (ts.tz_convert("Europe/London"), 8, 17),
        (ts.tz_convert("America/New_York"), 8, 17),
    ]

    active = []
    for local, start_hour, end_hour in sessions:
        minute = local.hour * 60 + local.minute
        start = start_hour * 60
        end = end_hour * 60

        if start <= minute < end:
            active.append(end - minute)

    if not active:
        return False

    return not any(minutes_left <= 30 for minutes_left in active)


def _detect_sp2l(d):
    last_i = len(d) - 1
    start_i = max(60, last_i - MAX_PATTERN_BARS)

    for breakout_i in range(last_i - 3, start_i, -1):
        base = d.iloc[max(0, breakout_i - RANGE_BARS):breakout_i]
        if len(base) < RANGE_BARS:
            continue

        br = d.iloc[breakout_i]
        atr = float(br["atr"])

        if pd.isna(atr) or atr <= 0:
            continue

        base_high = float(base["high"].max())
        base_low = float(base["low"].min())

        direction = 0
        if (
            float(br["close"]) > base_high
            and float(br["close"] - br["open"]) >= 0.30 * atr
        ):
            direction = 1
        elif (
            float(br["close"]) < base_low
            and float(br["open"] - br["close"]) >= 0.30 * atr
        ):
            direction = -1

        if direction == 0 or breakout_i + 1 > last_i:
            continue

        follow = d.iloc[breakout_i + 1]

        if direction == 1:
            if not (
                float(follow["close"]) > float(br["close"])
                and float(follow["close"]) >= base_high
            ):
                continue
        else:
            if not (
                float(follow["close"]) < float(br["close"])
                and float(follow["close"]) <= base_low
            ):
                continue

        correction = d.iloc[breakout_i + 2:last_i]
        if len(correction) < 1:
            continue

        last = d.iloc[last_i]

        if direction == 1:
            leg1 = float(br["high"]) - base_high
            correction_low = float(correction["low"].min())
            correction_size = float(br["high"]) - correction_low
            leg2 = float(last["high"]) - correction_low

            confirmation = (
                float(last["close"]) > float(last["open"])
                and float(last["close"]) > float(d.iloc[-2]["high"])
            )
        else:
            leg1 = base_low - float(br["low"])
            correction_high = float(correction["high"].max())
            correction_size = correction_high - float(br["low"])
            leg2 = correction_high - float(last["low"])

            confirmation = (
                float(last["close"]) < float(last["open"])
                and float(last["close"]) < float(d.iloc[-2]["low"])
            )

        if leg1 <= 0 or not confirmation:
            continue

        if correction_size < 0.15 * atr:
            continue
        if correction_size > 1.5 * leg1:
            continue

        ratio = leg2 / leg1
        if not 0.55 <= ratio <= 1.45:
            continue

        if leg2 > 3.2 * atr:
            continue

        return {
            "direction": direction,
            "ratio": ratio,
            "leg1": leg1,
            "leg2": leg2,
        }

    return None


def analyze_sp2l(df):
    d = _prepare_closed_data(df, interval_minutes=5)
    if d is None or len(d) < MIN_BARS:
        return None

    d = _add_indicators(d)
    last = d.iloc[-1]

    if not _entry_session_allowed(last["datetime"]):
        return None

    pattern = _detect_sp2l(d)
    if pattern is None:
        return None

    direction = pattern["direction"]
    side = "BUY" if direction == 1 else "SELL"
    entry = float(last["close"])
    atr = float(last["atr"])

    risk_data = _calculate_risk_levels(d, side, entry, atr)
    if risk_data is None or risk_data["risk_atr"] > MAX_STOP_ATR:
        return None

    targets = _calculate_targets(entry, direction, risk_data["risk"])
    session, _ = _session_info(last["datetime"])

    return {
        "strategy": "SP2L",
        "side": side,
        "direction": direction,
        "entry": entry,
        "stop": risk_data["stop"],
        "risk": risk_data["risk"],
        "risk_atr": risk_data["risk_atr"],
        "stop_anchor": risk_data["stop_anchor"],
        "atr": atr,
        "time": str(last["datetime"]),
        "session": session,
        "tp1": targets["tp1"],
        "tp2": targets["tp2"],
        "tp3": targets["tp3"],
        "tp4": targets["tp4"],
        "score": 80,
        "reasons": [
            "شکست محدوده و کندل پیگیری",
            "اصلاح پس از حرکت اولیه",
            f"نسبت لگ دوم به اول: {pattern['ratio']:.2f}",
            "تأیید ساختار قیمت",
        ],
    }
