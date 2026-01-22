#!/usr/bin/env python
# migrate_v1_to_v1.1.py
"""
Миграция базы данных с v1.0 на v1.1.
Добавляет новые колонки без потери данных.
"""
import sqlite3
import os

# Путь к базе
DB_PATH = os.path.join(os.path.dirname(__file__), "local.db")


def get_existing_columns(cursor, table_name):
    """Получить список существующих колонок в таблице."""
    cursor.execute(f"PRAGMA table_info({table_name})")
    return [row[1] for row in cursor.fetchall()]


def add_column_if_not_exists(cursor, table, column, col_type, default=None):
    """Добавить колонку если её нет."""
    existing = get_existing_columns(cursor, table)
    if column not in existing:
        default_clause = f" DEFAULT {default}" if default is not None else ""
        sql = f"ALTER TABLE {table} ADD COLUMN {column} {col_type}{default_clause}"
        print(f"  + {table}.{column}")
        cursor.execute(sql)
        return True
    return False


def migrate():
    """Выполнить миграцию."""
    if not os.path.exists(DB_PATH):
        print(f"[ERROR] База данных не найдена: {DB_PATH}")
        print("Запустите: python create_db.py")
        return False
    
    print(f"[INFO] Миграция базы: {DB_PATH}")
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    try:
        # Проверяем существование таблиц
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = [row[0] for row in cursor.fetchall()]
        print(f"[INFO] Существующие таблицы: {', '.join(tables)}")
        
        # ============================================================
        # Таблица chats
        # ============================================================
        if "chats" in tables:
            print("\n[MIGRATE] chats:")
            add_column_if_not_exists(cursor, "chats", "source_id", "VARCHAR", "NULL")
            add_column_if_not_exists(cursor, "chats", "source_type", "VARCHAR", "'group'")
        
        # ============================================================
        # Таблица parser_runs
        # ============================================================
        if "parser_runs" not in tables:
            print("\n[CREATE] parser_runs:")
            cursor.execute("""
                CREATE TABLE parser_runs (
                    id INTEGER PRIMARY KEY,
                    started_at DATETIME NOT NULL,
                    finished_at DATETIME,
                    mode VARCHAR NOT NULL,
                    filter_version VARCHAR NOT NULL DEFAULT 'v2.0',
                    parser_version VARCHAR,
                    chats_processed INTEGER DEFAULT 0,
                    messages_seen INTEGER DEFAULT 0,
                    candidates_hot INTEGER DEFAULT 0,
                    candidates_warm INTEGER DEFAULT 0,
                    discarded INTEGER DEFAULT 0,
                    skipped_duplicates INTEGER DEFAULT 0,
                    notes TEXT
                )
            """)
            cursor.execute("CREATE INDEX ix_parser_runs_id ON parser_runs (id)")
            print("  Таблица создана")
        else:
            print("\n[MIGRATE] parser_runs:")
            add_column_if_not_exists(cursor, "parser_runs", "parser_version", "VARCHAR", "NULL")
            add_column_if_not_exists(cursor, "parser_runs", "skipped_duplicates", "INTEGER", "0")
        
        # ============================================================
        # Таблица messages
        # ============================================================
        if "messages" in tables:
            print("\n[MIGRATE] messages:")
            add_column_if_not_exists(cursor, "messages", "topic_id", "INTEGER", "NULL")
            add_column_if_not_exists(cursor, "messages", "message_link", "VARCHAR", "NULL")
            add_column_if_not_exists(cursor, "messages", "sender_kind", "VARCHAR", "'user'")
            add_column_if_not_exists(cursor, "messages", "is_channel_post", "BOOLEAN", "0")
            add_column_if_not_exists(cursor, "messages", "context_text", "TEXT", "NULL")
            add_column_if_not_exists(cursor, "messages", "source_type", "VARCHAR", "NULL")
            add_column_if_not_exists(cursor, "messages", "run_id", "INTEGER", "NULL")
            
            # Создаём индексы если их нет
            try:
                cursor.execute("CREATE INDEX IF NOT EXISTS ix_message_topic_id ON messages (topic_id)")
                cursor.execute("CREATE INDEX IF NOT EXISTS ix_message_run_id ON messages (run_id)")
                cursor.execute("CREATE INDEX IF NOT EXISTS ix_message_sender_status ON messages (sender_id, status)")
                cursor.execute("CREATE INDEX IF NOT EXISTS ix_message_date_status ON messages (message_date, status)")
            except Exception as e:
                print(f"  [WARN] Индексы: {e}")
        
        # ============================================================
        # Таблица authors
        # ============================================================
        if "authors" in tables:
            print("\n[MIGRATE] authors:")
            add_column_if_not_exists(cursor, "authors", "candidate_count_7d", "INTEGER", "0")
            add_column_if_not_exists(cursor, "authors", "last_candidate_week_start", "DATETIME", "NULL")
        
        conn.commit()
        print("\n[OK] Миграция завершена успешно!")
        return True
        
    except Exception as e:
        print(f"\n[ERROR] Ошибка миграции: {e}")
        conn.rollback()
        return False
    finally:
        conn.close()


if __name__ == "__main__":
    migrate()
