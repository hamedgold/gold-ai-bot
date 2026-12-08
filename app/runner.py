import asyncio
import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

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
    else:
        timestamp = datetime.fromisoformat(str(value))

    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)

    return timestamp.astimezone(TEHRAN_TZ).strftime(
        "%Y-%m-%d | %H:%M"
    )


def now_utc():
    return datetime.now(timezone.utc)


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
    return _prepare_closed_data(
        df,
        interval_minutes=1,
    )


def _closed_5m_data(df):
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
        previous = datetime.fromisoformat(old_time)

        if previous.tzinfo is None:
            previous = previous.replace(
                tzinfo=timezone.utc
            )

        elapsed = (
            now_utc() - previous
        ).total_seconds()

        return (
            elapsed >= RANGE_ALERT_COOLDOWN,
            current_key,
        )

    except (ValueError, TypeError):
        return True, current_key


def _trade_target_count(strategy_key):
    return STRATEGIES[strategy_key]["max_tp"]


def _trade_tp_key(strategy_key, number):
    return f"tp{number}"


def _apply_market_context(signal, closed_5m):
    """
    روند ۱۵ دقیقه‌ای فیلتر سخت نیست.
    هم‌جهتی امتیاز مثبت می‌گیرد و خلاف جهت بودن فقط هشدار است.
    """

    if not signal:
        return None

    signal = dict(signal)
    signal["reasons"] = list(
        signal.get("reasons", [])
    )

    trend = get_15m_trend(closed_5m)

    trend_direction = int(
        trend.get("direction", 0)
    )

    signal_direction = int(
        signal.get("direction", 0)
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
    strategy_name = config["name"]

    side_text = (
        "خرید"
        if signal["side"] == "BUY"
        else "فروش"
    )

    timestamp = signal["time"]

    try:
        session, _ = _session_info(timestamp)
    except Exception:
        session = "نامشخص"

    message = (
        "📊 سیگنال جدید طلای جهانی\n\n"
        f"استراتژی: {strategy_name}\n"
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
        f"محل حد ضرر: {signal['stop_anchor']}\n\n"
        f"🎯 TP1: {fmt(signal['tp1'])}\n"
    )

    # SP2L فقط TP1 دارد.
    if strategy_key != "sp2l":
        message += (
            f"🎯 TP2: {fmt(signal['tp2'])}\n"
            f"🎯 TP3: {fmt(signal['tp3'])}\n"
            f"🎯 TP4: {fmt(signal['tp4'])}\n"
        )

    if signal.get("channel_type"):
        message += (
            f"نوع کانال: {signal['channel_type']}\n"
            f"عرض کانال: "
            f"{signal['channel_width_atr']:.2f} ATR\n"
        )

    message += (
        f"\nامتیاز کیفیت: {signal['score']}/100\n"
        f"ریسک حد ضرر: {signal['risk_atr']:.2f} ATR\n"
        "دلایل:\n- "
        + "\n- ".join(signal["reasons"])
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

    message = _build_signal_message(
        signal,
        strategy_key,
    )

    if not await send(
        context,
        chat_id,
        message,
    ):
        return

    state[signal_key_name] = signal_key
    state[trade_key] = signal

    state[config["state_alert"]] = 0
    state[config["state_tp"]] = 0
    state[config["state_1m"]] = None
    state[config["state_5m"]] = None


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

    # جهت معامله باید در هر چرخه مقداردهی شود؛
    # حتی اگر کندل یک‌دقیقه‌ای جدیدی وجود نداشته باشد.
    direction = int(trade["direction"])

    closed_1m = _closed_1m_data(df_1m)

    if closed_1m is None or closed_1m.empty:
        return

    last = closed_1m.iloc[-1]
    bar_time = str(last["datetime"])

    if state.get(time_1m_key) != bar_time:
        high = float(last["high"])
        low = float(last["low"])
        close = float(last["close"])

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

        reached_targets = []

        last_tp = int(
            state.get(tp_state_key, 0)
        )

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

        # اگر حد ضرر و تارگت در یک کندل لمس شوند،
        # ترتیب برخورد از OHLC مشخص نیست.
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
                "ترتیب برخورد از اطلاعات کندل مشخص نیست؛ "
                "نمودار را بررسی کن.\n"
                f"زمان: {tehran_time(bar_time)}"
            )

            if not await send(
                context,
                chat_id,
                message,
            ):
                return

            state[trade_key] = None
            state[tp_state_key] = 0
            state[alert_state_key] = 0
            state[time_1m_key] = bar_time

            save_state(state)
            return

        if stop_hit:
            message = (
                f"⛔ حد ضرر معامله {config['name']} لمس شد.\n\n"
                f"حد ضرر: {fmt(active_stop)}\n"
                f"بازه کندل یک‌دقیقه‌ای: "
                f"{fmt(low)} تا {fmt(high)}\n"
                f"زمان: {tehran_time(bar_time)}\n\n"
                "پایش این معامله پایان یافت. "
                "وضعیت را روی نمودار بررسی کن."
            )

            if not await send(
                context,
                chat_id,
                message,
            ):
                return

            state[trade_key] = None
            state[tp_state_key] = 0
            state[alert_state_key] = 0
            state[time_1m_key] = bar_time

            save_state(state)
            return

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
                        "طبق تنظیمات این استراتژی، "
                        "پایش معامله پایان می‌یابد."
                    )

                elif number == 1:
                    advice = (
                        "به TP1 رسیدی؛ کاهش ریسک و "
                        "حفاظت از سود را بررسی کن."
                    )

                elif number == 2:
                    advice = (
                        "به TP2 رسیدی؛ حد ضرر شناور فعال شده است."
                    )

                elif (
                    df_5m is not None
                    and continuation_strength(df_5m, trade)
                ):
                    advice = (
                        "قدرت حرکت مناسب است؛ ادامه روند تا "
                        "اهداف بعدی قابل بررسی است."
                    )

                else:
                    advice = (
                        "قدرت حرکت ضعیف شده؛ حفاظت از سود را "
                        "جدی بررسی کن."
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

            if not await send(
                context,
                chat_id,
                message,
            ):
                return

            state[tp_state_key] = highest

            # SP2L فقط یک تارگت دارد.
            if strategy_key == "sp2l":
                state[trade_key] = None
                state[tp_state_key] = 0
                state[alert_state_key] = 0
                state[time_1m_key] = bar_time

                save_state(state)
                return

            # پس از TP1 حد ضرر به نقطه ورود منتقل می‌شود.
            if (
                state[tp_state_key] >= 1
                and trade.get("trailing_stop") is None
            ):
                trade["trailing_stop"] = float(
                    trade["entry"]
                )

            # پس از TP2 حد ضرر شناور بر اساس ATR حرکت می‌کند.
            if state[tp_state_key] >= 2:
                atr = float(trade["atr"])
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

        state[time_1m_key] = bar_time

    # بررسی هشدارهای برگشت با هر کندل بسته‌شده ۵ دقیقه‌ای
    if df_5m is not None:
        closed_5m = _closed_5m_data(df_5m)

        if (
            closed_5m is not None
            and not closed_5m.empty
        ):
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
                        f"{'خرید' if direction == 1 else 'فروش'}\n"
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
                raise ValueError(
                    "Invalid state format"
                )

            state_loaded = True

            # دریافت ۲۴۰ کندل پنج‌دقیقه‌ای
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

            # فقط در صورت داشتن معامله باز، داده یک‌دقیقه‌ای می‌گیریم.
            if has_open_trade:
                df_1m = await asyncio.to_thread(
                    fetch_gold_bars,
                    "1min",
                    150,
                )

                for strategy_key, config in STRATEGIES.items():
                    if (
                        state.get(config["state_trade"])
                        is not None
                    ):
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

            # هشدار آماده‌باش شکست رنج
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

            # استراتژی اصلی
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

            state["current_last_processed_5m_time"] = (
                bar_time
            )

            # استراتژی مستقل SP2L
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

            state["sp2l_last_processed_5m_time"] = (
                bar_time
            )

            # استراتژی مستقل شکست کانال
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

            state["channel_last_processed_5m_time"] = (
                bar_time
            )

            state["data_error_sent"] = False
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
