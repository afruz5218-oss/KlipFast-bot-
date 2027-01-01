import asyncio
import logging
import os
import tempfile
from pathlib import Path

from aiohttp import ClientSession, ClientTimeout, web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (CallbackQuery, FSInputFile, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message)

BOT_TOKEN = os.environ["BOT_TOKEN"]
PORT = int(os.getenv("PORT", "10000"))
# Render bu manzilni o'zi beradi. Boshqa hostingda SELF_URL ni yozing.
SELF_URL = os.getenv("SELF_URL") or os.getenv("RENDER_EXTERNAL_URL")
PING_EVERY = 10 * 60          # har 10 daqiqada
MAX_SIZE = 20 * 1024 * 1024   # Telegram bot 20 MB gacha yuklab oladi

dp = Dispatcher()
queue = asyncio.Semaphore(1)  # bir vaqtda bitta video (server kuchsiz bo'lsa)

# ---------- Tillar ----------
LANGS = {"uz": "🇺🇿 O'zbekcha", "ru": "🇷🇺 Русский", "en": "🇬🇧 English",
         "tg": "🇹🇯 Тоҷикӣ", "kaa": "Qaraqalpaqsha"}
CHOOSE = ("🌍 Tilni tanlang · Выберите язык · Choose a language\n"
          "Забонро интихоб кунед · Tildi tańlań")
KEYS = ["hello", "vertical", "circle", "mp3", "gif", "slow", "lang", "send",
        "what", "big", "wait", "work", "huge", "error", "again"]
VALUES = {
    "uz": ["👋 Assalomu alaykum! Men KlipFast botiman. Vazifani tanlang:",
           "📱 Shorts/TikTok 9:16", "⭕ Dumaloq video", "🎵 MP3", "🎞 GIF",
           "🐢 Slow-mo", "🌐 Til", "🎬 Videoni yuboring (20 MB gacha).",
           "Nima qilamiz? 👇", "❌ Video 20 MB dan katta.", "⏳ Navbatda...",
           "⚙️ Tayyorlanyapti...", "❌ Natija juda katta. Qisqaroq video yuboring.",
           "❌ Xatolik. Boshqa video yuboring (MP3 uchun ovoz bo'lishi kerak).",
           "Videoni qaytadan yuboring."],
    "ru": ["👋 Привет! Я бот KlipFast. Выберите функцию:",
           "📱 Shorts/TikTok 9:16", "⭕ Видео-кружок", "🎵 MP3", "🎞 GIF",
           "🐢 Замедление", "🌐 Язык", "🎬 Отправьте видео (до 20 МБ).",
           "Что сделать? 👇", "❌ Видео больше 20 МБ.", "⏳ В очереди...",
           "⚙️ Обрабатываю...", "❌ Результат слишком большой. Отправьте видео короче.",
           "❌ Ошибка. Отправьте другое видео (для MP3 нужен звук).",
           "Отправьте видео ещё раз."],
    "en": ["👋 Hello! I am the KlipFast bot. Choose a function:",
           "📱 Shorts/TikTok 9:16", "⭕ Round video", "🎵 MP3", "🎞 GIF",
           "🐢 Slow-mo", "🌐 Language", "🎬 Send a video (up to 20 MB).",
           "What should I do? 👇", "❌ The video is over 20 MB.", "⏳ In queue...",
           "⚙️ Processing...", "❌ The result is too large. Send a shorter video.",
           "❌ Something went wrong. Try another video (MP3 needs sound).",
           "Please send the video again."],
    "tg": ["👋 Салом! Ман боти KlipFast ҳастам. Вазифаро интихоб кунед:",
           "📱 Shorts/TikTok 9:16", "⭕ Видеои даврашакл", "🎵 MP3", "🎞 GIF",
           "🐢 Видеои суст", "🌐 Забон", "🎬 Видео фиристед (то 20 МБ).",
           "Чӣ кор кунем? 👇", "❌ Видео аз 20 МБ калон аст.", "⏳ Дар навбат...",
           "⚙️ Омода шуда истодааст...", "❌ Натиҷа хеле калон аст. Видеои кӯтоҳтар фиристед.",
           "❌ Хато шуд. Видеои дигар фиристед (барои MP3 садо лозим аст).",
           "Видеоро аз нав фиристед."],
    "kaa": ["👋 Assalawma áleykum! Men KlipFast botıman. Wazıypanı tańlań:",
            "📱 Shorts/TikTok 9:16", "⭕ Dóńgelek video", "🎵 MP3", "🎞 GIF",
            "🐢 Slow-mo", "🌐 Til", "🎬 Videonı jiberiń (20 MB ǵa shekem).",
            "Ne isleymiz? 👇", "❌ Video 20 MB tan úlken.", "⏳ Náwbette...",
            "⚙️ Tayarlanıp atır...", "❌ Nátiyje júdá úlken. Qısqaraq video jiberiń.",
            "❌ Qátelik. Basqa video jiberiń (MP3 ushın dawıs kerek).",
            "Videonı qaytadan jiberiń."],
}
TEXT = {code: dict(zip(KEYS, v, strict=True)) for code, v in VALUES.items()}

user_lang: dict[int, str] = {}
pending: dict[int, str] = {}  # menyudan tanlangan vazifa
ACTIONS = ["vertical", "circle", "mp3", "gif", "slow"]


def t(user_id: int, key: str) -> str:
    return TEXT[user_lang.get(user_id, "uz")][key]


def lang_keyboard() -> InlineKeyboardMarkup:
    b = [InlineKeyboardButton(text=n, callback_data=f"lang:{c}")
         for c, n in LANGS.items()]
    return InlineKeyboardMarkup(inline_keyboard=[b[0:2], b[2:4], b[4:]])


def keyboard(user_id: int, prefix: str) -> InlineKeyboardMarkup:
    def btn(a):
        return InlineKeyboardButton(text=t(user_id, a), callback_data=f"{prefix}:{a}")
    rows = [[btn("vertical")], [btn("circle"), btn("mp3")], [btn("gif"), btn("slow")]]
    if prefix == "menu":
        rows.append([InlineKeyboardButton(text=t(user_id, "lang"),
                                          callback_data="setlang")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


H264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart"]


def ffmpeg_args(action: str, src: str, out: str) -> list[str]:
    base = ["ffmpeg", "-y", "-loglevel", "error"]
    if action == "vertical":
        graph = (
            "[0:v]split=2[a][b];"
            "[a]scale=720:1280:force_original_aspect_ratio=increase,"
            "crop=720:1280,boxblur=20:2[bg];"
            "[b]scale=720:1280:force_original_aspect_ratio=decrease:"
            "force_divisible_by=2[fg];"
            "[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v]"
        )
        return base + ["-i", src, "-t", "60", "-filter_complex", graph,
                       "-map", "[v]", "-map", "0:a:0?", *H264, out]
    if action == "circle":
        vf = "crop='min(iw,ih)':'min(iw,ih)',scale=384:384,setsar=1"
        return base + ["-i", src, "-t", "60", "-vf", vf, *H264, out]
    if action == "mp3":
        return base + ["-i", src, "-vn", "-c:a", "libmp3lame", "-q:a", "2", out]
    if action == "gif":
        graph = ("fps=12,scale=480:-2:flags=lanczos,split[a][b];"
                 "[a]palettegen[p];[b][p]paletteuse")
        return base + ["-t", "8", "-i", src, "-filter_complex", graph, out]
    if action == "slow":
        vf = "setpts=2*PTS,scale='min(1280,iw)':-2"
        return base + ["-t", "30", "-i", src, "-vf", vf,
                       "-af", "atempo=0.5", *H264, out]
    raise ValueError(action)


async def run_ffmpeg(args: list[str]) -> None:
    proc = await asyncio.create_subprocess_exec(
        *args, stderr=asyncio.subprocess.PIPE)
    try:
        _, err = await asyncio.wait_for(proc.communicate(), timeout=600)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise
    if proc.returncode != 0:
        raise RuntimeError(err.decode(errors="ignore")[-1000:])


def get_video(msg: Message):
    if msg.video:
        return msg.video
    if msg.document and (msg.document.mime_type or "").startswith("video/"):
        return msg.document
    return None


@dp.message(CommandStart())
@dp.message(Command("lang"))
async def start(msg: Message):
    pending.pop(msg.from_user.id, None)
    await msg.answer(CHOOSE, reply_markup=lang_keyboard())


@dp.callback_query(F.data == "setlang")
async def change_lang(call: CallbackQuery):
    await call.answer()
    await call.message.answer(CHOOSE, reply_markup=lang_keyboard())


@dp.callback_query(F.data.startswith("lang:"))
async def set_lang(call: CallbackQuery):
    code = call.data.split(":")[1]
    if code not in LANGS:
        return
    uid = call.from_user.id
    user_lang[uid] = code
    await call.answer()
    await call.message.edit_text(t(uid, "hello"), reply_markup=keyboard(uid, "menu"))


@dp.callback_query(F.data.startswith("menu:"))
async def choose_action(call: CallbackQuery):
    uid = call.from_user.id
    pending[uid] = call.data.split(":")[1]
    await call.answer()
    await call.message.answer(t(uid, "send"))


async def process(bot: Bot, action: str, source: Message, uid: int):
    video = get_video(source)
    chat = source.chat.id
    status = await bot.send_message(chat, t(uid, "wait"))
    try:
        async with queue:
            await status.edit_text(t(uid, "work"))
            with tempfile.TemporaryDirectory() as tmp:
                src = str(Path(tmp) / "input.mp4")
                ext = {"mp3": "mp3", "gif": "gif"}.get(action, "mp4")
                out = str(Path(tmp) / f"klipfast.{ext}")

                await bot.download(video.file_id, destination=src)
                await run_ffmpeg(ffmpeg_args(action, src, out))

                if os.path.getsize(out) > 49 * 1024 * 1024:
                    await status.edit_text(t(uid, "huge"))
                    return

                file = FSInputFile(out)
                if action == "mp3":
                    await bot.send_audio(chat, file, title="KlipFast")
                elif action == "circle":
                    await bot.send_video_note(chat, file, length=384)
                elif action == "gif":
                    await bot.send_animation(chat, file)
                else:
                    await bot.send_video(chat, file, supports_streaming=True)
        await status.delete()
        await bot.send_message(chat, t(uid, "what"),
                               reply_markup=keyboard(uid, "menu"))
    except Exception:
        logging.exception("Xato: %s", action)
        await status.edit_text(t(uid, "error"))


@dp.message(F.video | F.document)
async def got_video(msg: Message, bot: Bot):
    uid = msg.from_user.id
    video = get_video(msg)
    if not video:
        await msg.answer(t(uid, "send"))
    elif (video.file_size or 0) > MAX_SIZE:
        await msg.reply(t(uid, "big"))
    elif uid in pending:
        await process(bot, pending.pop(uid), msg, uid)
    else:
        await msg.reply(t(uid, "what"), reply_markup=keyboard(uid, "do"))


@dp.callback_query(F.data.startswith("do:"))
async def do_action(call: CallbackQuery, bot: Bot):
    uid = call.from_user.id
    action = call.data.split(":")[1]
    source = getattr(call.message, "reply_to_message", None)
    if action not in ACTIONS or not source or not get_video(source):
        await call.answer(t(uid, "again"), show_alert=True)
        return
    await call.answer("✅")
    await process(bot, action, source, uid)


# ---------- Botni uyg'oq ushlab turish ----------
async def health(_):
    return web.Response(text="KlipFast ishlayapti ✅")


async def start_web():
    app = web.Application()
    app.router.add_get("/", health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()


async def keep_alive():
    if not SELF_URL:
        logging.warning("SELF_URL yo'q: o'zini uyg'otish o'chiq")
        return
    async with ClientSession(timeout=ClientTimeout(total=30)) as session:
        while True:
            await asyncio.sleep(PING_EVERY)
            try:
                async with session.get(SELF_URL) as r:
                    logging.info("Ping: %s", r.status)
            except Exception as e:
                logging.warning("Ping xatosi: %s", e)


async def main():
    logging.basicConfig(level=logging.INFO)
    bot = Bot(BOT_TOKEN)
    await start_web()
    ping = asyncio.create_task(keep_alive())
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot)
    finally:
        ping.cancel()


if __name__ == "__main__":
    asyncio.run(main())
