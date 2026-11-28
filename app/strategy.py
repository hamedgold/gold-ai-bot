
import pandas as pd


# تنظیمات اولیه مدیریت ریسک برای آزمایش دمو
ATR_PERIOD = 14
SWING_LOOKBACK = 7

STOP_BUFFER_ATR = 0.20
MIN_STOP_ATR = 0.35
MAX_STOP_ATR = 2.00

MIN_REWARD_RISK = 2.00

TP_R_MULTIPLES = {
    "tp1": 2.0,
    "tp2": 3.0,
    "tp3": 4.0,
    "tp4": 5.0,
}


def _ema(series, period):
    return series.ewm(span=period, adjust=False).mean()


def _prepare_closed_data(df):
    if df is None or len(df) < 71:
        return None

    d = df.copy()

    required = ["open", "high", "low", "close", "datetime"]
    if any(col not in d.columns for col in required):
        return None

    d = d.sort_values("datetime").reset_index(drop=True)

    for col in ["open", "high", "low", "close"]:
        d[col] = pd.to_numeric(d[col], errors="coerce")

    d = d.dropna(subset=["open", "high", "low", "close"])

    # حذف کندل در حال تشکیل
    d = d.iloc[:-1].copy()

    if len(d) < 70:
        return None

    return d.reset_index(drop=True)


def _add_indicators(df):
    d = df.copy()

    d["ema20"] = _ema(d["close"], 20)
    d["ema60"] = _ema(d["close"], 60)

    previous_close = d["close"].shift(1)

    tr1 = d["high"] - d["low"]
    tr2 = (d["high"] - previous_close).abs()
    tr3 = (d["low"] - previous_close).abs()

    true_range = pd.concat(
        [tr1, tr2, tr3],
        axis=1
    ).max(axis=1)

    d["atr"] = true_range.rolling(ATR_PERIOD).mean()

    return d


def _calculate_risk_levels(d, side, entry, atr):
    """
    تعیین حد ضرر پشت کندل تأییدیه و کف/سقف ساختاری.
    حد ضرر باید بیرون از محدوده نوسان معمول باشد.
    """

    recent = d.iloc[-SWING_LOOKBACK:]
    signal = d.iloc[-1]

    buffer = STOP_BUFFER_ATR * atr

    if side == "BUY":
        signal_low = float(signal["low"])
        swing_low = float(recent["low"].min())

        anchor = min(signal_low, swing_low)
        stop = anchor - buffer

        anchor_type = (
            "کندل تأییدیه"
            if signal_low <= swing_low
            else "کف ساختاری"
        )

        risk = entry - stop

    else:
        signal_high = float(signal["high"])
        swing_high = float(recent["high"].max())

        anchor = max(signal_high, swing_high)
        stop = anchor + buffer

        anchor_type = (
            "کندل تأییدیه"
            if signal_high >= swing_high
            else "سقف ساختاری"
        )

        risk = stop - entry

    if risk <= 0:
        return None

    risk_atr = risk / atr

    # حد ضرر بیش از حد کوچک یا بزرگ پذیرفته نمی‌شود
    if risk_atr < MIN_STOP_ATR:
        return None

    if risk_atr > MAX_STOP_ATR:
        return None

    return {
        "stop": float(stop),
        "risk": float(risk),
        "risk_atr": float(risk_atr),
        "stop_anchor": anchor_type,
        "buffer": float(buffer),
    }


def _calculate_targets(entry, direction, risk):
    targets = {}

    for name, multiple in TP_R_MULTIPLES.items():
        targets[name] = (
            entry + direction * risk * multiple
        )

    return targets


def analyze(df):
    d = _prepare_closed_data(df)

    if d is None:
        return None

    d = _add_indicators(d)

    last = d.iloc[-1]
    prev = d.iloc[-2]
    recent = d.iloc[-21:-1]

    atr = float(last["atr"])

    if pd.isna(atr) or atr <= 0:
        return None

    score_buy = 0
    score_sell = 0

    reasons_buy = []
    reasons_sell = []

    # موقعیت قیمت نسبت به EMA60
    if last["close"] > last["ema60"]:
        score_buy += 20
        reasons_buy.append("قیمت بالای EMA60")

    elif last["close"] < last["ema60"]:
        score_sell += 20
        reasons_sell.append("قیمت پایین EMA60")

    # ترتیب EMA20 و EMA60
    if last["ema20"] > last["ema60"]:
        score_buy += 15
        reasons_buy.append("ترتیب صعودی میانگین‌ها")

    elif last["ema20"] < last["ema60"]:
        score_sell += 15
        reasons_sell.append("ترتیب نزولی میانگین‌ها")

    # شکست محدوده یا کندل قبلی
    range_high = recent["high"].max()
    range_low = recent["low"].min()

    if last["close"] > range_high:
        score_buy += 25
        reasons_buy.append("شکست سقف محدوده اخیر")

    elif last["close"] < range_low:
        score_sell += 25
        reasons_sell.append("شکست کف محدوده اخیر")

    elif last["close"] > prev["high"]:
        score_buy += 20
        reasons_buy.append("شکست سقف کندل قبل")

    elif last["close"] < prev["low"]:
        score_sell += 20
        reasons_sell.append("شکست کف کندل قبل")

    # قدرت بدنه کندل
    body = abs(float(last["close"] - last["open"]))

    if body >= 0.6 * atr and last["close"] > last["open"]:
        score_buy += 20
        reasons_buy.append("کندل صعودی قدرتمند")

    elif body >= 0.6 * atr and last["close"] < last["open"]:
        score_sell += 20
        reasons_sell.append("کندل نزولی قدرتمند")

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

    if score < 80:
        return None

    entry = float(last["close"])
    direction = 1 if side == "BUY" else -1

    # محاسبه حد ضرر ساختاری
    risk_data = _calculate_risk_levels(
        d=d,
        side=side,
        entry=entry,
        atr=atr,
    )

    if risk_data is None:
        return None

    stop = risk_data["stop"]
    risk = risk_data["risk"]

    # محاسبه حد سود بر اساس ریسک واقعی
    targets = _calculate_targets(
        entry=entry,
        direction=direction,
        risk=risk,
    )

    # حداقل نسبت سود به ضرر
    actual_rr = abs(targets["tp1"] - entry) / risk

    if actual_rr < MIN_REWARD_RISK:
        return None

    reasons = list(reasons)
    reasons.append(
        f"حد ضرر پشت {risk_data['stop_anchor']}"
    )
    reasons.append(
        f"ریسک {risk_data['risk_atr']:.2f} برابر ATR"
    )
    reasons.append("حد سود بر اساس نسبت ریسک به بازده")

    return {
        "side": side,
        "score": min(score, 100),
        "entry": entry,
        "stop": stop,
        "risk": risk,
        "risk_atr": risk_data["risk_atr"],
        "stop_anchor": risk_data["stop_anchor"],
        "atr": atr,
        "direction": direction,
        "reasons": reasons,
        "time": str(last["datetime"]),
        "tp1": targets["tp1"],
        "tp2": targets["tp2"],
        "tp3": targets["tp3"],
        "tp4": targets["tp4"],
    }


def reversal_level(df, trade):
    d = _prepare_closed_data(df)

    if d is None or not trade:
        return 0

    d = _add_indicators(d)

    last = d.iloc[-1]
    prev = d.iloc[-2]

    direction = int(trade["direction"])
    against = 0

    # سطح اول: عبور از EMA20
    if (
        direction == 1 and last["close"] < last["ema20"]
    ) or (
        direction == -1 and last["close"] > last["ema20"]
    ):
        against += 1

    # سطح دوم: تغییر جهت EMA20
    if (
        direction == 1 and last["ema20"] < prev["ema20"]
    ) or (
        direction == -1 and last["ema20"] > prev["ema20"]
    ):
        against += 1

    # سطح سوم: شکست ساختار کوتاه‌مدت
    window = d.iloc[-6:-1]

    if (
        direction == 1 and last["close"] < window["low"].min()
    ) or (
        direction == -1 and last["close"] > window["high"].max()
    ):
        against += 1

    # سطح چهارم: عبور از EMA60
    if (
        direction == 1 and last["close"] < last["ema60"]
    ) or (
        direction == -1 and last["close"] > last["ema60"]
    ):
        against += 1

    return min(against, 4)
