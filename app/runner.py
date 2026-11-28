
import logging
import asyncio

from telegram.error import TelegramError

from app.data import fetch_gold_bars
from app.strategy import analyze, reversal_level
from app.state import load_state, save_state

log = logging.getLogger(__name__)


def fmt(value):
    return f"{float(value):.2f}"


async def send(context, chat_id, message):
    try:
        await context.bot.send_message(
            chat_id=chat_id,
            text=message
        )
        return True
    except TelegramError:
        log.exception("Telegram message failed")
        return False


def start_monitor(application, chat_id):

    async def monitor(context):
        state = load_state()

        try:
            df = await asyncio.to_thread(fetch_gold_bars)

            if df is None or df.empty:
                return

            df = df.sort_values("datetime").reset_index(drop=True)

            # آخرین کندل از قبل کنار گذاشته می‌شود؛
            # چون ممکن است هنوز در حال تشکیل باشد.
            if len(df) < 72:
                return

            closed = df.iloc[:-1].copy().reset_index(drop=True)

            if len(closed) < 71:
                return

            bar = closed.iloc[-1]
            bar_time = str(bar["datetime"])

            # هر کندل فقط یک بار پردازش شود.
            if state.get("last_processed_bar_time") == bar_time:
                return

            state["last_processed_bar_time"] = bar_time

            high = float(bar["high"])
            low = float(bar["low"])
            close = float(bar["close"])

            state["data_error_sent"] = False

            trade = state.get("trade")

            if trade:
                direction = int(trade["direction"])

                # =================================
                # بررسی حد ضرر
                # =================================

                active_stop = float(
                    trade.get("trailing_stop", trade["stop"])
                )

                stop_hit = (
                    low <= active_stop
                    if direction == 1
                    else high >= active_stop
                )

                if stop_hit:
                    reason = (
                        "حد ضرر شناور"
                        if trade.get("trailing_stop") is not None
                        else "حد ضرر اولیه"
                    )

                    await send(
                        context,
                        chat_id,
                        f"⛔ {reason} لمس شد.\n"
                        f"سطح حد ضرر: {fmt(active_stop)}\n"
                        f"بازه کندل: {fmt(low)} تا {fmt(high)}\n"
                        "پایش معامله آزمایشی پایان یافت."
                    )

                    state["trade"] = None
                    state["last_alert_level"] = 0
                    state["last_tp"] = 0
                    save_state(state)
                    return

                # =================================
                # بررسی TP1 تا TP4
                # =================================

                for n in range(1, 5):
                    if state.get("last_tp", 0) >= n:
                        continue

                    target = float(trade[f"tp{n}"])

                    reached = (
                        high >= target
                        if direction == 1
                        else low <= target
                    )

                    if reached:
                        sent = await send(
                            context,
                            chat_id,
                            f"🎯 حد سود شماره {n} لمس شد.\n"
                            f"سطح هدف: {fmt(target)}\n"
                            f"بازه کندل: {fmt(low)} تا {fmt(high)}"
                        )

                        if sent:
                            state["last_tp"] = n

                # =================================
                # بررسی هشدار برگشت روند
                # =================================

                level = reversal_level(closed, trade)
                previous = state.get("last_alert_level", 0)

                messages = {
                    1: "🟡 هشدار سطح ۱: ضعف اولیه روند.",
                    2: "🟠 هشدار سطح ۲: احتمال تغییر روند افزایش یافته.",
                    3: "🔴 هشدار سطح ۳: شکست ساختار در خلاف جهت معامله.",
                    4: "🚨 هشدار سطح ۴: عبور قیمت از EMA60 در خلاف جهت معامله."
                }

                if level > previous:
                    sent = await send(
                        context,
                        chat_id,
                        f"{messages[level]}\n"
                        f"جهت معامله: {'خرید' if direction == 1 else 'فروش'}\n"
                        f"قیمت بسته‌شدن: {fmt(close)}\n\n"
                        "⚠️ احتمال برگشت روند وجود دارد. "
                        "خروج یا محافظت از سود را بررسی کن.\n"
                        "ربات سفارش را خودکار نمی‌بندد."
                    )

                    if sent:
                        state["last_alert_level"] = level

                # =================================
                # حد ضرر شناور بعد از TP4
                # =================================

                if state.get("last_tp", 0) >= 4:
                    distance = float(trade["atr"])

                    candidate = close - direction * distance

                    old_trail = trade.get("trailing_stop")

                    if old_trail is None:
                        trade["trailing_stop"] = candidate

                    elif direction == 1:
                        trade["trailing_stop"] = max(
                            float(old_trail),
                            candidate
                        )

                    else:
                        trade["trailing_stop"] = min(
                            float(old_trail),
                            candidate
                        )

                save_state(state)
                return

            # =================================
            # جستجوی سیگنال جدید
            # =================================

            signal = analyze(df)

            if signal:
                key = f'{signal["side"]}:{signal["time"]}'

                if key != state.get("last_signal_key"):
                    sent = await send(
                        context,
                        chat_id,
                        "📊 سیگنال جدید طلای جهانی\n\n"
                        f"جهت: {'خرید' if signal['side'] == 'BUY' else 'فروش'}\n"
                        "تایم‌فریم: ۵ دقیقه\n\n"
                        f"ورود: {fmt(signal['entry'])}\n"
                        f"حد ضرر: {fmt(signal['stop'])}\n\n"
                        f"🎯 TP1: {fmt(signal['tp1'])}\n"
                        f"🎯 TP2: {fmt(signal['tp2'])}\n"
                        f"🎯 TP3: {fmt(signal['tp3'])}\n"
                        f"🎯 TP4: {fmt(signal['tp4'])}\n\n"
                        f"قدرت سیگنال: {signal['score']}/100\n"
                        f"دلایل: {'، '.join(signal['reasons'])}\n\n"
                        "⚠️ سیگنال آزمایشی است.\n"
                        "ربات سفارش واقعی ثبت نمی‌کند."
                    )

                    if sent:
                        state["last_signal_key"] = key
                        state["trade"] = signal
                        state["last_alert_level"] = 0
                        state["last_tp"] = 0

            save_state(state)

        except Exception as exc:
            log.exception("Market monitor failed")

            if not state.get("data_error_sent"):
                sent = await send(
                    context,
                    chat_id,
                    "⚠️ خطا در بررسی بازار طلا:\n"
                    f"{str(exc)[:250]}\n"
                    "تنظیمات منبع داده را بررسی کن."
                )

                if sent:
                    state["data_error_sent"] = True
                    save_state(state)

    application.job_queue.run_repeating(
        monitor,
        interval=60,
        first=10,
        name="gold-market-monitor"
    )
