import pandas as pd

from app.strategy import (
    _prepare_closed_data,
    _add_indicators,
)

CHANNEL_LOOKBACK = 80
MIN_PIVOTS = 3

CHANNEL_MIN_WIDTH_ATR = 0.5
CHANNEL_MAX_WIDTH_ATR = 8.0

BREAKOUT_ATR_BUFFER = 0.08
MIN_BREAKOUT_BODY_ATR = 0.25
MAX_BREAKOUT_DISTANCE_ATR = 1.5

MIN_STOP_ATR = 0.20
MAX_STOP_ATR = 2.00
STOP_BUFFER_ATR = 0.12


def _pivots(df, column, kind):
    values = df[column].astype(float).tolist()
    points = []

    for i in range(2, len(values) - 2):
        value = values[i]
        left = values[i - 2:i]
        right = values[i + 1:i + 3]

        if kind == "high":
            if value >= max(left) and value > max(right):
                points.append((i, value))
        else:
            if value <= min(left) and value < min(right):
                points.append((i, value))

    return points


def _linear_slope(points):
    if len(points) < MIN_PIVOTS:
        return None

    xs = [float(item[0]) for item in points]
    ys = [float(item[1]) for item in points]

    x_mean = sum(xs) / len(xs)
    y_mean = sum(ys) / len(ys)

    denominator = sum(
        (x - x_mean) ** 2 for x in xs
    )

    if denominator <= 0:
        return None

    numerator = sum(
        (x - x_mean) * (y - y_mean)
        for x, y in zip(xs, ys)
    )

    return numerator / denominator


def _median(values):
    return float(pd.Series(values).median())


def _detect_channel(history, atr):
    if history is None or len(history) < CHANNEL_LOOKBACK:
        return None

    d = (
        history.iloc[-CHANNEL_LOOKBACK:]
        .reset_index(drop=True)
    )

    highs = _pivots(d, "high", "high")
    lows = _pivots(d, "low", "low")

    if (
        len(highs) < MIN_PIVOTS
        or len(lows) < MIN_PIVOTS
    ):
        return None

    high_slope = _linear_slope(highs)
    low_slope = _linear_slope(lows)

    if high_slope is None or low_slope is None:
        return None

    slope_difference = abs(high_slope - low_slope)

    if slope_difference * CHANNEL_LOOKBACK > 0.8 * atr:
        return None

    slope = (high_slope + low_slope) / 2.0

    upper_intercept = _median([
        price - slope * index
        for index, price in highs
    ])

    lower_intercept = _median([
        price - slope * index
        for index, price in lows
    ])

    width = upper_intercept - lower_intercept

    if width <= 0:
        return None

    if not (
        CHANNEL_MIN_WIDTH_ATR * atr
        <= width
        <= CHANNEL_MAX_WIDTH_ATR * atr
    ):
        return None

    upper_errors = [
        abs(
            price
            - (upper_intercept + slope * index)
        )
        for index, price in highs
    ]

    lower_errors = [
        abs(
            price
            - (lower_intercept + slope * index)
        )
        for index, price in lows
    ]

    fit_error = _median(
        upper_errors + lower_errors
    )

    if fit_error > 0.35 * atr:
        return None

    upper_touches = sum(
        error <= 0.30 * atr
        for error in upper_errors
    )

    lower_touches = sum(
        error <= 0.30 * atr
        for error in lower_errors
    )

    if upper_touches < 2 or lower_touches < 2:
        return None

    slope_move = slope * 20

    if slope_move > 0.15 * atr:
        direction = 1
        label = "کانال صعودی"
    elif slope_move < -0.15 * atr:
        direction = -1
        label = "کانال نزولی"
    else:
        direction = 0
        label = "کانال تقریباً افقی"

    return {
        "slope": float(slope),
        "upper_intercept": float(upper_intercept),
        "lower_intercept": float(lower_intercept),
        "width": float(width),
        "direction": direction,
        "label": label,
        "fit_error": float(fit_error),
        "touches": upper_touches + lower_touches,
    }


def _line_value(intercept, slope, index):
    return float(intercept + slope * index)


def analyze_channel_breakout(df):
    d = _prepare_closed_data(
        df,
        interval_minutes=5,
    )

    if d is None or len(d) < CHANNEL_LOOKBACK + 10:
        return None

    d = _add_indicators(d)

    last = d.iloc[-1]
    previous = d.iloc[-2]

    atr = float(last["atr"])

    if pd.isna(atr) or atr <= 0:
        return None

    history = d.iloc[
        -(CHANNEL_LOOKBACK + 2):-2
    ].copy()

    channel = _detect_channel(
        history,
        atr,
    )

    if channel is None:
        return None

    previous_index = CHANNEL_LOOKBACK
    last_index = CHANNEL_LOOKBACK + 1

    upper_previous = _line_value(
        channel["upper_intercept"],
        channel["slope"],
        previous_index,
    )

    upper_last = _line_value(
        channel["upper_intercept"],
        channel["slope"],
        last_index,
    )

    lower_previous = _line_value(
        channel["lower_intercept"],
        channel["slope"],
        previous_index,
    )

    lower_last = _line_value(
        channel["lower_intercept"],
        channel["slope"],
        last_index,
    )

    previous_close = float(previous["close"])
    close = float(last["close"])
    op = float(last["open"])
    high = float(last["high"])
    low = float(last["low"])

    body = abs(close - op)
    buffer = BREAKOUT_ATR_BUFFER * atr

    bullish_confirmation = (
        close > op
        and close > previous_close
        and body >= MIN_BREAKOUT_BODY_ATR * atr
    )

    bearish_confirmation = (
        close < op
        and close < previous_close
        and body >= MIN_BREAKOUT_BODY_ATR * atr
    )

    buy_breakout = (
        previous_close > upper_previous + buffer
        and close > upper_last + buffer
        and bullish_confirmation
        and close - upper_last
        <= MAX_BREAKOUT_DISTANCE_ATR * atr
    )

    sell_breakout = (
        previous_close < lower_previous - buffer
        and close < lower_last - buffer
        and bearish_confirmation
        and lower_last - close
        <= MAX_BREAKOUT_DISTANCE_ATR * atr
    )

    if buy_breakout:
        side = "BUY"
        direction = 1

        structural_stop = min(
            float(previous["low"]),
            low,
        )

        stop = (
            structural_stop
            - STOP_BUFFER_ATR * atr
        )

        entry = close
        risk = entry - stop

        reasons = [
            channel["label"],
            "بسته‌شدن دو کندل خارج از مرز بالایی کانال",
            "تأیید شکست با کندل صعودی",
            "بدنه کندل تأیید نسبت به ATR مناسب است",
            "ورود بیش از حد از مرز کانال فاصله نگرفته است",
        ]

    elif sell_breakout:
        side = "SELL"
        direction = -1

        structural_stop = max(
            float(previous["high"]),
            high,
        )

        stop = (
            structural_stop
            + STOP_BUFFER_ATR * atr
        )

        entry = close
        risk = stop - entry

        reasons = [
            channel["label"],
            "بسته‌شدن دو کندل خارج از مرز پایینی کانال",
            "تأیید شکست با کندل نزولی",
            "بدنه کندل تأیید نسبت به ATR مناسب است",
            "ورود بیش از حد از مرز کانال فاصله نگرفته است",
        ]

    else:
        return None

    if risk <= 0:
        return None

    risk_atr = risk / atr

    if not MIN_STOP_ATR <= risk_atr <= MAX_STOP_ATR:
        return None

    tp1 = entry + direction * risk
    tp2 = entry + direction * risk * 2
    tp3 = entry + direction * risk * 3
    tp4 = entry + direction * risk * 4

    fit_quality = max(
        0,
        10 - int(channel["fit_error"] / atr * 20),
    )

    touch_quality = min(
        5,
        int(channel["touches"]),
    )

    score = min(
        95,
        75 + fit_quality + touch_quality,
    )

    reasons.extend([
        "حد ضرر پشت ساختار کندل شکست و تأیید",
        "کیفیت برازش مرزهای کانال بررسی شده است",
    ])

    return {
        "strategy": "شکست کانال با تأییدیه",
        "side": side,
        "direction": direction,
        "score": int(score),
        "entry": float(entry),
        "stop": float(stop),
        "risk": float(risk),
        "risk_atr": float(risk_atr),
        "atr": float(atr),
        "stop_anchor": "پشت ساختار کندل شکست و تأیید",
        "tp1": float(tp1),
        "tp2": float(tp2),
        "tp3": float(tp3),
        "tp4": float(tp4),
        "time": str(last["datetime"]),
        "reasons": reasons,
        "channel_type": channel["label"],
        "channel_width_atr": float(
            channel["width"] / atr
        ),
    }
