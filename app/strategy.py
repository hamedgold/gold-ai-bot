import pandas as pd

def _ema(series, period):
    return series.ewm(span=period, adjust=False).mean()

def analyze(df):
    if df is None or len(df) < 70:
        return None

    d = df.copy()
    close = d["close"]
    d["ema20"] = _ema(close, 20)
    d["ema60"] = _ema(close, 60)
    d["range"] = d["high"] - d["low"]
    d["atr"] = d["range"].rolling(14).mean()

    last = d.iloc[-1]
    prev = d.iloc[-2]
    recent = d.iloc[-21:-1]
    atr = float(last["atr"])

    if pd.isna(atr) or atr <= 0:
        return None

    score_buy = 0
    score_sell = 0
    reasons_buy, reasons_sell = [], []

    if last["close"] > last["ema60"]:
        score_buy += 20
        reasons_buy.append("قیمت بالای میانگین ۶۰")

    if last["close"] < last["ema60"]:
        score_sell += 20
        reasons_sell.append("قیمت پایین میانگین ۶۰")

    if last["ema20"] > last["ema60"]:
        score_buy += 15
        reasons_buy.append("ترتیب صعودی میانگین‌ها")

    if last["ema20"] < last["ema60"]:
        score_sell += 15
        reasons_sell.append("ترتیب نزولی میانگین‌ها")

    if last["close"] > prev["high"]:
        score_buy += 20
        reasons_buy.append("شکست سقف کندل قبل")

    if last["close"] < prev["low"]:
        score_sell += 20
        reasons_sell.append("شکست کف کندل قبل")

    if last["close"] > recent["high"].max():
        score_buy += 25
        reasons_buy.append("شکست سقف محدوده اخیر")

    if last["close"] < recent["low"].min():
        score_sell += 25
        reasons_sell.append("شکست کف محدوده اخیر")

    body = abs(float(last["close"] - last["open"]))

    if body >= 0.6 * atr and last["close"] > last["open"]:
        score_buy += 20
        reasons_buy.append("کندل صعودی قدرتمند")

    if body >= 0.6 * atr and last["close"] < last["open"]:
        score_sell += 20
        reasons_sell.append("کندل نزولی قدرتمند")

    side, score, reasons = (
        ("BUY", score_buy, reasons_buy)
        if score_buy >= score_sell
        else ("SELL", score_sell, reasons_sell)
    )

    if score < 80:
        return None

    entry = float(last["close"])
    stop = entry - 1.2 * atr if side == "BUY" else entry + 1.2 * atr
    direction = 1 if side == "BUY" else -1

    return {
        "side": side,
        "score": min(score, 100),
        "entry": entry,
        "stop": stop,
        "atr": atr,
        "direction": direction,
        "reasons": reasons,
        "time": str(last["datetime"]),
        "tp1": entry + direction * 1.0 * atr,
        "tp2": entry + direction * 2.0 * atr,
        "tp3": entry + direction * 3.0 * atr,
        "tp4": entry + direction * 4.0 * atr,
    }


def reversal_level(df, trade):
    d = df.copy()
    d["ema20"] = _ema(d["close"], 20)
    d["ema60"] = _ema(d["close"], 60)

    last, prev = d.iloc[-1], d.iloc[-2]
    direction = trade["direction"]
    against = 0

    if (direction == 1 and last["close"] < last["ema20"]) or \
       (direction == -1 and last["close"] > last["ema20"]):
        against += 1

    if (direction == 1 and last["ema20"] < prev["ema20"]) or \
       (direction == -1 and last["ema20"] > prev["ema20"]):
        against += 1

    window = d.iloc[-6:-1]

    if direction == 1 and last["close"] < window["low"].min():
        against += 1

    if direction == -1 and last["close"] > window["high"].max():
        against += 1

    if (direction == 1 and last["close"] < last["ema60"]) or \
       (direction == -1 and last["close"] > last["ema60"]):
        against += 1

    return min(against, 4)
