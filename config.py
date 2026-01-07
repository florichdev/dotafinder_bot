import json
import os

def load_config():
    if not os.path.exists('config.json'):
        print("❌ Файл config.json не найден!")
        exit(1)
    
    try:
        with open('config.json', 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        print(f"❌ Ошибка при загрузке config.json: {e}")
        exit(1)

config = load_config()