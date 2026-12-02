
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
        "این ربات فقط تحلیل و هشدار آزمایشی ارسال می‌کند "
        "و هیچ معامله واقعی باز نمی‌کند.\n\n"
        "تایم‌فریم تحلیل: ۵ دقیقه\n"
        "پایش معامله باز: ۱ دقیقه\n"
        "/status — وضعیت ربات\n"
        "/help — راهنما"
    )


async def help_cmd(update, context):
    await update.message.reply_text(
        "راهنمای ربات پایش طلای جهانی\n\n"
        "نماد: XAU/USD\n"
        "تایم‌فریم تحلیل و ورود: ۵ دقیقه\n"
        "پایش حد ضرر و تارگت معامله باز: ۱ دقیقه\n"
        "حداقل امتیاز سیگنال: ۶۰ از ۱۰۰\n"
        "تحلیل و هشدار در تمام ساعات بازار انجام می‌شود.\n"
        "دو بازه زمانی تهران ۱۰:۳۰ تا ۱۳:۳۰ و "
        "۱۶:۰۰ تا ۱۸:۳۰ امتیاز کمکی ۵+ دارند.\n\n"
        "هشدار شکست رنج، هشدار برگشت روند، "
        "حد ضرر ساختاری و اهداف TP1 تا TP4 بررسی می‌شوند.\n\n"
        "این ربات فقط هشدار می‌دهد؛ "
        "اتصال به حساب معاملاتی و اجرای خودکار سفارش ندارد."
    )


async def status(update, context):
    await update.message.reply_text(
        "وضعیت: فعال\n"
        "تنظیم کلید داده بازار: "
        + ("بله" if API_KEY else "خیر")
        + "\nحالت: هشدار آزمایشی، بدون اجرای سفارش\n"
        "تحلیل و ورود: ۵ دقیقه\n"
        "مدیریت معامله باز: ۱ دقیقه\n"
        "حداقل امتیاز سیگنال: ۶۰"
    )


def main():
    if not TOKEN or not CHAT_ID:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN و TELEGRAM_CHAT_ID "
            "باید در متغیرهای محیطی تنظیم شوند."
        )

    if not API_KEY:
        raise RuntimeError(
            "TWELVEDATA_API_KEY باید در متغیرهای محیطی تنظیم شود."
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
