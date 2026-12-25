import logging
import os
import secrets
import sqlite3
from datetime import datetime
from pathlib import Path

from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatMemberStatus, ParseMode
from aiogram.filters import CommandStart
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
DB_PATH = os.getenv("DB_PATH", "bot.db")
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}

# Majburiy obuna kanallari. Format (vergul bilan ajrating):
# REQUIRED_CHANNELS=Kanal1|@kanal1|https://t.me/kanal1,Kanal2|@kanal2|https://t.me/kanal2
REQUIRED_CHANNELS = []
for item in os.getenv("REQUIRED_CHANNELS", "").split(","):
    parts = [p.strip() for p in item.split("|")]
    if len(parts) == 3 and all(parts):
        REQUIRED_CHANNELS.append({"title": parts[0], "chat": parts[1], "url": parts[2]})

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bot")

# ---- Menyu: (tugma matni, javob matni) ----
MENU_ROWS = [
    ("🧾 Katalog", "📦 Xizmatlar"),
    ("⭐ Premium", "🤖 Bot yaratish"),
    ("💳 To'lov qilish", "👤 Hisobim"),
    ("🛒 Buyurtmalar", "💰 Pul ishlash"),
    ("📚 Qoidalar", "🤝 Hamkorlik"),
    ("📖 Qo'llanma / Murojaat",),
]

REPLIES = {
    "🧾 Katalog": "🧾 Katalog tez orada to'ldiriladi.",
    "📦 Xizmatlar": "📦 Xizmatlar ro'yxati tez orada qo'shiladi.",
    "⭐ Premium": "⭐ Premium tariflar tez orada e'lon qilinadi.",
    "🤖 Bot yaratish": "🤖 Bot yaratish xizmati bo'yicha ma'lumot tez orada qo'shiladi.",
    "💳 To'lov qilish": "💳 To'lov usullari tez orada qo'shiladi.",
    "💰 Pul ishlash": "💰 Hamkorlik va daromad bo'yicha ma'lumot tez orada qo'shiladi.",
    "📚 Qoidalar": "📚 Foydalanish qoidalari tez orada e'lon qilinadi.",
    "🤝 Hamkorlik": "🤝 Hamkorlik uchun murojaat: @your_admin",
    "📖 Qo'llanma / Murojaat": "📖 Qo'llanma tez orada. Murojaat uchun: @your_admin",
}

# Har bir bo'limga mos rasm: assets/<kalit>.png (hozir placeholder, o'zingiznikiga almashtiring)
ASSETS_DIR = Path(__file__).resolve().parent / "assets"

MENU_IMAGES = {
    "🧾 Katalog": "catalog",
    "📦 Xizmatlar": "services",
    "⭐ Premium": "premium",
    "🤖 Bot yaratish": "create_bot",
    "💳 To'lov qilish": "payment",
    "👤 Hisobim": "account",
    "🛒 Buyurtmalar": "orders",
    "💰 Pul ishlash": "earn",
    "📚 Qoidalar": "rules",
    "🤝 Hamkorlik": "partnership",
    "📖 Qo'llanma / Murojaat": "help",
}


async def send_with_image(message: Message, key: str, text: str, reply_markup=None):
    """Rasm bor bo'lsa rasm bilan (matn caption bo'lib), bo'lmasa oddiy matn yuboradi."""
    path = ASSETS_DIR / f"{key}.png"
    if path.exists():
        await message.answer_photo(FSInputFile(path), caption=text, reply_markup=reply_markup)
    else:
        await message.answer(text, reply_markup=reply_markup)


# ---- Ma'lumotlar bazasi ----
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS users (
                   id INTEGER PRIMARY KEY,
                   username TEXT,
                   created_at TEXT
               )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS orders (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   user_id INTEGER NOT NULL,
                   item TEXT NOT NULL,
                   status TEXT NOT NULL DEFAULT 'new',
                   created_at TEXT
               )"""
        )


def save_user(user_id: int, username: str | None):
    with db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users (id, username, created_at) VALUES (?, ?, ?)",
            (user_id, username, datetime.utcnow().isoformat()),
        )


# ---- Klaviaturalar ----
def main_menu() -> ReplyKeyboardMarkup:
    keyboard = [
        [KeyboardButton(text=label) for label in row] for row in MENU_ROWS
    ]
    return ReplyKeyboardMarkup(keyboard=keyboard, resize_keyboard=True)


def subscribe_gate() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=f"➕ {ch['title']}", url=ch["url"])]
        for ch in REQUIRED_CHANNELS
    ]
    rows.append([InlineKeyboardButton(text="✅ Tekshirish", callback_data="check_sub")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


GATE_TEXT = (
    "🤖 Botdan foydalanish uchun quyidagi kanallarga obuna bo'ling:\n\n"
    + "\n".join(f"{i}. {ch['title']}" for i, ch in enumerate(REQUIRED_CHANNELS, 1))
    + "\n\n👇 Obuna bo'lgach, «✅ Tekshirish» tugmasini bosing."
)


async def is_subscribed(bot: Bot, user_id: int) -> bool:
    for ch in REQUIRED_CHANNELS:
        try:
            member = await bot.get_chat_member(chat_id=ch["chat"], user_id=user_id)
        except Exception as exc:  # bot kanalda admin bo'lmasa yoki kanal topilmasa
            log.warning("Obunani tekshirib bo'lmadi %s: %s", ch["chat"], exc)
            return False
        if member.status in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED):
            return False
    return True


# ---- Handlerlar ----
dp = Dispatcher()


@dp.message(CommandStart())
async def cmd_start(message: Message, bot: Bot):
    save_user(message.from_user.id, message.from_user.username)
    if REQUIRED_CHANNELS and not await is_subscribed(bot, message.from_user.id):
        await send_with_image(message, "welcome", GATE_TEXT, reply_markup=subscribe_gate())
        return
    await send_with_image(message, "welcome", "🏠 Asosiy menyu", reply_markup=main_menu())


@dp.callback_query(F.data == "check_sub")
async def cb_check_sub(call: CallbackQuery, bot: Bot):
    if not await is_subscribed(bot, call.from_user.id):
        await call.answer("❌ Hali barcha kanallarga obuna bo'lmadingiz.", show_alert=True)
        return
    await call.answer("✅ Rahmat!")
    await call.message.delete()
    await send_with_image(call.message, "welcome", "🏠 Asosiy menyu", reply_markup=main_menu())


@dp.message(F.text == "🛒 Buyurtmalar")
async def orders(message: Message):
    with db() as conn:
        rows = conn.execute(
            "SELECT id, item, status, created_at FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT 10",
            (message.from_user.id,),
        ).fetchall()
    if not rows:
        text = "🛒 Sizda hali buyurtma yo'q."
    else:
        lines = [f"#{r['id']} | {r['item']} | {r['status']}" for r in rows]
        text = "🛒 Oxirgi buyurtmalaringiz:\n\n" + "\n".join(lines)
    await send_with_image(message, MENU_IMAGES["🛒 Buyurtmalar"], text)


@dp.message(F.text == "👤 Hisobim")
async def account(message: Message):
    text = (
        f"👤 Sizning ID: <code>{message.from_user.id}</code>\n"
        f"Username: @{message.from_user.username or '—'}"
    )
    await send_with_image(message, MENU_IMAGES["👤 Hisobim"], text)


@dp.message(F.text.in_(REPLIES.keys()))
async def static_reply(message: Message):
    label = message.text
    await send_with_image(message, MENU_IMAGES[label], REPLIES[label])


@dp.message(F.text.startswith("/admin"))
async def admin_stats(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    with db() as conn:
        users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        orders_cnt = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    await message.answer(f"📊 Foydalanuvchilar: {users}\n🛒 Buyurtmalar: {orders_cnt}")


WEBHOOK_PATH = "/webhook"
PORT = int(os.getenv("PORT", "10000"))
# Render web service'da RENDER_EXTERNAL_URL avtomatik beriladi (masalan https://utkir-smm.onrender.com)
PUBLIC_URL = os.getenv("PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL", "")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET") or secrets.token_urlsafe(32)


def build_bot() -> Bot:
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN ko'rsatilmagan (Render Environment yoki .env).")
    return Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))


async def on_startup(bot: Bot):
    # Telegram'ga webhook manzilini bildiramiz: xabar kelganda shu manzilga so'rov boradi
    await bot.set_webhook(
        url=f"{PUBLIC_URL}{WEBHOOK_PATH}",
        secret_token=WEBHOOK_SECRET,
        drop_pending_updates=True,
    )
    log.info("Webhook o'rnatildi: %s%s", PUBLIC_URL, WEBHOOK_PATH)


async def health(_request: web.Request) -> web.Response:
    return web.Response(text="ok")


def run_webhook(bot: Bot):
    dp.startup.register(on_startup)
    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)
    SimpleRequestHandler(dispatcher=dp, bot=bot, secret_token=WEBHOOK_SECRET).register(
        app, path=WEBHOOK_PATH
    )
    setup_application(app, dp, bot=bot)
    web.run_app(app, host="0.0.0.0", port=PORT)


async def run_polling(bot: Bot):
    # Lokal ishga tushirish uchun (PUBLIC_URL bo'lmasa)
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    init_db()
    bot = build_bot()
    log.info("Bot ishga tushdi")
    if PUBLIC_URL:
        run_webhook(bot)
    else:
        import asyncio

        asyncio.run(run_polling(bot))
