
import pandas as pd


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

    # آخرین کندل ممکن است هنوز در حال تشکیل باشد.
    # برای تحلیل محافظه‌کارانه از آن استفاده نمی‌کنیم.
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

    d["atr"] = true_range.rolling(14).mean()

    return d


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

    # جهت قیمت نسبت به EMA60
    if last["close"] > last["ema60"]:
        score_buy += 20
        reasons_buy.append("قیمت بالای EMA60")

    elif last["close"] < last["ema60"]:
        score_sell += 20
        reasons_sell.append("قیمت پایین EMA60")

    # ترتیب میانگین‌ها
    if last["ema20"] > last["ema60"]:
        score_buy += 15
        reasons_buy.append("ترتیب صعودی EMA20 و EMA60")

    elif last["ema20"] < last["ema60"]:
        score_sell += 15
        reasons_sell.append("ترتیب نزولی EMA20 و EMA60")

    # شکست محدوده؛ برای جلوگیری از امتیاز تکراری،
    # شکست محدوده و شکست کندل قبلی با هم جمع نمی‌شوند.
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

    if score < 80:
        return None

    entry = float(last["close"])
    direction = 1 if side == "BUY" else -1

    stop = entry - direction * 1.2 * atr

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
