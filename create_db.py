# create_db.py
"""Создание/пересоздание базы данных."""
from app.db import engine, Base
from app import models  # важно импортнуть, чтобы таблицы зарегистрировались


def init_db(drop_existing: bool = False):
    """
    Инициализировать базу данных.
    
    Args:
        drop_existing: если True, удалит существующие таблицы
    """
    if drop_existing:
        print("Удаляем существующие таблицы...")
        Base.metadata.drop_all(bind=engine)
    
    print("Создаём таблицы...")
    Base.metadata.create_all(bind=engine)
    print("База данных готова!")
    
    # Показываем список таблиц
    from sqlalchemy import inspect
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    print(f"Таблицы: {', '.join(tables)}")


if __name__ == "__main__":
    import sys
    
    drop = "--drop" in sys.argv or "-d" in sys.argv
    
    if drop:
        confirm = input("Вы уверены, что хотите удалить все данные? (yes/no): ")
        if confirm.lower() != "yes":
            print("Отменено")
            sys.exit(0)
    
    init_db(drop_existing=drop)
