import os
import logging

from telegram.ext import (
    Application,
    CommandHandler,
)

from app.runner import start_monitor


logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format=(
        "%(asctime)s | %(levelname)s | "
        "%(name)s | %(message)s"
    ),
)

log = logging.getLogger("gold-ai")

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
API_KEY = os.getenv("TWELVEDATA_API_KEY")


async def start(update, context):
    await update.message.reply_text(
        "سلام! ربات پایش طلای جهانی آماده است.\n\n"
        "این ربات فقط تحلیل و هشدار آزمایشی ارسال می‌کند "
        "و هیچ معامله واقعی باز نمی‌کند.\n\n"
        "نماد: XAU/USD\n"
        "تایم‌فریم تحلیل و ورود: ۵ دقیقه\n"
        "تایم‌فریم جهت روند: ۱۵ دقیقه\n"
        "تایم‌فریم مدیریت معامله: ۱ دقیقه\n\n"
        "استراتژی‌های فعال:\n"
        "۱. استراتژی اصلی — TP1 تا TP4\n"
        "۲. SP2L — فقط TP1\n"
        "۳. شکست کانال با تأییدیه — TP1 تا TP4\n\n"
        "/status — وضعیت ربات\n"
        "/help — راهنما"
    )


async def help_cmd(update, context):
    await update.message.reply_text(
        "راهنمای ربات پایش طلای جهانی\n\n"
        "نماد: XAU/USD\n\n"
        "تایم‌فریم تحلیل و ورود: ۵ دقیقه\n"
        "تایم‌فریم جهت روند: ۱۵ دقیقه\n"
        "مدیریت معامله باز: ۱ دقیقه\n\n"
        "استراتژی اصلی:\n"
        "حداقل امتیاز: ۶۰ از ۱۰۰\n"
        "اهداف: TP1 تا TP4\n\n"
        "استراتژی SP2L:\n"
        "حداقل امتیاز: ۸۰ از ۱۰۰\n"
        "هدف: فقط TP1\n"
        "دارای فیلتر جلوگیری از ورود در انتهای سشن منتخب\n\n"
        "استراتژی شکست کانال:\n"
        "حداقل امتیاز: ۸۰ از ۱۰۰\n"
        "نیازمند شکست کانال و تأیید کندل بعدی\n"
        "اهداف: TP1 تا TP4\n\n"
        "هر سه استراتژی وضعیت معاملات مستقل دارند.\n"
        "روند ۱۵ دقیقه‌ای فیلتر سخت ورود نیست و فقط "
        "برای امتیازدهی و هشدار استفاده می‌شود.\n\n"
        "این ربات فقط هشدار می‌دهد؛ به حساب معاملاتی "
        "متصل نیست و سفارش خودکار ثبت نمی‌کند."
    )


async def status(update, context):
    await update.message.reply_text(
        "وضعیت: فعال\n"
        "تنظیم کلید داده بازار: "
        + ("بله" if API_KEY else "خیر")
        + "\n"
        "حالت: هشدار آزمایشی، بدون اجرای سفارش\n"
        "نماد: XAU/USD\n"
        "تحلیل و ورود: ۵ دقیقه\n"
        "روند کمکی: ۱۵ دقیقه\n"
        "مدیریت معاملات: ۱ دقیقه\n\n"
        "استراتژی‌ها:\n"
        "استراتژی اصلی: TP1 تا TP4\n"
        "SP2L: فقط TP1\n"
        "شکست کانال: TP1 تا TP4"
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

    application = (
        Application.builder()
        .token(TOKEN)
        .build()
    )

    application.add_handler(
        CommandHandler("start", start)
    )

    application.add_handler(
        CommandHandler("help", help_cmd)
    )

    application.add_handler(
        CommandHandler("status", status)
    )

    start_monitor(
        application,
        CHAT_ID,
    )

    log.info("Gold AI Bot started")

    application.run_polling()


if __name__ == "__main__":
    main()
