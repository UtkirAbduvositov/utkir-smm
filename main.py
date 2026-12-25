import html
import json
import logging
import os
import secrets
import sqlite3
from datetime import datetime
from pathlib import Path

from aiohttp import web
from aiogram import BaseMiddleware, Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatMemberStatus, ParseMode
from aiogram.exceptions import TelegramBadRequest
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
    WebAppInfo,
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
    ("🎮 Donat va giftlar", "📦 Xizmatlar"),
    ("⭐ Stars va Premium", "🤖 Bot yaratish"),
    ("💳 To'lov qilish", "👤 Hisobim"),
    ("🛒 Buyurtmalar", "💰 Pul ishlash"),
    ("📚 Bot qoidalari", "🤝 Hamkorlik"),
    ("👥 Adminlar", "🆘 Qo'llab-quvvatlash"),
    ("📖 Qo'llanma", "📩 Murojaat"),
]
# Rangli tugmalar: success = yashil, primary = ko'k, danger = qizil
MENU_STYLES = {"🎮 Donat va giftlar": "success", "📦 Xizmatlar": "primary", "⭐ Stars va Premium": "primary"}

# Telegram xabar effektlari (faqat shaxsiy chatda ko'rinadi)
EFFECT_FIRE = "5104841245755180586"
EFFECT_PARTY = "5046509860389126442"
EFFECT_HEART = "5159385139981059251"

GAMES_PER_PAGE = 6

MENU_LABELS = {label for row in MENU_ROWS for label in row}

# Doimiy bo'limlar: kalit -> (nomi, izoh, buyurtmada so'raladigan ma'lumot)
SERVICES = {
    "stars": ("⭐ Telegram Stars", "Stars paketini tanlang yoki so'rov yuboring.",
              "👤 Stars qaysi akkauntga yuborilsin? @username yozing:"),
    "premium": ("🎁 Telegram Premium", "Muddatni tanlang yoki so'rov yuboring.",
                "👤 Premium qaysi akkauntga ulansin? @username yozing:"),
    "gifts": ("🎀 Telegram giftlar", "Giftni tanlang yoki so'rov yuboring.",
              "👤 Gift kimga yuborilsin? @username yozing:"),
    "ads_tg": ("📢 Telegram reklama", "Kanallarda reklama joylash va Telegram reklamasini sozlash.",
               "🔗 Reklama qilinadigan kanal yoki bot havolasini yuboring:"),
    "ads_ig": ("📸 Instagram reklama", "Instagram reklamasini sozlash.",
               "🔗 Instagram sahifangiz havolasini yuboring:"),
    "ads_tt": ("🎵 TikTok reklama", "TikTok reklamasini sozlash.",
               "🔗 TikTok sahifangiz havolasini yuboring:"),
    "ads_yt": ("▶️ YouTube reklama", "YouTube reklamasini sozlash.",
               "🔗 YouTube kanal yoki video havolasini yuboring:"),
    "bot": ("🤖 Bot yaratish", "Do'kon, buyurtma yoki kanalingiz uchun Telegram bot.",
            "📝 Qanday bot kerakligini qisqacha yozing:"),
    "design": ("🎨 Post va dizayn", "Post matni, logo va banner tayyorlash.",
               "📝 Nima kerakligini qisqacha yozing:"),
}
# Bo'limdan "Orqaga" bosilganda qayerga qaytiladi
SERVICE_PARENT = {"stars": "nav:sp", "premium": "nav:sp", "gifts": "nav:donat", "bot": "back"}
GAME_PROMPT = "🆔 O'yin ID'ingizni yuboring:"
STATUS_NAMES = {
    "new": "🕐 kutilmoqda",
    "work": "⚙️ bajarilmoqda",
    "done": "✅ bajarildi",
    "cancel": "❌ rad etildi",
}

# Katalog va buyurtma tugmalari alohida handler'larda, qolganlari shu yerda
REPLIES = {
    "💳 To'lov qilish": "💳 To'lov usullari tez orada qo'shiladi.",
    "💰 Pul ishlash": "💰 Hamkorlik va daromad bo'yicha ma'lumot tez orada qo'shiladi.",
    "📚 Bot qoidalari": "📚 Foydalanish qoidalari tez orada e'lon qilinadi.",
    "🤝 Hamkorlik": "🤝 Hamkorlik uchun murojaat: @Utkir_Abduvositov",
    "🆘 Qo'llab-quvvatlash": "🆘 Yordam uchun yozing: @Utkir_Abduvositov",
    "👥 Adminlar": "👥 Adminlar: @Utkir_Abduvositov",
    "📖 Qo'llanma": (
        "📖 Buyurtma berish tartibi\n\n"
        "1️⃣ «🎮 Donat va giftlar», «⭐ Stars va Premium» yoki «📦 Xizmatlar» bo'limini oching\n"
        "2️⃣ Mahsulotni tanlang yoki so'rov yuboring\n"
        "3️⃣ So'ralgan ma'lumotni yozib, tasdiqlang\n"
        "4️⃣ To'lov uchun admin siz bilan bog'lanadi\n"
        "5️⃣ Holatni «🛒 Buyurtmalar» bo'limida kuzating\n\n"
        "⚠️ Parol va SMS kodlarni hech kimga yubormang."
    ),
}

# Har bir bo'limga mos rasm: assets/<kalit>.png
ASSETS_DIR = Path(__file__).resolve().parent / "assets"

MENU_IMAGES = {
    "🎮 Donat va giftlar": "donat",
    "📦 Xizmatlar": "services",
    "⭐ Stars va Premium": "premium",
    "🤖 Bot yaratish": "create_bot",
    "💳 To'lov qilish": "payment",
    "👤 Hisobim": "account",
    "🛒 Buyurtmalar": "orders",
    "💰 Pul ishlash": "earn",
    "📚 Bot qoidalari": "rules",
    "🤝 Hamkorlik": "partnership",
    "📖 Qo'llanma": "help",
}
FILE_IDS: dict[str, str] = {}  # bir marta yuklangan rasm qayta yuklanmaydi


async def with_effect(send, effect: str | None):
    """Xabarni effekt bilan yuboradi; Telegram effektni qabul qilmasa, oddiy yuboradi."""
    if effect:
        try:
            return await send(message_effect_id=effect)
        except TelegramBadRequest as exc:
            log.warning("Effekt ishlamadi: %s", exc)
    return await send()


async def send_with_image(message: Message, key: str, text: str, reply_markup=None, effect=None):
    """assets/<key>.mp4 (animatsiya) yoki .png bo'lsa media bilan, bo'lmasa matn yuboradi."""
    video, photo = ASSETS_DIR / f"{key}.mp4", ASSETS_DIR / f"{key}.png"

    async def send(**extra):
        if key and video.exists():
            sent = await message.answer_animation(
                FILE_IDS.get(key) or FSInputFile(video), caption=text, reply_markup=reply_markup, **extra
            )
            if sent.animation:
                FILE_IDS[key] = sent.animation.file_id
        elif key and photo.exists():
            sent = await message.answer_photo(
                FILE_IDS.get(key) or FSInputFile(photo), caption=text, reply_markup=reply_markup, **extra
            )
            if sent.photo:
                FILE_IDS[key] = sent.photo[-1].file_id
        else:
            sent = await message.answer(text, reply_markup=reply_markup, **extra)
        return sent

    return await with_effect(send, effect)


async def show(call: CallbackQuery, text: str, rows):
    """Yangi xabar yubormasdan, shu xabarning o'zini yangilaydi."""
    markup = InlineKeyboardMarkup(inline_keyboard=rows)
    try:
        if call.message.photo or call.message.animation:
            await call.message.edit_caption(caption=text, reply_markup=markup)
        else:
            await call.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc):
            await call.message.answer(text, reply_markup=markup)
    await call.answer()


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
        conn.execute(
            """CREATE TABLE IF NOT EXISTS favorites (
                   user_id INTEGER NOT NULL,
                   product_id INTEGER NOT NULL,
                   PRIMARY KEY (user_id, product_id)
               )"""
        )
        # Eski bazaga yangi ustunlarni qo'shish
        if "kind" not in {r["name"] for r in conn.execute("PRAGMA table_info(games)")}:
            conn.execute("ALTER TABLE games ADD COLUMN kind TEXT NOT NULL DEFAULT 'game'")
        if "old_price" not in {r["name"] for r in conn.execute("PRAGMA table_info(products)")}:
            conn.execute("ALTER TABLE products ADD COLUMN old_price INTEGER")
        for kind, (title, _, _) in SERVICES.items():
            if not conn.execute("SELECT 1 FROM games WHERE name = ?", (title,)).fetchone():
                conn.execute("INSERT INTO games (name, kind) VALUES (?, ?)", (title, kind))
        load_catalog(conn)


def load_catalog(conn):
    """Baza bo'sh bo'lsa, catalog.json dagi mahsulotlarni yuklaydi (qayta ishga tushganda tiklanadi)."""
    path = Path(__file__).resolve().parent / "catalog.json"
    if not path.exists() or conn.execute("SELECT 1 FROM products LIMIT 1").fetchone():
        return
    for section in json.loads(path.read_text(encoding="utf-8")):
        kind = section.get("kind", "game")
        name = SERVICES[kind][0] if kind in SERVICES else section["name"]
        if not conn.execute("SELECT 1 FROM games WHERE name = ?", (name,)).fetchone():
            conn.execute("INSERT INTO games (name, kind) VALUES (?, ?)", (name, kind))
        game_id = conn.execute("SELECT id FROM games WHERE name = ?", (name,)).fetchone()["id"]
        for item in section.get("products", []):
            conn.execute(
                "INSERT INTO products (game_id, name, price, old_price, delivery) VALUES (?, ?, ?, ?, ?)",
                (game_id, item["name"], item["price"], item.get("old_price"), item.get("delivery", "")),
            )


def save_user(user_id: int, username: str | None):
    with db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users (id, username, created_at) VALUES (?, ?, ?)",
            (user_id, username, datetime.utcnow().isoformat()),
        )


def fmt_price(value: int) -> str:
    return f"{value:,}".replace(",", " ") + " so'm"


def list_games(mode: str = "all", user_id: int = 0):
    """mode: all = hammasi, fav = sevimli mahsuloti bor o'yinlar, top = ko'p buyurtma qilinganlar."""
    where, order, args = "1 = 1", "g.id", ()
    if mode == "fav":
        where = """g.id IN (SELECT p.game_id FROM products p JOIN favorites f ON f.product_id = p.id
                            WHERE f.user_id = ? AND p.active = 1)"""
        args = (user_id,)
    elif mode == "top":
        count = """(SELECT COUNT(*) FROM shop_orders o JOIN products p ON p.id = o.product_id
                    WHERE p.game_id = g.id)"""
        where, order = f"{count} > 0", f"{count} DESC, g.id"
    with db() as conn:
        return conn.execute(
            f"SELECT g.id, g.name FROM games g WHERE g.kind = 'game' AND {where} ORDER BY {order}", args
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
            """SELECT p.*, g.name AS game_name, g.kind FROM products p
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


def query_products(where: str, args=()):
    with db() as conn:
        return conn.execute(
            f"""SELECT p.*, g.name AS game_name, g.kind FROM products p
                JOIN games g ON g.id = p.game_id
                WHERE p.active = 1 AND {where} ORDER BY g.name, p.price""",
            args,
        ).fetchall()


def create_request(user, title: str, details: str) -> int:
    """Narxi kelishiladigan so'rov (price = 0)."""
    with db() as conn:
        return conn.execute(
            """INSERT INTO shop_orders
               (user_id, username, product_id, product_name, price, player_id, created_at)
               VALUES (?, ?, 0, ?, 0, ?, ?)""",
            (user.id, user.username, title, details, datetime.utcnow().isoformat()),
        ).lastrowid


def esc(value) -> str:
    return html.escape(str(value), quote=False)


def user_link(user) -> str:
    name = f"@{user.username}" if user.username else esc(user.full_name)
    return f'<a href="tg://user?id={user.id}">{name}</a> ({user.id})'


# ---- Klaviaturalar ----
def main_menu() -> ReplyKeyboardMarkup:
    keyboard = [
        [KeyboardButton(text=label, style=MENU_STYLES.get(label)) for label in row] for row in MENU_ROWS
    ]
    return ReplyKeyboardMarkup(keyboard=keyboard, resize_keyboard=True)


def subscribe_gate() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=f"➕ {ch['title']}", url=ch["url"])]
        for ch in REQUIRED_CHANNELS
    ]
    rows.append([InlineKeyboardButton(text="✅ Tekshirish", callback_data="check_sub", style="success")])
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


class ResetStateOnMenu(BaseMiddleware):
    """Forma to'ldirilayotganda menyu tugmasi yoki buyruq bosilsa, formani bekor qiladi."""

    async def __call__(self, handler, event, data):
        text = event.text or ""
        if (text in MENU_LABELS or text.startswith("/")) and data.get("raw_state"):
            await data["state"].clear()
            data["raw_state"] = None
        return await handler(event, data)


dp.message.outer_middleware(ResetStateOnMenu())


class OrderFlow(StatesGroup):
    waiting_player_id = State()
    confirm = State()


class PostStarsFlow(StatesGroup):
    waiting_link = State()
    waiting_stars = State()
    confirm = State()


class RequestFlow(StatesGroup):
    waiting_text = State()


class SearchFlow(StatesGroup):
    waiting_query = State()


class AppealFlow(StatesGroup):
    waiting_text = State()


async def notify_admins(bot: Bot, text: str, reply_markup=None):
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, text, reply_markup=reply_markup)
        except Exception as exc:
            log.warning("Adminga xabar yuborilmadi %s: %s", admin_id, exc)


def btn(text: str, data: str, style: str | None = None) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data, style=style)


BACK_CLOSE = btn("✖️ Yopish", "back")


def order_admin_markup(order_id: int, user_id: int) -> InlineKeyboardMarkup:
    tail = f"{order_id}:{user_id}"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [btn("⚙️ Ishga oldim", f"adm:work:{tail}", "primary"), btn("✅ Bajarildi", f"adm:done:{tail}", "success")],
            [btn("❌ Rad etish", f"adm:cancel:{tail}", "danger")],
        ]
    )


DONAT_TEXT = "🎮 <b>Donat va giftlar</b>\n\nKerakli bo'limni tanlang 👇"
SP_TEXT = "⭐ <b>Stars va Premium</b>\n\nQaysi biri kerak? 👇"
SERVICES_TEXT = "📦 <b>Xizmatlar</b>\n\nQaysi xizmat kerak? 👇"


def donat_rows():
    return [
        [btn("🎮 O'yinlar", "gl:all:0", "success"), btn("🎁 Giftlar", "s:gifts", "primary")],
        [btn("⭐ Post Stars", "d:post", "primary")],
        [btn("🛍 Mening xaridlarim", "d:mine")],
        [BACK_CLOSE],
    ]


def sp_rows():
    return [
        [btn("⭐ Telegram Stars", "s:stars", "primary"), btn("🎁 Telegram Premium", "s:premium", "success")],
        [BACK_CLOSE],
    ]


def services_rows():
    return [
        [btn("📢 Telegram reklama", "s:ads_tg", "primary"), btn("📸 Instagram reklama", "s:ads_ig", "danger")],
        [btn("🎵 TikTok reklama", "s:ads_tt", "primary"), btn("▶️ YouTube reklama", "s:ads_yt", "danger")],
        [btn("🎨 Post va dizayn", "s:design", "success"), btn("🔥 Chegirmalar", "d:sale", "success")],
        [btn("❤️ Sevimlilar", "d:fav"), btn("🔎 Qidirish", "d:search")],
        [BACK_CLOSE],
    ]


NAV = {"donat": (DONAT_TEXT, donat_rows), "sp": (SP_TEXT, sp_rows), "services": (SERVICES_TEXT, services_rows)}


def service_rows(kind: str):
    rows = product_rows(query_products("g.kind = ?", (kind,)))
    if kind == "stars":
        rows.append([btn("⭐ Postga Stars yuborish", "d:post", "primary")])
    if kind == "gifts" and WEBAPP_URL:
        rows.append([InlineKeyboardButton(text="🌐 Web App'ni ochish", web_app=WebAppInfo(url=WEBAPP_URL))])
    rows.append([btn("✍️ So'rov yuborish", f"req:{kind}", "success")])
    parent = SERVICE_PARENT.get(kind, "nav:services")
    rows.append([BACK_CLOSE if parent == "back" else btn("⬅️ Orqaga", parent)])
    return rows


def product_rows(products, with_section: bool = False):
    rows = []
    for p in products[:50]:
        name = f"{p['game_name']}: {p['name']}" if with_section else p["name"]
        mark = "🔥 " if p["old_price"] else ""
        rows.append([btn(f"{mark}{name} — {fmt_price(p['price'])}", f"p:{p['id']}")])
    return rows


def my_orders_text(user_id: int) -> str:
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM shop_orders WHERE user_id = ? ORDER BY id DESC LIMIT 10", (user_id,)
        ).fetchall()
    if not rows:
        return "🛒 Sizda hali buyurtma yo'q."
    lines = [
        f"#{r['id']} | {esc(r['product_name'])} | "
        f"{fmt_price(r['price']) if r['price'] else 'narx kelishiladi'} | "
        f"{STATUS_NAMES.get(r['status'], r['status'])}"
        for r in rows
    ]
    return "🛒 Oxirgi buyurtmalaringiz:\n\n" + "\n".join(lines)


def welcome_text(user) -> str:
    return (
        f"👋 Assalomu alaykum, <b>{esc(user.first_name)}</b>!\n\n"
        "🎮 O'yin donatlari va giftlar\n⭐ Telegram Stars va Premium\n📢 Reklama, dizayn va botlar\n\n"
        "Kerakli bo'limni tanlang 👇"
    )


@dp.message(CommandStart())
async def cmd_start(message: Message, bot: Bot):
    save_user(message.from_user.id, message.from_user.username)
    if REQUIRED_CHANNELS and not await is_subscribed(bot, message.from_user.id):
        await send_with_image(message, "welcome", GATE_TEXT, reply_markup=subscribe_gate())
        return
    await send_with_image(
        message, "welcome", welcome_text(message.from_user), reply_markup=main_menu(), effect=EFFECT_FIRE
    )


@dp.callback_query(F.data == "check_sub")
async def cb_check_sub(call: CallbackQuery, bot: Bot):
    if not await is_subscribed(bot, call.from_user.id):
        await call.answer("❌ Hali barcha kanallarga obuna bo'lmadingiz.", show_alert=True)
        return
    await call.answer("✅ Rahmat!")
    await call.message.delete()
    await send_with_image(
        call.message, "welcome", welcome_text(call.from_user), reply_markup=main_menu(), effect=EFFECT_PARTY
    )


# ---- Xizmatlar ----
@dp.message(F.text.in_({"🎮 Donat va giftlar", "⭐ Stars va Premium", "📦 Xizmatlar"}))
async def open_section(message: Message):
    key = {"🎮 Donat va giftlar": "donat", "⭐ Stars va Premium": "sp", "📦 Xizmatlar": "services"}[message.text]
    text, rows = NAV[key]
    await send_with_image(
        message, MENU_IMAGES[message.text], text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows())
    )


@dp.message(F.text == "🤖 Bot yaratish")
async def open_bot_service(message: Message):
    title, about, _ = SERVICES["bot"]
    await send_with_image(
        message,
        MENU_IMAGES[message.text],
        f"<b>{title}</b>\n\n{about}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=service_rows("bot")),
    )


@dp.callback_query(F.data.startswith("nav:"))
async def cb_nav(call: CallbackQuery):
    text, rows = NAV[call.data.split(":")[1]]
    await show(call, text, rows())


@dp.callback_query(F.data.startswith("s:"))
async def cb_service(call: CallbackQuery):
    kind = call.data.split(":")[1]
    if kind not in SERVICES:
        await call.answer("Bo'lim topilmadi.", show_alert=True)
        return
    title, about, _ = SERVICES[kind]
    await show(call, f"<b>{title}</b>\n\n{about}", service_rows(kind))


@dp.callback_query(F.data.startswith("req:"))
async def cb_request(call: CallbackQuery, state: FSMContext):
    kind = call.data.split(":")[1]
    if kind in SERVICES:
        title = SERVICES[kind][0]
    elif kind.isdecimal() and (game := get_game(int(kind))):
        title = f"🎮 {game['name']}"
    else:
        await call.answer("Bo'lim topilmadi.", show_alert=True)
        return
    await state.set_state(RequestFlow.waiting_text)
    await state.update_data(title=title)
    await call.message.answer("✍️ Nima kerakligini bitta xabarda yozing (miqdor, @username yoki havola bilan):")
    await call.answer()


@dp.message(RequestFlow.waiting_text)
async def got_request(message: Message, state: FSMContext, bot: Bot):
    text = (message.text or "").strip()
    if not text or len(text) > 1000:
        await message.answer("❌ So'rovni matn ko'rinishida yuboring (1000 belgigacha).")
        return
    title = (await state.get_data())["title"]
    await state.clear()
    order_id = create_request(message.from_user, title, text)
    await with_effect(
        lambda **extra: message.answer(
            f"✅ So'rovingiz <b>#{order_id}</b> qabul qilindi. Admin narxni aytib, siz bilan bog'lanadi.", **extra
        ),
        EFFECT_PARTY,
    )
    await notify_admins(
        bot,
        f"✍️ Yangi so'rov #{order_id}\n{esc(title)}\n\n{esc(text)}\n\n"
        f"Mijoz: {user_link(message.from_user)}",
        order_admin_markup(order_id, message.from_user.id),
    )


@dp.callback_query(F.data == "d:sale")
async def cb_sale(call: CallbackQuery):
    products = query_products("p.old_price IS NOT NULL")
    if not products:
        await call.answer("Hozircha chegirmalar yo'q.", show_alert=True)
        return
    rows = product_rows(products, with_section=True) + [[btn("⬅️ Orqaga", "nav:services")]]
    await show(call, "🔥 Chegirmalar 👇", rows)


@dp.callback_query(F.data == "d:fav")
async def cb_favorites(call: CallbackQuery):
    products = query_products(
        "p.id IN (SELECT product_id FROM favorites WHERE user_id = ?)", (call.from_user.id,)
    )
    if not products:
        await call.answer("Sevimlilar bo'sh. Mahsulot sahifasida ❤️ tugmasini bosing.", show_alert=True)
        return
    rows = product_rows(products, with_section=True) + [[btn("⬅️ Orqaga", "nav:services")]]
    await show(call, "❤️ Sevimlilar 👇", rows)


@dp.callback_query(F.data == "d:search")
async def cb_search(call: CallbackQuery, state: FSMContext):
    await state.set_state(SearchFlow.waiting_query)
    await call.message.answer("🔎 Mahsulot yoki o'yin nomini yozing:")
    await call.answer()


@dp.message(SearchFlow.waiting_query)
async def got_search(message: Message, state: FSMContext):
    query = (message.text or "").strip().casefold()
    if not query:
        await message.answer("❌ Nomini matn bilan yozing.")
        return
    await state.clear()
    found = [p for p in query_products("1 = 1") if query in f"{p['game_name']} {p['name']}".casefold()]
    rows = [[btn(g["name"], f"g:{g['id']}", "success")] for g in list_games() if query in g["name"].casefold()][:20]
    rows += product_rows(found, with_section=True)
    if not rows:
        await message.answer("🔎 Hech narsa topilmadi.")
        return
    await message.answer("🔎 Topilganlar 👇", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("gl:"))
async def cb_games(call: CallbackQuery):
    _, mode, page_text = call.data.split(":")
    games = list_games(mode, call.from_user.id)
    if not games:
        empty = {
            "fav": "Sevimli o'yin yo'q. Mahsulot sahifasida ❤️ tugmasini bosing.",
            "top": "Hali buyurtmalar yo'q, ommabop ro'yxat keyin to'ladi.",
        }
        await call.answer(empty.get(mode, "Hozircha o'yinlar yo'q."), show_alert=True)
        return
    pages = (len(games) - 1) // GAMES_PER_PAGE + 1
    page = int(page_text) % pages
    start = page * GAMES_PER_PAGE
    rows = [[btn(g["name"], f"g:{g['id']}", "success")] for g in games[start : start + GAMES_PER_PAGE]]
    if pages > 1:
        rows.append(
            [btn("⬅️", f"gl:{mode}:{(page - 1) % pages}"), btn(f"{page + 1} / {pages}", "noop"),
             btn("➡️", f"gl:{mode}:{(page + 1) % pages}")]
        )
    tabs = (("all", "📋 Hammasi"), ("fav", "❤️ Sevimli"), ("top", "🔥 Ommabop"))
    rows.append([btn(name, f"gl:{key}:0", "primary" if key == mode else None) for key, name in tabs])
    rows.append([btn("🔎 Nomi orqali qidirish", "d:search")])
    rows.append([btn("⬅️ Orqaga", "nav:donat")])
    await show(call, "🎮 <b>O'yinni tanlang</b> 👇", rows)


@dp.callback_query(F.data == "noop")
async def cb_noop(call: CallbackQuery):
    await call.answer()


@dp.callback_query(F.data.startswith("g:"))
async def cb_game(call: CallbackQuery):
    game = get_game(int(call.data.split(":")[1]))
    if not game:
        await call.answer("O'yin topilmadi.", show_alert=True)
        return
    products = list_products(game["id"])
    hint = "Mahsulotni tanlang 👇" if products else "Narxlar tez orada qo'shiladi. Hozircha so'rov yuboring 👇"
    rows = product_rows(products)
    rows.append([btn("✍️ So'rov yuborish", f"req:{game['id']}", "success")])
    rows.append([btn("⬅️ Orqaga", "gl:all:0")])
    await show(call, f"🎮 <b>{esc(game['name'])}</b>\n\n{hint}", rows)


def product_buttons(product, user_id: int):
    product_id = product["id"]
    parent = f"s:{product['kind']}" if product["kind"] in SERVICES else f"g:{product['game_id']}"
    with db() as conn:
        fav = conn.execute(
            "SELECT 1 FROM favorites WHERE user_id = ? AND product_id = ?", (user_id, product_id)
        ).fetchone()
    return [
        [btn("🛒 Buyurtma berish", f"buy:{product_id}", "success")],
        [btn("💔 Sevimlilardan olish" if fav else "❤️ Sevimlilarga", f"fav:{product_id}")],
        [btn("⬅️ Orqaga", parent)],
    ]


@dp.callback_query(F.data.startswith("p:"))
async def cb_product(call: CallbackQuery):
    product = get_product(int(call.data.split(":")[1]))
    if not product or not product["active"]:
        await call.answer("Mahsulot topilmadi.", show_alert=True)
        return
    price = fmt_price(product["price"])
    if product["old_price"]:
        price = f"<s>{fmt_price(product['old_price'])}</s> {price} 🔥"
    text = f"{esc(product['game_name'])}\n🛍 {esc(product['name'])}\n💰 {price}"
    if product["delivery"]:
        text += f"\n\n{esc(product['delivery'])}"
    await show(call, text, product_buttons(product, call.from_user.id))


@dp.callback_query(F.data.startswith("fav:"))
async def cb_toggle_fav(call: CallbackQuery):
    product = get_product(int(call.data.split(":")[1]))
    if not product:
        await call.answer("Mahsulot topilmadi.", show_alert=True)
        return
    key = (call.from_user.id, product["id"])
    with db() as conn:
        removed = conn.execute("DELETE FROM favorites WHERE user_id = ? AND product_id = ?", key).rowcount
        if not removed:
            conn.execute("INSERT INTO favorites (user_id, product_id) VALUES (?, ?)", key)
    await call.message.edit_reply_markup(
        reply_markup=InlineKeyboardMarkup(inline_keyboard=product_buttons(product, key[0]))
    )
    await call.answer("Sevimlilardan olindi" if removed else "❤️ Sevimlilarga qo'shildi")


@dp.callback_query(F.data == "back")
async def cb_back(call: CallbackQuery):
    await call.answer()
    try:
        await call.message.delete()
    except Exception:
        pass


@dp.callback_query(F.data.startswith("buy:"))
async def cb_buy(call: CallbackQuery, state: FSMContext):
    product = get_product(int(call.data.split(":")[1]))
    if not product or not product["active"]:
        await call.answer("Mahsulot topilmadi.", show_alert=True)
        return
    await state.set_state(OrderFlow.waiting_player_id)
    await state.update_data(product_id=product["id"])
    await call.message.answer(SERVICES[product["kind"]][2] if product["kind"] in SERVICES else GAME_PROMPT)
    await call.answer()


@dp.message(OrderFlow.waiting_player_id)
async def got_order_details(message: Message, state: FSMContext, bot: Bot):
    details = (message.text or "").strip()
    if not details or len(details) > 500:
        await message.answer("❌ Ma'lumot noto'g'ri. Matn ko'rinishida qayta yuboring.")
        return
    product = get_product((await state.get_data())["product_id"])
    if not product or not product["active"]:
        await state.clear()
        await message.answer("❌ Mahsulot topilmadi. Bo'limdan qaytadan tanlang.")
        return
    await state.update_data(details=details, price=product["price"])
    await state.set_state(OrderFlow.confirm)
    await message.answer(
        f"🧾 <b>Buyurtmani tekshiring</b>\n\n{esc(product['game_name'])}\n🛍 {esc(product['name'])}\n"
        f"💰 {fmt_price(product['price'])}\n📝 <code>{esc(details)}</code>\n\nHammasi to'g'rimi?",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[btn("✅ Tasdiqlash", "ord:yes", "success"), btn("❌ Bekor qilish", "ord:no", "danger")]]
        ),
    )


@dp.callback_query(OrderFlow.confirm, F.data.in_({"ord:yes", "ord:no"}))
async def order_confirm(call: CallbackQuery, state: FSMContext, bot: Bot):
    data = await state.get_data()
    await state.clear()
    await call.message.edit_reply_markup(reply_markup=None)
    await call.answer()
    if call.data == "ord:no":
        await call.message.answer("❌ Buyurtma bekor qilindi.")
        return
    product = get_product(data["product_id"])
    if not product or not product["active"] or product["price"] != data["price"]:
        await call.message.answer("❌ Mahsulot yoki narx o'zgargan. Bo'limdan qaytadan tanlang.")
        return
    order_id = create_order(call.from_user, product, data["details"])
    item = f"{esc(product['game_name'])} — {esc(product['name'])}\n💰 {fmt_price(product['price'])}"
    await with_effect(
        lambda **extra: call.message.answer(
            f"🎉 Buyurtma <b>#{order_id}</b> qabul qilindi!\n{item}\n\nTo'lov uchun admin siz bilan bog'lanadi.",
            **extra,
        ),
        EFFECT_PARTY,
    )
    await notify_admins(
        bot,
        f"🛒 Yangi buyurtma #{order_id}\n{item}\nMa'lumot: <code>{esc(data['details'])}</code>\n"
        f"Mijoz: {user_link(call.from_user)}",
        order_admin_markup(order_id, call.from_user.id),
    )


async def set_order_status(bot: Bot, order_id: int, status: str, user_id: int | None = None) -> str:
    """Holatni o'zgartirib, mijozga xabar beradi. user_id mos kelmasa, eski xabar deb hisoblanadi."""
    with db() as conn:
        order = conn.execute("SELECT * FROM shop_orders WHERE id = ?", (order_id,)).fetchone()
        if not order or (user_id is not None and order["user_id"] != user_id):
            return "❌ Buyurtma topilmadi."
        if order["status"] in ("done", "cancel", status):
            return f"Buyurtma #{order_id}: {STATUS_NAMES[order['status']]}"
        conn.execute("UPDATE shop_orders SET status = ? WHERE id = ?", (status, order_id))
    text, effect = {
        "work": (f"⚙️ Buyurtmangiz <b>#{order_id}</b> bajarilmoqda.", None),
        "done": (f"✅ Buyurtmangiz <b>#{order_id}</b> bajarildi. Rahmat!", EFFECT_HEART),
        "cancel": (f"❌ Buyurtmangiz <b>#{order_id}</b> rad etildi. Savol bo'lsa: @Utkir_Abduvositov", None),
    }[status]
    try:
        await with_effect(lambda **extra: bot.send_message(order["user_id"], text, **extra), effect)
    except Exception as exc:
        log.warning("Mijozga xabar yuborilmadi: %s", exc)
        return f"Buyurtma #{order_id}: {STATUS_NAMES[status]} (mijozga xabar bormadi)"
    return f"Buyurtma #{order_id}: {STATUS_NAMES[status]}"


@dp.callback_query(F.data.startswith("adm:"))
async def cb_admin_order(call: CallbackQuery, bot: Bot):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Bu tugma faqat admin uchun.", show_alert=True)
        return
    _, status, order_id, user_id = call.data.split(":")
    result = await set_order_status(bot, int(order_id), status, int(user_id))
    if status in ("done", "cancel") and "topilmadi" not in result:
        await call.message.edit_reply_markup(reply_markup=None)
    await call.answer(result)
    await call.message.reply(result)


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
    if not link.startswith("https://t.me/") or len(link) > 200:
        await message.answer("❌ Havola noto'g'ri. Masalan: https://t.me/kanal/123")
        return
    await state.update_data(link=link)
    await state.set_state(PostStarsFlow.waiting_stars)
    await message.answer("2) Stars miqdorini kiriting (faqat raqam):")


@dp.message(PostStarsFlow.waiting_stars)
async def post_stars(message: Message, state: FSMContext):
    text = (message.text or "").strip()
    if not text.isdecimal() or len(text) > 7 or int(text) <= 0:
        await message.answer("❌ Faqat musbat raqam kiriting.")
        return
    await state.update_data(stars=int(text))
    await state.set_state(PostStarsFlow.confirm)
    data = await state.get_data()
    markup = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Tasdiqlash", callback_data="ps:yes", style="success")],
            [InlineKeyboardButton(text="❌ Bekor qilish", callback_data="ps:no", style="danger")],
        ]
    )
    await message.answer(
        f"3) Tasdiqlang:\n\nPost: {esc(data['link'])}\nStars: {data['stars']}\n\n"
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
    await call.message.edit_reply_markup(reply_markup=None)
    order_id = create_request(call.from_user, f"⭐ Postga {data['stars']} Stars", data["link"])
    await call.message.answer(f"✅ Post Stars buyurtmangiz #{order_id} qabul qilindi. Admin tez orada bog'lanadi.")
    await notify_admins(
        bot,
        f"⭐ Yangi Post Stars buyurtma #{order_id}\nPost: {esc(data['link'])}\nStars: {data['stars']}\n"
        f"Mijoz: {user_link(call.from_user)}",
        order_admin_markup(order_id, call.from_user.id),
    )
    await call.answer()


@dp.message(F.text == "🛒 Buyurtmalar")
async def orders(message: Message):
    await send_with_image(message, MENU_IMAGES["🛒 Buyurtmalar"], my_orders_text(message.from_user.id)[:1000])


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
        f"📩 Yangi murojaat\nMijoz: {user_link(message.from_user)}\n\n{esc(text[:3000])}",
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
        "/addgame Nomi, /delgame o'yin_id\n"
        "/addprod bo'lim_id | nomi | narx | yetkazish matni\n"
        "/games (bo'limlar ID si), /products\n"
        "/sale mahsulot_id | yangi narx\n"
        "/unsale mahsulot_id\n"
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
    text = "\n".join(f"{r['id']}. {esc(r['name'])}" for r in rows) or "O'yinlar yo'q. /addgame bilan qo'shing."
    await message.answer(text)


@dp.message(Command("addprod"))
async def admin_add_product(message: Message):
    if not is_admin(message):
        return
    parts = [p.strip() for p in arg_text(message).split("|")]
    if len(parts) < 3 or not parts[0].isdigit() or not parts[2].replace(" ", "").isdigit():
        await message.answer("Format: /addprod bo'lim_id | nomi | narx | yetkazish matni (ixtiyoriy)")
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
    lines = [f"{r['id']}. {esc(r['game_name'])} — {esc(r['name'])} — {fmt_price(r['price'])}" for r in rows]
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


@dp.message(Command("sale"))
async def admin_sale(message: Message):
    if not is_admin(message):
        return
    parts = [p.strip().replace(" ", "") for p in arg_text(message).split("|")]
    if len(parts) != 2 or not all(p.isdecimal() for p in parts):
        await message.answer("Format: /sale mahsulot_id | yangi narx")
        return
    with db() as conn:
        # Chegirma faqat haqiqiy narxdan past bo'lsa qo'yiladi
        changed = conn.execute(
            """UPDATE products SET old_price = COALESCE(old_price, price), price = ?
               WHERE id = ? AND active = 1 AND COALESCE(old_price, price) > ?""",
            (int(parts[1]), int(parts[0]), int(parts[1])),
        ).rowcount
    await message.answer("🔥 Chegirma qo'yildi." if changed else "❌ Mahsulot topilmadi yoki yangi narx pastroq emas.")


@dp.message(Command("unsale"))
async def admin_unsale(message: Message):
    if not is_admin(message):
        return
    arg = arg_text(message)
    if not arg.isdecimal():
        await message.answer("Format: /unsale mahsulot_id")
        return
    with db() as conn:
        changed = conn.execute(
            "UPDATE products SET price = old_price, old_price = NULL WHERE id = ? AND old_price IS NOT NULL",
            (int(arg),),
        ).rowcount
    await message.answer("✅ Chegirma olib tashlandi." if changed else "❌ Bu mahsulotda chegirma yo'q.")


@dp.message(Command("orders"))
async def admin_orders(message: Message):
    if not is_admin(message):
        return
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM shop_orders WHERE status IN ('new', 'work') ORDER BY id DESC LIMIT 20"
        ).fetchall()
    if not rows:
        await message.answer("🆕 Yangi buyurtmalar yo'q.")
        return
    lines = [
        f"#{r['id']} | {esc(r['product_name'])} | {esc(r['player_id'][:100])} | @{r['username'] or r['user_id']}"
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
    await message.answer(await set_order_status(bot, int(arg), "done"))


@dp.message(Command("delgame"))
async def admin_del_game(message: Message):
    if not is_admin(message):
        return
    arg = arg_text(message)
    if not arg.isdecimal():
        await message.answer("Format: /delgame o'yin_id")
        return
    with db() as conn:
        removed = conn.execute("DELETE FROM games WHERE id = ? AND kind = 'game'", (int(arg),)).rowcount
        if removed:
            conn.execute("UPDATE products SET active = 0 WHERE game_id = ?", (int(arg),))
    await message.answer("✅ O'yin o'chirildi." if removed else "❌ Bunday o'yin yo'q.")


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
    BotCommand(command="delgame", description="O'yinni o'chirish"),
    BotCommand(command="addprod", description="Mahsulot qo'shish"),
    BotCommand(command="games", description="Bo'limlar va o'yinlar ID si"),
    BotCommand(command="products", description="Mahsulotlar ro'yxati"),
    BotCommand(command="delprod", description="Mahsulotni o'chirish"),
    BotCommand(command="sale", description="Chegirma qo'yish"),
    BotCommand(command="unsale", description="Chegirmani olib tashlash"),
    BotCommand(command="orders", description="Yangi buyurtmalar"),
    BotCommand(command="done", description="Buyurtmani bajarildi deb belgilash"),
]


# /start bosilishidan oldin bo'sh chatda ko'rinadigan matn (512 belgigacha)
BOT_DESCRIPTION = """👋 Assalomu alaykum!

🎮 O'yinlarga donat va giftlar
⭐ Telegram Stars va Premium
📢 Reklama, post va dizayn
🤖 Telegram bot yaratish

✅ Buyurtma holatini botning o'zida kuzatasiz
🔒 Parol va SMS kod so'ralmaydi

👤 Admin: @Utkir_Abduvositov

👇 Boshlash uchun pastdagi tugmani bosing"""


async def set_description(bot: Bot):
    try:
        if (await bot.get_my_description()).description != BOT_DESCRIPTION:
            await bot.set_my_description(description=BOT_DESCRIPTION)
        log.info("Bot tavsifi o'rnatildi")
    except Exception as exc:  # tavsif xatosi botni to'xtatmasin
        log.warning("Bot tavsifi o'rnatilmadi: %s", exc)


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
    await set_description(bot)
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
