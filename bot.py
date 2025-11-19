import asyncio
import os
import re
import requests
import yt_dlp
from uuid import uuid4
from io import BytesIO
from PIL import Image

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup
)
from telegram.ext import (
    ApplicationBuilder, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters
)

# ========== تكوينات ==========
BOT_TOKEN = os.getenv("7935272847:AAHu4FfloEkogH2ykvbfwtv7G5BTCPplZ7g")  # ← مهم جداً: يأخذ التوكن من Render
TEMP_DIR = "tmp_dl"
os.makedirs(TEMP_DIR, exist_ok=True)

JOB_STORE = {}

url_regex = re.compile(r'(https?://[^\s]+)')


def extract_urls(text):
    return url_regex.findall(text)


def safe_path(name):
    return re.sub(r'[^A-Za-z0-9\-\._ ]+', '_', name)


# ========== أوامر ==========
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 أهلاً! أرسل رابطًا من أي موقع أو اكتب اسم للبحث في YouTube.\n"
        "يمكنك إرسال عدة روابط."
    )


# ========== معالجة الرسائل ==========
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (update.message.text or "").strip()
    urls = extract_urls(text)

    if urls:
        for url in urls:
            job_id = str(uuid4())
            JOB_STORE[job_id] = {"url": url}

            kb = InlineKeyboardMarkup([
                [InlineKeyboardButton("📹 تحميل فيديو", callback_data=f"choose_video|{job_id}")],
                [InlineKeyboardButton("🎧 MP3", callback_data=f"choose_audio|{job_id}|mp3"),
                 InlineKeyboardButton("🎧 M4A", callback_data=f"choose_audio|{job_id}|m4a")]
            ])
            await update.message.reply_text(f"🔗 الرابط:\n{url}", reply_markup=kb)
        return

    # بحث يوتيوب بسيط
    query = text.replace(" ", "+")
    html = requests.get(f"https://www.youtube.com/results?search_query={query}").text

    video_ids = re.findall(r'"videoId":"(.*?)"', html)
    titles = re.findall(r'"title":{"runs":\[{"text":"(.*?)"}', html)
    thumbs = re.findall(r'"thumbnail":{"thumbnails":\[{"url":"(.*?)"', html)

    results = []
    for i, vid in enumerate(video_ids[:6]):
        title = titles[i] if i < len(titles) else "بدون عنوان"
        url = f"https://www.youtube.com/watch?v={vid}"
        thumb = thumbs[i] if i < len(thumbs) else None
        results.append((title, url, thumb))

    for title, url, thumb in results:
        job_id = str(uuid4())
        JOB_STORE[job_id] = {"url": url}

        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("📹 تحميل فيديو", callback_data=f"choose_video|{job_id}")],
            [InlineKeyboardButton("🎧 MP3", callback_data=f"choose_audio|{job_id}|mp3"),
             InlineKeyboardButton("🎧 M4A", callback_data=f"choose_audio|{job_id}|m4a")]
        ])

        if thumb:
            await update.message.reply_photo(thumb, caption=f"🎬 {title}\n{url}", reply_markup=kb)
        else:
            await update.message.reply_text(f"🎬 {title}\n{url}", reply_markup=kb)


# ========== اختيار الجودة ==========
async def choose_video_quality(job_id):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔝 تلقائي", callback_data=f"do_download|video|{job_id}|best")],
        [InlineKeyboardButton("1080p", callback_data=f"do_download|video|{job_id}|1080")],
        [InlineKeyboardButton("720p", callback_data=f"do_download|video|{job_id}|720")],
        [InlineKeyboardButton("480p", callback_data=f"do_download|video|{job_id}|480")],
        [InlineKeyboardButton("360p", callback_data=f"do_download|video|{job_id}|360")],
    ])


# ========== الكولباك ==========
async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    parts = query.data.split("|")

    if parts[0] == "choose_video":
        job_id = parts[1]
        kb = await choose_video_quality(job_id)
        await query.message.reply_text("🎯 اختر الجودة:", reply_markup=kb)

    elif parts[0] == "choose_audio":
        await do_download(query, job_id=parts[1], mode="audio", choice=parts[2])

    elif parts[0] == "do_download":
        await do_download(query, job_id=parts[2], mode=parts[1], choice=parts[3])


# ========== التحميل ==========
async def do_download(query, job_id, mode, choice):
    msg = await query.message.reply_text("⏳ جاري التحميل...")

    url = JOB_STORE[job_id]["url"]
    unique = safe_path(str(uuid4()))

    if mode == "video":
        outpath = f"{TEMP_DIR}/{unique}.mp4"
    else:
        outpath = f"{TEMP_DIR}/{unique}.%(ext)s"

    opts = {
        "outtmpl": outpath,
        "quiet": True,
    }

    if mode == "video":
        opts["format"] = "bestvideo+bestaudio/best" if choice == "best" else f"bestvideo[height<={choice}]+bestaudio/best"
        opts["merge_output_format"] = "mp4"
    else:
        opts["format"] = "bestaudio/best"
        opts["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": choice,
            "preferredquality": "192"
        }]

    def run():
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=True)

    info = await asyncio.to_thread(run)

    # إرسال الملف
    final_file = None
    for f in os.listdir(TEMP_DIR):
        if unique in f:
            final_file = f"{TEMP_DIR}/{f}"
            break

    if mode == "video":
        await query.message.reply_video(video=open(final_file, "rb"))
    else:
        await query.message.reply_audio(audio=open(final_file, "rb"))

    os.remove(final_file)
    await msg.edit_text("✅ تم التحميل!")


# ========== تشغيل البوت ==========
async def main():
    app = ApplicationBuilder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.add_handler(CallbackQueryHandler(callback_handler))

    await app.initialize()
    await app.start()
    await app.updater.start_polling()
    print("🚀 Bot is running on Render!")

    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
