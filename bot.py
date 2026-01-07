import asyncio
import aiohttp
import logging
import html
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton
from aiogram.utils.keyboard import ReplyKeyboardBuilder, InlineKeyboardBuilder
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
import json
from datetime import datetime, timedelta
from config import config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BOT_TOKEN = config['main_bot']['token']
CHANNEL_ID = config['main_bot']['channel_id']
CHANNEL_URL = config['main_bot']['channel_url']
SUPPORT_BOT_URL = config['main_bot'].get('support_bot_url', 'https://t.me/support_bot')
SITE_URL = config['main_bot'].get('site_url', 'http://localhost')
SITE_API_URL = f"{SITE_URL}/php"
MAIN_MENU_IMAGE_PATH = "main.png"

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

user_message_history = {}

class UserStates(StatesGroup):
    waiting_for_match_id = State()
    waiting_for_binding_code = State()

class OpenDotaAPI:
    BASE_URL = "https://api.opendota.com/api"
    
    def __init__(self):
        self.session = None
        self.heroes = {}
    
    async def init(self):
        self.session = aiohttp.ClientSession()
        await self.load_heroes()
    
    async def close(self):
        if self.session:
            await self.session.close()
    
    async def load_heroes(self):
        try:
            async with self.session.get(f"{self.BASE_URL}/heroes") as response:
                if response.status == 200:
                    heroes_data = await response.json()
                    self.heroes = {hero['id']: hero for hero in heroes_data}
        except Exception as e:
            logger.error(f"Error loading heroes: {e}")
    
    async def get_match_info(self, match_id):
        try:
            async with self.session.get(f"{self.BASE_URL}/matches/{match_id}") as response:
                if response.status == 200:
                    return await response.json()
                else:
                    return None
        except Exception as e:
            logger.error(f"Error fetching match {match_id}: {e}")
            return None
    
    def get_hero_name(self, hero_id):
        hero = self.heroes.get(hero_id)
        return hero['localized_name'] if hero else "Неизвестно"
    
    def get_hero_icon_url(self, hero_id):
        hero = self.heroes.get(hero_id)
        if hero:
            hero_name = hero['localized_name'].lower().replace(' ', '_')
            return f"https://cdn.dota2.com/apps/dota2/images/heroes/{hero_name}_sb.png"
        return None

class SiteAPI:
    def __init__(self):
        self.session = None
    
    async def init(self):
        self.session = aiohttp.ClientSession()
    
    async def close(self):
        if self.session:
            await self.session.close()
    
    async def bind_telegram(self, steam_id, telegram_id, telegram_username, binding_code):
        try:
            url = f"{SITE_URL}/php/bind_telegram.php"
            data = {
                'steam_id': steam_id,
                'telegram_id': telegram_id,
                'telegram_username': telegram_username,
                'binding_code': binding_code
            }
            
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                'Accept': 'application/json',
                'Content-Type': 'application/x-www-form-urlencoded',
            }
            
            logger.info(f"Sending bind request to: {url}")
            logger.info(f"Request data: {data}")
            
            async with self.session.post(url, data=data, headers=headers) as response:
                response_text = await response.text()
                logger.info(f"Response status: {response.status}")
                logger.info(f"Response text: {response_text}")
                
                if response.status == 200:
                    try:
                        result = await response.json()
                        logger.info(f"JSON response: {result}")
                        return result.get('success', False), result.get('message', 'Неизвестная ошибка')
                    except json.JSONDecodeError as e:
                        logger.error(f"JSON decode error: {e}")
                        if 'success' in response_text.lower() or 'успешно' in response_text.lower():
                            return True, 'Аккаунт успешно привязан'
                        safe_text = html.escape(response_text[:200])
                        return False, f"Ошибка формата ответа: {safe_text}"
                else:
                    logger.error(f"HTTP error {response.status}")
                    try:
                        result = await response.json()
                        return False, result.get('message', f'Ошибка сервера {response.status}')
                    except:
                        if 'not found' in response_text.lower():
                            return False, "Файл привязки не найден на сервере. Проверьте настройки сайта."
                        safe_text = html.escape(response_text[:200])
                        return False, f"Ошибка сервера {response.status}: {safe_text}"
                        
        except aiohttp.ClientConnectorError as e:
            logger.error(f"Connection error: {e}")
            return False, f"Ошибка подключения к сайту: {str(e)}"
        except aiohttp.ClientError as e:
            logger.error(f"Client error: {e}")
            return False, f"Сетевая ошибка: {str(e)}"
        except Exception as e:
            logger.error(f"Unexpected error: {e}")
            return False, f"Неожиданная ошибка: {str(e)}"
    
    async def unbind_telegram(self, telegram_id):
        try:
            url = f"{SITE_URL}/php/unbind_telegram_api.php"
            data = {'telegram_id': telegram_id}
            
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                'Content-Type': 'application/x-www-form-urlencoded',
            }
            
            logger.info(f"Sending unbind request to: {url}")
            logger.info(f"Request data: {data}")
            
            async with self.session.post(url, data=data, headers=headers) as response:
                response_text = await response.text()
                logger.info(f"Response status: {response.status}")
                logger.info(f"Response text: {response_text}")
                
                if response.status == 200:
                    try:
                        result = await response.json()
                        logger.info(f"JSON response: {result}")
                        return result.get('success', False), result.get('message', 'Неизвестная ошибка')
                    except json.JSONDecodeError as e:
                        logger.error(f"JSON decode error: {e}")
                        if 'успешно' in response_text.lower():
                            return True, 'Аккаунт успешно отвязан'
                        return False, f"Ошибка формата ответа: {response_text[:100]}"
                else:
                    logger.error(f"HTTP error {response.status}")
                    return False, f"Ошибка сервера: {response.status}"
                    
        except Exception as e:
            logger.error(f"Error unbinding telegram: {e}")
            return False, f"Ошибка: {str(e)}"

    async def save_match_history(self, telegram_id, match_id):
        try:
            url = f"{SITE_URL}/php/save_match_history.php"
            data = {
                'telegram_id': telegram_id,
                'match_id': match_id
            }
            
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                'Content-Type': 'application/x-www-form-urlencoded',
            }
            
            async with self.session.post(url, data=data, headers=headers) as response:
                if response.status == 200:
                    result = await response.json()
                    return result.get('success', False)
                return False
        except Exception as e:
            logger.error(f"Error saving match history: {e}")
            return False

    async def get_user_profile(self, telegram_id):
        try:
            url = f"{SITE_URL}/php/get_user_profile.php?telegram_id={telegram_id}"
            
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            }
            
            async with self.session.get(url, headers=headers) as response:
                if response.status == 200:
                    return await response.json()
                return None
        except Exception as e:
            logger.error(f"Error getting user profile: {e}")
            return None
        
    async def get_match_history(self, telegram_id):
        try:
            url = f"{SITE_URL}/php/get_match_history.php?telegram_id={telegram_id}"
            
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            }
            
            logger.info(f"Fetching match history for telegram_id: {telegram_id}")
            
            async with self.session.get(url, headers=headers) as response:
                logger.info(f"Match history response status: {response.status}")
                
                if response.status == 200:
                    history = await response.json()
                    logger.info(f"Match history data: {len(history) if history else 0} items")
                    return history
                else:
                    logger.warning(f"Failed to get match history: {response.status}")
                    return None
        except Exception as e:
            logger.error(f"Error getting match history: {e}")
            return None

opendota_api = OpenDotaAPI()
site_api = SiteAPI()

async def check_subscription(user_id: int) -> bool:
    try:
        chat_member = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        return chat_member.status in ['member', 'administrator', 'creator']
    except Exception as e:
        logger.error(f"Error checking subscription for user {user_id}: {e}")
        return False

async def cleanup_user_messages(user_id):
    if user_id in user_message_history:
        for msg_id in user_message_history[user_id]:
            try:
                await bot.delete_message(chat_id=user_id, message_id=msg_id)
            except Exception as e:
                logger.error(f"Error deleting message {msg_id} for user {user_id}: {e}")
        user_message_history[user_id] = []

def add_message_to_history(user_id, message_id):
    if user_id not in user_message_history:
        user_message_history[user_id] = []
    user_message_history[user_id].append(message_id)
    if len(user_message_history[user_id]) > 20:
        user_message_history[user_id] = user_message_history[user_id][-20:]
async def send_main_menu_with_image(chat_id, message_to_delete=None):
    await cleanup_user_messages(chat_id)
    
    is_subscribed = await check_subscription(chat_id)
    
    if not is_subscribed:
        subscribe_kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Подписаться на канал", url=CHANNEL_URL)],
            [InlineKeyboardButton(text="✅ Я подписался", callback_data="check_subscription")]
        ])
        
        welcome_text = (
            "👋 Добро пожаловать в DotaFinder Bot!\n\n"
            "Для использования бота необходимо подписаться на наш канал с актуальной информацией о Dota 2.\n\n"
            "После подписки нажмите кнопку ниже для проверки."
        )
        
        message = await bot.send_message(chat_id, welcome_text, reply_markup=subscribe_kb)
        add_message_to_history(chat_id, message.message_id)
        return message
    
    main_kb, _ = await get_main_keyboard(chat_id)
    
    try:
        with open(MAIN_MENU_IMAGE_PATH, 'rb') as photo_file:
            message = await bot.send_photo(
                chat_id=chat_id,
                photo=types.BufferedInputFile(photo_file.read(), filename="main_menu.png"),
                caption="🏠 <b>Главное меню DotaFinder</b>\n\nВыберите действие:",
                reply_markup=main_kb,
                parse_mode=ParseMode.HTML
            )
            add_message_to_history(chat_id, message.message_id)
            return message
    except FileNotFoundError:
        logger.warning(f"Main menu image not found at {MAIN_MENU_IMAGE_PATH}, sending text only")
    except Exception as e:
        logger.error(f"Error sending photo: {e}")
    
    welcome_text = (
        "🏠 <b>Главное меню DotaFinder</b>\n\n"
        "Выберите действие:"
    )
    message = await bot.send_message(chat_id, welcome_text, reply_markup=main_kb, parse_mode=ParseMode.HTML)
    add_message_to_history(chat_id, message.message_id)
    return message

async def get_main_keyboard(user_id: int):
    is_subscribed = await check_subscription(user_id)
    
    if not is_subscribed:
        subscribe_kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Подписаться на канал", url=CHANNEL_URL)],
            [InlineKeyboardButton(text="✅ Я подписался", callback_data="check_subscription")]
        ])
        return None, subscribe_kb
    
    builder = ReplyKeyboardBuilder()
    builder.add(KeyboardButton(text="🔍 Поиск"))
    builder.add(KeyboardButton(text="ℹ️ О нас"))
    builder.add(KeyboardButton(text="👤 Профиль"))
    builder.add(KeyboardButton(text="🆘 Поддержка"))
    builder.adjust(1, 2, 1)
    
    return builder.as_markup(resize_keyboard=True), None
def get_main_inline_keyboard():
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(text="🔍 Поиск", callback_data="inline_search"))
    builder.add(InlineKeyboardButton(text="ℹ️ О нас", callback_data="inline_about"))
    builder.add(InlineKeyboardButton(text="👤 Профиль", callback_data="inline_profile"))
    builder.add(InlineKeyboardButton(text="🆘 Поддержка", callback_data="inline_support"))
    builder.adjust(2, 2)
    return builder.as_markup()

def get_back_to_main_keyboard():
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(text="↩️ Вернуться в главное меню", callback_data="back_to_main"))
    return builder.as_markup()

def escape_html(text):
    if text is None:
        return ""
    return html.escape(str(text))

def get_rank_name(rank_tier):
    if not rank_tier or rank_tier == 0:
        return "⚪️ Без ранга"
    
    medal_level = rank_tier // 10
    star_level = rank_tier % 10
    
    ranks = {
        1: "🟢 Рекрут",
        2: "🟤 Страж",
        3: "🔵 Рыцарь",
        4: "🟡 Герой",
        5: "🟠 Легенда",
        6: "🟣 Властелин",
        7: "⚫️ Божество",
        8: "🔴 Титан"
    }
    
    rank_name = ranks.get(medal_level, "⚪️ Без ранга")
    if star_level > 0 and medal_level > 0:
        return f"{rank_name} ({star_level}⭐)"
    return rank_name

def get_rank_emoji(rank_tier):
    if not rank_tier or rank_tier == 0:
        return "⚪️"
    
    medal_level = rank_tier // 10
    
    emojis = {
        1: "🟢",
        2: "🟤",
        3: "🔵", 
        4: "🟡",
        5: "🟠",
        6: "🟣",
        7: "⚫️",
        8: "🔴"
    }
    
    return emojis.get(medal_level, "⚪️")
@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    
    await state.clear()
    await cleanup_user_messages(user_id)
    await send_main_menu_with_image(user_id)

@dp.callback_query(F.data == "check_subscription")
async def check_subscription_callback(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    is_subscribed = await check_subscription(user_id)
    
    if is_subscribed:
        await callback.message.delete()
        await send_main_menu_with_image(user_id)
    else:
        await callback.answer("❌ Вы еще не подписались на канал. Пожалуйста, подпишитесь и попробуйте снова.", show_alert=True)

@dp.message(F.text == "🔍 Поиск")
async def search_match(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    
    is_subscribed = await check_subscription(user_id)
    if not is_subscribed:
        await message.answer("❌ Для использования этой функции необходимо подписаться на канал.")
        return
    
    await state.clear()
    
    await state.set_state(UserStates.waiting_for_match_id)
    msg = await message.answer("🔍 Введите ID матча для поиска:", reply_markup=get_back_to_main_keyboard())
    add_message_to_history(user_id, msg.message_id)

@dp.callback_query(F.data == "inline_search")
async def inline_search_callback(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    
    is_subscribed = await check_subscription(user_id)
    if not is_subscribed:
        await callback.answer("❌ Для использования этой функции необходимо подписаться на канал.")
        return
    
    await state.clear()
    
    await state.set_state(UserStates.waiting_for_match_id)
    await callback.message.edit_text("🔍 Введите ID матча для поиска:", reply_markup=get_back_to_main_keyboard())

@dp.message(UserStates.waiting_for_match_id)
async def process_match_id(message: types.Message, state: FSMContext):
    match_id = message.text.strip()
    
    if not match_id.isdigit():
        msg = await message.answer("❌ Пожалуйста, введите корректный числовой ID матча.", reply_markup=get_back_to_main_keyboard())
        add_message_to_history(message.from_user.id, msg.message_id)
        return
    
    search_msg = await message.answer("🔍 Ищем информацию о матче...", reply_markup=get_back_to_main_keyboard())
    add_message_to_history(message.from_user.id, search_msg.message_id)
    
    match_data = await opendota_api.get_match_info(match_id)
    
    if not match_data:
        await search_msg.edit_text("❌ Не удалось найти матч с таким ID. Проверьте правильность введенного ID.", reply_markup=get_back_to_main_keyboard())
        await state.clear()
        return
    
    user_id = message.from_user.id
    await site_api.save_match_history(user_id, match_id)
    
    match_info = format_match_info(match_data)
    
    try:
        await search_msg.edit_text(match_info, parse_mode=ParseMode.HTML, reply_markup=get_back_to_main_keyboard())
    except Exception as e:
        logger.error(f"Error sending match info: {e}")
        plain_text = match_info.replace('<b>', '').replace('</b>', '').replace('<i>', '').replace('</i>', '')
        await search_msg.edit_text(plain_text, parse_mode=None, reply_markup=get_back_to_main_keyboard())
    
    await state.clear()
def format_time(seconds):
    if not seconds:
        return "0 секунд"
    minutes = seconds // 60
    remaining_seconds = seconds % 60
    if minutes > 0 and remaining_seconds > 0:
        return f"{minutes} минут {remaining_seconds} секунд"
    elif minutes > 0:
        return f"{minutes} минут"
    else:
        return f"{seconds} секунд"

def format_player_info(player, number):
    hero_id = player.get('hero_id', 0)
    hero_name = escape_html(opendota_api.get_hero_name(hero_id))
    
    kills = escape_html(player.get('kills', 0))
    deaths = escape_html(player.get('deaths', 0))
    assists = escape_html(player.get('assists', 0))
    level = escape_html(player.get('level', 0))
    gold_per_min = escape_html(player.get('gold_per_min', 0))
    xp_per_min = escape_html(player.get('xp_per_min', 0))
    tower_damage = escape_html(player.get('tower_damage', 0))
    hero_damage = escape_html(player.get('hero_damage', 0))
    hero_healing = escape_html(player.get('hero_healing', 0))
    
    personaname = player.get('personaname', 'Аноним')
    if not personaname or personaname == 'Anonymous':
        personaname = 'Аноним'
    personaname_escaped = escape_html(personaname)
    
    rank_tier = player.get('rank_tier', 0)
    rank_emoji = get_rank_emoji(rank_tier)
    
    if len(personaname_escaped) > 15:
        personaname_escaped = personaname_escaped[:12] + "..."
    
    player_line = f"{number}. {rank_emoji} <b>{hero_name}</b>\n"
    player_line += f"   👤 {personaname_escaped}\n"
    player_line += f"   ⚔️ K/D/A: <b>{kills}/{deaths}/{assists}</b>\n"
    player_line += f"   📊 Урон: {hero_damage} | Хил: {hero_healing}\n"
    player_line += f"   🏗️ Урон по строениям: {tower_damage}\n"
    player_line += f"   💰 GPM: {gold_per_min} | ⚡ XPM: {xp_per_min} | 🎯 Уровень: {level}\n"
    
    return player_line

async def on_startup():
    await opendota_api.init()
    await site_api.init()
    logger.info("Bot started")

async def on_shutdown():
    await opendota_api.close()
    await site_api.close()
    logger.info("Bot stopped")

async def main():
    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)
    
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())