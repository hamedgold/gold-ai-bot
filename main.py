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
        "این ربات فقط تحلیل و هشدار ارسال می‌کند و معامله واقعی باز نمی‌کند.\n\n"
        "استراتژی اصلی: TP1 تا TP4\n"
        "استراتژی SP2L: فقط TP1\n"
        "تایم‌فریم تحلیل و ورود: ۵ دقیقه\n"
        "پایش معاملات باز: ۱ دقیقه\n\n"
        "/status — وضعیت ربات\n"
        "/help — راهنما"
    )


async def help_cmd(update, context):
    await update.message.reply_text(
        "راهنمای ربات پایش طلای جهانی\n\n"
        "نماد: XAU/USD\n"
        "استراتژی اول: استراتژی اصلی، TP1 تا TP4\n"
        "استراتژی دوم: SP2L، فقط TP1\n"
        "تایم‌فریم تحلیل و ورود: ۵ دقیقه\n"
        "پایش حد ضرر و تارگت: ۱ دقیقه\n"
        "حداقل امتیاز استراتژی اصلی: ۶۰\n"
        "حداقل امتیاز SP2L: ۸۰\n\n"
        "هر استراتژی وضعیت معامله و مدیریت مستقل دارد.\n"
        "ربات فقط هشدار می‌دهد و سفارش خودکار ثبت نمی‌کند."
    )


async def status(update, context):
    await update.message.reply_text(
        "وضعیت: فعال\n"
        "اتصال کلید داده بازار: "
        + ("بله" if API_KEY else "خیر")
        + "\n"
        "استراتژی اصلی: فعال | TP1 تا TP4\n"
        "استراتژی SP2L: فعال | فقط TP1\n"
        "تحلیل و ورود: ۵ دقیقه\n"
        "مدیریت معامله باز: ۱ دقیقه\n"
        "حالت: هشدار آزمایشی، بدون اجرای سفارش"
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
