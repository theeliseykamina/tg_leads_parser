#!/usr/bin/env python
# check_db.py - статистика базы данных
"""
Скрипт для просмотра статистики базы данных.
Показывает прогоны, чаты, сообщения и кандидатов.
"""
from datetime import datetime, timedelta, timezone
from sqlalchemy import func

from app.db import get_session
from app.models import Chat, Message, Author, ParserRun


def check_db():
    """Вывести статистику по базе данных."""
    session = get_session()
    
    print("=" * 70)
    print("СТАТИСТИКА БАЗЫ ДАННЫХ")
    print("=" * 70)
    
    # Последние прогоны
    print(f"\n📊 ПРОГОНЫ ПАРСЕРА:")
    runs = session.query(ParserRun).order_by(ParserRun.started_at.desc()).limit(5).all()
    
    if runs:
        for run in runs:
            duration = ""
            if run.finished_at and run.started_at:
                delta = run.finished_at - run.started_at
                duration = f" ({delta.seconds}s)"
            
            parser_ver = run.parser_version or "?"
            filter_ver = run.filter_version or "?"
            
            print(f"   #{run.id} [{run.mode}] {run.started_at.strftime('%d.%m %H:%M')}{duration}")
            print(f"      parser: {parser_ver} | filter: {filter_ver}")
            print(f"      чатов: {run.chats_processed} | сообщений: {run.messages_seen}")
            print(f"      🔥 HOT: {run.candidates_hot} | 🌡️ WARM: {run.candidates_warm} | ❌ discarded: {run.discarded}")
            if run.skipped_duplicates:
                print(f"      📋 duplicates: {run.skipped_duplicates}")
    else:
        print("   Нет записей о прогонах")
    
    # Чаты
    chats_count = session.query(Chat).count()
    active_chats = session.query(Chat).filter_by(is_active=True).count()
    print(f"\n📁 ЧАТЫ: {chats_count} (активных: {active_chats})")
    
    for chat in session.query(Chat).all():
        msg_count = session.query(Message).filter_by(chat_id=chat.id).count()
        hot_count = session.query(Message).filter_by(chat_id=chat.id, status="candidate_hot").count()
        warm_count = session.query(Message).filter_by(chat_id=chat.id, status="candidate_warm").count()
        source_type = chat.source_type or "group"
        print(f"   - {chat.title or chat.tg_chat_id} [{source_type}]: {msg_count} сообщений, {hot_count} HOT, {warm_count} WARM")
    
    # Сообщения
    print(f"\n📨 СООБЩЕНИЯ:")
    total_messages = session.query(Message).count()
    
    status_counts = session.query(
        Message.status, 
        func.count(Message.id)
    ).group_by(Message.status).all()
    
    print(f"   Всего: {total_messages}")
    for status, count in status_counts:
        emoji_map = {
            "candidate_hot": "🔥",
            "candidate_warm": "🌡️",
            "post_purchase": "📦",
            "not_user": "🤖",
            "discarded": "❌",
            "junk": "🗑️",
        }
        emoji = emoji_map.get(status, "•")
        print(f"   {emoji} {status}: {count}")
    
    # Статистика по sender_kind
    print(f"\n👤 ТИПЫ ОТПРАВИТЕЛЕЙ:")
    sender_kinds = session.query(
        Message.sender_kind,
        func.count(Message.id)
    ).group_by(Message.sender_kind).all()
    
    for kind, count in sender_kinds:
        kind_label = kind or "unknown"
        print(f"   {kind_label}: {count}")
    
    # Новые лиды (по ingested_at)
    last_run = session.query(ParserRun).order_by(ParserRun.finished_at.desc()).first()
    if last_run and last_run.finished_at:
        prev_run = session.query(ParserRun).filter(
            ParserRun.id != last_run.id
        ).order_by(ParserRun.finished_at.desc()).first()
        
        if prev_run and prev_run.finished_at:
            new_leads = session.query(Message).filter(
                Message.status.in_(["candidate_hot", "candidate_warm"]),
                Message.ingested_at > prev_run.finished_at
            ).count()
            print(f"\n   🆕 Новых лидов с прошлого прогона: {new_leads}")
    
    # Авторы
    print(f"\n👤 АВТОРЫ:")
    authors_count = session.query(Author).count()
    authors_with_candidates = session.query(Author).filter(Author.candidate_count_total > 0).count()
    authors_repeat = session.query(Author).filter(Author.repeat_after_6h == True).count()
    print(f"   Всего: {authors_count}")
    print(f"   С кандидатами: {authors_with_candidates}")
    print(f"   С повторяемостью (6h+): {authors_repeat}")
    
    # Топ авторов
    top_authors = session.query(Author).filter(
        Author.candidate_count_total > 0
    ).order_by(Author.candidate_count_21d.desc()).limit(10).all()
    
    if top_authors:
        print(f"\n🔥 ТОП-10 АВТОРОВ (по кандидатам за 21 день):")
        for i, author in enumerate(top_authors, 1):
            username = f"@{author.username_last}" if author.username_last else f"id:{author.sender_id}"
            repeat_mark = " 🔄" if author.repeat_after_6h else ""
            week_count = author.candidate_count_7d or 0
            print(f"   {i}. {username}: {author.candidate_count_21d} за 21д ({week_count} за 7д) / {author.candidate_count_total} всего{repeat_mark}")
    
    # Последние HOT
    print(f"\n📝 ПОСЛЕДНИЕ 5 HOT КАНДИДАТОВ:")
    recent_hot = session.query(Message).filter(
        Message.status == "candidate_hot",
        Message.sender_kind == "user"
    ).order_by(Message.ingested_at.desc()).limit(5).all()
    
    for msg in recent_hot:
        username = f"@{msg.username}" if msg.username else f"id:{msg.sender_id}"
        chat = session.query(Chat).get(msg.chat_id)
        chat_name = chat.title if chat else "?"
        repeat_mark = " 🔄" if msg.repeat_after_6h else ""
        
        print(f"\n   🔥 [{msg.message_date.strftime('%d.%m %H:%M')}] {username} в {chat_name}{repeat_mark}")
        print(f"   Score: {msg.signal_score:.1f} | Reason: {msg.reason_category}")
        text_preview = (msg.text[:100] + "...") if len(msg.text or "") > 100 else msg.text
        print(f"   Текст: {text_preview}")
        if msg.message_link:
            print(f"   Ссылка: {msg.message_link}")
    
    # Последние WARM
    print(f"\n📝 ПОСЛЕДНИЕ 3 WARM КАНДИДАТА:")
    recent_warm = session.query(Message).filter(
        Message.status == "candidate_warm",
        Message.sender_kind == "user"
    ).order_by(Message.ingested_at.desc()).limit(3).all()
    
    for msg in recent_warm:
        username = f"@{msg.username}" if msg.username else f"id:{msg.sender_id}"
        chat = session.query(Chat).get(msg.chat_id)
        chat_name = chat.title if chat else "?"
        
        print(f"\n   🌡️ [{msg.message_date.strftime('%d.%m %H:%M')}] {username} в {chat_name}")
        print(f"   Score: {msg.signal_score:.1f} | Reason: {msg.reason_category}")
        text_preview = (msg.text[:80] + "...") if len(msg.text or "") > 80 else msg.text
        print(f"   Текст: {text_preview}")
    
    session.close()
    print("\n" + "=" * 70)


if __name__ == "__main__":
    check_db()
