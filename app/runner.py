
import logging
import asyncio
from datetime import datetime, timezone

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

RANGE_ALERT_COOLDOWN = 20 * 60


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


def _now_utc():
    return datetime.now(timezone.utc)


def _range_alert_allowed(state, alert):
    now = _now_utc()

    previous_time = state.get("last_range_alert_time")
    previous_key = state.get("last_range_alert_key")

    current_key = (
        f'{alert["side"]}:{round(float(alert["level"]), 2)}'
    )

    if previous_key != current_key:
        return True, current_key

    if not previous_time:
        return True, current_key

    try:
        old_time = datetime.fromisoformat(previous_time)

        if old_time.tzinfo is None:
            old_time = old_time.replace(tzinfo=timezone.utc)

        elapsed = (now - old_time).total_seconds()

        return elapsed >= RANGE_ALERT_COOLDOWN, current_key

    except (ValueError, TypeError):
        return True, current_key


def start_monitor(application, chat_id):

    async def monitor(context):
        state = load_state()

        try:
            df = await asyncio.to_thread(fetch_gold_bars)

            if df is None or df.empty or len(df) < 72:
                return

            df = (
                df.sort_values("datetime")
                .reset_index(drop=True)
            )

            # strategy.py خودش کندل در حال تشکیل را تشخیص می‌دهد.
            # اینجا دیگر آخرین ردیف را حذف نمی‌کنیم.

            closed = df.copy()

            bar_time = None

            # برای جلوگیری از پردازش تکراری، آخرین کندل بسته‌شده را پیدا می‌کنیم.
            from app.strategy import _prepare_closed_data

            checked = _prepare_closed_data(closed)

            if checked is None or checked.empty:
                return

            bar = checked.iloc[-1]
            bar_time = str(bar["datetime"])

            if state.get("last_processed_bar_time") == bar_time:
                return

            high = float(bar["high"])
            low = float(bar["low"])
            close = float(bar["close"])

            state["data_error_sent"] = False

            trade = state.get("trade")

            # -----------------------------------------
            # مدیریت معامله فعال
            # -----------------------------------------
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

                reached_targets = []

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
                        reached_targets.append(n)

                # برخورد حد ضرر و تارگت در یک کندل
                if stop_hit and reached_targets:
                    sent = await send(
                        context,
                        chat_id,
                        "⚠️ ابهام در نتیجه کندل\n\n"
                        "در یک کندل هم حد ضرر و هم تارگت لمس شده‌اند.\n"
                        f"حد ضرر: {fmt(active_stop)}\n"
                        f"تارگت‌های لمس‌شده: "
                        f"{', '.join('TP' + str(n) for n in reached_targets)}\n"
                        f"بازه کندل: {fmt(low)} تا {fmt(high)}\n\n"
                        "ترتیب برخورد از اطلاعات کندل مشخص نیست. "
                        "برای ثبت محافظه‌کارانه پایش این معامله پایان می‌یابد. "
                        "نتیجه واقعی را روی نمودار بررسی کن.\n"
                        "ربات هیچ سفارشی اجرا نمی‌کند."
                    )

                    if not sent:
                        return

                    state["trade"] = None
                    state["last_alert_level"] = 0
                    state["last_tp"] = 0
                    state["last_processed_bar_time"] = bar_time
                    save_state(state)
                    return

                # فقط حد ضرر لمس شده است
                if stop_hit:
                    reason = (
                        "حد ضرر شناور"
                        if trade.get("trailing_stop") is not None
                        else "حد ضرر اولیه"
                    )

                    sent = await send(
                        context,
                        chat_id,
                        f"⛔ {reason} لمس شد.\n"
                        f"سطح: {fmt(active_stop)}\n"
                        f"بازه کندل: {fmt(low)} تا {fmt(high)}\n\n"
                        "پایش معامله آزمایشی پایان یافت. "
                        "وضعیت واقعی اجرا را بررسی کن."
                    )

                    if not sent:
                        return

                    state["trade"] = None
                    state["last_alert_level"] = 0
                    state["last_tp"] = 0
                    state["last_processed_bar_time"] = bar_time
                    save_state(state)
                    return

                # گزارش تارگت‌ها
                if reached_targets:
                    highest = max(reached_targets)

                    if len(reached_targets) == 1:
                        n = highest
                        strong = continuation_strength(df, trade)

                        if n == 1:
                            advice = (
                                "به نسبت ۱:۱ رسیدی. "
                                "ذخیره بخشی از سود و مدیریت باقی معامله را بررسی کن."
                            )
                        elif n == 2:
                            advice = (
                                "به نسبت ۱:۲ رسیدی. "
                                "در صورت حفظ قدرت حرکت، ادامه معامله را بررسی کن."
                            )
                        elif strong:
                            advice = (
                                "قدرت حرکت هنوز مناسب است؛ "
                                "ادامه تا تارگت بعدی قابل بررسی است."
                            )
                        else:
                            advice = (
                                "قدرت حرکت ضعیف شده؛ "
                                "ذخیره سود را جدی بررسی کن."
                            )

                        message = (
                            f"🎯 تارگت TP{n} لمس شد.\n"
                            f"سطح هدف: {fmt(trade[f'tp{n}'])}\n"
                            f"بازه کندل: {fmt(low)} تا {fmt(high)}\n\n"
                            f"{advice}\n"
                            "ربات معامله را نمی‌بندد."
                        )

                    else:
                        lines = [
                            f"TP{n}: {fmt(trade[f'tp{n}'])}"
                            for n in reached_targets
                        ]

                        message = (
                            "🎯 چند تارگت در یک کندل لمس شدند.\n\n"
                            + "\n".join(lines)
                            + f"\n\nبالاترین تارگت: TP{highest}\n"
                            "ترتیب دقیق رسیدن به تارگت‌ها مشخص نیست.\n"
                            "ربات معامله را نمی‌بندد."
                        )

                    sent = await send(context, chat_id, message)

                    if not sent:
                        return

                    state["last_tp"] = highest

                # انتقال حد ضرر به نقطه ورود پس از TP1
                if state.get("last_tp", 0) >= 1:
                    entry = float(trade["entry"])
                    old_trail = trade.get("trailing_stop")

                    if old_trail is None:
                        trade["trailing_stop"] = entry

                    elif direction == 1:
                        trade["trailing_stop"] = max(
                            float(old_trail),
                            entry
                        )

                    else:
                        trade["trailing_stop"] = min(
                            float(old_trail),
                            entry
                        )

                # حد ضرر شناور پس از TP2
                if state.get("last_tp", 0) >= 2:
                    atr = float(trade["atr"])
                    candidate = close - direction * atr

                    old_trail = float(trade["trailing_stop"])

                    if direction == 1:
                        candidate = min(candidate, close)
                        trade["trailing_stop"] = max(
                            old_trail,
                            candidate
                        )
                    else:
                        candidate = max(candidate, close)
                        trade["trailing_stop"] = min(
                            old_trail,
                            candidate
                        )

                # هشدار ضعف یا برگشت روند
                level = reversal_level(df, trade)
                previous = state.get("last_alert_level", 0)

                messages = {
                    1: "🟡 نشانه‌های اولیه ضعف روند مشاهده شد.",
                    2: "🟠 احتمال اصلاح یا برگشت بیشتر شده است.",
                    3: "🔴 ساختار کوتاه‌مدت در خلاف جهت معامله شکسته شده است.",
                    4: "🚨 چند نشانه مهم برگشت هم‌زمان دیده می‌شود."
                }

                if level > previous:
                    sent = await send(
                        context,
                        chat_id,
                        f"{messages[level]}\n"
                        f"جهت معامله: "
                        f"{'خرید' if direction == 1 else 'فروش'}\n"
                        f"قیمت: {fmt(close)}\n\n"
                        "ذخیره سود یا خروج را بررسی کن.\n"
                        "ربات سفارش را خودکار نمی‌بندد."
                    )

                    if not sent:
                        return

                    state["last_alert_level"] = level

                state["last_processed_bar_time"] = bar_time
                save_state(state)
                return

            # -----------------------------------------
            # هشدار آماده‌باش شکست رنج
            # -----------------------------------------
            alert = range_alert(df)

            if alert:
                allowed, key = _range_alert_allowed(
                    state,
                    alert
                )

                if allowed:
                    sent = await send(
                        context,
                        chat_id,
                        "👀 هشدار آماده‌باش شکست رنج\n\n"
                        f'{alert["message"]}\n'
                        f'سطح محدوده: {fmt(alert["level"])}\n'
                        "این هشدار ورود نیست؛ "
                        "منتظر نشانه معتبر شکست باش."
                    )

                    if not sent:
                        return

                    state["last_range_alert_key"] = key
                    state["last_range_alert_time"] = (
                        _now_utc().isoformat()
                    )
                    save_state(state)

            # -----------------------------------------
            # بررسی سیگنال ورود
            # -----------------------------------------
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
                        "⚠️ هشدار آزمایشی است؛ "
                        "سفارش خودکار ثبت نمی‌شود."
                    )

                    if not sent:
                        return

                    state["last_signal_key"] = key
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
