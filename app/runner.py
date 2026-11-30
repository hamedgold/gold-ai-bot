
import logging
import asyncio

from telegram.error import TelegramError

from app.data import fetch_gold_bars
from app.strategy import (
    analyze,
    reversal_level,
    range_alert,
    continuation_strength,
)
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

            if df is None or df.empty or len(df) < 72:
                return

            df = df.sort_values("datetime").reset_index(drop=True)
            closed = df.iloc[:-1].copy().reset_index(drop=True)

            if len(closed) < 71:
                return

            bar = closed.iloc[-1]
            bar_time = str(bar["datetime"])

            if state.get("last_processed_bar_time") == bar_time:
                return

            state["last_processed_bar_time"] = bar_time

            high = float(bar["high"])
            low = float(bar["low"])
            close = float(bar["close"])

            state["data_error_sent"] = False

            trade = state.get("trade")

            # مدیریت معامله فعال
            if trade:
                direction = int(trade["direction"])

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
                        f"سطح: {fmt(active_stop)}\n"
                        f"بازه کندل: {fmt(low)} تا {fmt(high)}\n"
                        "پایش معامله پایان یافت. وضعیت واقعی اجرا را بررسی کن."
                    )

                    state["trade"] = None
                    state["last_alert_level"] = 0
                    state["last_tp"] = 0
                    save_state(state)
                    return

                # بررسی تارگت‌ها
                for n in range(1, 5):
                    if state.get("last_tp", 0) >= n:
                        continue

                    target = float(trade[f"tp{n}"])

                    reached = (
                        high >= target
                        if direction == 1
                        else low <= target
                    )

                    if not reached:
                        continue

                    strong = continuation_strength(df, trade)

                    if n == 1:
                        advice = (
                            "به ۱:۱ رسیدی. می‌توانی بخشی از سود را ذخیره کنی "
                            "و با حفظ حد ضرر، باقی معامله را مدیریت کنی."
                        )
                    elif n == 2:
                        advice = (
                            "به ۱:۲ رسیدی. سود را بررسی کن؛ "
                            "اگر قدرت حرکت حفظ شده، ادامه معامله ممکن است."
                        )
                    else:
                        advice = (
                            "قدرت حرکت هنوز مناسب است؛ "
                            "می‌توانی ادامه تا تارگت بعدی را بررسی کنی."
                            if strong
                            else
                            "قدرت ادامه حرکت ضعیف شده؛ "
                            "ذخیره سود را جدی بررسی کن."
                        )

                    message = (
                        f"🎯 تارگت TP{n} لمس شد.\n"
                        f"سطح هدف: {fmt(target)}\n"
                        f"بازه کندل: {fmt(low)} تا {fmt(high)}\n\n"
                        f"{advice}\n"
                        "ربات معامله را نمی‌بندد."
                    )

                    sent = await send(context, chat_id, message)

                    if sent:
                        state["last_tp"] = n

                        if n >= 1:
                            trade["tp1_reached"] = True

                # انتقال حد ضرر به نقطه ورود پس از TP1
                if state.get("last_tp", 0) >= 1:
                    entry = float(trade["entry"])
                    old_trail = trade.get("trailing_stop")

                    if old_trail is None:
                        trade["trailing_stop"] = entry
                    elif direction == 1:
                        trade["trailing_stop"] = max(
                            float(old_trail), entry
                        )
                    else:
                        trade["trailing_stop"] = min(
                            float(old_trail), entry
                        )

                # بعد از TP2، حد ضرر شناور با فاصله ATR
                if state.get("last_tp", 0) >= 2:
                    atr = float(trade["atr"])
                    candidate = close - direction * atr

                    old_trail = trade.get("trailing_stop")

                    if direction == 1:
                        trade["trailing_stop"] = max(
                            float(old_trail),
                            candidate
                        )
                    else:
                        trade["trailing_stop"] = min(
                            float(old_trail),
                            candidate
                        )

                # هشدار برگشت روند
                level = reversal_level(df, trade)
                previous = state.get("last_alert_level", 0)

                messages = {
                    1: "🟡 ضعف اولیه روند مشاهده شد.",
                    2: "🟠 احتمال اصلاح یا برگشت افزایش یافته.",
                    3: "🔴 ساختار کوتاه‌مدت در خلاف جهت معامله شکسته شده.",
                    4: "🚨 قیمت از EMA60 در خلاف جهت معامله عبور کرده."
                }

                if level > previous:
                    sent = await send(
                        context,
                        chat_id,
                        f"{messages[level]}\n"
                        f"جهت معامله: {'خرید' if direction == 1 else 'فروش'}\n"
                        f"قیمت: {fmt(close)}\n\n"
                        "ذخیره سود یا خروج را بررسی کن.\n"
                        "ربات سفارش را خودکار نمی‌بندد."
                    )

                    if sent:
                        state["last_alert_level"] = level

                save_state(state)
                return

            # هشدار آماده‌باش نزدیک سقف و کف رنج
            alert = range_alert(df)

            if alert:
                key = f'{alert["side"]}:{alert["time"]}'

                if key != state.get("last_range_alert_key"):
                    sent = await send(
                        context,
                        chat_id,
                        "👀 هشدار آماده‌باش شکست رنج\n\n"
                        f'{alert["message"]}\n'
                        f'سطح محدوده: {fmt(alert["level"])}\n'
                        "این هشدار ورود نیست؛ منتظر نشانه معتبر شکست باش."
                    )

                    if sent:
                        state["last_range_alert_key"] = key

            # بررسی سیگنال ورود
            signal = analyze(df)

            if signal:
                key = f'{signal["side"]}:{signal["time"]}'

                if key != state.get("last_signal_key"):
                    sent = await send(
                        context,
                        chat_id,
                        "📊 سیگنال جدید طلای جهانی\n\n"
                        f'جهت: {"خرید" if signal["side"] == "BUY" else "فروش"}\n'
                        "تایم‌فریم: ۵ دقیقه\n"
                        f'سشن: {signal.get("session", "-")}\n\n'
                        f'ورود: {fmt(signal["entry"])}\n'
                        f'حد ضرر: {fmt(signal["stop"])}\n\n'
                        f'🎯 TP1 (۱:۱): {fmt(signal["tp1"])}\n'
                        f'🎯 TP2 (۱:۲): {fmt(signal["tp2"])}\n'
                        f'🎯 TP3 (۱:۳): {fmt(signal["tp3"])}\n'
                        f'🎯 TP4 (۱:۴): {fmt(signal["tp4"])}\n\n'
                        f'امتیاز کیفیت: {signal["score"]}/100\n'
                        f'دلایل: {"، ".join(signal["reasons"])}\n\n'
                        "⚠️ هشدار آزمایشی است؛ سفارش خودکار ثبت نمی‌شود."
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
                    f"{str(exc)[:250]}"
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
