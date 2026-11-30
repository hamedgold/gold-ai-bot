
import asyncio
import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from telegram.error import TelegramError

from app.data import fetch_gold_bars
from app.strategy import (
    analyze,
    reversal_level,
    range_alert,
    continuation_strength,
    _prepare_closed_data,
    _session_info,
)
from app.state import load_state, save_state

log = logging.getLogger(__name__)

MIN_SIGNAL_SCORE = 80
RANGE_ALERT_COOLDOWN = 20 * 60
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


async def send(context, chat_id, message):
    try:
        await context.bot.send_message(
            chat_id=chat_id,
            text=message
        )
        return True
    except Exception:
        log.exception("Telegram message failed")
        return False


def now_utc():
    return datetime.now(timezone.utc)


def range_alert_allowed(state, alert):
    current_key = (
        f'{alert["side"]}:{round(float(alert["level"]), 2)}'
    )

    old_key = state.get("last_range_alert_key")
    old_time = state.get("last_range_alert_time")

    if current_key != old_key or not old_time:
        return True, current_key

    try:
        previous = datetime.fromisoformat(old_time)

        if previous.tzinfo is None:
            previous = previous.replace(tzinfo=timezone.utc)

        elapsed = (now_utc() - previous).total_seconds()

        return elapsed >= RANGE_ALERT_COOLDOWN, current_key

    except (ValueError, TypeError):
        return True, current_key


def start_monitor(application, chat_id):

    monitor_running = False

    async def monitor(context):
        nonlocal monitor_running

        if monitor_running:
            log.warning("Previous monitoring cycle is still running")
            return

        monitor_running = True
        state = {}

        try:
            state = load_state()

            df = await asyncio.to_thread(fetch_gold_bars)

            if df is None or df.empty or len(df) < 72:
                log.warning("Not enough market data")
                return

            df = (
                df.sort_values("datetime")
                .reset_index(drop=True)
            )

            closed = _prepare_closed_data(df)

            if closed is None or closed.empty:
                log.warning("No closed candles available")
                return

            last = closed.iloc[-1]
            bar_time = str(last["datetime"])

            if state.get("last_processed_bar_time") == bar_time:
                return

            high = float(last["high"])
            low = float(last["low"])
            close = float(last["close"])

            state["data_error_sent"] = False

            # =====================================
            # مدیریت معامله فعال
            # =====================================

            trade = state.get("trade")

            if trade:
                if not isinstance(trade, dict):
                    log.error("Invalid active trade state")
                    return

                direction = int(trade["direction"])

                active_stop = float(
                    trade.get("trailing_stop", trade["stop"])
                )

                stop_hit = (
                    low <= active_stop
                    if direction == 1
                    else high >= active_stop
                )

                reached_targets = []

                for number in range(1, 5):
                    if state.get("last_tp", 0) >= number:
                        continue

                    target = float(trade[f"tp{number}"])

                    reached = (
                        high >= target
                        if direction == 1
                        else low <= target
                    )

                    if reached:
                        reached_targets.append(number)

                # برخورد حد ضرر و هدف در یک کندل
                if stop_hit and reached_targets:
                    message = (
                        "⚠️ وضعیت مبهم معامله\n\n"
                        "در یک کندل هم حد ضرر و هم تارگت لمس شده‌اند.\n"
                        f"حد ضرر: {fmt(active_stop)}\n"
                        f"تارگت‌های لمس‌شده: "
                        f'{", ".join("TP" + str(n) for n in reached_targets)}\n\n'
                        "ترتیب برخورد از اطلاعات کندل مشخص نیست. "
                        "نتیجه را روی نمودار بررسی کن.\n"
                        f"زمان: {tehran_time(bar_time)}"
                    )

                    if not await send(context, chat_id, message):
                        return

                    state["trade"] = None
                    state["last_alert_level"] = 0
                    state["last_tp"] = 0
                    state["last_processed_bar_time"] = bar_time
                    save_state(state)
                    return

                # فقط حد ضرر لمس شده است
                if stop_hit:
                    message = (
                        "⛔ حد ضرر معامله آزمایشی لمس شد.\n\n"
                        f"حد ضرر: {fmt(active_stop)}\n"
                        f"بازه کندل: {fmt(low)} تا {fmt(high)}\n"
                        f"زمان: {tehran_time(bar_time)}\n\n"
                        "پایش این معامله پایان یافت. "
                        "وضعیت را روی نمودار بررسی کن."
                    )

                    if not await send(context, chat_id, message):
                        return

                    state["trade"] = None
                    state["last_alert_level"] = 0
                    state["last_tp"] = 0
                    state["last_processed_bar_time"] = bar_time
                    save_state(state)
                    return

                # =====================================
                # بررسی تارگت‌ها
                # =====================================

                if reached_targets:
                    highest = max(reached_targets)

                    if len(reached_targets) == 1:
                        number = highest

                        if number == 1:
                            advice = (
                                "به TP1 رسیدی؛ کاهش ریسک و "
                                "حفاظت از سود را بررسی کن."
                            )
                        elif number == 2:
                            advice = (
                                "به TP2 رسیدی؛ حد ضرر شناور "
                                "فعال شده است."
                            )
                        elif continuation_strength(df, trade):
                            advice = (
                                "قدرت حرکت مناسب است؛ "
                                "ادامه روند تا اهداف بعدی قابل بررسی است."
                            )
                        else:
                            advice = (
                                "قدرت حرکت ضعیف شده؛ "
                                "حفاظت از سود را جدی بررسی کن."
                            )

                        message = (
                            f"🎯 تارگت TP{number} لمس شد.\n"
                            f"سطح هدف: {fmt(trade[f'tp{number}'])}\n"
                            f"بازه کندل: {fmt(low)} تا {fmt(high)}\n"
                            f"زمان: {tehran_time(bar_time)}\n\n"
                            f"{advice}\n"
                            "ربات معامله را خودکار نمی‌بندد."
                        )

                    else:
                        targets_text = "\n".join(
                            f"TP{n}: {fmt(trade[f'tp{n}'])}"
                            for n in reached_targets
                        )

                        message = (
                            "🎯 چند تارگت در یک کندل لمس شدند.\n\n"
                            f"{targets_text}\n\n"
                            "ترتیب دقیق رسیدن به اهداف مشخص نیست.\n"
                            f"زمان: {tehran_time(bar_time)}"
                        )

                    if not await send(context, chat_id, message):
                        return

                    state["last_tp"] = highest

                # =====================================
                # حد ضرر شناور بعد از TP1
                # =====================================

                if state.get("last_tp", 0) >= 1:
                    entry = float(trade["entry"])

                    if trade.get("trailing_stop") is None:
                        trade["trailing_stop"] = entry

                # =====================================
                # حد ضرر شناور بعد از TP2
                # =====================================

                if state.get("last_tp", 0) >= 2:
                    atr = float(trade["atr"])
                    candidate = close - direction * atr

                    old_trail = float(
                        trade.get("trailing_stop", trade["stop"])
                    )

                    if direction == 1:
                        trade["trailing_stop"] = max(
                            old_trail,
                            min(candidate, close)
                        )
                    else:
                        trade["trailing_stop"] = min(
                            old_trail,
                            max(candidate, close)
                        )

                # =====================================
                # هشدار برگشت روند
                # =====================================

                level = reversal_level(df, trade)
                previous_level = state.get(
                    "last_alert_level", 0
                )

                reversal_messages = {
                    1: "🟡 نشانه اولیه ضعف روند مشاهده شد.",
                    2: "🟠 احتمال اصلاح یا برگشت افزایش یافته است.",
                    3: "🔴 ساختار کوتاه‌مدت در خلاف جهت معامله شکسته شده است.",
                    4: "🚨 چند نشانه مهم برگشت هم‌زمان دیده می‌شود."
                }

                if level > previous_level:
                    message = (
                        f"{reversal_messages[level]}\n\n"
                        f"جهت معامله: "
                        f'{"خرید" if direction == 1 else "فروش"}\n'
                        f"قیمت فعلی: {fmt(close)}\n"
                        f"زمان: {tehran_time(bar_time)}\n\n"
                        "حفاظت از سود یا خروج را بررسی کن. "
                        "ربات سفارش خودکار نمی‌بندد."
                    )

                    if not await send(context, chat_id, message):
                        return

                    state["last_alert_level"] = level

                state["last_processed_bar_time"] = bar_time
                save_state(state)
                return

            # =====================================
            # ساعت معاملاتی منتخب
            # =====================================

            session, preferred = _session_info(
                last["datetime"]
            )

            # =====================================
            # هشدار آماده‌باش شکست رنج
            # =====================================

            if preferred:
                alert = range_alert(df)

                if alert:
                    allowed, key = range_alert_allowed(
                        state, alert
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

                        if not await send(context, chat_id, message):
                            return

                        state["last_range_alert_key"] = key
                        state["last_range_alert_time"] = (
                            now_utc().isoformat()
                        )
                        save_state(state)

            # =====================================
            # بررسی سیگنال ورود
            # =====================================

            signal = analyze(df)

            if (
                signal
                and signal["score"] >= MIN_SIGNAL_SCORE
                and signal.get("preferred_session", False)
            ):
                signal_key = (
                    f'{signal["side"]}:{signal["time"]}'
                )

                if signal_key != state.get("last_signal_key"):

                    message = (
                        "📊 سیگنال جدید طلای جهانی\n\n"
                        f'جهت: {"خرید" if signal["side"] == "BUY" else "فروش"}\n'
                        "نماد: XAU/USD\n"
                        "تایم‌فریم: ۵ دقیقه\n"
                        f"سشن: {signal.get('session', session)}\n"
                        f"زمان: {tehran_time(signal['time'])}\n\n"
                        f'ورود: {fmt(signal["entry"])}\n'
                        f'حد ضرر: {fmt(signal["stop"])}\n\n'
                        f'🎯 TP1 (۱R): {fmt(signal["tp1"])}\n'
                        f'🎯 TP2 (۲R): {fmt(signal["tp2"])}\n'
                        f'🎯 TP3 (۳R): {fmt(signal["tp3"])}\n'
                        f'🎯 TP4 (۴R): {fmt(signal["tp4"])}\n\n'
                        f'امتیاز کیفیت: {signal["score"]}/100\n'
                        f'ریسک حد ضرر: {signal["risk_atr"]:.2f} ATR\n'
                        f'دلایل: {"، ".join(signal["reasons"])}\n\n'
                        "⚠️ هشدار آزمایشی است؛ "
                        "هیچ سفارش خودکاری ثبت نمی‌شود."
                    )

                    if not await send(context, chat_id, message):
                        return

                    state["last_signal_key"] = signal_key
                    state["trade"] = signal
                    state["last_alert_level"] = 0
                    state["last_tp"] = 0

            state["last_processed_bar_time"] = bar_time
            save_state(state)

        except Exception as exc:
            log.exception("Market monitor failed")

            if not state.get("data_error_sent"):
                sent = await send(
                    context,
                    chat_id,
                    "⚠️ خطا در پایش بازار طلا:\n"
                    f"{str(exc)[:250]}"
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
        interval=60,
        first=10,
        name="gold-market-monitor"
    )
