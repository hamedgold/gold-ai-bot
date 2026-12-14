import asyncio
import logging
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from app.data import fetch_gold_bars
from app.strategy import (
    analyze,
    reversal_level,
    range_alert,
    continuation_strength,
    _prepare_closed_data,
    _session_info,
    get_15m_trend,
    volume_spike_ratio,
)
from app.sp2l_strategy import analyze_sp2l
from app.channel import analyze_channel_breakout
from app.state import load_state, save_state

log = logging.getLogger(__name__)

MIN_SIGNAL_SCORE = 60
SP2L_MIN_SIGNAL_SCORE = 80
CHANNEL_MIN_SIGNAL_SCORE = 80

RANGE_ALERT_COOLDOWN = 20 * 60

VOLUME_SPIKE_THRESHOLD = 1.5
VOLUME_SCORE_BONUS = 5

TEHRAN_TZ = ZoneInfo("Asia/Tehran")

STRATEGIES = {
    "current": {
        "name": "استراتژی اصلی",
        "state_trade": "current_trade",
        "state_signal": "current_last_signal_key",
        "state_alert": "current_last_alert_level",
        "state_tp": "current_last_tp",
        "state_1m": "current_last_processed_1m_time",
        "state_5m": "current_last_processed_5m_time",
        "max_tp": 4,
    },
    "sp2l": {
        "name": "SP2L",
        "state_trade": "sp2l_trade",
        "state_signal": "sp2l_last_signal_key",
        "state_alert": "sp2l_last_alert_level",
        "state_tp": "sp2l_last_tp",
        "state_1m": "sp2l_last_processed_1m_time",
        "state_5m": "sp2l_last_processed_5m_time",
        "max_tp": 1,
    },
    "channel": {
        "name": "شکست کانال با تأییدیه",
        "state_trade": "channel_trade",
        "state_signal": "channel_last_signal_key",
        "state_alert": "channel_last_alert_level",
        "state_tp": "channel_last_tp",
        "state_1m": "channel_last_processed_1m_time",
        "state_5m": "channel_last_processed_5m_time",
        "max_tp": 4,
    },
}


def fmt(value):
    return f"{float(value):.2f}"


def tehran_time(value=None):
    if value is None:
        timestamp = datetime.now(timezone.utc)
    elif isinstance(value, datetime):
        timestamp = value
    else:
        timestamp = datetime.fromisoformat(str(value))

    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)

    return timestamp.astimezone(TEHRAN_TZ).strftime(
        "%Y-%m-%d | %H:%M"
    )


def now_utc():
    return datetime.now(timezone.utc)


def _to_utc(value):
    timestamp = pd.Timestamp(value)

    if timestamp.tzinfo is None:
        return timestamp.tz_localize("UTC")

    return timestamp.tz_convert("UTC")


async def send(context, chat_id, message):
    try:
        await context.bot.send_message(
            chat_id=chat_id,
            text=message,
        )
        return True

    except Exception:
        log.exception("Telegram message failed")
        return False


def _closed_1m_data(df):
    if df is None or df.empty:
        return None

    return _prepare_closed_data(
        df,
        interval_minutes=1,
    )


def _closed_5m_data(df):
    if df is None or df.empty:
        return None

    return _prepare_closed_data(
        df,
        interval_minutes=5,
    )


def range_alert_allowed(state, alert):
    current_key = (
        f'{alert["side"]}:'
        f'{round(float(alert["level"]), 2)}'
    )

    old_key = state.get("last_range_alert_key")
    old_time = state.get("last_range_alert_time")

    if current_key != old_key or not old_time:
        return True, current_key

    try:
        previous = _to_utc(old_time)

        elapsed = (
            pd.Timestamp.now(tz="UTC") - previous
        ).total_seconds()

        return elapsed >= RANGE_ALERT_COOLDOWN, current_key

    except (ValueError, TypeError):
        return True, current_key


def _trade_target_count(strategy_key):
    return STRATEGIES[strategy_key]["max_tp"]


def _trade_tp_key(strategy_key, number):
    return f"tp{number}"


def _apply_market_context(signal, closed_5m):
    if not signal:
        return None

    signal = dict(signal)
    signal["reasons"] = list(
        signal.get("reasons", [])
    )

    trend = get_15m_trend(closed_5m) or {}

    trend_direction = int(
        trend.get("direction", 0) or 0
    )

    signal_direction = int(
        signal.get("direction", 0) or 0
    )

    signal["trend_15m"] = trend.get(
        "label",
        "نامشخص",
    )

    if (
        trend_direction != 0
        and signal_direction == trend_direction
    ):
        signal["score"] = min(
            100,
            int(signal.get("score", 0)) + 5,
        )

        signal["reasons"].append(
            "هم‌جهت با روند ۱۵ دقیقه‌ای"
        )

    elif (
        trend_direction != 0
        and signal_direction != trend_direction
    ):
        signal["reasons"].append(
            "هشدار: سیگنال خلاف جهت روند ۱۵ دقیقه‌ای است"
        )

    else:
        signal["reasons"].append(
            "روند ۱۵ دقیقه‌ای خنثی یا نامشخص است"
        )

    ratio = volume_spike_ratio(closed_5m)

    if ratio is None:
        signal["volume_status"] = (
            "داده حجم در دسترس نیست"
        )

    elif ratio >= VOLUME_SPIKE_THRESHOLD:
        signal["volume_status"] = (
            f"افزایش حجم نسبی: {ratio:.2f} برابر میانه"
        )

        signal["score"] = min(
            100,
            int(signal.get("score", 0))
            + VOLUME_SCORE_BONUS,
        )

        signal["reasons"].append(
            "افزایش حجم نسبی در کندل اخیر"
        )

    else:
        signal["volume_status"] = (
            f"حجم عادی: {ratio:.2f} برابر میانه"
        )

    return signal


def _build_signal_message(signal, strategy_key):
    config = STRATEGIES[strategy_key]

    side_text = (
        "خرید"
        if signal.get("side") == "BUY"
        else "فروش"
    )

    timestamp = signal.get("time")

    try:
        session, _ = _session_info(timestamp)
    except Exception:
        session = "نامشخص"

    stop_anchor = signal.get(
        "stop_anchor",
        "سطح ساختاری",
    )

    risk_atr = signal.get("risk_atr")

    if risk_atr is None:
        atr = float(signal.get("atr", 0) or 0)
        risk = abs(
            float(signal["entry"])
            - float(signal["stop"])
        )

        risk_atr = risk / atr if atr > 0 else 0

    message = (
        "📊 سیگنال جدید طلای جهانی\n\n"
        f"استراتژی: {config['name']}\n"
        f"جهت: {side_text}\n"
        "نماد: XAU/USD\n"
        "تایم‌فریم ورود و تحلیل: ۵ دقیقه\n"
        "تایم‌فریم جهت روند: ۱۵ دقیقه\n"
        "تایم‌فریم مدیریت معامله: ۱ دقیقه\n"
        f"روند ۱۵ دقیقه‌ای: "
        f"{signal.get('trend_15m', 'نامشخص')}\n"
        f"سشن: {session}\n"
        f"حجم بازار: "
        f"{signal.get('volume_status', 'بررسی نشده')}\n"
        f"زمان: {tehran_time(timestamp)}\n\n"
        f"ورود: {fmt(signal['entry'])}\n"
        f"حد ضرر: {fmt(signal['stop'])}\n"
        f"محل حد ضرر: {stop_anchor}\n\n"
        f"🎯 TP1: {fmt(signal['tp1'])}\n"
    )

    if strategy_key != "sp2l":
        for number in range(
            2,
            config["max_tp"] + 1,
        ):
            target_key = f"tp{number}"

            if target_key in signal:
                message += (
                    f"🎯 TP{number}: "
                    f"{fmt(signal[target_key])}\n"
                )

    if signal.get("channel_type"):
        message += (
            f"نوع کانال: {signal['channel_type']}\n"
        )

    if signal.get("channel_width_atr") is not None:
        message += (
            "عرض کانال: "
            f"{float(signal['channel_width_atr']):.2f} ATR\n"
        )

    message += (
        f"\nامتیاز کیفیت: "
        f"{int(signal.get('score', 0))}/100\n"
        f"ریسک حد ضرر: {float(risk_atr):.2f} ATR\n"
        "دلایل:\n- "
        + "\n- ".join(signal.get("reasons", []))
        + "\n\n"
        "⚠️ هشدار آزمایشی است؛ "
        "هیچ سفارش خودکاری ثبت نمی‌شود."
    )

    return message


async def _check_new_signal(
    context,
    chat_id,
    state,
    strategy_key,
    signal,
    minimum_score,
    closed_5m,
):
    config = STRATEGIES[strategy_key]

    trade_key = config["state_trade"]
    signal_key_name = config["state_signal"]

    if state.get(trade_key) is not None:
        return

    if not signal:
        return

    signal = _apply_market_context(
        signal,
        closed_5m,
    )

    if not signal:
        return

    if int(signal.get("score", 0)) < minimum_score:
        return

    signal_key = (
        f'{signal["side"]}:{signal["time"]}'
    )

    if signal_key == state.get(signal_key_name):
        return

    signal = dict(signal)
    signal["strategy"] = config["name"]

    # سیگنال پس از بسته‌شدن کندل ۵ دقیقه‌ای صادر می‌شود.
    signal_time = _to_utc(signal["time"])
    signal["entry_time"] = (
        signal_time + pd.Timedelta(minutes=5)
    ).isoformat()

    signal["trailing_stop"] = None
    signal["review_required"] = False

    message = _build_signal_message(
        signal,
        strategy_key,
    )

    if not await send(context, chat_id, message):
        return

    state[signal_key_name] = signal_key
    state[trade_key] = signal

    state[config["state_alert"]] = 0
    state[config["state_tp"]] = 0
    state[config["state_1m"]] = None
    state[config["state_5m"]] = None

    save_state(state)


async def _manage_one_1m_bar(
    context,
    chat_id,
    state,
    strategy_key,
    trade,
    bar,
    bar_time,
):
    config = STRATEGIES[strategy_key]

    trade_key = config["state_trade"]
    tp_state_key = config["state_tp"]
    alert_state_key = config["state_alert"]

    direction = int(trade["direction"])

    high = float(bar["high"])
    low = float(bar["low"])
    close = float(bar["close"])

    active_stop = float(
        trade.get("trailing_stop")
        if trade.get("trailing_stop") is not None
        else trade["stop"]
    )

    stop_hit = (
        low <= active_stop
        if direction == 1
        else high >= active_stop
    )

    last_tp = int(state.get(tp_state_key, 0))
    reached_targets = []

    for number in range(
        last_tp + 1,
        _trade_target_count(strategy_key) + 1,
    ):
        target_key = _trade_tp_key(
            strategy_key,
            number,
        )

        if target_key not in trade:
            continue

        target = float(trade[target_key])

        reached = (
            high >= target
            if direction == 1
            else low <= target
        )

        if reached:
            reached_targets.append(number)

    if stop_hit and reached_targets:
        targets_text = "، ".join(
            f"TP{number}"
            for number in reached_targets
        )

        message = (
            f"⚠️ وضعیت مبهم معامله - {config['name']}\n\n"
            "در یک کندل یک‌دقیقه‌ای هم حد ضرر و هم تارگت "
            "لمس شده‌اند.\n"
            f"حد ضرر: {fmt(active_stop)}\n"
            f"تارگت‌های لمس‌شده: {targets_text}\n\n"
            "ترتیب برخورد از اطلاعات کندل مشخص نیست. "
            "معامله را روی نمودار بررسی کن.\n"
            f"زمان: {tehran_time(bar_time)}"
        )

        if not await send(context, chat_id, message):
            return False

        trade["review_required"] = True
        trade["ambiguous_bar_time"] = bar_time

        state[trade_key] = trade
        save_state(state)

        return True

    if stop_hit:
        message = (
            f"⛔ حد ضرر معامله {config['name']} لمس شد.\n\n"
            f"حد ضرر: {fmt(active_stop)}\n"
            f"بازه کندل یک‌دقیقه‌ای: "
            f"{fmt(low)} تا {fmt(high)}\n"
            f"زمان: {tehran_time(bar_time)}\n\n"
            "پایش این معامله پایان یافت."
        )

        if not await send(context, chat_id, message):
            return False

        state[trade_key] = None
        state[tp_state_key] = 0
        state[alert_state_key] = 0

        save_state(state)
        return True

    if reached_targets:
        highest = max(reached_targets)

        if len(reached_targets) == 1:
            number = highest
            target_key = _trade_tp_key(
                strategy_key,
                number,
            )

            if strategy_key == "sp2l":
                advice = (
                    "هدف اول SP2L لمس شد. "
                    "پایش این معامله پایان می‌یابد."
                )

            elif number == 1:
                advice = (
                    "به TP1 رسیدی؛ حفاظت از سود را بررسی کن."
                )

            elif number == 2:
                advice = (
                    "به TP2 رسیدی؛ حد ضرر شناور فعال شده است."
                )

            elif (
                continuation_strength(
                    state.get("_latest_5m_data"),
                    trade,
                )
            ):
                advice = (
                    "قدرت حرکت مناسب است؛ ادامه روند قابل بررسی است."
                )

            else:
                advice = (
                    "قدرت حرکت ضعیف شده؛ حفاظت از سود را بررسی کن."
                )

            message = (
                f"🎯 تارگت TP{number} استراتژی "
                f"{config['name']} لمس شد.\n"
                f"سطح هدف: {fmt(trade[target_key])}\n"
                f"بازه کندل یک‌دقیقه‌ای: "
                f"{fmt(low)} تا {fmt(high)}\n"
                f"زمان: {tehran_time(bar_time)}\n\n"
                f"{advice}\n"
                "ربات معامله را خودکار نمی‌بندد."
            )

        else:
            targets_text = "\n".join(
                f"TP{number}: "
                f"{fmt(trade[_trade_tp_key(strategy_key, number)])}"
                for number in reached_targets
            )

            message = (
                f"🎯 چند تارگت استراتژی {config['name']} "
                "در یک کندل یک‌دقیقه‌ای لمس شدند.\n\n"
                f"{targets_text}\n\n"
                "ترتیب دقیق رسیدن به اهداف مشخص نیست.\n"
                f"زمان: {tehran_time(bar_time)}"
            )

        if not await send(context, chat_id, message):
            return False

        state[tp_state_key] = highest

        if strategy_key == "sp2l":
            state[trade_key] = None
            state[tp_state_key] = 0
            state[alert_state_key] = 0
            save_state(state)
            return True

        if highest >= config["max_tp"]:
            state[trade_key] = None
            state[tp_state_key] = 0
            state[alert_state_key] = 0
            save_state(state)
            return True

        if (
            state[tp_state_key] >= 1
            and trade.get("trailing_stop") is None
        ):
            trade["trailing_stop"] = float(
                trade["entry"]
            )

        if state[tp_state_key] >= 2:
            atr = float(trade.get("atr", 0) or 0)

            if atr > 0:
                candidate = close - direction * atr

                old_trail = float(
                    trade.get("trailing_stop")
                    if trade.get("trailing_stop") is not None
                    else trade["stop"]
                )

                if direction == 1:
                    trade["trailing_stop"] = max(
                        old_trail,
                        min(candidate, close),
                    )
                else:
                    trade["trailing_stop"] = min(
                        old_trail,
                        max(candidate, close),
                    )

    state[trade_key] = trade
    save_state(state)

    return True


async def _manage_trade(
    context,
    chat_id,
    state,
    strategy_key,
    df_1m,
    df_5m,
):
    config = STRATEGIES[strategy_key]

    trade_key = config["state_trade"]
    tp_state_key = config["state_tp"]
    alert_state_key = config["state_alert"]
    time_1m_key = config["state_1m"]
    time_5m_key = config["state_5m"]

    trade = state.get(trade_key)

    if not trade:
        return

    if trade.get("review_required"):
        return

    closed_1m = _closed_1m_data(df_1m)

    if closed_1m is None or closed_1m.empty:
        return

    entry_time = _to_utc(
        trade.get(
            "entry_time",
            trade["time"],
        )
    )

    if state.get(time_1m_key):
        last_processed = _to_utc(
            state[time_1m_key]
        )

        unseen = closed_1m.loc[
            closed_1m["datetime"] > last_processed
        ].copy()

        if not unseen.empty:
            first_unseen = _to_utc(
                unseen.iloc[0]["datetime"]
            )

            if (
                first_unseen
                > last_processed + pd.Timedelta(minutes=1)
            ):
                message = (
                    f"⚠️ داده یک‌دقیقه‌ای معامله "
                    f"{config['name']} ناقص است.\n\n"
                    "بین کندل‌های پردازش‌شده فاصله زمانی وجود دارد. "
                    "برای جلوگیری از اعلام نتیجه اشتباه، "
                    "وضعیت معامله را روی نمودار بررسی کن.\n"
                    f"زمان: {tehran_time(first_unseen)}"
                )

                if await send(context, chat_id, message):
                    trade["review_required"] = True
                    state[trade_key] = trade
                    save_state(state)

                return

    else:
        unseen = closed_1m.loc[
            closed_1m["datetime"] >= entry_time
        ].copy()

    unseen = unseen.loc[
        unseen["datetime"] >= entry_time
    ].copy()

    if not unseen.empty:
        state["_latest_5m_data"] = (
            _closed_5m_data(df_5m)
            if df_5m is not None
            else None
        )

        for _, bar in unseen.iterrows():
            bar_time = str(bar["datetime"])

            keep_processing = await _manage_one_1m_bar(
                context,
                chat_id,
                state,
                strategy_key,
                trade,
                bar,
                bar_time,
            )

            state[time_1m_key] = bar_time
            save_state(state)

            if not keep_processing:
                return

            if (
                state.get(trade_key) is None
                or trade.get("review_required")
            ):
                return

    if df_5m is not None:
        closed_5m = _closed_5m_data(df_5m)

        if closed_5m is not None and not closed_5m.empty:
            time_5m = str(
                closed_5m.iloc[-1]["datetime"]
            )

            if state.get(time_5m_key) != time_5m:
                level = reversal_level(
                    closed_5m,
                    trade,
                )

                previous_level = int(
                    state.get(alert_state_key, 0)
                )

                reversal_messages = {
                    1: "🟡 نشانه اولیه ضعف روند مشاهده شد.",
                    2: "🟠 احتمال اصلاح یا برگشت افزایش یافته است.",
                    3: "🔴 ساختار کوتاه‌مدت در خلاف جهت معامله شکسته شده است.",
                    4: "🚨 چند نشانه مهم برگشت هم‌زمان دیده می‌شود.",
                }

                if (
                    level > previous_level
                    and level in reversal_messages
                ):
                    current_close = float(
                        closed_5m.iloc[-1]["close"]
                    )

                    message = (
                        f"{reversal_messages[level]}\n"
                        f"استراتژی: {config['name']}\n"
                        f"جهت معامله: "
                        f"{'خرید' if int(trade['direction']) == 1 else 'فروش'}\n"
                        f"قیمت: {fmt(current_close)}\n"
                        f"زمان: {tehran_time(time_5m)}\n\n"
                        "حفاظت از سود یا خروج را بررسی کن. "
                        "ربات سفارش خودکار نمی‌بندد."
                    )

                    if not await send(
                        context,
                        chat_id,
                        message,
                    ):
                        return

                    state[alert_state_key] = level

                state[time_5m_key] = time_5m

    save_state(state)


def start_monitor(application, chat_id):
    monitor_running = False

    async def monitor(context):
        nonlocal monitor_running

        if monitor_running:
            log.warning(
                "Previous monitoring cycle is still running"
            )
            return

        monitor_running = True
        state = None
        state_loaded = False

        try:
            state = load_state()

            if not isinstance(state, dict):
                raise ValueError("Invalid state format")

            state_loaded = True

            df_5m = await asyncio.to_thread(
                fetch_gold_bars,
                "5min",
                240,
            )

            if (
                df_5m is None
                or df_5m.empty
                or len(df_5m) < 90
            ):
                raise RuntimeError(
                    "داده پنج‌دقیقه‌ای کافی دریافت نشد."
                )

            df_5m = (
                df_5m.sort_values("datetime")
                .reset_index(drop=True)
            )

            has_open_trade = any(
                state.get(config["state_trade"]) is not None
                for config in STRATEGIES.values()
            )

            if has_open_trade:
                df_1m = await asyncio.to_thread(
                    fetch_gold_bars,
                    "1min",
                    150,
                )

                if df_1m is not None and not df_1m.empty:
                    for strategy_key, config in STRATEGIES.items():
                        if state.get(config["state_trade"]) is not None:
                            await _manage_trade(
                                context,
                                chat_id,
                                state,
                                strategy_key,
                                df_1m,
                                df_5m,
                            )

            closed = _closed_5m_data(df_5m)

            if closed is None or closed.empty:
                raise RuntimeError(
                    "کندل بسته‌شده پنج‌دقیقه‌ای موجود نیست."
                )

            last = closed.iloc[-1]
            bar_time = str(last["datetime"])

            alert = range_alert(closed)

            if alert:
                allowed, key = range_alert_allowed(
                    state,
                    alert,
                )

                if allowed:
                    message = (
                        "👀 هشدار آماده‌باش شکست رنج\n\n"
                        f'{alert["message"]}\n'
                        f'سطح محدوده: {fmt(alert["level"])}\n'
                        f"زمان: {tehran_time(bar_time)}\n\n"
                        "این هشدار ورود نیست؛ "
                        "منتظر نشانه معتبر شکست باش."
                    )

                    if await send(
                        context,
                        chat_id,
                        message,
                    ):
                        state["last_range_alert_key"] = key
                        state["last_range_alert_time"] = (
                            now_utc().isoformat()
                        )

            if (
                state.get("current_last_processed_5m_time")
                != bar_time
                and state.get("current_trade") is None
            ):
                current_signal = analyze(closed)

                await _check_new_signal(
                    context,
                    chat_id,
                    state,
                    "current",
                    current_signal,
                    MIN_SIGNAL_SCORE,
                    closed,
                )

            state["current_last_processed_5m_time"] = bar_time

            if (
                state.get("sp2l_last_processed_5m_time")
                != bar_time
                and state.get("sp2l_trade") is None
            ):
                sp2l_signal = analyze_sp2l(closed)

                await _check_new_signal(
                    context,
                    chat_id,
                    state,
                    "sp2l",
                    sp2l_signal,
                    SP2L_MIN_SIGNAL_SCORE,
                    closed,
                )

            state["sp2l_last_processed_5m_time"] = bar_time

            if (
                state.get("channel_last_processed_5m_time")
                != bar_time
                and state.get("channel_trade") is None
            ):
                channel_signal = analyze_channel_breakout(
                    closed
                )

                await _check_new_signal(
                    context,
                    chat_id,
                    state,
                    "channel",
                    channel_signal,
                    CHANNEL_MIN_SIGNAL_SCORE,
                    closed,
                )

            state["channel_last_processed_5m_time"] = bar_time

            state["data_error_sent"] = False
            state.pop("_latest_5m_data", None)

            save_state(state)

        except Exception as exc:
            log.exception("Market monitor failed")

            if state_loaded and state is not None:
                if not state.get("data_error_sent"):
                    sent = await send(
                        context,
                        chat_id,
                        "⚠️ خطا در پایش بازار طلا:\n"
                        + str(exc)[:250],
                    )

                    if sent:
                        state["data_error_sent"] = True

                        try:
                            save_state(state)
                        except Exception:
                            log.exception(
                                "Could not save error state"
                            )

        finally:
            monitor_running = False

    application.job_queue.run_repeating(
        monitor,
        interval=15,
        first=10,
        name="gold-market-monitor",
                )
