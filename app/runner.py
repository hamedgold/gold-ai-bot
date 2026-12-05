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
)
from app.sp2l_strategy import analyze_sp2l
from app.state import load_state, save_state

log = logging.getLogger(__name__)

MIN_SIGNAL_SCORE = 60
RANGE_ALERT_COOLDOWN = 1200
TEHRAN_TZ = ZoneInfo("Asia/Tehran")


def fmt(value):
    return f"{float(value):.2f}"


def tehran_time(value=None):
    if value is None:
        value = datetime.now(timezone.utc)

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


def _closed(df, minutes):
    return _prepare_closed_data(df, interval_minutes=minutes)


def _signal_message(signal, strategy_name):
    side = "خرید" if signal["side"] == "BUY" else "فروش"
    reasons = "، ".join(signal.get("reasons", []))

    return (
        "📊 سیگنال جدید طلای جهانی\n\n"
        f"استراتژی: {strategy_name}\n"
        f"جهت: {side}\n"
        "نماد: XAU/USD\n"
        "تایم‌فریم: ۵ دقیقه\n"
        f"سشن: {signal.get('session', 'نامشخص')}\n"
        f"زمان: {tehran_time(signal['time'])}\n\n"
        f"ورود: {fmt(signal['entry'])}\n"
        f"حد ضرر: {fmt(signal['stop'])}\n"
        f"محل حد ضرر: {signal.get('stop_anchor', 'ساختار قیمت')}\n\n"
        f"🎯 TP1: {fmt(signal['tp1'])}\n"
        f"🎯 TP2: {fmt(signal['tp2'])}\n"
        f"🎯 TP3: {fmt(signal['tp3'])}\n"
        f"🎯 TP4: {fmt(signal['tp4'])}\n\n"
        f"امتیاز کیفیت: {signal.get('score', 0)}/100\n"
        f"ریسک حد ضرر: {signal['risk_atr']:.2f} ATR\n"
        f"دلایل: {reasons}\n\n"
        "⚠️ هشدار آزمایشی است؛ هیچ سفارش خودکاری ثبت نمی‌شود."
    )


async def _manage_one_trade(
    context,
    chat_id,
    state,
    trade,
    df_1m,
    df_5m,
    prefix,
    strategy_name,
):
    closed_1m = _closed(df_1m, 1)
    if closed_1m is None or closed_1m.empty:
        return

    last = closed_1m.iloc[-1]
    bar_time = str(last["datetime"])

    time_key = f"{prefix}_last_1m_time"
    if state.get(time_key) == bar_time:
        return

    high = float(last["high"])
    low = float(last["low"])
    close = float(last["close"])
    direction = int(trade["direction"])

    tp_key = f"{prefix}_last_tp"
    alert_key = f"{prefix}_last_alert_level"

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

    reached = []
    for number in range(1, 5):
        if state.get(tp_key, 0) >= number:
            continue

        target = float(trade[f"tp{number}"])
        hit = high >= target if direction == 1 else low <= target

        if hit:
            reached.append(number)

    if stop_hit:
        if reached:
            message = (
                f"⚠️ وضعیت مبهم معامله {strategy_name}\n\n"
                "در یک کندل یک‌دقیقه‌ای هم حد ضرر و هم تارگت لمس شده‌اند.\n"
                f"حد ضرر: {fmt(active_stop)}\n"
                f"تارگت‌ها: {', '.join('TP' + str(n) for n in reached)}\n"
                "ترتیب برخورد مشخص نیست؛ نمودار را بررسی کن.\n"
                f"زمان: {tehran_time(bar_time)}"
            )
        else:
            message = (
                f"⛔ حد ضرر معامله {strategy_name} لمس شد.\n\n"
                f"حد ضرر: {fmt(active_stop)}\n"
                f"بازه کندل: {fmt(low)} تا {fmt(high)}\n"
                f"زمان: {tehran_time(bar_time)}\n\n"
                "پایش این معامله پایان یافت."
            )

        if not await send(context, chat_id, message):
            return

        state[f"{prefix}_trade"] = None
        state[tp_key] = 0
        state[alert_key] = 0
        state[time_key] = bar_time
        save_state(state)
        return

    if reached:
        highest = max(reached)

        if len(reached) == 1:
            number = highest
            advice = (
                "حفاظت از سود را بررسی کن."
                if number >= 2
                else "کاهش ریسک و حفاظت از سود را بررسی کن."
            )

            if (
                number >= 3
                and continuation_strength(df_5m, trade)
            ):
                advice = "قدرت حرکت مناسب است؛ ادامه روند قابل بررسی است."

            message = (
                f"🎯 {strategy_name}: تارگت TP{number} لمس شد.\n"
                f"سطح هدف: {fmt(trade[f'tp{number}'])}\n"
                f"زمان: {tehran_time(bar_time)}\n\n"
                f"{advice}\n"
                "ربات معامله را خودکار نمی‌بندد."
            )
        else:
            targets_text = "\n".join(
                f"TP{n}: {fmt(trade[f'tp{n}'])}"
                for n in reached
            )
            message = (
                f"🎯 چند تارگت {strategy_name} در یک کندل لمس شدند.\n\n"
                f"{targets_text}\n"
                "ترتیب دقیق رسیدن به اهداف مشخص نیست.\n"
                f"زمان: {tehran_time(bar_time)}"
            )

        if not await send(context, chat_id, message):
            return

        state[tp_key] = highest

    if state.get(tp_key, 0) >= 1 and trade.get("trailing_stop") is None:
        trade["trailing_stop"] = float(trade["entry"])

    if state.get(tp_key, 0) >= 2:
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

    closed_5m = _closed(df_5m, 5) if df_5m is not None else None
    if closed_5m is not None and not closed_5m.empty:
        time_5m = str(closed_5m.iloc[-1]["datetime"])
        five_key = f"{prefix}_last_5m_time"

        if state.get(five_key) != time_5m:
            level = reversal_level(closed_5m, trade)
            previous = state.get(alert_key, 0)

            messages = {
                1: "🟡 نشانه اولیه ضعف روند مشاهده شد.",
                2: "🟠 احتمال اصلاح یا برگشت افزایش یافته است.",
                3: "🔴 ساختار کوتاه‌مدت خلاف جهت معامله شکسته شده است.",
                4: "🚨 چند نشانه مهم برگشت هم‌زمان دیده می‌شود.",
            }

            if level > previous:
                message = (
                    f"{messages[level]}\n"
                    f"استراتژی: {strategy_name}\n"
                    f"جهت معامله: {'خرید' if direction == 1 else 'فروش'}\n"
                    f"قیمت: {fmt(close)}\n"
                    f"زمان: {tehran_time(time_5m)}\n\n"
                    "حفاظت از سود یا خروج را بررسی کن. "
                    "ربات سفارش خودکار نمی‌بندد."
                )

                if not await send(context, chat_id, message):
                    return

                state[alert_key] = level

            state[five_key] = time_5m

    state[time_key] = bar_time
    save_state(state)


def start_monitor(application, chat_id):
    monitor_running = False

    async def monitor(context):
        nonlocal monitor_running

        if monitor_running:
            log.warning("Previous monitoring cycle is still running")
            return

        monitor_running = True
        state = {}
        state_loaded = False

        try:
            state = load_state()
            state_loaded = True

            current_trade = state.get("current_trade")
            sp2l_trade = state.get("sp2l_trade")

            # فقط یک درخواست ۵ دقیقه‌ای مشترک برای هر دو استراتژی
            df_5m = await asyncio.to_thread(
                fetch_gold_bars,
                "5min",
                150,
            )

            if df_5m is None or df_5m.empty or len(df_5m) < 72:
                return

            df_5m = df_5m.sort_values("datetime").reset_index(drop=True)
            closed_5m = _closed(df_5m, 5)

            if closed_5m is None or closed_5m.empty:
                return

            last = closed_5m.iloc[-1]
            bar_time = str(last["datetime"])

            # مدیریت مستقل معامله‌های باز
            if current_trade or sp2l_trade:
                df_1m = await asyncio.to_thread(
                    fetch_gold_bars,
                    "1min",
                    150,
                )

                if current_trade:
                    await _manage_one_trade(
                        context,
                        chat_id,
                        state,
                        current_trade,
                        df_1m,
                        df_5m,
                        "current",
                        "استراتژی اصلی",
                    )

                if sp2l_trade:
                    await _manage_one_trade(
                        context,
                        chat_id,
                        state,
                        sp2l_trade,
                        df_1m,
                        df_5m,
                        "sp2l",
                        "SP2L",
                    )

            # تحلیل استراتژی اصلی، مستقل از معامله SP2L
            if (
                state.get("current_last_5m_time") != bar_time
                and state.get("current_trade") is None
            ):
                signal = analyze(closed_5m)

                if signal and signal["score"] >= MIN_SIGNAL_SCORE:
                    key = f'{signal["side"]}:{signal["time"]}'

                    if key != state.get("last_signal_key"):
                        if await send(
                            context,
                            chat_id,
                            _signal_message(signal, "استراتژی اصلی"),
                        ):
                            state["last_signal_key"] = key
                            state["current_trade"] = signal
                            state["current_last_tp"] = 0
                            state["current_last_alert_level"] = 0
                            state["current_last_1m_time"] = None

                alert = range_alert(closed_5m)
                if alert:
                    old_key = state.get("last_range_alert_key")
                    old_time = state.get("last_range_alert_time")
                    key = (
                        f'{alert["side"]}:'
                        f'{round(float(alert["level"]), 2)}'
                    )

                    allowed = key != old_key or not old_time
                    if not allowed:
                        try:
                            previous = datetime.fromisoformat(old_time)
                            if previous.tzinfo is None:
                                previous = previous.replace(tzinfo=timezone.utc)
                            allowed = (
                                now_utc() - previous
                            ).total_seconds() >= RANGE_ALERT_COOLDOWN
                        except (ValueError, TypeError):
                            allowed = True

                    if allowed:
                        message = (
                            "👀 هشدار آماده‌باش شکست رنج\n\n"
                            f'{alert["message"]}\n'
                            f'سطح محدوده: {fmt(alert["level"])}\n'
                            f"زمان: {tehran_time(bar_time)}\n\n"
                            "این هشدار ورود نیست."
                        )
                        if await send(context, chat_id, message):
                            state["last_range_alert_key"] = key
                            state["last_range_alert_time"] = now_utc().isoformat()

                state["current_last_5m_time"] = bar_time

            # تحلیل SP2L، مستقل از استراتژی اصلی
            if (
                state.get("sp2l_last_5m_time") != bar_time
                and state.get("sp2l_trade") is None
            ):
                sp2l_signal = analyze_sp2l(closed_5m)

                if sp2l_signal:
                    key = f'{sp2l_signal["side"]}:{sp2l_signal["time"]}'

                    if key != state.get("last_sp2l_signal_key"):
                        if await send(
                            context,
                            chat_id,
                            _signal_message(sp2l_signal, "SP2L"),
                        ):
                            state["last_sp2l_signal_key"] = key
                            state["sp2l_trade"] = sp2l_signal
                            state["sp2l_last_tp"] = 0
                            state["sp2l_last_alert_level"] = 0
                            state["sp2l_last_1m_time"] = None

                state["sp2l_last_5m_time"] = bar_time

            state["last_processed_5m_time"] = bar_time
            state["last_processed_bar_time"] = bar_time
            state["data_error_sent"] = False
            save_state(state)

        except Exception as exc:
            log.exception("Market monitor failed")

            if state_loaded and not state.get("data_error_sent"):
                sent = await send(
                    context,
                    chat_id,
                    "⚠️ خطا در پایش بازار طلا:\n" + str(exc)[:250],
                )

                if sent:
                    state["data_error_sent"] = True
                    try:
                        save_state(state)
                    except Exception:
                        log.exception("Could not save error state")

        finally:
            monitor_running = False

    application.job_queue.run_repeating(
        monitor,
        interval=15,
        first=10,
        name="gold-market-monitor",
    )
