import asyncio
import logging
import os
from datetime import datetime
from typing import Optional

import aiohttp
import aiosqlite
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

# ================= КОНФІГУРАЦІЯ =================
BOT_TOKEN = os.getenv("BOT_TOKEN", "9244195640:AAE1eK1NiWPRZmtxI9WT6X1JrQFZCv1ezcw")
ADMIN_IDS = [9148849677]  # Вкажіть ваш Telegram ID (число)
SUPPORT_USERNAME = "@ahyutelen"
DB_PATH = "bot_database.db"
GETGEMS_GRAPHQL_URL = "https://api.getgems.io/graphql"

logging.basicConfig(level=logging.INFO)
router = Router()

# ================= СТАНИ FSM =================
class EvaluateNFT(StatesGroup):
    waiting_collection_address = State()


class SellNFT(StatesGroup):
    waiting_nft_link = State()
    waiting_price = State()
    waiting_contact = State()


class AdminBroadcast(StatesGroup):
    waiting_message = State()


# ================= БАЗА ДАНИХ =================
async def init_db() -&gt; None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                full_name TEXT,
                joined_at TEXT
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS sell_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                username TEXT,
                nft_link TEXT,
                price TEXT,
                contact TEXT,
                status TEXT DEFAULT 'new',
                created_at TEXT
            )
            """
        )
        await db.commit()


async def add_user(user_id: int, username: Optional[str], full_name: str) -&gt; None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT OR IGNORE INTO users (user_id, username, full_name, joined_at)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, username or "", full_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        await db.commit()


async def get_user_stats(user_id: int) -&gt; tuple[Optional[str], int]:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT joined_at FROM users WHERE user_id = ?", (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
            joined_at = row[0] if row else None
        async with db.execute(
            "SELECT COUNT(*) FROM sell_requests WHERE user_id = ?", (user_id,)
        ) as cursor:
            count_row = await cursor.fetchone()
            requests_count = count_row[0] if count_row else 0
        return joined_at, requests_count


async def create_sell_request(
    user_id: int, username: str, nft_link: str, price: str, contact: str
) -&gt; int:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            INSERT INTO sell_requests (user_id, username, nft_link, price, contact, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, username, nft_link, price, contact, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        await db.commit()
        return cursor.lastrowid


# ================= ПАРСИНГ FLOOR PRICE (GETGEMS) =================
async def get_collection_floor_price(address: str) -&gt; dict:
    clean_addr = address.strip()
    if "getgems.io/collection/" in clean_addr:
        clean_addr = clean_addr.split("getgems.io/collection/")[-1].split("/")[0].split("?")[0]

    query = """
    query nftCollectionStats($address: String!) {
      alphaNftCollectionStats(address: $address) {
        floorPrice
        totalVolumeSold
        itemsCount
        holders
      }
      nftCollectionByAddress(address: $address) {
        name
        address
      }
    }
    """
    payload = {"query": query, "variables": {"address": clean_addr}}
    headers = {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}

    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            async with session.post(GETGEMS_GRAPHQL_URL, json=payload, headers=headers) as resp:
                if resp.status != 200:
                    return {"ok": False, "error": f"HTTP {resp.status}"}
                data = await resp.json()

        stats = (data.get("data") or {}).get("alphaNftCollectionStats")
        col = (data.get("data") or {}).get("nftCollectionByAddress")
        if not stats and not col:
            return {"ok": False, "error": "Колекцію не знайдено. Перевірте адресу або посилання."}

        floor_raw = stats.get("floorPrice") if stats else None
        floor_ton = round(float(floor_raw) / 1e9, 2) if floor_raw else None
        volume_raw = stats.get("totalVolumeSold") if stats else None
        volume_ton = round(float(volume_raw) / 1e9, 2) if volume_raw else None

        return {
            "ok": True,
            "name": (col or {}).get("name", "Невідома колекція"),
            "address": clean_addr,
            "floor_ton": floor_ton,
            "volume_ton": volume_ton,
            "items": (stats or {}).get("itemsCount", "—"),
            "holders": (stats or {}).get("holders", "—"),
        }
    except Exception as e:
        return {"ok": False, "error": f"Помилка запиту: {e}"}


# ================= КЛАВІАТУРИ =================
def main_menu_kb() -&gt; ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="💎 Оцінка NFT"), KeyboardButton(text="💰 Продаж NFT")],
            [KeyboardButton(text="👤 Профіль"), KeyboardButton(text="🆘 Підтримка")],
            [KeyboardButton(text="❓ Допомога")],
        ],
        resize_keyboard=True,
    )


def cancel_kb() -&gt; ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="❌ Скасувати")]],
        resize_keyboard=True,
    )


def admin_kb() -&gt; InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📊 Статистика", callback_data="admin_stats")],
            [InlineKeyboardButton(text="📋 Останні заявки", callback_data="admin_requests")],
            [InlineKeyboardButton(text="📢 Розсилка", callback_data="admin_broadcast")],
        ]
    )


# ================= ОСНОВНІ ХЕНДЛЕРИ =================
@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -&gt; None:
    await state.clear()
    await add_user(message.from_user.id, message.from_user.username, message.from_user.full_name)
    await message.answer(
        f"Вітаємо, &lt;b&gt;{message.from_user.first_name}&lt;/b&gt;!\n\n"
        f"Офіційний бот {SUPPORT_USERNAME} для оцінки та продажу NFT.\n"
        f"Оберіть потрібний розділ у меню нижче:",
        reply_markup=main_menu_kb(),
    )


@router.message(F.text == "❌ Скасувати")
async def cancel_handler(message: Message, state: FSMContext) -&gt; None:
    await state.clear()
    await message.answer("Дію скасовано.", reply_markup=main_menu_kb())


@router.message(F.text == "🆘 Підтримка")
async def support_handler(message: Message) -&gt; None:
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Написати в підтримку", url=f"https://t.me/{SUPPORT_USERNAME.lstrip('@')}")]
        ]
    )
    await message.answer(
        f"З усіх питань звертайтесь до нашої підтримки: {SUPPORT_USERNAME}",
        reply_markup=kb,
    )


@router.message(F.text == "❓ Допомога")
async def help_handler(message: Message) -&gt; None:
    await message.answer(
        "&lt;b&gt;Як користуватися ботом:&lt;/b&gt;\n\n"
        "• &lt;b&gt;💎 Оцінка NFT&lt;/b&gt; — надішліть адресу або посилання на колекцію Getgems, щоб дізнатися актуальний Floor Price.\n"
        "• &lt;b&gt;💰 Продаж NFT&lt;/b&gt; — створіть заявку на продаж, і ми зв'яжемося з вами.\n"
        "• &lt;b&gt;👤 Профіль&lt;/b&gt; — ваша статистика та кількість заявок.\n"
        f"• &lt;b&gt;🆘 Підтримка&lt;/b&gt; — зв'язок з {SUPPORT_USERNAME}."
    )


@router.message(F.text == "👤 Профіль")
async def profile_handler(message: Message) -&gt; None:
    joined_at, req_count = await get_user_stats(message.from_user.id)
    await message.answer(
        "&lt;b&gt;Ваш профіль&lt;/b&gt;\n\n"
        f"🆔 ID: &lt;code&gt;{message.from_user.id}&lt;/code&gt;\n"
        f"👤 Username: @{message.from_user.username or 'не вказано'}\n"
        f"📅 У боті з: {joined_at or 'сьогодні'}\n"
        f"📦 Заявок на продаж: &lt;b&gt;{req_count}&lt;/b&gt;"
    )


# ================= ОЦІНКА NFT =================
@router.message(F.text == "💎 Оцінка NFT")
async def evaluate_start(message: Message, state: FSMContext) -&gt; None:
    await state.set_state(EvaluateNFT.waiting_collection_address)
    await message.answer(
        "Надішліть &lt;b&gt;посилання на колекцію Getgems&lt;/b&gt; або її &lt;b&gt;TON-адресу&lt;/b&gt; (наприклад, EQ...):",
        reply_markup=cancel_kb(),
    )


@router.message(EvaluateNFT.waiting_collection_address)
async def evaluate_process(message: Message, state: FSMContext) -&gt; None:
    wait_msg = await message.answer("⏳ Отримую дані з Getgems...")
    res = await get_collection_floor_price(message.text or "")
    await state.clear()

    if not res["ok"]:
        await wait_msg.edit_text(f"❌ {res['error']}")
        await message.answer("Повернення до меню.", reply_markup=main_menu_kb())
        return

    floor_str = f"{res['floor_ton']} TON" if res["floor_ton"] is not None else "немає активних лотів"
    vol_str = f"{res['volume_ton']} TON" if res["volume_ton"] is not None else "—"
    await wait_msg.edit_text(
        f"&lt;b&gt;{res['name']}&lt;/b&gt;\n\n"
        f"📉 Floor Price: &lt;b&gt;{floor_str}&lt;/b&gt;\n"
        f"📊 Обсяг продажів: {vol_str}\n"
        f"🖼 Предметів: {res['items']}\n"
        f"👥 Холдерів: {res['holders']}\n"
        f"🔗 Адреса: &lt;code&gt;{res['address']}&lt;/code&gt;"
    )
    await message.answer("Оберіть наступну дію:", reply_markup=main_menu_kb())


# ================= ПРОДАЖ NFT (FSM) =================
@router.message(F.text == "💰 Продаж NFT")
async def sell_start(message: Message, state: FSMContext) -&gt; None:
    await state.set_state(SellNFT.waiting_nft_link)
    await message.answer(
        "Крок 1/3: Надішліть &lt;b&gt;посилання на ваш NFT&lt;/b&gt; або його назву:",
        reply_markup=cancel_kb(),
    )


@router.message(SellNFT.waiting_nft_link)
async def sell_link(message: Message, state: FSMContext) -&gt; None:
    await state.update_data(nft_link=message.text)
    await state.set_state(SellNFT.waiting_price)
    await message.answer("Крок 2/3: Вкажіть бажану &lt;b&gt;ціну&lt;/b&gt; (у TON або USD):")


@router.message(SellNFT.waiting_price)
async def sell_price(message: Message, state: FSMContext) -&gt; None:
    await state.update_data(price=message.text)
    await state.set_state(SellNFT.waiting_contact)
    await message.answer("Крок 3/3: Залиште &lt;b&gt;контакт для зв'язку&lt;/b&gt; (Telegram @username або картку/коментар):")


@router.message(SellNFT.waiting_contact)
async def sell_finish(message: Message, state: FSMContext, bot: Bot) -&gt; None:
    data = await state.get_data()
    await state.clear()

    username = message.from_user.username or "без_юзернейму"
    req_id = await create_sell_request(
        message.from_user.id,
        username,
        data["nft_link"],
        data["price"],
        message.text,
    )

    admin_text = (
        f"🆕 &lt;b&gt;Нова заявка на продаж #{req_id}&lt;/b&gt;\n\n"
        f"👤 Користувач: @{username} (&lt;code&gt;{message.from_user.id}&lt;/code&gt;)\n"
        f"🔗 NFT: {data['nft_link']}\n"
        f"💵 Ціна: {data['price']}\n"
        f"📞 Контакт/Реквізити: {message.text}"
    )
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, admin_text)
        except Exception:
            pass

    await message.answer(
        f"✅ Заявку &lt;b&gt;#{req_id}&lt;/b&gt; прийнято!\n"
        f"Адміністратор {SUPPORT_USERNAME} скоро зв'яжеться з вами.",
        reply_markup=main_menu_kb(),
    )


# ================= АДМІН-ПАНЕЛЬ =================
def is_admin(user_id: int) -&gt; bool:
    return user_id in ADMIN_IDS


@router.message(Command("admin"))
async def admin_panel(message: Message) -&gt; None:
    if not is_admin(message.from_user.id):
        return
    await message.answer("⚙️ &lt;b&gt;Адмін-панель&lt;/b&gt;", reply_markup=admin_kb())


@router.callback_query(F.data == "admin_stats")
async def admin_stats(cb: CallbackQuery) -&gt; None:
    if not is_admin(cb.from_user.id):
        return
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM users") as c:
            users_count = (await c.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM sell_requests") as c:
            req_count = (await c.fetchone())[0]
    await cb.message.edit_text(
        f"📊 &lt;b&gt;Статистика бота&lt;/b&gt;\n\n"
        f"👥 Користувачів: &lt;b&gt;{users_count}&lt;/b&gt;\n"
        f"📦 Усього заявок: &lt;b&gt;{req_count}&lt;/b&gt;",
        reply_markup=admin_kb(),
    )
    await cb.answer()


@router.callback_query(F.data == "admin_requests")
async def admin_requests(cb: CallbackQuery) -&gt; None:
    if not is_admin(cb.from_user.id):
        return
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id, username, nft_link, price, contact, created_at FROM sell_requests ORDER BY id DESC LIMIT 10"
        ) as c:
            rows = await c.fetchall()

    if not rows:
        await cb.message.edit_text("Заявок поки немає.", reply_markup=admin_kb())
        await cb.answer()
        return

    text = "&lt;b&gt;Останні 10 заявок:&lt;/b&gt;\n\n"
    for r in rows:
        text += (
            f"&lt;b&gt;#{r[0]}&lt;/b&gt; | @{r[1]} | {r[5]}\n"
            f"NFT: {r[2]}\nЦіна: {r[3]} | Контакт: {r[4]}\n\n"
        )
    await cb.message.edit_text(text, reply_markup=admin_kb())
    await cb.answer()


@router.callback_query(F.data == "admin_broadcast")
async def admin_broadcast_start(cb: CallbackQuery, state: FSMContext) -&gt; None:
    if not is_admin(cb.from_user.id):
        return
    await state.set_state(AdminBroadcast.waiting_message)
    await cb.message.answer(
        "Надішліть текст для розсилки всім користувачам (або натисніть «Скасувати»):",
        reply_markup=cancel_kb(),
    )
    await cb.answer()


@router.message(AdminBroadcast.waiting_message)
async def admin_broadcast_send(message: Message, state: FSMContext, bot: Bot) -&gt; None:
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT user_id FROM users") as c:
            users = await c.fetchall()

    sent = 0
    for (uid,) in users:
        try:
            await bot.send_message(uid, message.text)
            sent += 1
            await asyncio.sleep(0.05)
        except Exception:
            pass

    await message.answer(
        f"✅ Розсилку завершено! Доставлено: &lt;b&gt;{sent}/{len(users)}&lt;/b&gt;",
        reply_markup=main_menu_kb(),
    )


# ================= ЗАПУСК =================
async def main() -&gt; None:
    await init_db()
    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
