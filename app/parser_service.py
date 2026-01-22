import asyncio
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Dict, Union

from telethon import TelegramClient
from telethon.tl.types import User, Channel, Chat as TgChat, PeerChannel
from telethon.tl import functions
from telethon.errors import RPCError, FloodWaitError

from app.config import (
    TG_API_ID, TG_API_HASH, TG_SESSION_NAME,
    CHAT_CONFIGS, DAYS_LIMIT, MIN_MESSAGE_LENGTH,
    INITIAL_BACKFILL_LIMIT, JK_DICTIONARY, PARSER_VERSION
)
from app.db import get_session
from app.models import Chat, Message, Author, ParserRun
from app.signals import (
    analyze_message, detect_jk_from_text,
    is_forwarded_news, is_spam_message, normalize_text,
    FILTER_VERSION
)


def ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


class TelegramParser:
    MAX_RETRIES = 3
    RETRY_DELAY = 5

    def __init__(self):
        self.client: Optional[TelegramClient] = None
        self.session = None
        self.current_run: Optional[ParserRun] = None
        self._entity_cache: Dict[str, any] = {}

    async def start(self):
        self.client = TelegramClient(TG_SESSION_NAME, int(TG_API_ID), TG_API_HASH)
        await self.client.start()
        print("[INFO] Telegram клиент запущен")

    async def stop(self):
        if self.client:
            await self.client.disconnect()
            print("[INFO] Telegram клиент остановлен")

    def get_db_session(self):
        if not self.session:
            self.session = get_session()
        return self.session

    def close_db_session(self):
        if self.session:
            self.session.close()
            self.session = None

    async def get_or_create_chat(self, chat_config: Dict) -> Optional[Chat]:
        session = self.get_db_session()
        identifier = chat_config["identifier"]

        for attempt in range(self.MAX_RETRIES):
            try:
                entity = await self.client.get_entity(identifier)
                break
            except FloodWaitError as e:
                print(f"[WARN] FloodWait: ждём {e.seconds} секунд")
                await asyncio.sleep(e.seconds)
            except RPCError as e:
                if attempt < self.MAX_RETRIES - 1:
                    print(f"[WARN] Ретрай {attempt + 1}/{self.MAX_RETRIES} для {identifier}: {e}")
                    await asyncio.sleep(self.RETRY_DELAY)
                else:
                    print(f"[ERROR] Не удалось получить чат {identifier}: {e}")
                    return None

        tg_chat_id = str(entity.id)

        chat = session.query(Chat).filter_by(tg_chat_id=tg_chat_id).first()

        if not chat:
            chat = Chat(
                tg_chat_id=tg_chat_id,
                title=getattr(entity, "title", None),
                username=getattr(entity, "username", None),
                link=identifier if isinstance(identifier, str) else None,
                category=chat_config.get("category"),
                jk_name=chat_config.get("jk_name"),
                source_id=chat_config.get("id"),
                source_type=chat_config.get("source_type", "group"),
                is_active=True,
            )
            session.add(chat)
            session.commit()
            session.refresh(chat)
            print(f"[INFO] Создан новый чат в БД: {chat.title}")
        else:
            chat.title = getattr(entity, "title", chat.title)
            chat.username = getattr(entity, "username", chat.username)
            chat.category = chat_config.get("category", chat.category)
            chat.jk_name = chat_config.get("jk_name", chat.jk_name)
            chat.source_id = chat_config.get("id", chat.source_id)
            chat.source_type = chat_config.get("source_type", chat.source_type)
            session.commit()

        self._entity_cache[tg_chat_id] = entity

        return chat

    def get_cutoff_date(self) -> datetime:
        return datetime.now(timezone.utc) - timedelta(days=DAYS_LIMIT)

    async def fetch_messages(
            self,
            chat: Chat,
            limit: int = INITIAL_BACKFILL_LIMIT,
            min_id: int = 0,
            reply_to: int = None
    ) -> List[Dict]:
        messages = []
        cutoff_date = self.get_cutoff_date()

        entity = self._entity_cache.get(chat.tg_chat_id)
        if not entity:
            try:
                entity = await self.client.get_entity(int(chat.tg_chat_id))
                self._entity_cache[chat.tg_chat_id] = entity
            except RPCError as e:
                print(f"[ERROR] Не удалось получить entity для {chat.title}: {e}")
                return messages

        topic_info = f" (топик {reply_to})" if reply_to else ""
        print(f"[INFO] Читаем сообщения из: {chat.title}{topic_info}")

        count = 0
        skipped = 0

        try:
            async for msg in self.client.iter_messages(
                    entity,
                    limit=limit,
                    min_id=min_id,
                    reply_to=reply_to
            ):
                if msg.date and msg.date.replace(tzinfo=timezone.utc) < cutoff_date:
                    print(f"[INFO] Достигнута граница {DAYS_LIMIT} дней, прекращаем")
                    break

                if not msg.message:
                    skipped += 1
                    continue

                sender_data = await self._extract_sender_data(msg)

                if sender_data.get("is_bot"):
                    skipped += 1
                    continue

                reply_to_msg_id = None
                if msg.reply_to and hasattr(msg.reply_to, 'reply_to_msg_id'):
                    reply_to_msg_id = msg.reply_to.reply_to_msg_id

                messages.append({
                    "tg_message_id": msg.id,
                    "tg_chat_id": chat.tg_chat_id,
                    "chat_id": chat.id,
                    "date": msg.date,
                    "text": msg.message,
                    "sender_id": sender_data.get("sender_id"),
                    "username": sender_data.get("username"),
                    "first_name": sender_data.get("first_name"),
                    "last_name": sender_data.get("last_name"),
                    "is_bot": sender_data.get("is_bot", False),
                    "sender_kind": sender_data.get("sender_kind", "unknown"),
                    "is_channel_post": sender_data.get("is_channel_post", False),
                    "is_forwarded": msg.forward is not None,
                    "topic_id": reply_to,
                    "reply_to_msg_id": reply_to_msg_id,
                })
                count += 1

        except FloodWaitError as e:
            print(f"[WARN] FloodWait при чтении {chat.title}: ждём {e.seconds} сек")
            await asyncio.sleep(e.seconds)
        except Exception as e:
            print(f"[ERROR] Ошибка при чтении сообщений из {chat.title}: {e}")
            import traceback
            traceback.print_exc()

        print(f"[INFO] {chat.title}{topic_info}: получено {count}, пропущено {skipped}")
        return messages

    async def _extract_sender_data(self, msg) -> Dict:
        data = {
            "sender_id": None,
            "username": None,
            "first_name": None,
            "last_name": None,
            "is_bot": False,
            "sender_kind": "unknown",
            "is_channel_post": False,
        }

        if msg.sender_id:
            data["sender_id"] = str(msg.sender_id)

        sender = msg.sender

        if sender:
            if isinstance(sender, User):
                data["username"] = sender.username
                data["first_name"] = sender.first_name
                data["last_name"] = sender.last_name
                data["is_bot"] = sender.bot
                data["sender_kind"] = "bot" if sender.bot else "user"
            elif isinstance(sender, Channel):
                data["username"] = sender.username
                data["sender_kind"] = "channel"
                data["is_channel_post"] = True
            elif hasattr(sender, "username"):
                data["username"] = sender.username

        if msg.post:
            data["is_channel_post"] = True
            if data["sender_kind"] == "unknown":
                data["sender_kind"] = "channel"

        return data

    def _build_message_link(self, chat: Chat, tg_message_id: int, topic_id: Optional[int] = None) -> str:
        if not chat or not chat.username:
            return ""

        if topic_id:
            return f"https://t.me/{chat.username}/{topic_id}/{tg_message_id}"
        return f"https://t.me/{chat.username}/{tg_message_id}"

    def process_message(self, msg_data: Dict, chat: Chat) -> Optional[Message]:
        session = self.get_db_session()

        exists = session.query(Message).filter_by(
            tg_chat_id=msg_data["tg_chat_id"],
            tg_message_id=msg_data["tg_message_id"]
        ).first()

        if exists:
            return None

        text = msg_data["text"]
        sender_kind = msg_data.get("sender_kind", "unknown")
        is_channel_post = msg_data.get("is_channel_post", False)

        if sender_kind != "user" or is_channel_post:
            return self._save_not_user(msg_data, chat)

        if is_forwarded_news(text, msg_data.get("is_forwarded", False)):
            return self._save_discarded(msg_data, chat, "forwarded_news")

        if is_spam_message(text):
            return self._save_discarded(msg_data, chat, "spam")

        text_for_analysis = text
        context_text = None

        if len(text) < 100 and msg_data.get("reply_to_msg_id"):
            context_text = self.get_reply_context(msg_data, chat)
            if context_text:
                text_for_analysis = f"[Контекст: {context_text}] {text}"

        analysis = analyze_message(text_for_analysis)

        jk_name = chat.jk_name
        if not jk_name:
            jk_name = detect_jk_from_text(text, JK_DICTIONARY)

        status = analysis["status"]
        reason = analysis["reason_category"]

        msg_date = msg_data["date"]
        if msg_date.tzinfo is None:
            msg_date = msg_date.replace(tzinfo=timezone.utc)

        cutoff = self.get_cutoff_date()
        if msg_date < cutoff:
            status = "discarded"
            reason = "old_message"

        signal_groups = {
            "A": analysis.get("signals_a", []),
            "B": analysis.get("signals_b", []),
            "C": analysis.get("signals_c", []),
            "D": analysis.get("signals_d", []),
            "E": analysis.get("signals_e", []),
            "weak": analysis.get("signals_weak", []),
        }

        message_link = self._build_message_link(chat, msg_data["tg_message_id"], msg_data.get("topic_id"))

        message = Message(
            tg_message_id=msg_data["tg_message_id"],
            tg_chat_id=msg_data["tg_chat_id"],
            chat_id=msg_data["chat_id"],
            topic_id=msg_data.get("topic_id"),
            message_link=message_link,
            run_id=self.current_run.id if self.current_run else None,
            message_date=msg_date,
            ingested_at=datetime.now(timezone.utc),
            sender_id=msg_data.get("sender_id"),
            username=msg_data.get("username"),
            first_name=msg_data.get("first_name"),
            last_name=msg_data.get("last_name"),
            is_bot=msg_data.get("is_bot", False),
            sender_kind=sender_kind,
            is_channel_post=is_channel_post,
            text=text,
            text_normalized=analysis["text_normalized"],
            has_question_mark=analysis["has_question_mark"],
            context_text=context_text,
            status=status,
            reason_category=reason,
            filter_version=FILTER_VERSION,
            matched_signals=analysis["matched_signals"],
            signal_groups=signal_groups,
            signal_score=analysis["signal_score"],
            residential_complex=jk_name,
            is_forwarded=msg_data.get("is_forwarded", False),
            reply_to_msg_id=msg_data.get("reply_to_msg_id"),
            source_type=chat.source_type,
        )

        session.add(message)
        return message

    def _save_not_user(self, msg_data: Dict, chat: Chat) -> Message:
        session = self.get_db_session()

        msg_date = msg_data["date"]
        if msg_date.tzinfo is None:
            msg_date = msg_date.replace(tzinfo=timezone.utc)

        message = Message(
            tg_message_id=msg_data["tg_message_id"],
            tg_chat_id=msg_data["tg_chat_id"],
            chat_id=msg_data["chat_id"],
            topic_id=msg_data.get("topic_id"),
            run_id=self.current_run.id if self.current_run else None,
            message_date=msg_date,
            ingested_at=datetime.now(timezone.utc),
            sender_id=msg_data.get("sender_id"),
            username=msg_data.get("username"),
            sender_kind=msg_data.get("sender_kind", "unknown"),
            is_channel_post=msg_data.get("is_channel_post", False),
            text=msg_data["text"],
            status="not_user",
            reason_category=msg_data.get("sender_kind", "unknown"),
            filter_version=FILTER_VERSION,
            is_forwarded=msg_data.get("is_forwarded", False),
            source_type=chat.source_type,
        )

        session.add(message)
        return message

    def _save_discarded(self, msg_data: Dict, chat: Chat, reason: str) -> Message:
        session = self.get_db_session()

        msg_date = msg_data["date"]
        if msg_date.tzinfo is None:
            msg_date = msg_date.replace(tzinfo=timezone.utc)

        message = Message(
            tg_message_id=msg_data["tg_message_id"],
            tg_chat_id=msg_data["tg_chat_id"],
            chat_id=msg_data["chat_id"],
            topic_id=msg_data.get("topic_id"),
            run_id=self.current_run.id if self.current_run else None,
            message_date=msg_date,
            ingested_at=datetime.now(timezone.utc),
            sender_id=msg_data.get("sender_id"),
            username=msg_data.get("username"),
            sender_kind=msg_data.get("sender_kind", "unknown"),
            is_channel_post=msg_data.get("is_channel_post", False),
            text=msg_data["text"],
            status="discarded",
            reason_category=reason,
            filter_version=FILTER_VERSION,
            is_forwarded=msg_data.get("is_forwarded", False),
            reply_to_msg_id=msg_data.get("reply_to_msg_id"),
            source_type=chat.source_type,
        )

        session.add(message)
        return message

    def calculate_author_stats(self, message: Message):
        if message.status not in ("candidate_hot", "candidate_warm") or not message.sender_id:
            return

        session = self.get_db_session()
        cutoff = self.get_cutoff_date()

        count_in_chat = session.query(Message).filter(
            Message.sender_id == message.sender_id,
            Message.chat_id == message.chat_id,
            Message.status.in_(["candidate_hot", "candidate_warm"]),
            Message.message_date >= cutoff,
            Message.id != message.id
        ).count()

        count_total = session.query(Message).filter(
            Message.sender_id == message.sender_id,
            Message.status.in_(["candidate_hot", "candidate_warm"]),
            Message.message_date >= cutoff,
            Message.id != message.id
        ).count()

        last_candidate = session.query(Message).filter(
            Message.sender_id == message.sender_id,
            Message.status.in_(["candidate_hot", "candidate_warm"]),
            Message.id != message.id
        ).order_by(Message.message_date.desc()).first()

        message.author_candidate_count_21d_in_chat = count_in_chat
        message.author_candidate_count_21d_total = count_total
        message.author_last_candidate_date = last_candidate.message_date if last_candidate else None

        if last_candidate and message.message_date and last_candidate.message_date:
            msg_date = ensure_utc(message.message_date)
            last_date = ensure_utc(last_candidate.message_date)
            time_diff = msg_date - last_date
            hours_diff = time_diff.total_seconds() / 3600

            if hours_diff >= 6:
                message.repeat_after_6h = True

                if message.status == "candidate_warm":
                    message.status = "candidate_hot"
                    message.reason_category = (message.reason_category or "") + "_upgraded_by_repeat"

    def update_author_record(self, message: Message):
        if not message.sender_id:
            return

        session = self.get_db_session()
        cutoff = self.get_cutoff_date()
        week_ago = datetime.now(timezone.utc) - timedelta(days=7)

        author = session.query(Author).filter_by(sender_id=message.sender_id).first()

        if not author:
            for obj in session.new:
                if isinstance(obj, Author) and obj.sender_id == message.sender_id:
                    author = obj
                    break

        if not author:
            author = Author(
                sender_id=message.sender_id,
                username_last=message.username,
                first_name=message.first_name,
                last_name=message.last_name,
                total_messages=0,
                candidate_count_total=0,
                candidate_count_21d=0,
                candidate_count_7d=0,
                chats_seen=[],
            )
            session.add(author)

        if message.username:
            author.username_last = message.username
        if message.first_name:
            author.first_name = message.first_name
        if message.last_name:
            author.last_name = message.last_name

        author.total_messages = (author.total_messages or 0) + 1

        if message.status in ("candidate_hot", "candidate_warm"):
            author.candidate_count_total = (author.candidate_count_total or 0) + 1
            author.last_candidate_date = message.message_date

            if message.repeat_after_6h:
                author.repeat_after_6h = True

        msg_date = ensure_utc(message.message_date)
        first_seen = ensure_utc(author.first_seen)
        last_seen = ensure_utc(author.last_seen)

        if not first_seen or msg_date < first_seen:
            author.first_seen = msg_date

        if not last_seen or msg_date > last_seen:
            author.last_seen = msg_date

        chats = author.chats_seen or []
        if message.chat_id not in chats:
            chats.append(message.chat_id)
            author.chats_seen = chats

        count_21d = session.query(Message).filter(
            Message.sender_id == message.sender_id,
            Message.status.in_(["candidate_hot", "candidate_warm"]),
            Message.message_date >= cutoff
        ).count()
        author.candidate_count_21d = count_21d

        count_7d = session.query(Message).filter(
            Message.sender_id == message.sender_id,
            Message.status.in_(["candidate_hot", "candidate_warm"]),
            Message.message_date >= week_ago
        ).count()
        author.candidate_count_7d = count_7d

    async def get_forum_topics(self, chat_id: int) -> List[Dict]:
        try:
            entity = await self.client.get_entity(chat_id)

            if not getattr(entity, 'forum', False):
                return []

            try:
                result = await self.client(functions.channels.GetForumTopicsRequest(
                    channel=entity,
                    offset_date=None,
                    offset_id=0,
                    offset_topic=0,
                    limit=100
                ))

                topics = []
                for topic in result.topics:
                    topics.append({
                        "id": topic.id,
                        "title": getattr(topic, 'title', f'Topic {topic.id}'),
                    })

                return topics
            except AttributeError:
                print(f"[WARN] Версия Telethon не поддерживает GetForumTopicsRequest")
                return []

        except Exception as e:
            print(f"[WARN] Не удалось получить топики: {e}")
            return []

    async def parse_chat(self, chat_config: Dict, mode: str = "backfill") -> Dict:
        session = self.get_db_session()
        stats = {"fetched": 0, "saved": 0, "hot": 0, "warm": 0, "discarded": 0, "duplicates": 0, "not_user": 0}

        topic_id = chat_config.get("topic_id")

        chat = await self.get_or_create_chat(chat_config)
        if not chat:
            return stats

        if mode == "incremental" and chat.last_parsed_message_id:
            min_id = chat.last_parsed_message_id
            limit = 500
            print(f"[INFO] Инкрементальная загрузка с min_id={min_id}")
        else:
            min_id = 0
            limit = INITIAL_BACKFILL_LIMIT
            print(f"[INFO] Полная загрузка (backfill), limit={limit}")

        if topic_id:
            result = await self._parse_messages(chat, limit, min_id, topic_id, session)
            for k, v in result.items():
                stats[k] += v
        else:
            topics = await self.get_forum_topics(int(chat.tg_chat_id))

            if topics:
                print(f"[INFO] Найдено {len(topics)} топиков в {chat.title}")
                for topic in topics:
                    print(f"[INFO] Парсим топик: {topic['title']} (id={topic['id']})")
                    result = await self._parse_messages(chat, limit, min_id, topic['id'], session)
                    for k, v in result.items():
                        stats[k] += v
            else:
                result = await self._parse_messages(chat, limit, min_id, None, session)
                for k, v in result.items():
                    stats[k] += v

        return stats

    async def _parse_messages(
            self,
            chat: Chat,
            limit: int,
            min_id: int,
            topic_id: Optional[int],
            session
    ) -> Dict:
        stats = {"fetched": 0, "saved": 0, "hot": 0, "warm": 0, "discarded": 0, "duplicates": 0, "not_user": 0}

        messages_data = await self.fetch_messages(
            chat,
            limit=limit,
            min_id=min_id,
            reply_to=topic_id
        )

        if not messages_data:
            topic_info = f" (топик {topic_id})" if topic_id else ""
            print(f"[INFO] Нет новых сообщений в {chat.title}{topic_info}")
            return stats

        stats["fetched"] = len(messages_data)
        max_message_id = chat.last_parsed_message_id or 0

        for msg_data in messages_data:
            message = self.process_message(msg_data, chat)

            if message is None:
                stats["duplicates"] += 1
                continue

            stats["saved"] += 1

            if message.status == "candidate_hot":
                stats["hot"] += 1
                self.calculate_author_stats(message)
            elif message.status == "candidate_warm":
                stats["warm"] += 1
                self.calculate_author_stats(message)
                if message.status == "candidate_hot":
                    stats["hot"] += 1
                    stats["warm"] -= 1
            elif message.status == "not_user":
                stats["not_user"] += 1
            else:
                stats["discarded"] += 1

            if message.sender_kind == "user":
                self.update_author_record(message)

            if msg_data["tg_message_id"] > max_message_id:
                max_message_id = msg_data["tg_message_id"]

        chat.last_parsed_message_id = max_message_id
        chat.last_parsed_date = datetime.now(timezone.utc)

        session.commit()

        topic_info = f" (топик {topic_id})" if topic_id else ""
        print(f"[INFO] {chat.title}{topic_info}: "
              f"fetched={stats['fetched']}, saved={stats['saved']}, "
              f"hot={stats['hot']}, warm={stats['warm']}, "
              f"discarded={stats['discarded']}, duplicates={stats['duplicates']}")

        return stats

    def start_run(self, mode: str) -> ParserRun:
        session = self.get_db_session()

        run = ParserRun(
            started_at=datetime.now(timezone.utc),
            mode=mode,
            filter_version=FILTER_VERSION,
            parser_version=PARSER_VERSION,
        )
        session.add(run)
        session.commit()

        self.current_run = run
        print(f"[INFO] Начат прогон #{run.id} (mode={mode}, parser={PARSER_VERSION}, filter={FILTER_VERSION})")
        return run

    def finish_run(self, chats_processed: int, messages_seen: int,
                   candidates_hot: int, candidates_warm: int, discarded: int,
                   duplicates: int = 0):
        if not self.current_run:
            return

        session = self.get_db_session()

        self.current_run.finished_at = datetime.now(timezone.utc)
        self.current_run.chats_processed = chats_processed
        self.current_run.messages_seen = messages_seen
        self.current_run.candidates_hot = candidates_hot
        self.current_run.candidates_warm = candidates_warm
        self.current_run.discarded = discarded
        self.current_run.skipped_duplicates = duplicates

        session.commit()

        print(f"[INFO] Прогон #{self.current_run.id} завершён: "
              f"seen={messages_seen}, hot={candidates_hot}, warm={candidates_warm}, "
              f"discarded={discarded}, duplicates={duplicates}")

    async def parse_all_chats(self, mode: str = "backfill"):
        print(f"[INFO] Начинаем парсинг {len(CHAT_CONFIGS)} источников в режиме {mode}")

        self.start_run(mode)

        total_stats = {"fetched": 0, "saved": 0, "hot": 0, "warm": 0, "discarded": 0, "duplicates": 0}
        chats_processed = 0

        for chat_config in CHAT_CONFIGS:
            try:
                stats = await self.parse_chat(chat_config, mode=mode)
                for k, v in stats.items():
                    if k in total_stats:
                        total_stats[k] += v
                chats_processed += 1
            except FloodWaitError as e:
                print(f"[WARN] FloodWait: ждём {e.seconds} секунд")
                await asyncio.sleep(e.seconds)
            except Exception as e:
                source_id = chat_config.get('id', chat_config.get('identifier', 'unknown'))
                print(f"[ERROR] Ошибка при парсинге {source_id}: {e}")
                import traceback
                traceback.print_exc()

        self.finish_run(
            chats_processed=chats_processed,
            messages_seen=total_stats["fetched"],
            candidates_hot=total_stats["hot"],
            candidates_warm=total_stats["warm"],
            discarded=total_stats["discarded"],
            duplicates=total_stats["duplicates"],
        )

        print("[INFO] Парсинг завершён")

    def get_reply_context(self, msg_data: Dict, chat: Chat) -> Optional[str]:
        reply_to_id = msg_data.get("reply_to_msg_id")
        if not reply_to_id:
            return None

        session = self.get_db_session()

        original = session.query(Message).filter(
            Message.tg_chat_id == msg_data["tg_chat_id"],
            Message.tg_message_id == reply_to_id
        ).first()

        if original and original.text:
            return original.text[:500]

        return None


async def run_backfill():
    parser = TelegramParser()
    try:
        await parser.start()
        await parser.parse_all_chats(mode="backfill")
    finally:
        parser.close_db_session()
        await parser.stop()


async def run_incremental():
    parser = TelegramParser()
    try:
        await parser.start()
        await parser.parse_all_chats(mode="incremental")
    finally:
        parser.close_db_session()
        await parser.stop()


if __name__ == "__main__":
    import sys

    mode = sys.argv[1] if len(sys.argv) > 1 else "backfill"

    if mode == "incremental":
        asyncio.run(run_incremental())
    else:
        asyncio.run(run_backfill())