import logging
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.storage.memory import MemoryStorage
import aiohttp
import aiosqlite
import asyncio

BOT_TOKEN = "9244195640:AAE1eK1NiWPRZmtxI9WT6X1JrQFZCv1ezcw"
ADMIN_IDS = [9148849677]

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

async def init_db():
    async with aiosqlite.connect("nft_bot.db") as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT
            )
        """)
        await db.commit()

async def get_usd_rate():
    url = "https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange?valcode=USD&json"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url) as response:
                if response.status == 200:
                    data = await response.json()
                    return float(data[0]["rate"])
    except Exception as e:
        logging.error(f"Помилка отримання курсу НБУ: {e}")
    return 40.0

async def get_getgems_floor(collection_address: str) -> float:
    url = "https://api.getgems.io/graphql"
    query = """
    query CollectionFloor($address: String!) {
        nftCollection(address: $address) {
            marketStats {
                floorPrice
            }
        }
    }
    """
    try: 
     async def init_db():
            async with session.post(url, json={"query": query, "variables": {"address": collection_address}}) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    floor_nano = data["data"]["nftCollection"]["marketStats"]["floorPrice"]
                    return float(floor_nano) / 1e9
    except Exception as e:
        logging.error(f"Помилка Getgems: {e}")
    return 0.0

def get_main_keyboard(user_id: int):
    kb = [
        [types.KeyboardButton(text="Патріот Підтримка"), types.KeyboardButton(text="Профіль")],
        [types.KeyboardButton(text="Оцінка NFT"), types.KeyboardButton(text="Продаж NFT")],
        [types.KeyboardButton(text="Допомога")]
    ]
    if user_id in ADMIN_IDS:
        kb.append([types.KeyboardButton(text="Адмін-панель ★")])
    return types.ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    async with aiosqlite.connect("nft_bot.db") as db:
        await db.execute(
            "INSERT OR IGNORE INTO users (user_id, username) VALUES (?, ?)",
            (message.from_user.id, message.from_user.username)
        )
        await db.commit()
    await message.answer("Слава Україні! Оберіть необхідний розділ у меню:", reply_markup=get_main_keyboard(message.from_user.id))

@dp.message(F.text == "Патріот Підтримка")
async def process_support(message: types.Message):
    await message.answer("Якщо у вас виникли питання, пишіть адміністрації або звертайтесь до нашої служби підтримки.")

@dp.message(F.text == "Профіль")
async def process_profile(message: types.Message):
    await message.answer(f"Ваш ID Telegram: {message.from_user.id}\nСтатус: Активний учасник спільноти.")

@dp.message(F.text == "Оцінка NFT")
async def process_valuation(message: types.Message):
    usd_rate = await get_usd_rate()
    getgems_floor = await get_getgems_floor("EQD8PPAMH1yP3KqDpxa_z9S22w165k0oM4H0G6T-Q8b7XWw8")
    markup_price = getgems_floor * 1.05
    uah_price = markup_price * usd_rate
    
    response_text = (
        f"📊 **Аналіз ринку NFT**\n\n"
        f"🔹 Floor price Getgems: `{getgems_floor:.2f}` TON\n"
        f"🔹 З націнкою (5%): `{markup_price:.2f}` TON\n"
        f"🔹 Орієнтовна ціна в гривні: `{uah_price:,.0f}` UAH\n\n"
        f"⚠️ Ціна є орієнтовною та залежить від рідкісності (traits) вашого токена."
    )
    await message.answer(response_text, parse_mode="Markdown")

@dp.message(F.text == "Продаж NFT")
async def process_sale(message: types.Message):
    await message.answer("Щоб виставити NFT на продаж, скористайтесь внутрішнім маркетплейсом або зверніться до менеджера з лістингу.")

@dp.message(F.text == "Допомога")
async def process_help(message: types.Message):
    await message.answer("Інструкція з користування ботом:\n\n1. «Оцінка NFT» — показує актуальну підлогу ціни.\n2. «Профіль» — ваші дані.\n3. «Підтримка» — зв'язок з адмінами.")

@dp.message(F.text == "Адмін-панель ★")
async def process_admin(message: types.Message):
    if message.from_user.id in ADMIN_IDS:
        await message.answer("🔒 **Адмін-панель**\n\nДоступні функції:\n- Розсилка повідомлень: `/broadcast текст`\n- Статистика користувачів: `/stats`", parse_mode="Markdown")
    else:
        await message.answer("ронено.")

@dp.message(Command("stats"))
async def cmd_stats(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    async with aiosqlite.connect("nft_bot.db") as db:
        cursor = await db.execute("SELECT count(*) FROM users")
        row = await cursor.fetchone()
        count = row[0] if row else 0
    await message.answer(f"👥 Всього користувачів у базі: {count}")

@dp.message(Command("broadcast"))
async def cmd_broadcast(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.answer("Використання: `/broadcast текст`")
        return
    text = args[1]
    async with aiosqlite.connect("nft_bot.db") as db:
        cursor = await db.execute("SELECT user_id FROM users")
        rows = await cursor.fetchall()
        for row in rows:
            try:
                await bot.send_message(row[0], text)
            except Exception as e:
                logging.error(f"Не вдалося надіслати {row[0]}: {e}")
    await message.answer("✅ Розсилку завершено.")

async def main():
    await init_db()
    logging.info("Бот запущено")
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logging.info("Бот зупинений")
