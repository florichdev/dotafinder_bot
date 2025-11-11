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

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

MAIN_MENU_IMAGE_PATH = "main.png"

# Токен бота
BOT_TOKEN = "8333974332:AAE-swT0N-eC2P7RfrAAcWkZ57d7u3c_R5Y"

# ID канала для проверки подписки
CHANNEL_ID = "@dota2finder"
CHANNEL_URL = "https://t.me/dota2finder"

# URL поддержки
SUPPORT_BOT_URL = "https://t.me/dotafinder_support_bot"

# URL сайта
SITE_URL = "http://dotafinder.ru"
SITE_API_URL = f"{SITE_URL}/php"

# Инициализация бота и диспетчера
bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

# Хранилище для ID сообщений, которые нужно удалять
user_message_history = {}

# Состояния FSM
class UserStates(StatesGroup):
    waiting_for_match_id = State()
    waiting_for_binding_code = State()

# Класс для работы с OpenDota API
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

# Класс для работы с API сайта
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
            # ИСПРАВЛЕНИЕ: Правильный путь для Beget - файл в папке php/
            url = f"{SITE_URL}/php/bind_telegram.php"
            data = {
                'steam_id': steam_id,
                'telegram_id': telegram_id,
                'telegram_username': telegram_username,
                'binding_code': binding_code
            }
            
            # Заголовки для обхода защиты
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
                        # Пробуем сначала JSON
                        result = await response.json()
                        logger.info(f"JSON response: {result}")
                        return result.get('success', False), result.get('message', 'Неизвестная ошибка')
                    except json.JSONDecodeError as e:
                        logger.error(f"JSON decode error: {e}")
                        # Проверяем текстовый ответ на успех
                        if 'success' in response_text.lower() or 'успешно' in response_text.lower():
                            return True, 'Аккаунт успешно привязан'
                        safe_text = html.escape(response_text[:200])
                        return False, f"Ошибка формата ответа: {safe_text}"
                else:
                    logger.error(f"HTTP error {response.status}")
                    # Пробуем распарсить как JSON даже при ошибке
                    try:
                        result = await response.json()
                        return False, result.get('message', f'Ошибка сервера {response.status}')
                    except:
                        # Проверяем, это ли страница 404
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
            # ИСПРАВЛЕНИЕ: Используем новый API endpoint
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
                        # Проверяем текстовый ответ на успех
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

# Инициализация API
opendota_api = OpenDotaAPI()
site_api = SiteAPI()

# Функция для проверки подписки на канал
async def check_subscription(user_id: int) -> bool:
    try:
        chat_member = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        return chat_member.status in ['member', 'administrator', 'creator']
    except Exception as e:
        logger.error(f"Error checking subscription for user {user_id}: {e}")
        return False

# Функция для очистки истории сообщений пользователя
async def cleanup_user_messages(user_id):
    if user_id in user_message_history:
        for msg_id in user_message_history[user_id]:
            try:
                await bot.delete_message(chat_id=user_id, message_id=msg_id)
            except Exception as e:
                logger.error(f"Error deleting message {msg_id} for user {user_id}: {e}")
        user_message_history[user_id] = []

# Функция для добавления сообщения в историю
def add_message_to_history(user_id, message_id):
    if user_id not in user_message_history:
        user_message_history[user_id] = []
    user_message_history[user_id].append(message_id)
    # Ограничиваем историю последними 20 сообщениями
    if len(user_message_history[user_id]) > 20:
        user_message_history[user_id] = user_message_history[user_id][-20:]

# Добавим функцию для отправки главного меню с изображением
async def send_main_menu_with_image(chat_id, message_to_delete=None):
    """Отправляет главное меню с локальным изображением"""
    
    # Очищаем предыдущие сообщения
    await cleanup_user_messages(chat_id)
    
    # Проверяем подписку
    is_subscribed = await check_subscription(chat_id)
    
    if not is_subscribed:
        # Показываем сообщение с просьбой подписаться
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
    
    # Получаем клавиатуру главного меню
    main_kb, _ = await get_main_keyboard(chat_id)
    
    # Пробуем отправить с локальным изображением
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
    
    # Если изображение не найдено или произошла ошибка, отправляем текстовое сообщение
    welcome_text = (
        "🏠 <b>Главное меню DotaFinder</b>\n\n"
        "Выберите действие:"
    )
    message = await bot.send_message(chat_id, welcome_text, reply_markup=main_kb, parse_mode=ParseMode.HTML)
    add_message_to_history(chat_id, message.message_id)
    return message

# Функция для создания клавиатуры с проверкой подписки
async def get_main_keyboard(user_id: int):
    is_subscribed = await check_subscription(user_id)
    
    if not is_subscribed:
        subscribe_kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Подписаться на канал", url=CHANNEL_URL)],
            [InlineKeyboardButton(text="✅ Я подписался", callback_data="check_subscription")]
        ])
        return None, subscribe_kb
    
    # Основная клавиатура
    builder = ReplyKeyboardBuilder()
    builder.add(KeyboardButton(text="🔍 Поиск"))
    builder.add(KeyboardButton(text="ℹ️ О нас"))
    builder.add(KeyboardButton(text="👤 Профиль"))
    builder.add(KeyboardButton(text="🆘 Поддержка"))
    builder.adjust(1, 2, 1)
    
    return builder.as_markup(resize_keyboard=True), None

# Функция для создания inline-клавиатуры главного меню
def get_main_inline_keyboard():
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(text="🔍 Поиск", callback_data="inline_search"))
    builder.add(InlineKeyboardButton(text="ℹ️ О нас", callback_data="inline_about"))
    builder.add(InlineKeyboardButton(text="👤 Профиль", callback_data="inline_profile"))
    builder.add(InlineKeyboardButton(text="🆘 Поддержка", callback_data="inline_support"))
    builder.adjust(2, 2)
    return builder.as_markup()

# Функция для создания кнопки "Вернуться в главное меню"
def get_back_to_main_keyboard():
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(text="↩️ Вернуться в главное меню", callback_data="back_to_main"))
    return builder.as_markup()

# Функция для экранирования специальных символов
def escape_html(text):
    if text is None:
        return ""
    return html.escape(str(text))

# Функция для получения названия ранга на русском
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

# Функция для получения эмодзи ранга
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

# Обработчик команды /start
@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    
    # Очищаем состояние FSM (исправление проблемы с поиском)
    await state.clear()
    
    # Очищаем историю сообщений
    await cleanup_user_messages(user_id)
    
    # Отправляем главное меню с изображением
    await send_main_menu_with_image(user_id)

# Обработчик проверки подписки
@dp.callback_query(F.data == "check_subscription")
async def check_subscription_callback(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    is_subscribed = await check_subscription(user_id)
    
    if is_subscribed:
        # Удаляем сообщение с просьбой подписаться и отправляем главное меню
        await callback.message.delete()
        await send_main_menu_with_image(user_id)
    else:
        await callback.answer("❌ Вы еще не подписались на канал. Пожалуйста, подпишитесь и попробуйте снова.", show_alert=True)

# Обработчик кнопки "Поиск🔍"
@dp.message(F.text == "🔍 Поиск")
async def search_match(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    
    # Проверяем подписку
    is_subscribed = await check_subscription(user_id)
    if not is_subscribed:
        await message.answer("❌ Для использования этой функции необходимо подписаться на канал.")
        return
    
    # Очищаем состояние FSM на случай, если было предыдущее незавершенное состояние
    await state.clear()
    
    await state.set_state(UserStates.waiting_for_match_id)
    msg = await message.answer("🔍 Введите ID матча для поиска:", reply_markup=get_back_to_main_keyboard())
    add_message_to_history(user_id, msg.message_id)

# Обработчик inline кнопки "Поиск"
@dp.callback_query(F.data == "inline_search")
async def inline_search_callback(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    
    # Проверяем подписку
    is_subscribed = await check_subscription(user_id)
    if not is_subscribed:
        await callback.answer("❌ Для использования этой функции необходимо подписаться на канал.")
        return
    
    # Очищаем состояние FSM
    await state.clear()
    
    await state.set_state(UserStates.waiting_for_match_id)
    await callback.message.edit_text("🔍 Введите ID матча для поиска:", reply_markup=get_back_to_main_keyboard())

# Обработчик ввода ID матча
@dp.message(UserStates.waiting_for_match_id)
async def process_match_id(message: types.Message, state: FSMContext):
    match_id = message.text.strip()
    
    # Проверяем, что введено число
    if not match_id.isdigit():
        msg = await message.answer("❌ Пожалуйста, введите корректный числовой ID матча.", reply_markup=get_back_to_main_keyboard())
        add_message_to_history(message.from_user.id, msg.message_id)
        return
    
    # Показываем уведомление о начале поиска
    search_msg = await message.answer("🔍 Ищем информацию о матче...", reply_markup=get_back_to_main_keyboard())
    add_message_to_history(message.from_user.id, search_msg.message_id)
    
    # Получаем информацию о матче
    match_data = await opendota_api.get_match_info(match_id)
    
    if not match_data:
        await search_msg.edit_text("❌ Не удалось найти матч с таким ID. Проверьте правильность введенного ID.", reply_markup=get_back_to_main_keyboard())
        await state.clear()
        return
    
    # Сохраняем историю поиска на сайте
    user_id = message.from_user.id
    await site_api.save_match_history(user_id, match_id)
    
    # Форматируем информацию о матче
    match_info = format_match_info(match_data)
    
    # Отправляем информацию о матче
    try:
        await search_msg.edit_text(match_info, parse_mode=ParseMode.HTML, reply_markup=get_back_to_main_keyboard())
    except Exception as e:
        logger.error(f"Error sending match info: {e}")
        # Если возникает ошибка, отправляем без HTML разметки
        plain_text = match_info.replace('<b>', '').replace('</b>', '').replace('<i>', '').replace('</i>', '')
        await search_msg.edit_text(plain_text, parse_mode=None, reply_markup=get_back_to_main_keyboard())
    
    await state.clear()

# Функция для форматирования времени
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

# Функция для форматирования информации о матче
def format_match_info(match_data):
    # Основная информация о матче
    radiant_win = match_data.get('radiant_win', False)
    duration = match_data.get('duration', 0)
    start_time = match_data.get('start_time', 0)
    first_blood_time = match_data.get('first_blood_time', 0)
    radiant_score = match_data.get('radiant_score', 0)
    dire_score = match_data.get('dire_score', 0)
    
    # Форматируем время
    duration_str = format_time(duration)
    first_blood_str = format_time(first_blood_time)
    
    # Форматируем дату
    match_date = datetime.fromtimestamp(start_time).strftime("%d.%m.%Y, %H:%M:%S")
    
    # Определяем результат
    result = "🟢 Победа Radiant" if radiant_win else "🔴 Победа Dire"
    
    # Экранируем все текстовые данные
    match_id_escaped = escape_html(match_data.get('match_id', 'N/A'))
    match_date_escaped = escape_html(match_date)
    duration_str_escaped = escape_html(duration_str)
    first_blood_str_escaped = escape_html(first_blood_str)
    result_escaped = escape_html(result)
    radiant_score_escaped = escape_html(radiant_score)
    dire_score_escaped = escape_html(dire_score)
    
    # Создаем текст с основной информацией
    text = "🎮 <b>Информация о матче</b>\n"
    
    text += f"<b>📋 Основная информация:</b>\n"
    text += f"├ ID матча: <code>{match_id_escaped}</code>\n"
    text += f"├ Дата: {match_date_escaped}\n"
    text += f"├ Длительность: {duration_str_escaped}\n"
    text += f"├ Первое убийство: {first_blood_str_escaped}\n"
    text += f"├ Результат: {result_escaped}\n"
    text += f"├ Счет Radiant: {radiant_score_escaped}\n"
    text += f"└ Счет Dire: {dire_score_escaped}\n\n"
    
    # Добавляем информацию об игрокаи
    text += "👥 <b>Игроки</b>\n"
    
    # Разделяем игроков на Radiant и Dire
    radiant_players = []
    dire_players = []
    
    for player in match_data.get('players', []):
        if player.get('player_slot', 0) < 128:
            radiant_players.append(player)
        else:
            dire_players.append(player)
    
    # Добавляем заголовок для Radiant
    text += f"<b>🟢 RADIANT ({'ПОБЕДА' if radiant_win else 'ПОРАЖЕНИЕ'})</b>\n"
    
    # Добавляем игроков Radiant
    for i, player in enumerate(radiant_players, 1):
        player_info = format_player_info(player, i)
        text += f"{player_info}\n"
    
    text += "\n"
    
    # Добавляем заголовок для Dire
    text += f"<b>🔴 DIRE ({'ПОБЕДА' if not radiant_win else 'ПОРАЖЕНИЕ'})</b>\n"
    
    # Добавляем игроков Dire
    for i, player in enumerate(dire_players, 1):
        player_info = format_player_info(player, i + 5)
        text += f"{player_info}\n"
    
    # Добавляем легенду рангов
    text += "\n<b>📊 Ранги:</b>\n"
    text += "⚪️ Без ранга | 🟢 Рекрут | 🟤 Страж\n"
    text += "🔵 Рыцарь | 🟡 Герой | 🟠 Легенда\n"
    text += "🟣 Властелин | ⚫️ Божество | 🔴 Титан\n"
    
    return text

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
    
    # Получаем никнейм игрока
    personaname = player.get('personaname', 'Аноним')
    if not personaname or personaname == 'Anonymous':
        personaname = 'Аноним'
    personaname_escaped = escape_html(personaname)
    
    # Получаем ранг игрока
    rank_tier = player.get('rank_tier', 0)
    rank_emoji = get_rank_emoji(rank_tier)
    
    # Сокращаем длинные ники
    if len(personaname_escaped) > 15:
        personaname_escaped = personaname_escaped[:12] + "..."
    
    # Форматируем статистику игрока
    player_line = f"{number}. {rank_emoji} <b>{hero_name}</b>\n"
    player_line += f"   👤 {personaname_escaped}\n"
    player_line += f"   ⚔️ K/D/A: <b>{kills}/{deaths}/{assists}</b>\n"
    player_line += f"   📊 Урон: {hero_damage} | Хил: {hero_healing}\n"
    player_line += f"   🏗️ Урон по строениям: {tower_damage}\n"
    player_line += f"   💰 GPM: {gold_per_min} | ⚡ XPM: {xp_per_min} | 🎯 Уровень: {level}\n"
    
    return player_line

# Обработчик кнопки "О нас"
@dp.message(F.text == "ℹ️ О нас")
async def about_project(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    
    # Очищаем состояние FSM
    await state.clear()
    
    # Проверяем подписку
    is_subscribed = await check_subscription(user_id)
    if not is_subscribed:
        await message.answer("❌ Для использования этой функции необходимо подписаться на канал.")
        return
    
    about_text = (
        "🤖 <b>DotaFinder Bot</b>\n\n"
        "Добро пожаловать в официального Telegram бота DotaFinder!\n\n"
        "Наш бот предоставляет удобный доступ к анализу матчей Dota 2 прямо в Telegram. "
        "Вы можете быстро находить информацию о любом матче по его ID, просматривать статистику игроков "
        "и многое другое.\n\n"
        "Основные функции:\n"
        "• 🔍 Поиск матчей по ID\n"
        "• 📊 Детальная статистика матчей\n"
        "• 👥 Информация об игроках\n"
        "• 🏆 Результаты и длительность матчей\n\n"
        "Бот использует данные из OpenDota API для предоставления актуальной информации."
    )
    
    # Создаем клавиатуру с кнопкой "Ознакомиться подробнее"
    about_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🌐 Ознакомиться подробнее", url=f"{SITE_URL}/php/about.php")],
        [InlineKeyboardButton(text="↩️ Вернуться в главное меню", callback_data="back_to_main")]
    ])
    
    msg = await message.answer(about_text, reply_markup=about_kb, parse_mode=ParseMode.HTML)
    add_message_to_history(user_id, msg.message_id)

# Обработчик inline кнопки "О нас"
@dp.callback_query(F.data == "inline_about")
async def inline_about_callback(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    
    # Проверяем подписку
    is_subscribed = await check_subscription(user_id)
    if not is_subscribed:
        await callback.answer("❌ Для использования этой функции необходимо подписаться на канал.")
        return
    
    about_text = (
        "🤖 <b>DotaFinder Bot</b>\n\n"
        "Добро пожаловать в официального Telegram бота DotaFinder!\n\n"
        "Наш бот предоставляет удобный доступ к анализу матчей Dota 2 прямо в Telegram. "
        "Вы можете быстро находить информацию о любом матче по его ID, просматривать статистику игроков "
        "и многое другое.\n\n"
        "Основные функции:\n"
        "• 🔍 Поиск матчей по ID\n"
        "• 📊 Детальная статистика матчей\n"
        "• 👥 Информация об игроках\n"
        "• 🏆 Результаты и длительность матчей\n\n"
        "Бот использует данные из OpenDota API для предоставления актуальной информации."
    )
    
    about_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🌐 Ознакомиться подробнее", url=f"{SITE_URL}/php/about.php")],
        [InlineKeyboardButton(text="↩️ Вернуться в главное меню", callback_data="back_to_main")]
    ])
    
    await callback.message.edit_text(about_text, reply_markup=about_kb, parse_mode=ParseMode.HTML)

# Обработчик кнопки "Профиль"
@dp.message(F.text == "👤 Профиль")
async def user_profile(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    username = message.from_user.username
    
    # Очищаем состояние FSM
    await state.clear()
    
    # Проверяем подписку
    is_subscribed = await check_subscription(user_id)
    if not is_subscribed:
        await message.answer("❌ Для использования этой функции необходимо подписаться на канал.")
        return
    
    # Получаем информацию о профиле с сайта
    profile_data = await site_api.get_user_profile(user_id)
    
    if profile_data and profile_data.get('steam_id'):
        # Получаем историю поиска
        match_history = await site_api.get_match_history(user_id)
        if match_history:
            profile_data['match_history'] = match_history
        
        # Пользователь привязан к Steam
        profile_text = format_linked_profile(profile_data, username)
        profile_kb = get_linked_profile_keyboard(profile_data.get('steam_id', ''), match_history)
    else:
        # Пользователь не привязан
        profile_text = format_unlinked_profile(username)
        profile_kb = get_unlinked_profile_keyboard()
    
    msg = await message.answer(profile_text, reply_markup=profile_kb, parse_mode=ParseMode.HTML)
    add_message_to_history(user_id, msg.message_id)

# Обработчик inline кнопки "Профиль"
@dp.callback_query(F.data == "inline_profile")
async def inline_profile_callback(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    username = callback.from_user.username
    
    # Проверяем подписку
    is_subscribed = await check_subscription(user_id)
    if not is_subscribed:
        await callback.answer("❌ Для использования этой функции необходимо подписаться на канал.")
        return
    
    # Получаем информацию о профиле с сайта
    profile_data = await site_api.get_user_profile(user_id)
    
    if profile_data and profile_data.get('steam_id'):
        # Получаем историю поиска
        match_history = await site_api.get_match_history(user_id)
        if match_history:
            profile_data['match_history'] = match_history
        
        # Пользователь привязан к Steam
        profile_text = format_linked_profile(profile_data, username)
        profile_kb = get_linked_profile_keyboard(profile_data.get('steam_id', ''), match_history)
    else:
        # Пользователь не привязан
        profile_text = format_unlinked_profile(username)
        profile_kb = get_unlinked_profile_keyboard()
    
    await callback.message.edit_text(profile_text, reply_markup=profile_kb, parse_mode=ParseMode.HTML)

def format_linked_profile(profile_data, telegram_username):
    steam_id = profile_data.get('steam_id', '')
    steam_username = profile_data.get('username', '')
    match_history = profile_data.get('match_history', [])
    
    text = f"👤 <b>Профиль</b>\n"
    
    text += f"<b>Steam аккаунт:</b>\n"
    text += f"├ Имя: {escape_html(steam_username)}\n"
    text += f"├ Steam ID: <code>{steam_id}</code>\n"
    text += f"└ Профиль: https://steamcommunity.com/profiles/{steam_id}\n\n"
    
    text += f"<b>Telegram аккаунт:</b>\n"
    text += f"└ Username: @{telegram_username}\n\n"
    
    text += f"✅ <b>Аккаунты успешно привязаны!</b>\n"
    text += "История поиска матчей синхронизируется автоматически.\n\n"
    
    # Добавляем историю поиска
    if match_history:
        text += "🔍 <b>История поиска</b>\n"
        
        for i, match in enumerate(match_history[:10], 1):  # Последние 10 записей
            match_id = match.get('match_id', '')
            searched_at = match.get('searched_at', '')
            
            # Форматируем время
            time_text = format_search_time(searched_at)
            
            text += f"<b>ID матча:</b> <code>{match_id}</code>\n"
            text += f"<i>{time_text}</i>\n"
            text += "─" * 20 + "\n"
    else:
        text += "📝 <b>История поиска пуста</b>\n"
        text += "Начните искать матчи, чтобы они появились здесь!"
    
    return text

def format_search_time(timestamp):
    """Форматирует время поиска в удобный формат"""
    if not timestamp:
        return "Время неизвестно"
    
    try:
        # Если timestamp в формате строки из MySQL
        if isinstance(timestamp, str):
            try:
                # Пробуем разные форматы даты
                try:
                    dt = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
                except ValueError:
                    try:
                        dt = datetime.strptime(timestamp, '%Y-%m-%d %H:%M:%S')
                    except ValueError:
                        dt = datetime.strptime(timestamp, '%Y-%m-%d %H:%M:%S.%f')
            except ValueError:
                return str(timestamp)
        elif isinstance(timestamp, (int, float)) and timestamp > 0:
            dt = datetime.fromtimestamp(timestamp)
        else:
            return str(timestamp)
        
        now = datetime.now()
        # Исправление: учитываем разницу в днях правильно
        if dt.date() == now.date():
            return "сегодня"
        elif dt.date() == now.date() - timedelta(days=1):
            return "вчера"
        else:
            diff = now.date() - dt.date()
            days = diff.days
            if days < 7:
                return f"{days} дн. назад"
            else:
                return dt.strftime("%d.%m.%Y")
            
    except (ValueError, TypeError) as e:
        logger.error(f"Error formatting time {timestamp}: {e}")
        return str(timestamp)

def format_unlinked_profile(telegram_username):
    text = f"👤 <b>Профиль</b>\n"
    
    text += f"<b>Telegram аккаунт:</b>\n"
    text += f"└ Username: @{telegram_username}\n\n"
    
    text += "❌ <b>Аккаунт не привязан к Steam</b>\n\n"
    text += "Для доступа к полному функционалу:\n"
    text += "1. Авторизуйтесь на сайте через Steam\n"
    text += "2. Перейдите в настройки профиля\n"
    text += "3. Нажмите кнопку 'Привязать Telegram'\n"
    text += "4. Введите код привязки в этом боте\n\n"
    text += "После привязки вы получите доступ к истории матчей и персонализированным рекомендациям."
    
    return text

def get_linked_profile_keyboard(steam_id, match_history):
    keyboard = InlineKeyboardBuilder()
    
    # Основные кнопки
    keyboard.row(InlineKeyboardButton(text="🌐 Перейти на сайт", url=f"{SITE_URL}/php/profile.php"))
    keyboard.row(InlineKeyboardButton(text="🔓 Отвязать аккаунт", callback_data="unbind_account"))
    keyboard.row(InlineKeyboardButton(text="🎮 Steam профиль", url=f"https://steamcommunity.com/profiles/{steam_id}"))
    
    # Кнопки для истории поиска (если есть)
    if match_history:
        keyboard.row(InlineKeyboardButton(text="🔍 Поиск из истории", callback_data="show_history"))
    
    keyboard.row(InlineKeyboardButton(text="↩️ Главное меню", callback_data="back_to_main"))
    
    return keyboard.as_markup()

def get_unlinked_profile_keyboard():
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🌐 Авторизоваться на сайте", url=f"{SITE_URL}/php/login.php")],
        [InlineKeyboardButton(text="🔑 Ввести код привязки", callback_data="enter_binding_code")],
        [InlineKeyboardButton(text="↩️ Вернуться в главное меню", callback_data="back_to_main")]
    ])
    return keyboard

# Обработчик кнопки "Показать историю"
@dp.callback_query(F.data == "show_history")
async def show_history_callback(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    
    # Получаем историю поиска
    match_history = await site_api.get_match_history(user_id)
    
    if not match_history:
        await callback.answer("❌ История поиска пуста", show_alert=True)
        return
    
    # Создаем клавиатуру с историей поиска
    history_kb = InlineKeyboardBuilder()
    
    for match in match_history[:15]:  # Ограничиваем 15 записями
        match_id = match.get('match_id', '')
        searched_at = match.get('searched_at', '')
        time_text = format_search_time(searched_at)
        
        history_kb.row(
            InlineKeyboardButton(
                text=f"#{match_id} ({time_text})", 
                callback_data=f"search_history_{match_id}"
            )
        )
    
    history_kb.row(InlineKeyboardButton(text="↩️ Назад к профилю", callback_data="back_to_profile"))
    
    await callback.message.edit_text(
        "🔍 <b>История поиска</b>\n\n"
        "Выберите матч для просмотра:",
        reply_markup=history_kb.as_markup(),
        parse_mode=ParseMode.HTML
    )

# Обработчик поиска из истории
@dp.callback_query(F.data.startswith("search_history_"))
async def search_from_history(callback: types.CallbackQuery):
    match_id = callback.data.replace("search_history_", "")
    
    # Показываем уведомление о начале поиска
    search_msg = await callback.message.edit_text("🔍 Ищем информацию о матче...")
    
    # Получаем информацию о матче
    match_data = await opendota_api.get_match_info(match_id)
    
    if not match_data:
        await search_msg.edit_text(
            "❌ Не удалось найти матч с таким ID.\n"
            "Возможно, матч устарел или был удален.",
            reply_markup=get_back_to_profile_keyboard()
        )
        return
    
    # Сохраняем историю поиска на сайте (обновляем время)
    await site_api.save_match_history(callback.from_user.id, match_id)
    
    # Форматируем информацию о матче
    match_info = format_match_info(match_data)
    
    # Отправляем информацию о матче
    try:
        await search_msg.edit_text(
            match_info, 
            parse_mode=ParseMode.HTML, 
            reply_markup=get_back_to_profile_keyboard()
        )
    except Exception as e:
        logger.error(f"Error sending match info: {e}")
        plain_text = match_info.replace('<b>', '').replace('</b>', '').replace('<i>', '').replace('</i>', '')
        await search_msg.edit_text(
            plain_text, 
            parse_mode=None, 
            reply_markup=get_back_to_profile_keyboard()
        )

# Клавиатура для возврата к профилю
def get_back_to_profile_keyboard():
    keyboard = InlineKeyboardBuilder()
    keyboard.add(InlineKeyboardButton(text="↩️ Вернуться к профилю", callback_data="back_to_profile"))
    return keyboard.as_markup()

# Обработчик возврата к профилю
@dp.callback_query(F.data == "back_to_profile")
async def back_to_profile_callback(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    username = callback.from_user.username
    
    # Получаем информацию о профиле с сайта
    profile_data = await site_api.get_user_profile(user_id)
    
    if profile_data and profile_data.get('steam_id'):
        # Получаем историю поиска
        match_history = await site_api.get_match_history(user_id)
        if match_history:
            profile_data['match_history'] = match_history
        
        # Пользователь привязан к Steam
        profile_text = format_linked_profile(profile_data, username)
        profile_kb = get_linked_profile_keyboard(profile_data.get('steam_id', ''), match_history)
        
        await callback.message.edit_text(profile_text, reply_markup=profile_kb, parse_mode=ParseMode.HTML)
    else:
        # Пользователь не привязан
        profile_text = format_unlinked_profile(username)
        profile_kb = get_unlinked_profile_keyboard()
        await callback.message.edit_text(profile_text, reply_markup=profile_kb, parseMode=ParseMode.HTML)

# Обработчик ввода кода привязки
@dp.callback_query(F.data == "enter_binding_code")
async def enter_binding_code(callback: types.CallbackQuery, state: FSMContext):
    await callback.message.edit_text(
        "🔑 <b>Ввод кода привязки</b>\n\n"
        "Пожалуйста, введите код привязки, который вы получили на сайте:",
        parse_mode=ParseMode.HTML
    )
    await state.set_state(UserStates.waiting_for_binding_code)

# Обработчик кода привязки
@dp.message(UserStates.waiting_for_binding_code)
async def process_binding_code(message: types.Message, state: FSMContext):
    binding_code = message.text.strip()
    user_id = message.from_user.id
    username = message.from_user.username
    
    if not binding_code:
        await message.answer("❌ Пожалуйста, введите корректный код привязки.")
        return
    
    # Пытаемся привязать аккаунт
    success, result_message = await site_api.bind_telegram(
        steam_id="",  # Будет определено на стороне сайта по коду
        telegram_id=user_id,
        telegram_username=username,
        binding_code=binding_code
    )
    
    if success:
        # Удаляем сообщение с вводом кода и отправляем главное меню
        await message.delete()
        await send_main_menu_with_image(user_id)
        
        # Отправляем сообщение об успехе
        await message.answer(
            f"✅ {result_message}\n\n"
            "Аккаунт успешно привязан! Теперь ваша история поиска будет синхронизироваться между сайтом и ботом."
        )
    else:
        await message.answer(
            f"❌ {result_message}\n\n"
            "Пожалуйста, проверьте правильность кода и попробуйте снова."
        )
    
    await state.clear()

# Обработчик отвязки аккаунта
@dp.callback_query(F.data == "unbind_account")
async def unbind_account(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    
    success, result_message = await site_api.unbind_telegram(user_id)
    
    if success:
        # Удаляем текущее сообщение и отправляем главное меню
        await callback.message.delete()
        await send_main_menu_with_image(user_id)
        
        # Отправляем отдельное сообщение об успехе
        await callback.message.answer(
            f"✅ {result_message}\n\n"
            "Аккаунт успешно отвязан. История поиска больше не будет синхронизироваться."
        )
    else:
        await callback.answer(f"❌ {result_message}", show_alert=True)

# Обработчик кнопки "Поддержка"
@dp.message(F.text == "🆘 Поддержка")
async def support(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    
    # Очищаем состояние FSM
    await state.clear()
    
    # Проверяем подписку
    is_subscribed = await check_subscription(user_id)
    if not is_subscribed:
        await message.answer("❌ Для использования этой функции необходимо подписаться на канал.")
        return
    
    support_text = (
        "🆘 <b>Поддержка</b>\n\n"
        "Если у вас возникли вопросы, проблемы с работой бота или предложения по улучшению, "
        "обращайтесь в нашу службу поддержки.\n\n"
        "Наша команда ответит вам в кратчайшие сроки и поможет решить любые вопросы, "
        "связанные с работой DotaFinder."
    )
    
    # Создаем клавиатуру с кнопкой перехода в бот поддержки
    support_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💬 Написать в поддержку", url=SUPPORT_BOT_URL)],
        [InlineKeyboardButton(text="↩️ Вернуться в главное меню", callback_data="back_to_main")]
    ])
    
    msg = await message.answer(support_text, reply_markup=support_kb, parse_mode=ParseMode.HTML)
    add_message_to_history(user_id, msg.message_id)

# Обработчик inline кнопки "Поддержка"
@dp.callback_query(F.data == "inline_support")
async def inline_support_callback(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    
    # Проверяем подписку
    is_subscribed = await check_subscription(user_id)
    if not is_subscribed:
        await callback.answer("❌ Для использования этой функции необходимо подписаться на канал.")
        return
    
    support_text = (
        "🆘 <b>Поддержка</b>\n\n"
        "Если у вас возникли вопросы, проблемы с работой бота или предложения по улучшению, "
        "обращайтесь в нашу службу поддержки.\n\n"
        "Наша команда ответит вам в кратчайшие сроки и поможет решить любые вопросы, "
        "связанные с работой DotaFinder."
    )
    
    support_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💬 Написать в поддержку", url=SUPPORT_BOT_URL)],
        [InlineKeyboardButton(text="↩️ Вернуться в главное меню", callback_data="back_to_main")]
    ])
    
    await callback.message.edit_text(support_text, reply_markup=support_kb, parse_mode=ParseMode.HTML)

# Обработчик кнопки "Вернуться в главное меню"
@dp.callback_query(F.data == "back_to_main")
async def back_to_main_callback(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    
    # Очищаем состояние FSM
    await state.clear()
    
    # Отправляем новое главное меню и удаляем старое сообщение
    await send_main_menu_with_image(user_id)

# Обработчик всех сообщений для проверки подписки
@dp.message()
async def check_subscription_middleware(message: types.Message, state: FSMContext):
    # Пропускаем команду /start
    if message.text and message.text.startswith('/'):
        return
    
    # Очищаем состояние FSM при любом сообщении, не связанном с текущим состоянием
    current_state = await state.get_state()
    if current_state and not current_state == UserStates.waiting_for_match_id and not current_state == UserStates.waiting_for_binding_code:
        await state.clear()
    
    user_id = message.from_user.id
    
    # Проверяем подписку
    is_subscribed = await check_subscription(user_id)
    
    if not is_subscribed:
        # Показываем сообщение с просьбой подписаться
        subscribe_kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Подписаться на канал", url=CHANNEL_URL)],
            [InlineKeyboardButton(text="✅ Я подписался", callback_data="check_subscription")]
        ])
        
        warning_text = (
            "❌ <b>Доступ ограничен</b>\n\n"
            "Для использования функций бота необходимо подписаться на наш канал.\n\n"
            "После подписки нажмите кнопку 'Я подписался' для проверки."
        )
        
        msg = await message.answer(warning_text, reply_markup=subscribe_kb, parse_mode=ParseMode.HTML)
        add_message_to_history(user_id, msg.message_id)

# Функция инициализации
async def on_startup():
    await opendota_api.init()
    await site_api.init()
    logger.info("Bot started")

# Функция завершения работы
async def on_shutdown():
    await opendota_api.close()
    await site_api.close()
    logger.info("Bot stopped")

# Запуск бота
async def main():
    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)
    
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())