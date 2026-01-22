# 📊 TG Leads Parser

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Telethon](https://img.shields.io/badge/Telethon-1.34+-green.svg)](https://github.com/LonamiWebs/Telethon)

Система поиска потенциальных покупателей недвижимости в Telegram-группах. Парсит сообщения из чатов ЖК, применяет умный pre-filter без использования AI/LLM, выделяет горячих и тёплых лидов.

## 🎯 Что делает

1. **Парсит** сообщения из Telegram-групп (включая форум-топики)
2. **Фильтрует** по сигналам намерения покупки (ипотека, выбор квартиры, сделка)
3. **Отсеивает** мусор (аренда, реклама, бытовуха, новости)
4. **Ранжирует** по теплоте: 🔥 HOT → 🌡️ WARM
5. **Отслеживает** повторяемость авторов (кто пишет регулярно = более горячий)
6. **Экспортирует** в TSV/CSV/JSON для дальнейшей работы

## ⚡ Быстрый старт

```bash
# Клонировать репозиторий
git clone https://github.com/your-username/tg-leads-parser.git
cd tg-leads-parser

# Создать виртуальное окружение
python -m venv .venv
source .venv/bin/activate  # Linux/Mac
# .venv\Scripts\activate   # Windows

# Установить зависимости
pip install -r requirements.txt

# Настроить окружение
cp .env.example .env
# Заполнить TG_API_ID и TG_API_HASH (см. ниже)

# Создать базу данных
python create_db.py

# Запустить первичную загрузку
python -m app.parser_service backfill

# Посмотреть результаты
python check_db.py
```

## 🔑 Получение API-ключей Telegram

1. Откройте [my.telegram.org](https://my.telegram.org/)
2. Войдите с номером телефона
3. Перейдите в **API development tools**
4. Создайте приложение
5. Скопируйте `api_id` и `api_hash` в `.env`

```env
TG_API_ID=12345678
TG_API_HASH=abcdef1234567890abcdef1234567890
DB_URL=sqlite:///local.db
```

## 📁 Структура проекта

```
tg_leads/
├── app/
│   ├── __init__.py
│   ├── config.py          # Настройки, список чатов, словарь ЖК
│   ├── db.py              # Подключение к SQLite
│   ├── models.py          # SQLAlchemy модели (Chat, Message, Author, ParserRun)
│   ├── signals.py         # Pre-filter логика v2.1
│   ├── parser_service.py  # Telegram парсер
│   └── export_service.py  # Экспорт в TSV/CSV/JSON
├── create_db.py           # Создание/пересоздание БД
├── check_db.py            # Статистика и просмотр данных
├── run_polling.py         # Автоматический polling
├── export_tsv.py          # Быстрый экспорт
├── requirements.txt
├── .env                   # Секреты (не в git!)
└── local.db               # SQLite база (не в git!)
```

## ⚙️ Конфигурация чатов

Редактируйте `app/config.py`:

```python
CHAT_CONFIGS = [
    # Обычный чат
    {
        "identifier": "username_чата",
        "category": "ЖК",
        "jk_name": "ЖК Пример",
    },
    
    # Форум с конкретным топиком
    {
        "identifier": "forum_chat",
        "category": "ЖК", 
        "jk_name": "ЖК Форум",
        "topic_id": 1,  # ID топика
    },
    
    # Форум без topic_id → парсятся все топики
    {
        "identifier": "another_forum",
        "category": "ЖК",
        "jk_name": "ЖК Другой",
    },
]
```

## 🚀 Режимы запуска

### Первичная загрузка (backfill)
Загружает сообщения за последние 21 день:
```bash
python -m app.parser_service backfill
```

### Инкрементальная загрузка
Загружает только новые сообщения:
```bash
python -m app.parser_service incremental
```

### Автоматический polling
```bash
python run_polling.py        # Каждые 5 минут (по умолчанию)
python run_polling.py 10     # Каждые 10 минут
python run_polling.py once   # Один раз и выход
```

### Просмотр статистики
```bash
python check_db.py
```

### Экспорт данных
```bash
python export_tsv.py                           # TSV с последнего прогона
python -m app.export_service csv output.csv 7  # CSV за 7 дней
python -m app.export_service json output.json  # JSON
```

## 🧠 Логика Pre-filter v2.1

### Группы сигналов

| Группа | Описание | Примеры | Результат |
|--------|----------|---------|-----------|
| **A** | Намерение покупки | рассматриваем, выбираем, хотим купить | 🔥 HOT |
| **B** | Финансы/ипотека | ипотека, ставка, одобрение, ПВ | 🔥 HOT (с вопросом) |
| **C** | Сделка/юридическое | ДДУ, эскроу, переуступка | 🌡️ WARM |
| **D** | Сдача/ключи | сдача, очередь, акт приёма | 🌡️ WARM |
| **E** | Характеристики | корпус, этаж, планировка | 🌡️ WARM (с контекстом) |

### Правило допуска
Сообщение становится кандидатом, если:
- ✅ Есть **1 сильный сигнал** из A/B/C/D
- ✅ Или **2 любых попадания** (включая E с контекстом)

### Минус-фильтры (автоматическое отбрасывание)

| Фильтр | Что ловит |
|--------|-----------|
| `rent_filter` | Аренда: сниму, сдам, посуточно |
| `ads_filter` | Объявления: продам, цена, ₽ |
| `news_filter` | Новости: ссылки, Mash, РИА, репосты |
| `news_copypaste` | Длинные тексты с политиками/ФАС |
| `service_filter` | Бытовуха: УК, домофон, ремонт |
| `noise_purchase` | Бытовые покупки: ёлки, творог, роутер |

### Контекстные проверки (v2.1)

- **"купить/покупать"** — требует контекст недвижимости (не ёлки)
- **"банк"** — требует контекст ипотеки (не банкомат)
- **"приёмка"** — маркируется как `post_purchase` (уже купил)
- **"ипотека взял/оформил"** — тоже `post_purchase`

### Повторяемость (upgrade)
Если автор писал кандидатские сообщения с интервалом 6+ часов:
- `candidate_warm` → `candidate_hot` 
- Флаг `repeat_after_6h = true`

## 📊 Схема данных

### Message (сообщение)
```
id, tg_message_id, tg_chat_id, chat_id, run_id
message_date (когда написано), ingested_at (когда попало в БД)
sender_id, username, first_name, last_name
text, text_normalized, has_question_mark
status: raw | candidate_hot | candidate_warm | post_purchase | discarded
reason_category, matched_signals, signal_groups, signal_score
repeat_after_6h, author_candidate_count_21d_total
```

### Author (агрегация по автору)
```
sender_id, username_last
first_seen, last_seen, last_candidate_date
total_messages, candidate_count_total, candidate_count_21d
repeat_after_6h, repeat_after_24h
chats_seen
```

### ParserRun (журнал прогонов)
```
id, started_at, finished_at
mode: backfill | incremental
filter_version, chats_processed, messages_seen
candidates_hot, candidates_warm, discarded
```

## 📈 Пример вывода check_db.py

```
======================================================================
СТАТИСТИКА БАЗЫ ДАННЫХ
======================================================================

📊 ПРОГОНЫ ПАРСЕРА:
   #42 [incremental] 22.01 14:30 (12s)
      filter: v2.1 | чатов: 45 | сообщений: 234
      🔥 HOT: 8 | 🌡️ WARM: 15 | ❌ discarded: 211

📁 ЧАТЫ: 45 (активных: 45)
   - ЖК Витебский парк: 1240 сообщений, 23 HOT, 45 WARM

📨 СООБЩЕНИЯ:
   Всего: 15420
   🔥 candidate_hot: 312
   🌡️ candidate_warm: 589
   ❌ discarded: 14519

🔥 ТОП-10 АВТОРОВ (по кандидатам за 21 день):
   1. @buyer_active: 8 за 21д / 12 всего 🔄
   2. @interested_user: 5 за 21д / 5 всего
```

## 🔧 Расширение

### Добавление своих ЖК в словарь
```python
# config.py
JK_DICTIONARY = [
    ("северная долина", "Северная долина"),
    ("цветной город", "Цветной город"),
    # Добавьте свои
]
```

### Добавление сигналов
```python
# signals.py
SIGNALS_A_INTENTION = [
    # Добавьте паттерны
    r"\bваш_паттерн\w*",
]
```

## ⚠️ Ограничения

- Не использует AI/LLM — только regex-паттерны
- Не определяет "100% лид" — даёт кандидатов для ручной проверки
- Не пишет людям и не делает рассылки
- Требует ручной настройки списка чатов

## 📝 Лицензия

MIT License. Используйте на свой страх и риск.

## 🤝 Контрибьютинг

1. Fork репозитория
2. Создайте feature branch (`git checkout -b feature/amazing`)
3. Commit изменения (`git commit -m 'Add amazing feature'`)
4. Push в branch (`git push origin feature/amazing`)
5. Откройте Pull Request

---

**Совет:** начните с 2-3 чатов, проверьте качество фильтрации, затем масштабируйте.