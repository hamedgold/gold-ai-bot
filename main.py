import os
import logging

from telegram.ext import Application, CommandHandler
from app.runner import start_monitor

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

log = logging.getLogger("gold-ai")

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
API_KEY = os.getenv("TWELVEDATA_API_KEY")


async def start(update, context):
    await update.message.reply_text(
        "سلام! ربات پایش طلای جهانی آماده است.\n"
        "این ربات فقط تحلیل و هشدار آزمایشی ارسال می‌کند.\n"
        "هیچ معامله واقعی یا سفارش خودکاری ثبت نمی‌کند.\n\n"
        "استراتژی‌ها: اصلی و SP2L\n"
        "تایم‌فریم تحلیل: ۵ دقیقه\n"
        "پایش معاملات باز: ۱ دقیقه\n\n"
        "/status — وضعیت ربات\n"
        "/help — راهنما"
    )


async def help_cmd(update, context):
    await update.message.reply_text(
        "راهنمای ربات پایش طلای جهانی\n\n"
        "نماد: XAU/USD\n"
        "تایم‌فریم تحلیل: ۵ دقیقه\n"
        "پایش معامله باز: ۱ دقیقه\n\n"
        "استراتژی اول: استراتژی اصلی ربات\n"
        "استراتژی دوم: SP2L مستقل\n\n"
        "هر استراتژی معامله، حد ضرر، تارگت‌ها و هشدارهای "
        "مدیریتی مستقل دارد.\n"
        "اگر هر دو هم‌زمان سیگنال بدهند، دو پیام جدا ارسال می‌شود.\n\n"
        "اهداف TP1 تا TP4 و هشدار برگشت روند بررسی می‌شوند.\n"
        "ربات فقط هشدار می‌دهد و سفارش خودکار ثبت نمی‌کند."
    )


async def status(update, context):
    await update.message.reply_text(
        "وضعیت: فعال\n"
        f"کلید داده بازار: {'بله' if API_KEY else 'خیر'}\n"
        "حالت: هشدار آزمایشی، بدون اجرای سفارش\n"
        "استراتژی‌ها: اصلی + SP2L\n"
        "تحلیل: ۵ دقیقه\n"
        "مدیریت معامله: ۱ دقیقه"
    )


def main():
    if not TOKEN or not CHAT_ID:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN و TELEGRAM_CHAT_ID "
            "باید تنظیم شوند."
        )

    if not API_KEY:
        raise RuntimeError(
            "TWELVEDATA_API_KEY باید تنظیم شود."
        )

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("status", status))

    start_monitor(app, CHAT_ID)

    log.info("Gold AI Bot started")
    app.run_polling()


if __name__ == "__main__":
    main()
