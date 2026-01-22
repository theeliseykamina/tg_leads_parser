# app/models.py
"""
Модели SQLAlchemy для TG Leads Parser.
v1.1 - добавлены поля для воспроизводимости и дедупликации.
"""
from datetime import datetime, timezone
from sqlalchemy import (
    Column, Integer, String, DateTime, Boolean, Float, 
    ForeignKey, Text, JSON, UniqueConstraint, Index
)
from sqlalchemy.orm import relationship
from .db import Base


def utc_now():
    """Возвращает текущее время в UTC с timezone info."""
    return datetime.now(timezone.utc)


class Chat(Base):
    """Telegram-группа/чат для парсинга."""
    __tablename__ = "chats"

    id = Column(Integer, primary_key=True, index=True)
    tg_chat_id = Column(String, unique=True, index=True, nullable=False)
    title = Column(String, nullable=True)
    username = Column(String, nullable=True)  # @username
    link = Column(String, nullable=True)      # полная ссылка
    jk_name = Column(String, nullable=True)   # название ЖК
    category = Column(String, nullable=True)  # jk / mortgage / general
    
    # v1.1: тип источника и идентификатор из sources.yaml
    source_id = Column(String, nullable=True, index=True)  # id из sources.yaml
    source_type = Column(String, nullable=True)  # group / discussion / channel
    
    # Для инкрементального парсинга
    last_parsed_message_id = Column(Integer, nullable=True)
    last_parsed_date = Column(DateTime(timezone=True), nullable=True)
    
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), default=utc_now)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    messages = relationship("Message", back_populates="chat", cascade="all, delete-orphan")


class ParserRun(Base):
    """Журнал прогонов парсера. Каждый запуск = одна запись."""
    __tablename__ = "parser_runs"

    id = Column(Integer, primary_key=True, index=True)
    started_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    
    mode = Column(String, nullable=False)  # backfill / incremental
    filter_version = Column(String, nullable=False, default="v2.0")
    
    # v1.1: версия парсера
    parser_version = Column(String, nullable=True)
    
    # Статистика прогона
    chats_processed = Column(Integer, default=0)
    messages_seen = Column(Integer, default=0)
    candidates_hot = Column(Integer, default=0)
    candidates_warm = Column(Integer, default=0)
    discarded = Column(Integer, default=0)
    
    # v1.1: статистика по дедупликации
    skipped_duplicates = Column(Integer, default=0)
    
    notes = Column(Text, nullable=True)
    
    messages = relationship("Message", back_populates="parser_run")


class Message(Base):
    """Сообщение из Telegram."""
    __tablename__ = "messages"
    
    __table_args__ = (
        UniqueConstraint('tg_chat_id', 'tg_message_id', name='uix_chat_message'),
        Index('ix_message_sender_status', 'sender_id', 'status'),
        Index('ix_message_date_status', 'message_date', 'status'),
    )

    id = Column(Integer, primary_key=True, index=True)
    
    # ============================================================================
    # ИДЕНТИФИКАТОРЫ (v1.1: обязательные для воспроизводимости)
    # ============================================================================
    tg_message_id = Column(Integer, index=True, nullable=False)
    tg_chat_id = Column(String, index=True, nullable=False)
    chat_id = Column(Integer, ForeignKey("chats.id"), nullable=False)
    
    # v1.1: топик для форум-групп
    topic_id = Column(Integer, nullable=True, index=True)
    
    # v1.1: ссылка на сообщение (для публичных чатов)
    message_link = Column(String, nullable=True)
    
    # Связь с прогоном
    run_id = Column(Integer, ForeignKey("parser_runs.id"), nullable=True, index=True)
    
    # ============================================================================
    # ДАТЫ (v1.1: критически важно различать)
    # ============================================================================
    message_date = Column(DateTime(timezone=True), nullable=False, index=True)  # когда написано
    ingested_at = Column(DateTime(timezone=True), default=utc_now, index=True)  # когда попало в БД
    
    # ============================================================================
    # АВТОР (v1.1: добавлены sender_kind, is_channel_post)
    # ============================================================================
    sender_id = Column(String, index=True, nullable=True)
    username = Column(String, nullable=True, index=True)
    first_name = Column(String, nullable=True)
    last_name = Column(String, nullable=True)
    is_bot = Column(Boolean, default=False)
    
    # v1.1: тип отправителя
    sender_kind = Column(String, default="unknown")  # user / channel / bot / unknown
    is_channel_post = Column(Boolean, default=False)  # сообщение от имени канала
    
    # ============================================================================
    # ТЕКСТ (v1.1: разделены original_text и context_text)
    # ============================================================================
    text = Column(Text, nullable=True)  # оригинальный текст сообщения
    text_normalized = Column(Text, nullable=True)
    has_question_mark = Column(Boolean, default=False)
    
    # v1.1: контекст отдельно от основного текста
    context_text = Column(Text, nullable=True)  # текст reply-сообщения
    
    # ============================================================================
    # PRE-FILTER РЕЗУЛЬТАТЫ
    # ============================================================================
    status = Column(String, default="raw", index=True)  # raw/candidate_hot/candidate_warm/post_purchase/discarded/not_user/junk
    reason_category = Column(String, nullable=True)     # причина статуса
    filter_version = Column(String, nullable=True)      # версия фильтра
    
    matched_signals = Column(JSON, nullable=True)
    signal_groups = Column(JSON, nullable=True)  # {A: [...], B: [...], ...}
    signal_score = Column(Float, default=0.0)
    
    # ============================================================================
    # ПРИВЯЗКА К ЖК
    # ============================================================================
    residential_complex = Column(String, nullable=True, index=True)
    
    # ============================================================================
    # ПОВТОРЯЕМОСТЬ АВТОРА
    # ============================================================================
    author_candidate_count_21d_in_chat = Column(Integer, nullable=True)
    author_candidate_count_21d_total = Column(Integer, nullable=True)
    author_last_candidate_date = Column(DateTime(timezone=True), nullable=True)
    repeat_after_6h = Column(Boolean, default=False)  # апгрейд по повторяемости
    
    # ============================================================================
    # СЛУЖЕБНОЕ
    # ============================================================================
    is_forwarded = Column(Boolean, default=False)
    reply_to_msg_id = Column(Integer, nullable=True, index=True)
    
    # v1.1: source_type из конфига
    source_type = Column(String, nullable=True)  # group / discussion / channel
    
    chat = relationship("Chat", back_populates="messages")
    parser_run = relationship("ParserRun", back_populates="messages")


class Author(Base):
    """Агрегированные данные по автору."""
    __tablename__ = "authors"

    id = Column(Integer, primary_key=True, index=True)
    sender_id = Column(String, unique=True, index=True, nullable=False)
    username_last = Column(String, nullable=True, index=True)  # последний известный
    first_name = Column(String, nullable=True)
    last_name = Column(String, nullable=True)
    
    # Временные метки
    first_seen = Column(DateTime(timezone=True), nullable=True)
    last_seen = Column(DateTime(timezone=True), nullable=True)
    last_candidate_date = Column(DateTime(timezone=True), nullable=True)
    
    # Статистика
    total_messages = Column(Integer, default=0)
    candidate_count_total = Column(Integer, default=0)
    candidate_count_21d = Column(Integer, default=0)
    
    # v1.1: статистика за неделю
    candidate_count_7d = Column(Integer, default=0)
    last_candidate_week_start = Column(DateTime(timezone=True), nullable=True)
    
    # Повторяемость
    repeat_after_6h = Column(Boolean, default=False)
    repeat_after_24h = Column(Boolean, default=False)
    
    # Чаты
    chats_seen = Column(JSON, nullable=True)
    
    created_at = Column(DateTime(timezone=True), default=utc_now)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)
