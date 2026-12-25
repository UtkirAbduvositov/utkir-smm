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
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BotCommand,
    BotCommandScopeChat,
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
# Web App havolasi (ixtiyoriy). Bo'sh bo'lsa, gift bo'limida Web App tugmasi o'rniga matn chiqadi
WEBAPP_URL = os.getenv("WEBAPP_URL", "")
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

# ---- Menyu ----
MENU_ROWS = [
    ("🎮 Donat", "🧾 Katalog"),
    ("📦 Xizmatlar", "⭐ Premium"),
    ("⭐ Premium", "🤖 Bot yaratish"),
    ("💳 To'lov qilish", "👤 Hisobim"),
    ("🛒 Buyurtmalar", "💰 Pul ishlash"),
    ("📚 Qoidalar", "🤝 Hamkorlik"),
    ("📖 Qo'llanma / Murojaat",),
]

# Katalog va buyurtma tugmalari alohida handler'larda, qolganlari shu yerda
REPLIES = {
    "💳 To'lov qilish": "💳 To'lov usullari tez orada qo'shiladi.",
    "💰 Pul ishlash": "💰 Hamkorlik va daromad bo'yicha ma'lumot tez orada qo'shiladi.",
    "📚 Bot qoidalari": "📚 Foydalanish qoidalari tez orada e'lon qilinadi.",
    "🤝 Hamkorlik": "🤝 Hamkorlik uchun murojaat: @Utkir_Abduvositov",
    "🆘 Qo'llab-quvvatlash": "🆘 Yordam uchun yozing: @Utkir_Abduvositov",
    "👥 Adminlar": "👥 Adminlar: @Utkir_Abduvositov",
    "📖 Qo'llanma": "📖 Qo'llanma tez orada qo'shiladi.",
}

# Har bir bo'limga mos rasm: assets/<kalit>.png
ASSETS_DIR = Path(__file__).resolve().parent / "assets"

MENU_IMAGES = {
    "🎮 Donat": "donat",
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
            """CREATE TABLE IF NOT EXISTS games (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   name TEXT NOT NULL UNIQUE
               )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS products (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   game_id INTEGER NOT NULL REFERENCES games(id),
                   name TEXT NOT NULL,
                   price INTEGER NOT NULL,
                   delivery TEXT NOT NULL DEFAULT '',
                   active INTEGER NOT NULL DEFAULT 1
               )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS shop_orders (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   user_id INTEGER NOT NULL,
                   username TEXT,
                   product_id INTEGER NOT NULL,
                   product_name TEXT NOT NULL,
                   price INTEGER NOT NULL,
                   player_id TEXT NOT NULL,
                   status TEXT NOT NULL DEFAULT 'new',
                   created_at TEXT
               )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS post_stars_orders (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   user_id INTEGER NOT NULL,
                   username TEXT,
                   post_link TEXT NOT NULL,
                   stars INTEGER NOT NULL,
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


def fmt_price(value: int) -> str:
    return f"{value:,}".replace(",", " ") + " so'm"


def list_games():
    with db() as conn:
        return conn.execute(
            """SELECT g.id, g.name FROM games g
               WHERE EXISTS (SELECT 1 FROM products p WHERE p.game_id = g.id AND p.active = 1)
               ORDER BY g.name"""
        ).fetchall()


def get_game(game_id: int):
    with db() as conn:
        return conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()


def list_products(game_id: int):
    with db() as conn:
        return conn.execute(
            "SELECT * FROM products WHERE game_id = ? AND active = 1 ORDER BY price", (game_id,)
        ).fetchall()


def get_product(product_id: int):
    with db() as conn:
        return conn.execute(
            """SELECT p.*, g.name AS game_name FROM products p
               JOIN games g ON g.id = p.game_id WHERE p.id = ?""",
            (product_id,),
        ).fetchone()


def create_order(user, product, player_id: str) -> int:
    with db() as conn:
        cur = conn.execute(
            """INSERT INTO shop_orders
               (user_id, username, product_id, product_name, price, player_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                user.id,
                user.username,
                product["id"],
                f"{product['game_name']} — {product['name']}",
                product["price"],
                player_id,
                datetime.utcnow().isoformat(),
            ),
        )
        return cur.lastrowid


# ---- Klaviaturalar ----
def main_menu() -> ReplyKeyboardMarkup:
    keyboard = [[KeyboardButton(text=label) for label in row] for row in MENU_ROWS]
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


class OrderFlow(StatesGroup):
    waiting_player_id = State()


class PostStarsFlow(StatesGroup):
    waiting_link = State()
    waiting_stars = State()
    confirm = State()


class GiftFlow(StatesGroup):
    waiting_request = State()


class AppealFlow(StatesGroup):
    waiting_text = State()


async def notify_admins(bot: Bot, text: str):
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, text)
        except Exception as exc:
            log.warning("Adminga xabar yuborilmadi %s: %s", admin_id, exc)


def donat_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🎮 O'yinlarga donat", callback_data="d:games")],
            [InlineKeyboardButton(text="🎁 Giftlar", callback_data="d:gifts")],
            [InlineKeyboardButton(text="⭐ Post Stars", callback_data="d:post")],
            [InlineKeyboardButton(text="🛍 Mening xaridlarim", callback_data="d:mine")],
        ]
    )


def games_markup() -> InlineKeyboardMarkup | None:
    games = list_games()
    if not games:
        return None
    rows = [[InlineKeyboardButton(text=g["name"], callback_data=f"g:{g['id']}")] for g in games]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def my_orders_text(user_id: int) -> str:
    with db() as conn:
        rows = conn.execute(
            """SELECT id, product_name, price, status FROM shop_orders
               WHERE user_id = ? ORDER BY id DESC LIMIT 10""",
            (user_id,),
        ).fetchall()
    if not rows:
        return "🛍 Sizda hali xaridlar yo'q."
    lines = [f"#{r['id']} | {r['product_name']} | {fmt_price(r['price'])} | {r['status']}" for r in rows]
    return "🛍 Oxirgi xaridlaringiz:\n\n" + "\n".join(lines)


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


# ---- Katalog: o'yin → mahsulot → sotib olish ----
@dp.message(F.text == "🧾 Katalog")
async def catalog(message: Message):
    games = list_games()
    if not games:
        await send_with_image(
            message, MENU_IMAGES["🧾 Katalog"], "🧾 Hozircha mahsulotlar yo'q. Tez orada qo'shiladi."
        )
        return
    rows = [[InlineKeyboardButton(text=g["name"], callback_data=f"g:{g['id']}")] for g in games]
    await send_with_image(
        message,
        MENU_IMAGES["🧾 Katalog"],
        "🧾 O'yinni tanlang 👇",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@dp.callback_query(F.data.startswith("g:"))
async def cb_game(call: CallbackQuery):
    game = get_game(int(call.data.split(":")[1]))
    products = list_products(game["id"]) if game else []
    if not products:
        await call.answer("Bu o'yinda mahsulot yo'q.", show_alert=True)
        return
    rows = [
        [InlineKeyboardButton(text=f"{p['name']} — {fmt_price(p['price'])}", callback_data=f"p:{p['id']}")]
        for p in products
    ]
    rows.append([InlineKeyboardButton(text="⬅️ Orqaga", callback_data="back")])
    await call.message.answer(
        f"🎮 {game['name']} — mahsulot tanlang 👇",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await call.answer()


@dp.callback_query(F.data.startswith("p:"))
async def cb_product(call: CallbackQuery):
    product = get_product(int(call.data.split(":")[1]))
    if not product or not product["active"]:
        await call.answer("Mahsulot topilmadi.", show_alert=True)
        return
    text = (
        f"🎮 {product['game_name']}\n"
        f"🛍 {product['name']}\n"
        f"💰 {fmt_price(product['price'])}"
    )
    if product["delivery"]:
        text += f"\n\n{product['delivery']}"
    rows = [
        [InlineKeyboardButton(text="🛒 Sotib olish", callback_data=f"buy:{product['id']}")],
        [InlineKeyboardButton(text="⬅️ Orqaga", callback_data="back")],
    ]
    await call.message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@dp.callback_query(F.data == "back")
async def cb_back(call: CallbackQuery):
    await call.answer()
    try:
        await call.message.delete()
    except Exception:
        pass


@dp.callback_query(F.data.startswith("buy:"))
async def cb_buy(call: CallbackQuery, state: FSMContext):
    product_id = int(call.data.split(":")[1])
    await state.set_state(OrderFlow.waiting_player_id)
    await state.update_data(product_id=product_id)
    await call.message.answer("🆔 O'yin ID'ingizni yuboring:")
    await call.answer()


@dp.message(OrderFlow.waiting_player_id)
async def got_player_id(message: Message, state: FSMContext, bot: Bot):
    player_id = (message.text or "").strip()
    if not player_id or len(player_id) > 64:
        await message.answer("❌ O'yin ID noto'g'ri. Qayta yuboring.")
        return
    data = await state.get_data()
    product = get_product(data["product_id"])
    await state.clear()
    if not product:
        await message.answer("❌ Mahsulot topilmadi. Katalogdan qaytadan tanlang.")
        return

    order_id = create_order(message.from_user, product, player_id)
    await message.answer(
        f"✅ Buyurtma #{order_id} qabul qilindi.\n"
        f"🛍 {product['game_name']} — {product['name']}\n"
        f"💰 {fmt_price(product['price'])}\n\n"
        "Admin tez orada buyurtmani bajaradi."
    )
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(
                admin_id,
                f"🛒 Yangi buyurtma #{order_id}\n"
                f"{product['game_name']} — {product['name']} ({fmt_price(product['price'])})\n"
                f"O'yin ID: <code>{player_id}</code>\n"
                f"Foydalanuvchi: @{message.from_user.username or '—'} ({message.from_user.id})\n\n"
                f"Bajarilgach: /done {order_id}",
            )
        except Exception as exc:
            log.warning("Adminga xabar yuborilmadi %s: %s", admin_id, exc)


@dp.message(F.text.in_({"📦 Xizmatlar", "🎮 Donat"}))
async def donat(message: Message):
    await send_with_image(
        message,
        MENU_IMAGES["🎮 Donat"],
        "🎮 Donat va Giftlar bo'limiga xush kelibsiz!\n\nO'zingizga kerakli xizmatni tanlang 👇",
        reply_markup=donat_menu(),
    )


@dp.callback_query(F.data == "d:games")
async def cb_d_games(call: CallbackQuery):
    markup = games_markup()
    if markup is None:
        await call.answer("Hozircha o'yinlar yo'q.", show_alert=True)
        return
    await call.message.answer("🎮 O'yinni tanlang 👇", reply_markup=markup)
    await call.answer()


@dp.callback_query(F.data == "d:gifts")
async def cb_d_gifts(call: CallbackQuery):
    rows = [
        [InlineKeyboardButton(text="🤖 Telegram-bot orqali", callback_data="gift:bot")],
        [InlineKeyboardButton(text="🌐 Web App orqali", callback_data="gift:web")],
    ]
    await call.message.answer(
        "🎁 Giftlar\n\nQaysi bo'lim orqali sotib olmoqchisiz?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await call.answer()


@dp.callback_query(F.data == "gift:bot")
async def cb_gift_bot(call: CallbackQuery, state: FSMContext):
    await state.set_state(GiftFlow.waiting_request)
    await call.message.answer(
        "🎁 Gift so'rovingizni yozing: qabul qiluvchi @username va gift nomi."
    )
    await call.answer()


@dp.message(GiftFlow.waiting_request)
async def got_gift_request(message: Message, state: FSMContext, bot: Bot):
    text = (message.text or "").strip()
    await state.clear()
    if not text:
        await message.answer("❌ So'rov bo'sh. Qaytadan urinib ko'ring.")
        return
    with db() as conn:
        cur = conn.execute(
            """INSERT INTO shop_orders
               (user_id, username, product_id, product_name, price, player_id, created_at)
               VALUES (?, ?, 0, ?, 0, '-', ?)""",
            (message.from_user.id, message.from_user.username, f"🎁 Gift: {text}", datetime.utcnow().isoformat()),
        )
        order_id = cur.lastrowid
    await message.answer(f"✅ Gift so'rovingiz #{order_id} qabul qilindi. Admin narxni yuboradi.")
    await notify_admins(
        bot,
        f"🎁 Yangi gift so'rovi #{order_id}\n{text}\nFoydalanuvchi: @{message.from_user.username or '—'} ({message.from_user.id})\n\nBajarilgach: /done {order_id}",
    )


@dp.callback_query(F.data == "gift:web")
async def cb_gift_web(call: CallbackQuery):
    if WEBAPP_URL:
        from aiogram.types import WebAppInfo

        markup = InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="🌐 Web App'ni ochish", web_app=WebAppInfo(url=WEBAPP_URL))]]
        )
        await call.message.answer("🌐 Gift sotib olish uchun Web App'ni oching 👇", reply_markup=markup)
    else:
        await call.message.answer("🌐 Web App hali sozlanmagan. Admin bilan bog'laning.")
    await call.answer()


@dp.callback_query(F.data == "d:mine")
async def cb_d_mine(call: CallbackQuery):
    await call.message.answer(my_orders_text(call.from_user.id))
    await call.answer()


@dp.callback_query(F.data == "d:post")
async def cb_d_post(call: CallbackQuery, state: FSMContext):
    await state.set_state(PostStarsFlow.waiting_link)
    await call.message.answer(
        "⭐ Post Stars buyurtma\n\n1) Telegram kanal postining havolasini yuboring"
    )
    await call.answer()


@dp.message(PostStarsFlow.waiting_link)
async def post_link(message: Message, state: FSMContext):
    link = (message.text or "").strip()
    if not link.startswith("https://t.me/"):
        await message.answer("❌ Havola noto'g'ri. Masalan: https://t.me/kanal/123")
        return
    await state.update_data(link=link)
    await state.set_state(PostStarsFlow.waiting_stars)
    await message.answer("2) Stars miqdorini kiriting (faqat raqam):")


@dp.message(PostStarsFlow.waiting_stars)
async def post_stars(message: Message, state: FSMContext):
    text = (message.text or "").strip()
    if not text.isdigit() or int(text) <= 0:
        await message.answer("❌ Faqat musbat raqam kiriting.")
        return
    await state.update_data(stars=int(text))
    await state.set_state(PostStarsFlow.confirm)
    data = await state.get_data()
    markup = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Tasdiqlash", callback_data="ps:yes")],
            [InlineKeyboardButton(text="❌ Bekor qilish", callback_data="ps:no")],
        ]
    )
    await message.answer(
        f"3) Tasdiqlang:\n\nPost: {data['link']}\nStars: {data['stars']}\n\n"
        "Admin buyurtmani qo'lda bajaradi.",
        reply_markup=markup,
    )


@dp.callback_query(PostStarsFlow.confirm, F.data.in_({"ps:yes", "ps:no"}))
async def post_confirm(call: CallbackQuery, state: FSMContext, bot: Bot):
    if call.data == "ps:no":
        await state.clear()
        await call.message.answer("❌ Buyurtma bekor qilindi.")
        await call.answer()
        return
    data = await state.get_data()
    await state.clear()
    with db() as conn:
        cur = conn.execute(
            """INSERT INTO post_stars_orders (user_id, username, post_link, stars, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (call.from_user.id, call.from_user.username, data["link"], data["stars"], datetime.utcnow().isoformat()),
        )
        order_id = cur.lastrowid
    await call.message.answer(f"✅ Post Stars buyurtmangiz #{order_id} qabul qilindi. Admin tez orada bog'lanadi.")
    await notify_admins(
        bot,
        f"⭐ Yangi Post Stars buyurtma #{order_id}\nPost: {data['link']}\nStars: {data['stars']}\n"
        f"Foydalanuvchi: @{call.from_user.username or '—'} ({call.from_user.id})",
    )
    await call.answer()


@dp.message(F.text == "🛒 Buyurtmalar")
async def orders(message: Message):
    with db() as conn:
        rows = conn.execute(
            """SELECT id, product_name, price, status FROM shop_orders
               WHERE user_id = ? ORDER BY id DESC LIMIT 10""",
            (message.from_user.id,),
        ).fetchall()
    if not rows:
        text = "🛒 Sizda hali buyurtma yo'q."
    else:
        lines = [f"#{r['id']} | {r['product_name']} | {fmt_price(r['price'])} | {r['status']}" for r in rows]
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
    await send_with_image(message, MENU_IMAGES.get(label, ""), REPLIES[label])


@dp.message(F.text == "📩 Murojaat")
async def appeal_start(message: Message, state: FSMContext):
    await state.set_state(AppealFlow.waiting_text)
    await message.answer("📩 Murojaatingizni yozing. Admin tez orada javob beradi.")


@dp.message(AppealFlow.waiting_text)
async def appeal_got(message: Message, state: FSMContext, bot: Bot):
    text = (message.text or "").strip()
    await state.clear()
    if not text:
        await message.answer("❌ Bo'sh xabar. Qaytadan yuboring.")
        return
    await message.answer("✅ Murojaatingiz yuborildi. Rahmat!")
    await notify_admins(
        bot,
        f"📩 Yangi murojaat\nFoydalanuvchi: @{message.from_user.username or '—'} ({message.from_user.id})\n\n{text}",
    )


# ---- Admin buyruqlari ----
def is_admin(message: Message) -> bool:
    return message.from_user.id in ADMIN_IDS


def arg_text(message: Message) -> str:
    parts = (message.text or "").split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


@dp.message(Command("admin"))
async def admin_stats(message: Message):
    if not is_admin(message):
        return
    with db() as conn:
        users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        new = conn.execute("SELECT COUNT(*) FROM shop_orders WHERE status = 'new'").fetchone()[0]
    await message.answer(
        f"📊 Foydalanuvchilar: {users}\n🆕 Yangi buyurtmalar: {new}\n\n"
        "Buyruqlar:\n"
        "/addgame Nomi\n"
        "/addprod o'yin_id | nomi | narx | yetkazish matni\n"
        "/games, /products\n"
        "/delprod mahsulot_id\n"
        "/orders\n"
        "/done buyurtma_id"
    )


@dp.message(Command("addgame"))
async def admin_add_game(message: Message):
    if not is_admin(message):
        return
    name = arg_text(message)
    if not name:
        await message.answer("Format: /addgame Nomi")
        return
    with db() as conn:
        conn.execute("INSERT OR IGNORE INTO games (name) VALUES (?)", (name,))
        game = conn.execute("SELECT id FROM games WHERE name = ?", (name,)).fetchone()
    await message.answer(f"✅ O'yin qo'shildi. ID: {game['id']}")


@dp.message(Command("games"))
async def admin_games(message: Message):
    if not is_admin(message):
        return
    with db() as conn:
        rows = conn.execute("SELECT id, name FROM games ORDER BY id").fetchall()
    text = "\n".join(f"{r['id']}. {r['name']}" for r in rows) or "O'yinlar yo'q. /addgame bilan qo'shing."
    await message.answer(text)


@dp.message(Command("addprod"))
async def admin_add_product(message: Message):
    if not is_admin(message):
        return
    parts = [p.strip() for p in arg_text(message).split("|")]
    if len(parts) < 3 or not parts[0].isdigit() or not parts[2].replace(" ", "").isdigit():
        await message.answer("Format: /addprod o'yin_id | nomi | narx | yetkazish matni (ixtiyoriy)")
        return
    game_id, name, price = int(parts[0]), parts[1], int(parts[2].replace(" ", ""))
    delivery = parts[3] if len(parts) > 3 else ""
    with db() as conn:
        if not conn.execute("SELECT 1 FROM games WHERE id = ?", (game_id,)).fetchone():
            await message.answer("❌ Bunday o'yin yo'q. Avval /addgame bilan qo'shing.")
            return
        cur = conn.execute(
            "INSERT INTO products (game_id, name, price, delivery) VALUES (?, ?, ?, ?)",
            (game_id, name, price, delivery),
        )
    await message.answer(f"✅ Mahsulot qo'shildi. ID: {cur.lastrowid}")


@dp.message(Command("products"))
async def admin_products(message: Message):
    if not is_admin(message):
        return
    with db() as conn:
        rows = conn.execute(
            """SELECT p.id, p.name, p.price, g.name AS game_name FROM products p
               JOIN games g ON g.id = p.game_id WHERE p.active = 1 ORDER BY g.name, p.price"""
        ).fetchall()
    if not rows:
        await message.answer("Mahsulot yo'q. /addprod bilan qo'shing.")
        return
    lines = [f"{r['id']}. {r['game_name']} — {r['name']} — {fmt_price(r['price'])}" for r in rows]
    await message.answer("\n".join(lines))


@dp.message(Command("delprod"))
async def admin_del_product(message: Message):
    if not is_admin(message):
        return
    arg = arg_text(message)
    if not arg.isdigit():
        await message.answer("Format: /delprod mahsulot_id")
        return
    with db() as conn:
        conn.execute("UPDATE products SET active = 0 WHERE id = ?", (int(arg),))
    await message.answer("✅ Mahsulot o'chirildi (katalogdan yashirildi).")


@dp.message(Command("orders"))
async def admin_orders(message: Message):
    if not is_admin(message):
        return
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM shop_orders WHERE status = 'new' ORDER BY id DESC LIMIT 20"
        ).fetchall()
    if not rows:
        await message.answer("🆕 Yangi buyurtmalar yo'q.")
        return
    lines = [
        f"#{r['id']} | {r['product_name']} | ID: {r['player_id']} | @{r['username'] or '—'}"
        for r in rows
    ]
    await message.answer("🆕 Yangi buyurtmalar:\n\n" + "\n".join(lines))


@dp.message(Command("done"))
async def admin_done(message: Message, bot: Bot):
    if not is_admin(message):
        return
    arg = arg_text(message)
    if not arg.isdigit():
        await message.answer("Format: /done buyurtma_id")
        return
    with db() as conn:
        order = conn.execute("SELECT * FROM shop_orders WHERE id = ?", (int(arg),)).fetchone()
        if not order:
            await message.answer("❌ Buyurtma topilmadi.")
            return
        conn.execute("UPDATE shop_orders SET status = 'done' WHERE id = ?", (order["id"],))
    await message.answer(f"✅ Buyurtma #{order['id']} bajarildi.")
    try:
        await bot.send_message(order["user_id"], f"✅ Buyurtmangiz #{order['id']} bajarildi. Rahmat!")
    except Exception as exc:
        log.warning("Foydalanuvchiga xabar yuborilmadi: %s", exc)


# ---- Ishga tushirish ----
WEBHOOK_PATH = "/webhook"
PORT = int(os.getenv("PORT", "10000"))
# Render web service'da RENDER_EXTERNAL_URL avtomatik beriladi (masalan https://utkir-smm.onrender.com)
PUBLIC_URL = os.getenv("PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL", "")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET") or secrets.token_urlsafe(32)


def build_bot() -> Bot:
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN ko'rsatilmagan (Render Environment yoki .env).")
    return Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))


USER_COMMANDS = [BotCommand(command="start", description="Botni ishga tushirish")]

ADMIN_COMMANDS = USER_COMMANDS + [
    BotCommand(command="admin", description="Admin panel va yordam"),
    BotCommand(command="addgame", description="O'yin qo'shish"),
    BotCommand(command="addprod", description="Mahsulot qo'shish"),
    BotCommand(command="games", description="O'yinlar ro'yxati"),
    BotCommand(command="products", description="Mahsulotlar ro'yxati"),
    BotCommand(command="delprod", description="Mahsulotni o'chirish"),
    BotCommand(command="orders", description="Yangi buyurtmalar"),
    BotCommand(command="done", description="Buyurtmani bajarildi deb belgilash"),
]


async def set_commands(bot: Bot):
    # Oddiy foydalanuvchilar: faqat /start
    await bot.set_my_commands(USER_COMMANDS)
    # Adminlar: admin buyruqlari ham ko'rinadi
    for admin_id in ADMIN_IDS:
        try:
            await bot.set_my_commands(ADMIN_COMMANDS, scope=BotCommandScopeChat(chat_id=admin_id))
        except Exception as exc:
            log.warning("Admin buyruqlari o'rnatilmadi %s: %s", admin_id, exc)


async def on_startup(bot: Bot):
    # Telegram'ga webhook manzilini bildiramiz: xabar kelganda shu manzilga so'rov boradi
    await bot.set_webhook(
        url=f"{PUBLIC_URL}{WEBHOOK_PATH}",
        secret_token=WEBHOOK_SECRET,
        drop_pending_updates=True,
    )
    await set_commands(bot)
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
