# run_polling.py

import asyncio
import sys
from datetime import datetime

from app.config import POLL_INTERVAL_MINUTES
from app.parser_service import TelegramParser


async def polling_loop(interval_minutes: int = POLL_INTERVAL_MINUTES):
    parser = TelegramParser()
    
    try:
        await parser.start()
        
        while True:
            print(f"\n[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] Запуск инкрементального парсинга...")
            
            try:
                await parser.parse_all_chats(mode="incremental")
            except Exception as e:
                print(f"[ERROR] Ошибка при парсинге: {e}")
                import traceback
                traceback.print_exc()
            
            print(f"[INFO] Следующий запуск через {interval_minutes} минут...")
            await asyncio.sleep(interval_minutes * 60)
    
    except KeyboardInterrupt:
        print("\n[INFO] Остановка по Ctrl+C")
    finally:
        parser.close_db_session()
        await parser.stop()


async def single_run():
    parser = TelegramParser()
    
    try:
        await parser.start()
        await parser.parse_all_chats(mode="incremental")
    finally:
        parser.close_db_session()
        await parser.stop()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "once":
        # Одиночный запуск
        asyncio.run(single_run())
    else:
        # Бесконечный polling
        interval = int(sys.argv[1]) if len(sys.argv) > 1 else POLL_INTERVAL_MINUTES
        print(f"[INFO] Запуск polling с интервалом {interval} минут")
        print("[INFO] Для остановки нажмите Ctrl+C")
        asyncio.run(polling_loop(interval_minutes=interval))
