#!/usr/bin/env python3

"""
Модуль для работы с базой данных пользователей
Поддерживает как JSON файлы, так и SQLite для продакшена
"""

import json
import sqlite3
import os
import logging
from datetime import datetime
from typing import Dict, Optional, Any

logger = logging.getLogger(__name__)

class UserDatabase:
    """Класс для работы с базой данных пользователей"""
    
    def __init__(self, use_sqlite=False, db_path="users.db", json_path="user_profiles.json"):
        self.use_sqlite = use_sqlite
        self.db_path = db_path
        self.json_path = json_path
        
        if self.use_sqlite:
            self._init_sqlite()
        else:
            self._init_json()
    
    def _init_sqlite(self):
        """Инициализация SQLite базы данных"""
        try:
            self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
            self.conn.execute('''
                CREATE TABLE IF NOT EXISTS user_profiles (
                    telegram_id TEXT PRIMARY KEY,
                    account_id INTEGER UNIQUE,
                    steam_id TEXT UNIQUE,
                    personaname TEXT,
                    linked_at TEXT,
                    auth_method TEXT,
                    search_history TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            self.conn.commit()
            logger.info("SQLite database initialized")
        except Exception as e:
            logger.error(f"Error initializing SQLite: {e}")
            raise
    
    def _init_json(self):
        """Инициализация JSON файла"""
        self.profiles = {}
        if os.path.exists(self.json_path):
            try:
                with open(self.json_path, 'r', encoding='utf-8') as f:
                    self.profiles = json.load(f)
                logger.info(f"Loaded {len(self.profiles)} profiles from JSON")
            except Exception as e:
                logger.error(f"Error loading JSON profiles: {e}")
                self.profiles = {}
        else:
            logger.info("JSON profiles file not found, starting with empty database")
    
    def save_user_profile(self, telegram_id: str, profile_data: Dict[str, Any]) -> bool:
        """Сохраняет профиль пользователя"""
        try:
            if self.use_sqlite:
                return self._save_profile_sqlite(telegram_id, profile_data)
            else:
                return self._save_profile_json(telegram_id, profile_data)
        except Exception as e:
            logger.error(f"Error saving profile for user {telegram_id}: {e}")
            return False
    
    def _save_profile_sqlite(self, telegram_id: str, profile_data: Dict[str, Any]) -> bool:
        """Сохраняет профиль в SQLite"""
        try:
            search_history_json = json.dumps(profile_data.get('search_history', []))
            
            self.conn.execute('''
                INSERT OR REPLACE INTO user_profiles 
                (telegram_id, account_id, steam_id, personaname, linked_at, auth_method, search_history, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                telegram_id,
                profile_data.get('account_id'),
                profile_data.get('steam_id'),
                profile_data.get('personaname'),
                profile_data.get('linked_at'),
                profile_data.get('auth_method'),
                search_history_json,
                datetime.now().isoformat()
            ))
            self.conn.commit()
            return True
        except sqlite3.IntegrityError as e:
            if "account_id" in str(e) or "steam_id" in str(e):
                logger.warning(f"Steam account already linked to another user: {e}")
                return False
            raise
    
    def _save_profile_json(self, telegram_id: str, profile_data: Dict[str, Any]) -> bool:
        """Сохраняет профиль в JSON"""
        account_id = profile_data.get('account_id')
        steam_id = profile_data.get('steam_id')
        
        for existing_id, existing_profile in self.profiles.items():
            if existing_id != telegram_id:
                if (existing_profile.get('account_id') == account_id or 
                    existing_profile.get('steam_id') == steam_id):
                    logger.warning(f"Steam account {account_id} already linked to user {existing_id}")
                    return False
        
        self.profiles[telegram_id] = profile_data
        
        try:
            with open(self.json_path, 'w', encoding='utf-8') as f:
                json.dump(self.profiles, f, ensure_ascii=False, indent=2)
            return True
        except Exception as e:
            logger.error(f"Error saving JSON profiles: {e}")
            return False
    
    def get_user_profile(self, telegram_id: str) -> Optional[Dict[str, Any]]:
        """Получает профиль пользователя"""
        try:
            if self.use_sqlite:
                return self._get_profile_sqlite(telegram_id)
            else:
                return self._get_profile_json(telegram_id)
        except Exception as e:
            logger.error(f"Error getting profile for user {telegram_id}: {e}")
            return None
    
    def _get_profile_sqlite(self, telegram_id: str) -> Optional[Dict[str, Any]]:
        """Получает профиль из SQLite"""
        cursor = self.conn.execute(
            'SELECT * FROM user_profiles WHERE telegram_id = ?', 
            (telegram_id,)
        )
        row = cursor.fetchone()
        
        if row:
            columns = [description[0] for description in cursor.description]
            profile = dict(zip(columns, row))
            
            if profile.get('search_history'):
                try:
                    profile['search_history'] = json.loads(profile['search_history'])
                except:
                    profile['search_history'] = []
            
            return profile
        return None
    
    def _get_profile_json(self, telegram_id: str) -> Optional[Dict[str, Any]]:
        """Получает профиль из JSON"""
        return self.profiles.get(telegram_id)
    
    def get_all_profiles(self) -> Dict[str, Dict[str, Any]]:
        """Получает все профили"""
        if self.use_sqlite:
            return self._get_all_profiles_sqlite()
        else:
            return self.profiles.copy()
    
    def _get_all_profiles_sqlite(self) -> Dict[str, Dict[str, Any]]:
        """Получает все профили из SQLite"""
        cursor = self.conn.execute('SELECT * FROM user_profiles')
        profiles = {}
        
        for row in cursor.fetchall():
            columns = [description[0] for description in cursor.description]
            profile = dict(zip(columns, row))
            
            if profile.get('search_history'):
                try:
                    profile['search_history'] = json.loads(profile['search_history'])
                except:
                    profile['search_history'] = []
            
            profiles[profile['telegram_id']] = profile
        
        return profiles
    
    def delete_user_profile(self, telegram_id: str) -> bool:
        """Удаляет профиль пользователя"""
        try:
            if self.use_sqlite:
                self.conn.execute('DELETE FROM user_profiles WHERE telegram_id = ?', (telegram_id,))
                self.conn.commit()
                return True
            else:
                if telegram_id in self.profiles:
                    del self.profiles[telegram_id]
                    with open(self.json_path, 'w', encoding='utf-8') as f:
                        json.dump(self.profiles, f, ensure_ascii=False, indent=2)
                    return True
                return False
        except Exception as e:
            logger.error(f"Error deleting profile for user {telegram_id}: {e}")
            return False
    
    def is_steam_account_linked(self, account_id: int, steam_id: str) -> Optional[str]:
        """Проверяет, привязан ли Steam аккаунт к другому пользователю"""
        try:
            if self.use_sqlite:
                cursor = self.conn.execute(
                    'SELECT telegram_id FROM user_profiles WHERE account_id = ? OR steam_id = ?',
                    (account_id, steam_id)
                )
                row = cursor.fetchone()
                return row[0] if row else None
            else:
                for telegram_id, profile in self.profiles.items():
                    if (profile.get('account_id') == account_id or 
                        profile.get('steam_id') == steam_id):
                        return telegram_id
                return None
        except Exception as e:
            logger.error(f"Error checking Steam account link: {e}")
            return None
    
    def close(self):
        """Закрывает соединение с базой данных"""
        if self.use_sqlite and hasattr(self, 'conn'):
            self.conn.close()

# Глобальный экземпляр базы данных
# Теперь по умолчанию используется SQLite для продакшена
# Можно переключить на JSON установив переменную окружения USE_JSON=1
use_sqlite = os.getenv('USE_JSON', '0').lower() not in ('1', 'true', 'yes')
db = UserDatabase(use_sqlite=use_sqlite)

def get_database() -> UserDatabase:
    """Возвращает экземпляр базы данных"""
    return db