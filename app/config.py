
import os
from pathlib import Path
from typing import List, Dict, Any, Optional

from dotenv import load_dotenv

load_dotenv()


TG_API_ID = os.getenv("TG_API_ID")
TG_API_HASH = os.getenv("TG_API_HASH")
TG_SESSION_NAME = os.getenv("TG_SESSION_NAME", "tg_leads_session")


DB_URL = os.getenv("DB_URL", "sqlite:///local.db")


DAYS_LIMIT = 21
MIN_MESSAGE_LENGTH = 5
POLL_INTERVAL_MINUTES = 5
INITIAL_BACKFILL_LIMIT = 1000

PARSER_VERSION = "v1.1.0"


EXPORT_DIR = os.getenv("EXPORT_DIR", "exports")

def _find_sources_file() -> Optional[Path]:
    candidates = [
        Path(__file__).parent.parent / "sources.yaml",
        Path(__file__).parent / "sources.yaml",
        Path.cwd() / "sources.yaml",
    ]
    
    for path in candidates:
        if path.exists():
            return path
    
    return None


def load_sources() -> List[Dict[str, Any]]:
    sources_file = _find_sources_file()
    
    if not sources_file:
        print("[WARN] sources.yaml не найден, используем пустой список")
        return []
    
    try:
        import yaml
    except ImportError:
        print("[ERROR] PyYAML не установлен. Установите: pip install pyyaml")
        return []
    
    try:
        with open(sources_file, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        
        sources = data.get("sources", [])


        chat_configs = []
        for src in sources:
            if not src.get("active", True):
                continue
            
            config = {
                "id": src.get("id"),
                "identifier": src.get("identifier"),
                "jk_name": src.get("jk"),
                "category": src.get("category", "ЖК"),
                "source_type": src.get("source_type", "group"),
            }
            
            if src.get("topic_id"):
                config["topic_id"] = src["topic_id"]
            
            chat_configs.append(config)
        
        print(f"[INFO] Загружено {len(chat_configs)} активных источников из {sources_file}")
        return chat_configs
    
    except Exception as e:
        print(f"[ERROR] Ошибка загрузки sources.yaml: {e}")
        return []


CHAT_CONFIGS = load_sources()

JK_DICTIONARY = [
    # Формат: (паттерн, название ЖК)
    ("северная долина", "Северная долина"),
    ("цветной город", "Цветной город"),
    ("юнтолово", "Юнтолово"),
    ("девяткино", "Девяткино"),
    ("мурино", "Мурино"),
    ("кудрово", "Кудрово"),
    ("парнас", "Парнас"),
    ("шушары", "Шушары"),
    ("витебский парк", "Витебский парк"),
    ("эндфилд", "Эндфилд"),
    ("dreamline", "Dreamline"),
    ("светлана парк", "Светлана Парк"),
    ("аристократ", "Аристократ"),
    ("прайм приморский", "Прайм Приморский"),
    ("город звёзд", "Город звёзд"),
    ("город звезд", "Город звёзд"),
    ("солнечный город", "Солнечный город"),
    ("pulse premier", "Pulse Premier"),
    ("пульс премьер", "Pulse Premier"),
]

if not CHAT_CONFIGS:
    print("[WARN] Используем fallback CHAT_CONFIGS")
    CHAT_CONFIGS = [
        {
            "id": "vitebskij_park_main",
            "identifier": "vitebskij_park",
            "category": "ЖК",
            "jk_name": "Витебский парк",
            "source_type": "group",
            "topic_id": 1,
        },
    ]
