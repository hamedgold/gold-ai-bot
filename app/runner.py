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
RANGE_ALERT_COOLDOWN = 20 * 60
TEHRAN_TZ = ZoneInfo("Asia/Tehran")

STRATEGIES = {
    "current": {
        "title": "استراتژی اصلی",
        "analyze": analyze,
        "minimum_score": 60,
        "target_count": 4,
    },
    "sp2l": {
        "title": "SP2L",
        "analyze": analyze_sp2l,
        "minimum_score": 80,
        "target_count": 1,
    },
}


def fmt(value):
    return f"{float(value):.2f}"


def tehran_time(value=None):
    if value is None:
        value = datetime.now(timezone.utc)

    timestamp = datetime.fromisoformat(str(value))

    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)

    return timestamp.astimezone(TEHRAN_TZ).strftime("%Y-%m-%d | %H:%M")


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


def state_key(strategy, field):
    return f"{strategy}_{field}"


def closed_data(df, minutes):
    return _prepare_closed_data(df, interval_minutes=minutes)


def range_alert_allowed(state, alert):
    key = f'{alert["side"]}:{round(float(alert["level"]), 2)}'
    old_key = state.get("last_range_alert_key")
    old_time = state.get("last_range_alert_time")

    if key != old_key or not old_time:
        return True, key

    try:
        previous = datetime.fromisoformat(old_time)

        if previous.tzinfo is None:
            previous = previous.replace(tzinfo=timezone.utc)

        elapsed = (now_utc() - previous).total_seconds()
        return elapsed >= RANGE_ALERT_COOLDOWN, key

    except (ValueError, TypeError):
        return True, key


def build_signal_message(signal, title, strategy):
    lines = [
        "📊 سیگنال جدید طلای جهانی",
        "",
        f"استراتژی: {title}",
        f"جهت: {'خرید' if signal['side'] == 'BUY' else 'فروش'}",
        "نماد: XAU/USD",
        "تایم‌فریم تحلیل: ۵ دقیقه",
        f"سشن: {signal.get('session', '-')}",
        f"زمان: {tehran_time(signal['time'])}",
        "",
        f"ورود: {fmt(signal['entry'])}",
        f"حد ضرر: {fmt(signal['stop'])}",
        f"محل حد ضرر: {signal['stop_anchor']}",
        "",
        f"🎯 TP1: {fmt(signal['tp1'])}",
    ]

    if strategy == "current":
        lines.extend([
            f"🎯 TP2: {fmt(signal['tp2'])}",
            f"🎯 TP3: {fmt(signal['tp3'])}",
            f"🎯 TP4: {fmt(signal['tp4'])}",
        ])

    lines.extend([
        "",
        f"امتیاز کیفیت: {signal['score']}/100",
        f"ریسک حد ضرر: {signal['risk_atr']:.2f} ATR",
        f"دلایل: {'، '.join(signal['reasons'])}",
        "",
        "⚠️ هشدار آزمایشی است؛ هیچ سفارش خودکاری ثبت نمی‌شود.",
    ])

    return "\n".join(lines)


async def manage_trade(
    context,
    chat_id,
    state,
    strategy,
    trade,
    df_1m,
    df_5m,
):
    config = STRATEGIES[strategy]
    title = config["title"]
    target_count = config["target_count"]

    trade_key = state_key(strategy, "trade")
    tp_key = state_key(strategy, "last_tp")
    alert_key = state_key(strategy, "last_alert_level")
    processed_1m_key = state_key(strategy, "last_processed_1m_time")
    processed_5m_key = state_key(strategy, "last_processed_5m_time")

    closed_1m = closed_data(df_1m, 1)

    if closed_1m is None or closed_1m.empty:
        return

    last = closed_1m.iloc[-1]
    bar_time = str(last["datetime"])

    if state.get(processed_1m_key) == bar_time:
        return

    high = float(last["high"])
    low = float(last["low"])
    close = float(last["close"])
    direction = int(trade["direction"])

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

    for number in range(1, target_count + 1):
        if state.get(tp_key, 0) >= number:
            continue

        target = float(trade[f"tp{number}"])

        reached = (
            high >= target
            if direction == 1
            else low <= target
        )

        if reached:
            reached_targets.append(number)

    if stop_hit and reached_targets:
        targets_text = ", ".join(
            f"TP{number}" for number in reached_targets
        )

        message = (
            "⚠️ وضعیت مبهم معامله\n"
            f"استراتژی: {title}\n\n"
            "در یک کندل یک‌دقیقه‌ای هم حد ضرر و هم تارگت لمس شده‌اند.\n"
            f"حد ضرر: {fmt(active_stop)}\n"
            f"تارگت‌های لمس‌شده: {targets_text}\n\n"
            "ترتیب برخورد از اطلاعات کندل مشخص نیست؛ نمودار را بررسی کن.\n"
            f"زمان: {tehran_time(bar_time)}"
        )

        if not await send(context, chat_id, message):
            return

        state[trade_key] = None
        state[tp_key] = 0
        state[alert_key] = 0
        state[processed_1m_key] = bar_time
        save_state(state)
        return

    if stop_hit:
        message = (
            "⛔ حد ضرر معامله لمس شد.\n"
            f"استراتژی: {title}\n\n"
            f"حد ضرر: {fmt(active_stop)}\n"
            f"بازه کندل: {fmt(low)} تا {fmt(high)}\n"
            f"زمان: {tehran_time(bar_time)}\n\n"
            "پایش این معامله پایان یافت. ربات سفارش خودکار نمی‌بندد."
        )

        if not await send(context, chat_id, message):
            return

        state[trade_key] = None
        state[tp_key] = 0
        state[alert_key] = 0
        state[processed_1m_key] = bar_time
        save_state(state)
        return

    if reached_targets:
        highest = max(reached_targets)

        if len(reached_targets) > 1:
            targets_text = "\n".join(
                f"TP{number}: {fmt(trade[f'tp{number}'])}"
                for number in reached_targets
            )

            message = (
                "🎯 چند تارگت در یک کندل لمس شدند.\n"
                f"استراتژی: {title}\n\n"
                f"{targets_text}\n\n"
                "ترتیب دقیق رسیدن به اهداف مشخص نیست.\n"
                f"زمان: {tehran_time(bar_time)}"
            )

        else:
            if highest == 1:
                advice = (
                    "به TP1 رسیدی؛ کاهش ریسک و حفاظت از سود را بررسی کن."
                )
            elif highest == 2:
                advice = "به TP2 رسیدی؛ حد ضرر شناور فعال شده است."
            elif (
                df_5m is not None
                and continuation_strength(df_5m, trade)
            ):
                advice = (
                    "قدرت حرکت مناسب است؛ ادامه روند تا اهداف بعدی قابل بررسی است."
                )
            else:
                advice = (
                    "قدرت حرکت ضعیف شده؛ حفاظت از سود را جدی بررسی کن."
                )

            message = (
                f"🎯 تارگت TP{highest} لمس شد.\n"
                f"استراتژی: {title}\n\n"
                f"سطح هدف: {fmt(trade[f'tp{highest}'])}\n"
                f"بازه کندل: {fmt(low)} تا {fmt(high)}\n"
                f"زمان: {tehran_time(bar_time)}\n\n"
                f"{advice}\n"
                "ربات معامله را خودکار نمی‌بندد."
            )

        if not await send(context, chat_id, message):
            return

        state[tp_key] = highest

        if trade.get("trailing_stop") is None:
            trade["trailing_stop"] = float(trade["entry"])

        # حد ضرر شناور پس از TP2 فقط در استراتژی اصلی
        if strategy == "current" and highest >= 2:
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

        # در SP2L بعد از TP1 معامله از حالت پایش خارج می‌شود
        if strategy == "sp2l" and highest >= 1:
            state[trade_key] = None
            state[alert_key] = 0
            state[processed_1m_key] = bar_time
            save_state(state)
            return

    # بررسی برگشت روند
    closed_5m = closed_data(df_5m, 5)

    if closed_5m is not None and not closed_5m.empty:
        time_5m = str(closed_5m.iloc[-1]["datetime"])

        if state.get(processed_5m_key) != time_5m:
            level = reversal_level(closed_5m, trade)
            previous_level = state.get(alert_key, 0)

            reversal_messages = {
                1: "🟡 نشانه اولیه ضعف روند مشاهده شد.",
                2: "🟠 احتمال اصلاح یا برگشت افزایش یافته است.",
                3: "🔴 ساختار کوتاه‌مدت در خلاف جهت معامله شکسته شده است.",
                4: "🚨 چند نشانه مهم برگشت هم‌زمان دیده می‌شود.",
            }

            if level > previous_level:
                message = (
                    f"{reversal_messages[level]}\n"
                    f"استراتژی: {title}\n\n"
                    f"جهت معامله: {'خرید' if direction == 1 else 'فروش'}\n"
                    f"قیمت: {fmt(close)}\n"
                    f"زمان: {tehran_time(time_5m)}\n\n"
                    "حفاظت از سود یا خروج را بررسی کن. "
                    "ربات سفارش خودکار نمی‌بندد."
                )

                if not await send(context, chat_id, message):
                    return

                state[alert_key] = level

            state[processed_5m_key] = time_5m

    state[processed_1m_key] = bar_time
    save_state(state)


def start_monitor(application, chat_id):
    monitor_running = False

    async def monitor(context):
        nonlocal monitor_running

        if monitor_running:
            log.warning("Previous monitoring cycle is still running")
            return

        monitor_running = True
        state_loaded = False
        state = {}

        try:
            state = load_state()

            if not isinstance(state, dict):
                raise ValueError("Invalid state format")

            state_loaded = True

            df_5m = await asyncio.to_thread(
                fetch_gold_bars,
                "5min",
                150,
            )

            if df_5m is None or df_5m.empty:
                return

            df_5m = (
                df_5m.sort_values("datetime")
                .reset_index(drop=True)
            )

            closed_5m = closed_data(df_5m, 5)

            if closed_5m is None or closed_5m.empty:
                return

            open_trades = {
                strategy: state.get(state_key(strategy, "trade"))
                for strategy in STRATEGIES
            }

            if any(open_trades.values()):
                df_1m = await asyncio.to_thread(
                    fetch_gold_bars,
                    "1min",
                    150,
                )

                for strategy, trade in open_trades.items():
                    if trade:
                        await manage_trade(
                            context,
                            chat_id,
                            state,
                            strategy,
                            trade,
                            df_1m,
                            df_5m,
                        )

            last = closed_5m.iloc[-1]
            bar_time = str(last["datetime"])

            session, preferred = _session_info(last["datetime"])

            # هشدار آماده‌باش رنج استراتژی اصلی
            alert = range_alert(closed_5m)

            if alert:
                allowed, key = range_alert_allowed(state, alert)

                if allowed:
                    message = (
                        "👀 هشدار آماده‌باش شکست رنج\n"
                        "استراتژی: استراتژی اصلی\n\n"
                        f'{alert["message"]}\n'
                        f'سطح محدوده: {fmt(alert["level"])}\n'
                        f"زمان: {tehran_time(bar_time)}\n\n"
                        "این هشدار ورود نیست؛ منتظر نشانه معتبر شکست باش."
                    )

                    if await send(context, chat_id, message):
                        state["last_range_alert_key"] = key
                        state["last_range_alert_time"] = now_utc().isoformat()

            # اجرای مستقل تحلیل دو استراتژی
            for strategy, config in STRATEGIES.items():
                trade_key = state_key(strategy, "trade")
                signal_key_state = state_key(
                    strategy,
                    "last_signal_key",
                )
                processed_key = state_key(
                    strategy,
                    "last_processed_5m_time",
                )

                if state.get(trade_key):
                    continue

                if state.get(processed_key) == bar_time:
                    continue

                signal = config["analyze"](closed_5m)

                if not signal:
                    state[processed_key] = bar_time
                    continue

                if signal["score"] < config["minimum_score"]:
                    state[processed_key] = bar_time
                    continue

                unique_key = f'{signal["side"]}:{signal["time"]}'

                if unique_key == state.get(signal_key_state):
                    state[processed_key] = bar_time
                    continue

                signal["strategy"] = strategy

                message = build_signal_message(
                    signal,
                    config["title"],
                    strategy,
                )

                if not await send(context, chat_id, message):
                    continue

                state[signal_key_state] = unique_key
                state[trade_key] = signal
                state[state_key(strategy, "last_alert_level")] = 0
                state[state_key(strategy, "last_tp")] = 0
                state[state_key(strategy, "last_processed_1m_time")] = None
                state[processed_key] = bar_time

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
