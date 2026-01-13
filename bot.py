import asyncio
import aiohttp
import logging
import html
import json
import os
import hashlib
import secrets
import urllib.parse
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton, WebAppInfo
from aiogram.utils.keyboard import ReplyKeyboardBuilder, InlineKeyboardBuilder
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from datetime import datetime, timedelta
from config import config
from database import get_database

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BOT_TOKEN = config['main_bot']['token']
CHANNEL_ID = config['main_bot']['channel_id']
CHANNEL_URL = config['main_bot']['channel_url']
SUPPORT_BOT_URL = config['main_bot'].get('support_bot_url', 'https://t.me/support_bot')

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

user_message_history = {}
steam_auth_sessions = {} 

db = get_database()

PROFILES_FILE = "user_profiles.json"

def load_profiles():
    """Загружает профили пользователей (для совместимости)"""
    logger.info("Using database.py for profile management")

def save_profiles():
    """Сохраняет профили пользователей (для совместимости)"""
    pass

def get_user_profiles():
    """Возвращает все профили пользователей"""
    return db.get_all_profiles()

user_profiles = get_user_profiles()

class UserStates(StatesGroup):
    waiting_for_match_id = State()

class OpenDotaAPI:
    BASE_URL = "https://api.opendota.com/api"
    
    def __init__(self):
        self.session = None
        self.heroes = {}
    
    async def init(self):
        timeout = aiohttp.ClientTimeout(total=30)
        self.session = aiohttp.ClientSession(timeout=timeout)
        await self.load_heroes()
        logger.info("OpenDota API initialized successfully")
    
    async def close(self):
        if self.session:
            await self.session.close()
    
    async def load_heroes(self):
        try:
            async with self.session.get(f"{self.BASE_URL}/heroes") as response:
                if response.status == 200:
                    heroes_data = await response.json()
                    self.heroes = {hero['id']: hero for hero in heroes_data}
                    logger.info(f"Loaded {len(self.heroes)} heroes from OpenDota API")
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
    
    async def get_player_info(self, account_id):
        try:
            async with self.session.get(f"{self.BASE_URL}/players/{account_id}") as response:
                if response.status == 200:
                    return await response.json()
                else:
                    return None
        except Exception as e:
            logger.error(f"Error fetching player {account_id}: {e}")
            return None
    
    async def get_player_matches(self, account_id, limit=5):
        try:
            async with self.session.get(f"{self.BASE_URL}/players/{account_id}/matches?limit={limit}") as response:
                if response.status == 200:
                    return await response.json()
                else:
                    return None
        except Exception as e:
            logger.error(f"Error fetching matches for player {account_id}: {e}")
            return None
    
    async def get_player_heroes(self, account_id, limit=5):
        """Получает статистику по героям игрока"""
        try:
            async with self.session.get(f"{self.BASE_URL}/players/{account_id}/heroes") as response:
                if response.status == 200:
                    heroes_data = await response.json()
                    return sorted(heroes_data, key=lambda x: x.get('games', 0), reverse=True)[:limit]
                else:
                    return None
        except Exception as e:
            logger.error(f"Error fetching heroes for player {account_id}: {e}")
            return None
    
    async def get_player_wl(self, account_id):
        """Получает статистику побед/поражений игрока"""
        try:
            async with self.session.get(f"{self.BASE_URL}/players/{account_id}/wl") as response:
                if response.status == 200:
                    return await response.json()
                else:
                    return None
        except Exception as e:
            logger.error(f"Error fetching win/loss for player {account_id}: {e}")
            return None
    
    async def get_player_recent_matches(self, account_id, days=30):
        """Получает недавние матчи игрока за указанный период"""
        try:
            async with self.session.get(f"{self.BASE_URL}/players/{account_id}/matches?limit=100") as response:
                if response.status == 200:
                    matches = await response.json()
                    
                    from datetime import datetime, timedelta
                    cutoff_date = datetime.now() - timedelta(days=days)
                    cutoff_timestamp = int(cutoff_date.timestamp())
                    
                    recent_matches = [
                        match for match in matches 
                        if match.get('start_time', 0) >= cutoff_timestamp
                    ]
                    
                    return recent_matches
                else:
                    return None
        except Exception as e:
            logger.error(f"Error fetching recent matches for player {account_id}: {e}")
            return None
    
    def steam_id_to_account_id(self, steam_id):
        try:
            if steam_id.startswith('STEAM_'):
                parts = steam_id.split(':')
                if len(parts) == 3:
                    return int(parts[2]) * 2 + int(parts[1])
            elif len(steam_id) == 17 and steam_id.isdigit():
                return int(steam_id) - 76561197960265728
            elif steam_id.isdigit():
                return int(steam_id)
        except:
            pass
        return None
    
    def get_hero_name(self, hero_id):
        hero = self.heroes.get(hero_id)
        return hero['localized_name'] if hero else "Неизвестно"
    
    def get_game_mode_name(self, game_mode):
        game_modes = {
            0: "Неизвестно",
            1: "All Pick",
            2: "Captain's Mode", 
            3: "Random Draft",
            4: "Single Draft",
            5: "All Random",
            6: "Intro",
            7: "Diretide",
            8: "Reverse Captain's Mode",
            9: "Greeviling",
            10: "Tutorial",
            11: "Mid Only",
            12: "Least Played",
            13: "Limited Heroes",
            14: "Compendium Matchmaking",
            15: "Custom",
            16: "Captain's Draft",
            17: "Balanced Draft",
            18: "Ability Draft",
            19: "Event",
            20: "All Random Deathmatch",
            21: "1v1 Mid",
            22: "All Pick",
            23: "Turbo"
        }
        return game_modes.get(game_mode, f"Режим {game_mode}")
    
    def get_lobby_type_name(self, lobby_type):
        lobby_types = {
            0: "Обычная игра",
            1: "Практика",
            2: "Турнир",
            3: "Обучение",
            4: "Кооператив с ботами",
            5: "Командный рейтинг",
            6: "Соло рейтинг",
            7: "Рейтинговая игра",
            8: "1v1 Mid",
            9: "Battle Cup"
        }
        return lobby_types.get(lobby_type, f"Лобби {lobby_type}")

class SteamAuth:
    STEAM_OPENID_URL = 'https://steamcommunity.com/openid/login'
    
    @staticmethod
    def generate_auth_url(return_url, realm_url):
        """Генерирует URL для Steam OpenID авторизации"""
        params = {
            'openid.ns': 'http://specs.openid.net/auth/2.0',
            'openid.mode': 'checkid_setup',
            'openid.return_to': return_url,
            'openid.realm': realm_url,
            'openid.identity': 'http://specs.openid.net/auth/2.0/identifier_select',
            'openid.claimed_id': 'http://specs.openid.net/auth/2.0/identifier_select'
        }
        return f"{SteamAuth.STEAM_OPENID_URL}?{urllib.parse.urlencode(params)}"
    
    @staticmethod
    def extract_steam_id(identity_url):
        """Извлекает Steam ID из OpenID identity URL"""
        try:
            return identity_url.split('/')[-1]
        except:
            return None

opendota_api = OpenDotaAPI()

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

async def send_main_menu(chat_id):
    await cleanup_user_messages(chat_id)
    
    is_subscribed = await check_subscription(chat_id)
    
    if not is_subscribed:
        subscribe_kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Подписаться на канал", url=CHANNEL_URL)],
            [InlineKeyboardButton(text="✅ Я подписался", callback_data="check_subscription")]
        ])
        
        welcome_text = (
            "👋 Добро пожаловать в DotaFinder Bot!\n\n"
            "Для использования бота необходимо подписаться на наш канал.\n\n"
            "После подписки нажмите кнопку ниже для проверки."
        )
        
        message = await bot.send_message(chat_id, welcome_text, reply_markup=subscribe_kb)
        add_message_to_history(chat_id, message.message_id)
        return message
    
    main_kb = get_main_keyboard()
    
    welcome_text = (
        "🏠 <b>Главное меню DotaFinder</b>\n\n"
        "Выберите действие:"
    )
    message = await bot.send_message(chat_id, welcome_text, reply_markup=main_kb, parse_mode=ParseMode.HTML)
    add_message_to_history(chat_id, message.message_id)
    return message

def get_main_keyboard():
    builder = ReplyKeyboardBuilder()
    builder.add(KeyboardButton(text="🔍 Поиск"))
    builder.add(KeyboardButton(text="👤 Профиль"))
    builder.add(KeyboardButton(text="ℹ️ О нас"))
    builder.add(KeyboardButton(text="🆘 Поддержка"))
    builder.adjust(2, 2)
    
    return builder.as_markup(resize_keyboard=True)

def get_back_to_main_keyboard():
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(text="↩️ Вернуться в главное меню", callback_data="back_to_main"))
    return builder.as_markup()

def escape_html(text):
    if text is None:
        return ""
    return html.escape(str(text))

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

def get_rank_name(rank_tier):
    """Возвращает название ранга"""
    if not rank_tier or rank_tier == 0:
        return "Без ранга"
    
    medal_level = rank_tier // 10
    star_level = rank_tier % 10
    
    ranks = {
        1: "Рекрут",
        2: "Страж", 
        3: "Рыцарь",
        4: "Герой",
        5: "Легенда",
        6: "Властелин",
        7: "Божество",
        8: "Титан"
    }
    
    rank_name = ranks.get(medal_level, "Неизвестно")
    
    if star_level > 0:
        return f"{rank_name} {star_level}"
    else:
        return rank_name

async def cleanup_expired_sessions():
    """Очищает устаревшие сессии Steam авторизации"""
    current_time = datetime.now()
    expired_tokens = []
    
    for token, session_data in steam_auth_sessions.items():
        if current_time > session_data['expires_at']:
            expired_tokens.append(token)
    
    for token in expired_tokens:
        del steam_auth_sessions[token]
    
    if expired_tokens:
        logger.info(f"Cleaned up {len(expired_tokens)} expired Steam auth sessions")

@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    await state.clear()
    await cleanup_user_messages(user_id)
    await send_main_menu(user_id)

@dp.callback_query(F.data == "check_subscription")
async def check_subscription_callback(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    is_subscribed = await check_subscription(user_id)
    
    if is_subscribed:
        await callback.message.delete()
        await send_main_menu(user_id)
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
    
    user_id_str = str(message.from_user.id)
    profile = db.get_user_profile(user_id_str)
    
    if profile:
        search_history = profile.get('search_history', [])
        
        if match_id not in [h.get('match_id') for h in search_history]:
            search_history.append({
                'match_id': match_id,
                'searched_at': datetime.now().isoformat()
            })
            if len(search_history) > 20:
                search_history = search_history[-20:]
            
            profile['search_history'] = search_history
            db.save_user_profile(user_id_str, profile)
    
    match_info = format_match_info(match_data)
    
    try:
        await search_msg.edit_text(match_info, parse_mode=ParseMode.HTML, reply_markup=get_back_to_main_keyboard())
    except Exception as e:
        logger.error(f"Error sending match info: {e}")
        plain_text = match_info.replace('<b>', '').replace('</b>', '').replace('<i>', '').replace('</i>', '')
        await search_msg.edit_text(plain_text, parse_mode=None, reply_markup=get_back_to_main_keyboard())
    
    await state.clear()

@dp.message(F.text == "👤 Профиль")
async def user_profile(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    await state.clear()
    
    is_subscribed = await check_subscription(user_id)
    if not is_subscribed:
        await message.answer("❌ Для использования этой функции необходимо подписаться на канал.")
        return
    
    user_id_str = str(user_id)
    profile = db.get_user_profile(user_id_str)
    
    if profile and profile.get('account_id'):
        profile_text, profile_kb = await format_linked_profile(user_id_str)
    else:
        profile_text = format_unlinked_profile(message.from_user.first_name)
        profile_kb = get_unlinked_profile_keyboard()
    
    msg = await message.answer(profile_text, reply_markup=profile_kb, parse_mode=ParseMode.HTML)
    add_message_to_history(user_id, msg.message_id)

@dp.callback_query(F.data == "link_steam")
async def link_steam_callback(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    
    session_token = secrets.token_urlsafe(32)
    steam_auth_sessions[session_token] = {
        'user_id': user_id,
        'created_at': datetime.now(),
        'expires_at': datetime.now() + timedelta(minutes=10)
    }
    
    return_url = f"http://localhost:8080/auth/steam/return?token={session_token}"
    realm_url = "http://localhost:8080"
    
    steam_auth_url = SteamAuth.generate_auth_url(return_url, realm_url)
    
    auth_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔗 Авторизоваться через Steam", url=steam_auth_url)],
        [InlineKeyboardButton(text="↩️ Назад", callback_data="back_to_profile")]
    ])
    
    await callback.message.edit_text(
        "🔗 <b>Привязка Steam аккаунта</b>\n\n"
        "Нажмите кнопку ниже для безопасной авторизации через Steam.\n\n"
        "🔒 <i>Только вы сможете привязать свой Steam аккаунт - никто другой не получит к нему доступ.</i>\n\n"
        "⚠️ <i>Убедитесь, что локальный сервер запущен (автоматически при запуске бота).</i>",
        parse_mode=ParseMode.HTML,
        reply_markup=auth_kb
    )

@dp.callback_query(F.data == "unlink_steam")
async def unlink_steam_callback(callback: types.CallbackQuery):
    user_id_str = str(callback.from_user.id)
    
    if db.delete_user_profile(user_id_str):
        await callback.message.edit_text(
            "✅ Steam аккаунт успешно отвязан!",
            reply_markup=get_back_to_main_keyboard()
        )
    else:
        await callback.answer("❌ Аккаунт не был привязан", show_alert=True)

@dp.callback_query(F.data == "view_stats")
async def view_stats_callback(callback: types.CallbackQuery):
    user_id_str = str(callback.from_user.id)
    logger.info(f"User {user_id_str} requested stats")
    
    profile = db.get_user_profile(user_id_str)
    
    if not profile or not profile.get('account_id'):
        await callback.answer("❌ Сначала привяжите Steam аккаунт", show_alert=True)
        return
    
    account_id = profile['account_id']
    logger.info(f"Loading stats for account_id: {account_id}")
    
    await callback.message.edit_text("🔍 Загружаем статистику...")
    
    try:
        logger.info(f"Fetching player info for {account_id}")
        player_info = await opendota_api.get_player_info(account_id)
        
        if not player_info:
            logger.warning(f"No player info returned for {account_id}")
            await callback.message.edit_text(
                "❌ Не удалось загрузить статистику. Попробуйте позже.",
                reply_markup=get_back_to_profile_keyboard()
            )
            return
        
        logger.info(f"Player info loaded successfully for {account_id}")
        
        try:
            logger.info("Fetching W/L stats...")
            wl_stats = await opendota_api.get_player_wl(account_id)
            if wl_stats:
                player_info['wl_stats'] = wl_stats
                logger.info(f"W/L stats loaded: {wl_stats}")
            
            logger.info("Fetching top heroes...")
            favorite_heroes = await opendota_api.get_player_heroes(account_id, 3)
            if favorite_heroes:
                player_info['favorite_heroes'] = favorite_heroes
                logger.info(f"Top heroes loaded: {len(favorite_heroes)}")
                
        except Exception as e:
            logger.error(f"Error fetching additional stats: {e}")
        
        logger.info("Formatting player stats...")
        stats_text = format_player_stats_opendota(player_info)
        logger.info("Stats formatted successfully")
        
        await callback.message.edit_text(
            stats_text,
            parse_mode=ParseMode.HTML,
            reply_markup=get_back_to_profile_keyboard()
        )
        logger.info(f"Stats sent successfully for user {user_id_str}")
        
    except Exception as e:
        logger.error(f"Error in view_stats_callback: {e}")
        await callback.message.edit_text(
            "❌ Произошла ошибка при загрузке статистики. Попробуйте позже.",
            reply_markup=get_back_to_profile_keyboard()
        )

@dp.callback_query(F.data == "recent_matches")
async def recent_matches_callback(callback: types.CallbackQuery):
    user_id_str = str(callback.from_user.id)
    profile = db.get_user_profile(user_id_str)
    
    if not profile or not profile.get('account_id'):
        await callback.answer("❌ Сначала привяжите Steam аккаунт", show_alert=True)
        return
    
    account_id = profile['account_id']
    
    await callback.message.edit_text("🔍 Загружаем последние матчи...")
    
    matches = await opendota_api.get_player_matches(account_id, 5)
    
    if not matches:
        await callback.message.edit_text(
            "❌ Не удалось загрузить матчи. Попробуйте позже.",
            reply_markup=get_back_to_profile_keyboard()
        )
        return
    
    matches_text = format_recent_matches(matches)
    
    matches_kb = InlineKeyboardBuilder()
    for i, match in enumerate(matches[:5]):
        match_id = match.get('match_id')
        if match_id:
            matches_kb.row(
                InlineKeyboardButton(
                    text=f"📊 Матч {match_id}",
                    callback_data=f"view_match_{match_id}"
                )
            )
    
    matches_kb.row(InlineKeyboardButton(text="↩️ Назад к профилю", callback_data="back_to_profile"))
    
    await callback.message.edit_text(
        matches_text,
        parse_mode=ParseMode.HTML,
        reply_markup=matches_kb.as_markup()
    )

@dp.callback_query(F.data.startswith("view_match_"))
async def view_match_callback(callback: types.CallbackQuery):
    match_id = callback.data.replace("view_match_", "")
    
    await callback.message.edit_text("🔍 Загружаем информацию о матче...")
    
    match_data = await opendota_api.get_match_info(match_id)
    
    if not match_data:
        await callback.message.edit_text(
            "❌ Не удалось загрузить информацию о матче",
            reply_markup=get_back_to_profile_keyboard()
        )
        return
    
    user_id_str = str(callback.from_user.id)
    profile = db.get_user_profile(user_id_str)
    
    if profile:
        search_history = profile.get('search_history', [])
        
        if match_id not in [h.get('match_id') for h in search_history]:
            search_history.append({
                'match_id': match_id,
                'searched_at': datetime.now().isoformat()
            })
            if len(search_history) > 20:
                search_history = search_history[-20:]
            
            profile['search_history'] = search_history
            db.save_user_profile(user_id_str, profile)
    
    match_info = format_match_info(match_data)
    
    try:
        await callback.message.edit_text(
            match_info,
            parse_mode=ParseMode.HTML,
            reply_markup=get_back_to_profile_keyboard()
        )
    except Exception as e:
        logger.error(f"Error sending match info: {e}")
        plain_text = match_info.replace('<b>', '').replace('</b>', '').replace('<i>', '').replace('</i>', '')
        await callback.message.edit_text(
            plain_text,
            parse_mode=None,
            reply_markup=get_back_to_profile_keyboard()
        )

@dp.callback_query(F.data == "search_history")
async def search_history_callback(callback: types.CallbackQuery):
    user_id_str = str(callback.from_user.id)
    profile = db.get_user_profile(user_id_str)
    
    if not profile or not profile.get('search_history'):
        await callback.answer("❌ История поиска пуста", show_alert=True)
        return
    
    history = profile['search_history']
    
    history_kb = InlineKeyboardBuilder()
    
    for match in history[-10:]:
        match_id = match.get('match_id')
        searched_at = match.get('searched_at', '')
        
        try:
            dt = datetime.fromisoformat(searched_at.replace('Z', '+00:00'))
            time_text = dt.strftime("%d.%m %H:%M")
        except:
            time_text = "недавно"
        
        history_kb.row(
            InlineKeyboardButton(
                text=f"#{match_id} ({time_text})",
                callback_data=f"view_match_{match_id}"
            )
        )
    
    history_kb.row(InlineKeyboardButton(text="↩️ Назад к профилю", callback_data="back_to_profile"))
    
    await callback.message.edit_text(
        "🔍 <b>История поиска</b>\n\n"
        "Выберите матч для просмотра:",
        reply_markup=history_kb.as_markup(),
        parse_mode=ParseMode.HTML
    )

@dp.callback_query(F.data == "back_to_profile")
async def back_to_profile_callback(callback: types.CallbackQuery):
    user_id_str = str(callback.from_user.id)
    profile = db.get_user_profile(user_id_str)
    
    if profile and profile.get('account_id'):
        profile_text, profile_kb = await format_linked_profile(user_id_str)
    else:
        profile_text = format_unlinked_profile(callback.from_user.first_name)
        profile_kb = get_unlinked_profile_keyboard()
    
    await callback.message.edit_text(profile_text, reply_markup=profile_kb, parse_mode=ParseMode.HTML)

@dp.message(F.text == "ℹ️ О нас")
async def about_project(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    await state.clear()
    
    is_subscribed = await check_subscription(user_id)
    if not is_subscribed:
        await message.answer("❌ Для использования этой функции необходимо подписаться на канал.")
        return
    
    about_text = (
        "🤖 <b>DotaFinder Bot</b>\n\n"
        "Добро пожаловать в DotaFinder!\n\n"
        "Наш бот предоставляет удобный доступ к анализу матчей Dota 2 прямо в Telegram. "
        "Вы можете быстро находить информацию о любом матче по его ID, просматривать статистику игроков "
        "и многое другое.\n\n"
        "Основные функции:\n"
        "• 🔍 Поиск матчей по ID\n"
        "• 📊 Детальная статистика матчей\n"
        "• 👥 Информация об игроках\n"
        "• 🏆 Результаты и длительность матчей\n"
        "• 👤 Привязка Steam аккаунта\n"
        "• 🎮 История последних матчей\n\n"
        "Бот использует данные из OpenDota API для предоставления актуальной информации.\n\n"
        "💻 <b>Открытый исходный код</b>\n"
        "Проект полностью открыт и доступен для изучения и улучшения."
    )
    
    about_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📂 GitHub репозиторий", url="https://github.com/florichdev/dotafinder_bot")],
        [InlineKeyboardButton(text="↩️ Вернуться в главное меню", callback_data="back_to_main")]
    ])
    
    msg = await message.answer(about_text, reply_markup=about_kb, parse_mode=ParseMode.HTML)
    add_message_to_history(user_id, msg.message_id)

@dp.message(F.text == "🆘 Поддержка")
async def support(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    await state.clear()
    
    is_subscribed = await check_subscription(user_id)
    if not is_subscribed:
        await message.answer("❌ Для использования этой функции необходимо подписаться на канал.")
        return
    
    support_text = (
        "🆘 <b>Поддержка</b>\n\n"
        "Если у вас возникли вопросы, проблемы с работой бота или "
        "обращайтесь в поддержку."
    )
    
    support_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💬 Написать в поддержку", url=SUPPORT_BOT_URL)],
        [InlineKeyboardButton(text="↩️ Вернуться в главное меню", callback_data="back_to_main")]
    ])
    
    msg = await message.answer(support_text, reply_markup=support_kb, parse_mode=ParseMode.HTML)
    add_message_to_history(user_id, msg.message_id)

@dp.callback_query(F.data == "back_to_main")
async def back_to_main_callback(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    await state.clear()
    await send_main_menu(user_id)

@dp.message()
async def handle_all_messages(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    current_state = await state.get_state()
    
    if current_state:
        return
    
    is_subscribed = await check_subscription(user_id)
    
    if not is_subscribed:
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
    else:
        await send_main_menu(user_id)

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
    last_hits = escape_html(player.get('last_hits', 0))
    denies = escape_html(player.get('denies', 0))
    hero_damage = player.get('hero_damage', 0)
    tower_damage = player.get('tower_damage', 0)
    hero_healing = player.get('hero_healing', 0)
    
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
    player_line += f"   💰 GPM: {gold_per_min} | ⚡ XPM: {xp_per_min} | 🎯 Уровень: {level}\n"
    player_line += f"   🗡️ LH/D: {last_hits}/{denies}"
    
    if hero_damage > 0:
        hero_damage_k = hero_damage // 1000
        player_line += f" | 💥 Урон: {hero_damage_k}k"
    
    if hero_healing > 1000:
        hero_healing_k = hero_healing // 1000
        player_line += f" | 💚 Лечение: {hero_healing_k}k"
    
    player_line += "\n"
    
    return player_line

def format_match_info(match_data):
    radiant_win = match_data.get('radiant_win', False)
    duration = match_data.get('duration', 0)
    start_time = match_data.get('start_time', 0)
    radiant_score = match_data.get('radiant_score', 0)
    dire_score = match_data.get('dire_score', 0)
    game_mode = match_data.get('game_mode', 0)
    lobby_type = match_data.get('lobby_type', 0)
    avg_mmr = match_data.get('avg_mmr')
    avg_rank_tier = match_data.get('avg_rank_tier')
    
    duration_str = format_time(duration)
    match_date = datetime.fromtimestamp(start_time).strftime("%d.%m.%Y, %H:%M:%S")
    result = "🟢 Победа Radiant" if radiant_win else "🔴 Победа Dire"
    game_mode_name = opendota_api.get_game_mode_name(game_mode)
    lobby_type_name = opendota_api.get_lobby_type_name(lobby_type)
    
    match_id_escaped = escape_html(match_data.get('match_id', 'N/A'))
    match_date_escaped = escape_html(match_date)
    duration_str_escaped = escape_html(duration_str)
    result_escaped = escape_html(result)
    radiant_score_escaped = escape_html(radiant_score)
    dire_score_escaped = escape_html(dire_score)
    game_mode_escaped = escape_html(game_mode_name)
    lobby_type_escaped = escape_html(lobby_type_name)
    
    text = "🎮 <b>Информация о матче</b>\n\n"
    
    text += f"<b>📋 Основная информация:</b>\n"
    text += f"├ ID матча: <code>{match_id_escaped}</code>\n"
    text += f"├ Дата: {match_date_escaped}\n"
    text += f"├ Длительность: {duration_str_escaped}\n"
    text += f"├ Результат: {result_escaped}\n"
    text += f"├ Режим игры: {game_mode_escaped}\n"
    text += f"├ Тип лобби: {lobby_type_escaped}\n"
    text += f"├ Счет Radiant: {radiant_score_escaped}\n"
    text += f"└ Счет Dire: {dire_score_escaped}\n"
    
    if avg_mmr:
        text += f"\n<b>🏆 Рейтинговая информация:</b>\n"
        text += f"├ Средний MMR: ~{avg_mmr}\n"
        if avg_rank_tier:
            rank_emoji = get_rank_emoji(avg_rank_tier)
            text += f"└ Средний ранг: {rank_emoji}\n"
    
    first_blood_time = match_data.get('first_blood_time')
    if first_blood_time and first_blood_time > 0:
        fb_time_str = format_time(first_blood_time)
        text += f"\n<b>⚔️ Первая кровь:</b> {fb_time_str}\n"
    
    text += "\n👥 <b>Игроки</b>\n\n"
    
    radiant_players = []
    dire_players = []
    
    for player in match_data.get('players', []):
        if player.get('player_slot', 0) < 128:
            radiant_players.append(player)
        else:
            dire_players.append(player)
    
    text += f"<b>🟢 RADIANT ({'ПОБЕДА' if radiant_win else 'ПОРАЖЕНИЕ'})</b>\n"
    
    for i, player in enumerate(radiant_players, 1):
        player_info = format_player_info(player, i)
        text += f"{player_info}\n"
    
    text += f"\n<b>🔴 DIRE ({'ПОБЕДА' if not radiant_win else 'ПОРАЖЕНИЕ'})</b>\n"
    
    for i, player in enumerate(dire_players, 1):
        player_info = format_player_info(player, i + 5)
        text += f"{player_info}\n"
    
    text += "\n<b>📊 Ранги:</b>\n"
    text += "⚪️ Без ранга | 🟢 Рекрут | 🟤 Страж | 🔵 Рыцарь\n"
    text += "🟡 Герой | 🟠 Легенда | 🟣 Властелин | ⚫️ Божество | 🔴 Титан"
    
    return text

def format_unlinked_profile(first_name):
    text = f"👤 <b>Профиль</b>\n\n"
    text += f"<b>Telegram:</b>\n"
    text += f"└ Имя: {escape_html(first_name)}\n\n"
    text += "❌ <b>Steam аккаунт не привязан</b>\n\n"
    text += "Для доступа к полному функционалу:\n"
    text += "• Просмотр статистики аккаунта\n"
    text += "• История последних матчей\n"
    text += "• Сохранение истории поиска"
    
    return text

async def format_linked_profile(user_id_str):
    profile = db.get_user_profile(user_id_str)
    
    if not profile:
        return format_unlinked_profile("Пользователь"), get_unlinked_profile_keyboard()
    
    text = f"👤 <b>Профиль</b>\n\n"
    text += f"<b>Steam аккаунт:</b>\n"
    text += f"├ Игрок: {escape_html(profile.get('personaname', 'Unknown'))}\n"
    text += f"├ Account ID: {profile.get('account_id')}\n"
    
    linked_date = profile.get('linked_at', '')
    if linked_date:
        try:
            dt = datetime.fromisoformat(linked_date.replace('Z', '+00:00'))
            date_text = dt.strftime("%d.%m.%Y")
            text += f"└ Привязан: {date_text}\n\n"
        except:
            text += f"└ Привязан: недавно\n\n"
    
    text += "✅ <b>Аккаунт привязан!</b>\n"
    text += "Доступны все функции профиля."
    
    history_count = len(profile.get('search_history', []))
    if history_count > 0:
        text += f"\n\n📊 История поиска: {history_count} матчей"
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Моя статистика", callback_data="view_stats")],
        [InlineKeyboardButton(text="🎮 Последние матчи", callback_data="recent_matches")],
        [InlineKeyboardButton(text="🔍 История поиска", callback_data="search_history")],
        [InlineKeyboardButton(text="🔓 Отвязать Steam", callback_data="unlink_steam")],
        [InlineKeyboardButton(text="↩️ Главное меню", callback_data="back_to_main")]
    ])
    
    return text, kb

def get_unlinked_profile_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔗 Привязать Steam", callback_data="link_steam")],
        [InlineKeyboardButton(text="↩️ Главное меню", callback_data="back_to_main")]
    ])

def get_back_to_profile_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="↩️ Назад к профилю", callback_data="back_to_profile")]
    ])

def format_player_stats_opendota(player_info):
    """Форматирует статистику игрока используя данные OpenDota API"""
    profile = player_info.get('profile', {})
    
    text = f"📊 <b>Статистика игрока</b>\n\n"
    
    # 1. Ник игрока
    player_name = profile.get('personaname', 'Unknown')
    text += f"👤 <b>Игрок:</b> {escape_html(player_name)}\n\n"
    
    # 2. Steam ID
    steam_id = profile.get('steamid')
    if steam_id:
        text += f"🆔 <b>Steam ID:</b> {steam_id}\n\n"
    
    # 3. Винрейт (общий)
    wl_stats = player_info.get('wl_stats', {})
    wins = wl_stats.get('win', 0) or player_info.get('win', 0)
    losses = wl_stats.get('lose', 0) or player_info.get('lose', 0)
    total_matches = wins + losses
    
    if total_matches > 0:
        overall_winrate = (wins / total_matches * 100)
        text += f"📈 <b>Винрейт:</b> {overall_winrate:.1f}% ({wins}W/{losses}L)\n"
        text += f"<i>   С учетом всех режимов, по данным OpenDota API</i>\n\n"
    else:
        text += f"📈 <b>Винрейт:</b> Нет данных\n\n"
    
    # 4. Всего матчей
    text += f"🎮 <b>Всего матчей:</b> {total_matches}\n"
    text += f"<i>   С учетом всех режимов, по данным OpenDota API</i>\n\n"
    
    # 5. Ранг (с названием)
    rank_tier = player_info.get('rank_tier')
    if rank_tier:
        rank_emoji = get_rank_emoji(rank_tier)
        rank_name = get_rank_name(rank_tier)
        text += f"🏆 <b>Ранг:</b> {rank_emoji} {rank_name}\n\n"
    else:
        text += f"🏆 <b>Ранг:</b> ⚪️ Без ранга\n\n"
    
    # 6. MMR (если доступен)
    mmr = player_info.get('mmr_estimate', {}).get('estimate')
    if mmr:
        text += f"🎯 <b>MMR:</b> ~{mmr}\n\n"
    
    # 7. Топ 3 героя
    favorite_heroes = player_info.get('favorite_heroes', [])
    if favorite_heroes:
        text += f"🦸 <b>Топ герои:</b>\n"
        for i, hero_data in enumerate(favorite_heroes[:3], 1):
            hero_id = hero_data.get('hero_id')
            games = hero_data.get('games', 0)
            win = hero_data.get('win', 0)
            hero_winrate = (win / games * 100) if games > 0 else 0
            hero_name = opendota_api.get_hero_name(hero_id) if hero_id else "Unknown"
            text += f"   {i}. {escape_html(hero_name)}: {games} игр ({hero_winrate:.1f}%)\n"
        text += "\n"
    else:
        text += f"🦸 <b>Топ герои:</b> данные недоступны\n\n"
    
    text += f"<i>💡 Данные предоставлены OpenDota API</i>"
    
    return text

def format_recent_matches(matches):
    text = f"🎮 <b>Последние матчи</b>\n\n"
    
    for i, match in enumerate(matches[:5], 1):
        match_id = match.get('match_id')
        hero_id = match.get('hero_id')
        hero_name = opendota_api.get_hero_name(hero_id) if hero_id else "Unknown"
        
        player_slot = match.get('player_slot', 0)
        radiant_win = match.get('radiant_win', False)
        
        is_radiant = player_slot < 128
        won = (is_radiant and radiant_win) or (not is_radiant and not radiant_win)
        
        result = "🟢 Победа" if won else "🔴 Поражение"
        
        kills = match.get('kills', 0)
        deaths = match.get('deaths', 0)
        assists = match.get('assists', 0)
        
        duration = match.get('duration', 0)
        duration_str = format_time(duration)
        
        game_mode = match.get('game_mode', 0)
        game_mode_name = opendota_api.get_game_mode_name(game_mode)
        
        start_time = match.get('start_time', 0)
        if start_time:
            match_date = datetime.fromtimestamp(start_time)
            date_str = match_date.strftime("%d.%m %H:%M")
        else:
            date_str = "Неизвестно"
        
        mode_emoji = "⚡" if game_mode == 23 else "🎮"
        
        text += f"<b>{i}. {mode_emoji} {escape_html(hero_name)}</b>\n"
        text += f"   {result} | K/D/A: {kills}/{deaths}/{assists}\n"
        text += f"   📅 {date_str} | ⏱️ {duration_str}\n"
        text += f"   🎯 Режим: {escape_html(game_mode_name)}\n\n"
    
    return text

async def main():
    await opendota_api.init()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())