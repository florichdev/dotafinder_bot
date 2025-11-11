import asyncio
import logging
import sys
import time
from typing import Dict, Any

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('bot_manager.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger('BotManager')

class BotManager:
    def __init__(self):
        self.bots = {
            'bot': {
                'command': [sys.executable, 'bot.py'],
                'process': None,
                'restart_count': 0,
                'last_restart': 0
            },
            'supp': {
                'command': [sys.executable, 'supp.py'],
                'process': None,
                'restart_count': 0,
                'last_restart': 0
            }
        }
        self.running = True
        
    async def start_bot(self, bot_name: str) -> None:
        """Запускает бота"""
        bot_config = self.bots[bot_name]
        
        try:
            logger.info(f"Запускаем бота {bot_name}...")
            process = await asyncio.create_subprocess_exec(
                *bot_config['command'],
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env={**dict(os.environ), 'PYTHONIOENCODING': 'utf-8'}
            )
            
            bot_config['process'] = process
            bot_config['restart_count'] += 1
            bot_config['last_restart'] = time.time()
            
            logger.info(f"Бот {bot_name} запущен (PID: {process.pid}), перезапусков: {bot_config['restart_count']}")
            
            asyncio.create_task(self.read_output(bot_name, process.stdout, 'STDOUT'))
            asyncio.create_task(self.read_output(bot_name, process.stderr, 'STDERR'))
            asyncio.create_task(self.monitor_process(bot_name, process))
            
        except Exception as e:
            logger.error(f"Ошибка при запуске бота {bot_name}: {e}")
            
    async def read_output(self, bot_name: str, stream: asyncio.StreamReader, stream_type: str) -> None:
        """Читает вывод из потока бота с обработкой ошибок декодирования"""
        try:
            while self.running and stream:
                line = await stream.readline()
                if not line:
                    break
                
                decoded_line = None
                for encoding in ['utf-8', 'cp1251', 'cp866', 'latin-1']:
                    try:
                        decoded_line = line.decode(encoding).strip()
                        break
                    except UnicodeDecodeError:
                        continue
                
                if decoded_line is None:
                    decoded_line = line.decode('utf-8', errors='replace').strip()
                
                if decoded_line:
                    logger.info(f"[{bot_name} {stream_type}] {decoded_line}")
                    
        except Exception as e:
            logger.error(f"Ошибка при чтении {stream_type} бота {bot_name}: {e}")
            
    async def monitor_process(self, bot_name: str, process: asyncio.subprocess.Process) -> None:
        """Мониторит процесс бота и перезапускает при необходимости"""
        try:
            return_code = await process.wait()
            logger.warning(f"Бот {bot_name} завершился с кодом {return_code}")
            
            if self.running:
                await asyncio.sleep(2)
                logger.info(f"Перезапускаем бота {bot_name}...")
                await self.start_bot(bot_name)
                
        except Exception as e:
            logger.error(f"Ошибка при мониторинге бота {bot_name}: {e}")
            
    async def stop_bot(self, bot_name: str) -> None:
        """Останавливает бота"""
        bot_config = self.bots[bot_name]
        if bot_config['process'] and bot_config['process'].returncode is None:
            try:
                bot_config['process'].terminate()
                await asyncio.sleep(1)
                if bot_config['process'].returncode is None:
                    bot_config['process'].kill()
                await bot_config['process'].wait()
                logger.info(f"Бот {bot_name} остановлен")
            except Exception as e:
                logger.error(f"Ошибка при остановке бота {bot_name}: {e}")
                
    async def stop_all(self) -> None:
        """Останавливает всех ботов"""
        self.running = False
        logger.info("Останавливаем всех ботов...")
        
        for bot_name in self.bots:
            await self.stop_bot(bot_name)
            
    async def run(self) -> None:
        """Основной цикл запуска ботов"""
        logger.info("Запуск менеджера ботов...")
        
        tasks = [self.start_bot(bot_name) for bot_name in self.bots]
        await asyncio.gather(*tasks)
        
        try:
            while self.running:
                await asyncio.sleep(5)
                
                for bot_name, bot_config in self.bots.items():
                    if (bot_config['process'] is None or 
                        (bot_config['process'] and bot_config['process'].returncode is not None)) and self.running:
                        logger.warning(f"Бот {bot_name} не запущен, перезапускаем...")
                        await self.start_bot(bot_name)
                        
        except asyncio.CancelledError:
            logger.info("Получен сигнал остановки")
        finally:
            await self.stop_all()
            
    def get_status(self) -> Dict[str, Any]:
        """Возвращает статус всех ботов"""
        status = {}
        for bot_name, bot_config in self.bots.items():
            process = bot_config['process']
            status[bot_name] = {
                'running': process and process.returncode is None,
                'pid': process.pid if process else None,
                'return_code': process.returncode if process else None,
                'restart_count': bot_config['restart_count'],
                'last_restart': bot_config['last_restart']
            }
        return status

async def main():
    """Основная функция"""
    manager = BotManager()
    
    try:
        def signal_handler():
            logger.info("Получен сигнал остановки")
            asyncio.create_task(manager.stop_all())
            
        if sys.platform != 'win32':
            import signal
            loop = asyncio.get_running_loop()
            for sig in [signal.SIGINT, signal.SIGTERM]:
                loop.add_signal_handler(sig, signal_handler)
        
        await manager.run()
        
    except KeyboardInterrupt:
        logger.info("Остановка по Ctrl+C")
        await manager.stop_all()
    except Exception as e:
        logger.error(f"Критическая ошибка: {e}")
        await manager.stop_all()
        raise

if __name__ == "__main__":
    import os
    
    if not os.path.exists('bot.py'):
        logger.error("Файл bot.py не найден!")
        sys.exit(1)
    if not os.path.exists('supp.py'):
        logger.error("Файл supp.py не найден!")
        sys.exit(1)
        
    if sys.platform == "win32":
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')
    
    asyncio.run(main())