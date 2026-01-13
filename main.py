#!/usr/bin/env python3

"""
DotaFinder Bot - Объединенный запуск
Запускает основного бота, бота поддержки и Steam авторизационный сервер
"""

import asyncio
import logging
import subprocess
import sys
import os
import signal
import time
import supp
import json
import urllib.parse
import aiohttp
import html
import hashlib
import secrets

from datetime import datetime
from aiohttp import web, ClientSession
from config import config
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton, WebAppInfo
from aiogram.utils.keyboard import ReplyKeyboardBuilder, InlineKeyboardBuilder
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('bot_manager.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

processes = {}
running = True

class SteamAuthServer:
    """Встроенный Steam авторизационный сервер"""
    
    def __init__(self, host='localhost', port=8080):
        self.host = host
        self.port = port
        self.app = web.Application()
        self.setup_routes()
    
    def setup_routes(self):
        self.app.router.add_get('/auth/steam/return', self.handle_steam_return)
        self.app.router.add_get('/health', self.health_check)
    
    async def health_check(self, request):
        return web.json_response({'status': 'ok', 'timestamp': datetime.now().isoformat()})
    
    async def handle_steam_return(self, request):
        """Обрабатывает возврат от Steam OpenID"""
        try:
            from bot import steam_auth_sessions, bot
            
            token = request.query.get('token')
            if not token or token not in steam_auth_sessions:
                return web.Response(
                    text=self._error_page("Недействительная или истекшая сессия авторизации"),
                    status=400,
                    content_type='text/html',
                    charset='utf-8'
                )
            
            session_data = steam_auth_sessions[token]
            
            if datetime.now() > session_data['expires_at']:
                del steam_auth_sessions[token]
                return web.Response(
                    text=self._error_page("Сессия авторизации истекла. Попробуйте еще раз."),
                    status=400,
                    content_type='text/html',
                    charset='utf-8'
                )
            
            openid_params = dict(request.query)
            
            if not openid_params.get('openid.identity'):
                return web.Response(
                    text=self._error_page("Ошибка авторизации Steam"),
                    status=400,
                    content_type='text/html',
                    charset='utf-8'
                )
            
            steam_id64 = openid_params['openid.identity'].split('/')[-1]
            
            if not steam_id64.isdigit():
                return web.Response(
                    text=self._error_page("Некорректный Steam ID"),
                    status=400,
                    content_type='text/html',
                    charset='utf-8'
                )
            
            account_id = int(steam_id64) - 76561197960265728
            
            try:
                from bot import opendota_api, db, steam_auth_sessions, bot
            
                user_id = session_data['user_id']
                user_id_str = str(user_id)
                
                existing_user = db.is_steam_account_linked(account_id, steam_id64)
                if existing_user and existing_user != user_id_str:
                    logger.warning(f"Steam account {account_id} already linked to user {existing_user}, rejecting link for user {user_id}")
                    return web.Response(
                        text=self._error_page("Этот Steam аккаунт уже привязан к другому аккаунту Telegram. Если это ваш аккаунт, обратитесь в поддержку."),
                        status=400,
                        content_type='text/html',
                        charset='utf-8'
                    )
                
                player_info = await opendota_api.get_player_info(account_id)
                
                if not player_info:
                    return web.Response(
                        text=self._error_page("Не удалось найти информацию о Dota 2 профиле. Убедитесь, что профиль публичный и есть матчи в Dota 2."),
                        status=400,
                        content_type='text/html',
                        charset='utf-8'
                    )
                
                user_id = session_data['user_id']
                user_id_str = str(user_id)
                
                profile_data = {
                    'account_id': account_id,
                    'steam_id': steam_id64,
                    'personaname': player_info.get('profile', {}).get('personaname', 'Unknown'),
                    'linked_at': datetime.now().isoformat(),
                    'search_history': [],
                    'auth_method': 'steam_oauth'  
                }
                
                if not db.save_user_profile(user_id_str, profile_data):
                    return web.Response(
                        text=self._error_page("Этот Steam аккаунт уже привязан к другому аккаунту Telegram. Если это ваш аккаунт, обратитесь в поддержку."),
                        status=400,
                        content_type='text/html',
                        charset='utf-8'
                    )
                
                logger.info(f"Successfully linked Steam account for user {user_id}: {account_id}")
                
                del steam_auth_sessions[token]
                
                try:
                    await bot.send_message(
                        user_id,
                        f"<b>Steam аккаунт успешно привязан!</b>\n\n"
                        f"Игрок: {player_info.get('profile', {}).get('personaname', 'Unknown')}\n"
                        f"Account ID: {account_id}\n",
                        parse_mode='HTML'
                    )
                    logger.info(f"Notification sent to user {user_id}")
                except Exception as e:
                    logger.error(f"Error sending notification: {e}")
                
                return web.Response(
                    text=self._success_page(player_info.get('profile', {}).get('personaname', 'Unknown'), account_id),
                    content_type='text/html',
                    charset='utf-8'
                )
                
            except Exception as api_error:
                logger.error(f"Error in Steam auth process: {api_error}")
                return web.Response(
                    text=self._error_page(f"Ошибка при обработке данных Steam. Обратитесь в поддержку."),
                    status=500,
                    content_type='text/html',
                    charset='utf-8'
                )
            
        except Exception as e:
            logger.error(f"Error in Steam auth handler: {e}")
            return web.Response(
                text=self._error_page("Произошла ошибка при обработке авторизации"),
                status=500,
                content_type='text/html',
                charset='utf-8'
            )
    
    def _success_page(self, player_name, account_id):
        """HTML страница успешной авторизации"""
        return f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="utf-8">
            <title>Авторизация успешна</title>
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <style>
                body {{ 
                    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; 
                    text-align: center; 
                    padding: 40px 20px;
                    background: #f5f5f5;
                    color: #333;
                    margin: 0;
                    min-height: 100vh;
                    display: flex;
                    flex-direction: column;
                    justify-content: center;
                }}
                .container {{
                    background: white;
                    padding: 40px;
                    border-radius: 64px;
                    box-shadow: 0 2px 10px rgba(0, 0, 0, 0.1);
                    max-width: 400px;
                    margin: 0 auto;
                }}
                .success {{ 
                    color: #28a745; 
                    font-size: 24px; 
                    margin-bottom: 20px;
                    font-weight: 600;
                }}
                .info {{ 
                    font-size: 16px; 
                    line-height: 1.6;
                    margin-bottom: 30px;
                    color: #666;
                }}
                .player-info {{
                    background: #f8f9fa;
                    padding: 20px;
                    border-radius: 6px;
                    margin: 20px 0;
                }}
                .btn {{
                    background: #007bff;
                    color: white;
                    border: none;
                    padding: 12px 24px;
                    font-size: 14px;
                    border-radius: 24px;
                    cursor: pointer;
                    margin: 8px;
                    text-decoration: none;
                    display: inline-block;
                    transition: background-color 0.2s;
                }}
                .btn:hover {{
                    background: #0056b3;
                }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="success">Steam аккаунт привязан</div>
                <div class="player-info">
                    <p><strong>Игрок:</strong> {html.escape(player_name)}</p>
                    <p><strong>Account ID:</strong> {account_id}</p>
                    <p><strong>Статус:</strong> Успешно привязан</p>
                </div>
                <div class="info">
                    <p>Привязка сохранена.</p>
                    <p>Теперь вы можете использовать все функции бота.</p>
                </div>
                <a href="tg://resolve" class="btn">Вернуться в Telegram</a>
            </div>
        </body>
        </html>
        """
    
    def _error_page(self, error_message):
        """HTML страница ошибки"""
        return f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="utf-8">
            <title>Ошибка авторизации</title>
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <style>
                body {{ 
                    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; 
                    text-align: center; 
                    padding: 40px 20px;
                    background: #f5f5f5;
                    color: #333;
                    margin: 0;
                    min-height: 100vh;
                    display: flex;
                    flex-direction: column;
                    justify-content: center;
                }}
                .container {{
                    background: white;
                    padding: 40px;
                    border-radius: 64px;
                    box-shadow: 0 2px 10px rgba(0, 0, 0, 0.1);
                    max-width: 400px;
                    margin: 0 auto;
                }}
                .error {{ 
                    color: #dc3545; 
                    font-size: 24px; 
                    margin-bottom: 20px;
                    font-weight: 600;
                }}
                .info {{ 
                    font-size: 16px; 
                    line-height: 1.6;
                    margin-bottom: 30px;
                    color: #666;
                }}
                .error-details {{
                    background: #f8d7da;
                    color: #721c24;
                    padding: 15px;
                    border-radius: 32px;
                    margin: 20px 0;
                }}
                .btn {{
                    background: #007bff;
                    color: white;
                    border: none;
                    padding: 12px 24px;
                    font-size: 14px;
                    border-radius: 24px;
                    cursor: pointer;
                    margin: 8px;
                    text-decoration: none;
                    display: inline-block;
                    transition: background-color 0.2s;
                }}
                .btn:hover {{
                    background: #0056b3;
                }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="error">Ошибка авторизации</div>
                <div class="error-details">
                    {html.escape(error_message)}
                </div>
                <div class="info">
                    <p><strong>Что можно сделать:</strong></p>
                    <ul style="text-align: left; display: inline-block;">
                        <li>Попробуйте еще раз через бота</li>
                        <li>Убедитесь, что вы вошли в Steam</li>
                        <li>Обратитесь в поддержку, если проблема повторяется</li>
                    </ul>
                </div>
                <a href="tg://resolve" class="btn">Вернуться в Telegram</a>
            </div>
        </body>
        </html>
        """
    
    async def start(self):
        """Запускает веб-сервер"""
        runner = web.AppRunner(self.app)
        await runner.setup()
        site = web.TCPSite(runner, self.host, self.port)
        await site.start()
        logger.info(f"Steam auth server started on http://{self.host}:{self.port}")
        return runner

async def run_main_bot():
    """Запуск основного бота"""
    try:
        logger.info("Starting main bot...")
        
        from bot import opendota_api, load_profiles, dp, bot
        
        await opendota_api.init()
        load_profiles()
        await dp.start_polling(bot)
    except Exception as e:
        logger.error(f"Main bot error: {e}")
        raise

async def run_support_bot():
    """Запуск бота поддержки"""
    try:
        logger.info("Starting support bot...")
        await supp.main()
    except Exception as e:
        logger.error(f"Support bot error: {e}")
        raise

async def run_steam_server():
    """Запуск Steam авторизационного сервера"""
    try:
        logger.info("Starting Steam auth server...")
        server = SteamAuthServer()
        runner = await server.start()
        
        while running:
            await asyncio.sleep(1)
            
        await runner.cleanup()
    except Exception as e:
        logger.error(f"Steam server error: {e}")
        raise

async def cleanup_expired_sessions_task():
    """Периодическая очистка устаревших сессий"""
    while running:
        try:
            from bot import cleanup_expired_sessions
            await cleanup_expired_sessions()
            await asyncio.sleep(300)
        except Exception as e:
            logger.error(f"Session cleanup error: {e}")
            await asyncio.sleep(60)

def signal_handler(signum, frame):
    """Обработчик сигналов для корректного завершения"""
    global running
    logger.info(f"Received signal {signum}, shutting down...")
    running = False

async def main():
    """Главная функция - запускает все компоненты"""
    global running
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    logger.info("🚀 Starting DotaFinder Bot Suite...")
    logger.info("Components: Main Bot + Support Bot + Steam Auth Server")
    
    try:
        tasks = [
            asyncio.create_task(run_main_bot(), name="main_bot"),
            asyncio.create_task(run_support_bot(), name="support_bot"),
            asyncio.create_task(run_steam_server(), name="steam_server"),
            asyncio.create_task(cleanup_expired_sessions_task(), name="session_cleanup")
        ]
        
        logger.info("✅ All components started successfully!")
        logger.info("🔗 Steam auth available at: http://localhost:8080")
        logger.info("📱 Bots are ready to receive messages")
        
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        
        running = False
        
        for task in pending:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        
        for task in done:
            if task.exception():
                logger.error(f"Task {task.get_name()} failed: {task.exception()}")
                raise task.exception()
    
    except KeyboardInterrupt:
        logger.info("Received keyboard interrupt")
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        raise
    finally:
        running = False
        logger.info("🛑 Shutting down all components...")
        
        try:
            await opendota_api.close()
        except:
            pass
        
        logger.info("✅ Shutdown complete")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n👋 Goodbye!")
    except Exception as e:
        logger.error(f"Failed to start: {e}")
        sys.exit(1)