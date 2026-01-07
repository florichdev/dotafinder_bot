import asyncio
import logging
import random
import time
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.utils.keyboard import ReplyKeyboardBuilder, InlineKeyboardBuilder
from config import config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BOT_TOKEN = config['support_bot']['token']
CHANNEL_ID = config['support_bot']['channel_id']

MAX_MESSAGES_PER_MINUTE = 3
SPAM_TIME_WINDOW = 60

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

user_data = {}
spam_protection = {}

ANIMALS = ["🐱", "🐶", "🐭", "🐹", "🐰", "🦊", "🐻", "🐼"]

def get_new_message_keyboard():
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(text="📨 Отправить новое сообщение", callback_data="new_message"))
    return builder.as_markup()

def generate_captcha_keyboard():
    builder = ReplyKeyboardBuilder()

    selected_animals = random.sample(ANIMALS, 4)
    correct_emoji = random.choice(selected_animals)

    for emoji in selected_animals:
        builder.add(KeyboardButton(text=emoji))
    
    builder.adjust(2)
    
    return builder.as_markup(resize_keyboard=True), correct_emoji

def check_spam(user_id):
    now = time.time()
    
    if user_id not in spam_protection:
        spam_protection[user_id] = []
    
    spam_protection[user_id] = [ts for ts in spam_protection[user_id] if now - ts < SPAM_TIME_WINDOW]
    
    if len(spam_protection[user_id]) >= MAX_MESSAGES_PER_MINUTE:
        return False, f"⚠️ Слишком много сообщений! Подождите {SPAM_TIME_WINDOW} секунд перед отправкой следующего."
    
    spam_protection[user_id].append(now)
    return True, None

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    await message.answer(
        "👋 Привет! Я бот-саппорт.\n"
        "Отправь мне свое сообщение, и я перешлю его администраторам."
    )

@dp.callback_query(F.data == "new_message")
async def new_message_callback(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    
    allowed, error_message = check_spam(user_id)
    if not allowed:
        await callback.answer(error_message, show_alert=True)
        return
    
    user_data[user_id] = {'waiting_for_message': True}
    
    await callback.message.answer(
        "📝 Введите ваше новое сообщение:",
        reply_markup=ReplyKeyboardRemove()
    )
    await callback.answer()

@dp.message(F.text & ~F.text.in_(ANIMALS))
async def handle_message(message: types.Message):
    user_id = message.from_user.id
    
    allowed, error_message = check_spam(user_id)
    if not allowed:
        await message.answer(error_message)
        return
    
    if user_data.get(user_id, {}).get('captcha_passed'):
        try:
            user = message.from_user
            username = f"@{user.username}" if user.username else "Не указан"
            
            message_text = (
                "📧 Новое сообщение с бота\n\n"
                f"👤 Имя: {user.first_name or 'Не указано'}\n"
                f"📱 Telegram: {username}\n"
                f"📝 Сообщение: {message.text}"
            )
            
            await bot.send_message(CHANNEL_ID, message_text)
            await message.answer(
                "✅ Ваше сообщение успешно отправлено администраторам!",
                reply_markup=get_new_message_keyboard()
            )
            
        except Exception as e:
            logger.error(f"Ошибка при отправке сообщения в канал: {e}")
            await message.answer("❌ Произошла ошибка при отправке сообщения.")
        
        user_data[user_id] = {}
        return
    
    if not user_data.get(user_id) or user_data[user_id].get('waiting_for_message'):
        user_data[user_id] = {
            'message_text': message.text,
            'captcha_passed': False,
            'waiting_for_message': False
        }
        
        keyboard, correct_emoji = generate_captcha_keyboard()
        user_data[user_id]['correct_emoji'] = correct_emoji
        
        await message.answer(
            "🔒 Пожалуйста, подтвердите, что вы не робот:\n"
            f"Выберите {correct_emoji} из предложенных вариантов:",
            reply_markup=keyboard
        )

@dp.message(F.text.in_(ANIMALS))
async def check_captcha(message: types.Message):
    user_id = message.from_user.id
    user_info = user_data.get(user_id, {})
    
    if not user_info:
        await message.answer("❌ Пожалуйста, сначала отправьте ваше сообщение.")
        return
    
    correct_emoji = user_info.get('correct_emoji')
    
    if message.text == correct_emoji:
        user_data[user_id]['captcha_passed'] = True
        
        try:
            user = message.from_user
            username = f"@{user.username}" if user.username else "Не указан"
            user_message = user_info['message_text']
            
            message_text = (
                "📧 Новое сообщение с бота\n\n"
                f"👤 Имя: {user.first_name or 'Не указано'}\n"
                f"📱 Telegram: {username}\n"
                f"📝 Сообщение: {user_message}"
            )
            
            await bot.send_message(CHANNEL_ID, message_text)
            await message.answer(
                "✅ Ваше сообщение успешно отправлено администраторам!",
                reply_markup=get_new_message_keyboard()
            )
            
        except Exception as e:
            logger.error(f"Ошибка при отправке сообщения в канал: {e}")
            await message.answer(
                "❌ Произошла ошибка при отправке сообщения.",
                reply_markup=ReplyKeyboardRemove()
            )
        
        user_data[user_id] = {}
        
    else:
        keyboard, new_correct_emoji = generate_captcha_keyboard()
        user_data[user_id]['correct_emoji'] = new_correct_emoji
        
        await message.answer(
            "❌ Неправильный выбор. Попробуйте снова:\n"
            f"Выберите {new_correct_emoji} из предложенных вариантов:",
            reply_markup=keyboard
        )

async def main():
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()

if __name__ == "__main__":
    asyncio.run(main())