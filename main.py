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

async def start(update, context):
    await update.message.reply_text(
        "سلام! ربات پایش طلای جهانی آماده است.\n"
        "فعلاً فقط هشدار و تحلیل آزمایشی می‌فرستد و معامله واقعی باز نمی‌کند.\n\n"
        "/status — وضعیت ربات\n"
        "/help — راهنما"
    )

async def help_cmd(update, context):
    await update.message.reply_text(
        "این نسخه برای آزمایش و ارسال هشدار است.\n"
        "نماد: XAU/USD | تایم‌فریم: ۵ دقیقه\n"
        "سیگنال فقط با امتیاز ۸۰ به بالا صادر می‌شود.\n"
        "هشدار برگشت روند چهار سطح دارد و مدیریت حد سود تا TP4 و ادامه شناور را بررسی می‌کند.\n"
        "برای جلوگیری از ریسک، اتصال به حساب معاملاتی و اجرای خودکار سفارش در این نسخه وجود ندارد."
    )

async def status(update, context):
    await update.message.reply_text(
        "وضعیت: فعال\n"
        "داده بازار: " + ("متصل" if os.getenv("TWELVEDATA_API_KEY") else "کلید API تنظیم نشده") + "\n"
        "حالت: هشدار آزمایشی، بدون اجرای سفارش"
    )

def main():
    if not TOKEN or not CHAT_ID:
        raise RuntimeError("TELEGRAM_BOT_TOKEN و TELEGRAM_CHAT_ID باید در متغیرهای محیطی تنظیم شوند.")
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("status", status))
    start_monitor(app, CHAT_ID)
    log.info("Bot started")
    app.run_polling()

if __name__ == "__main__":
    main()
