import csv
import hashlib
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import List, Optional, Union, Dict

from sqlalchemy import desc, case, func
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Chat, Message, ParserRun
from app.config import PARSER_VERSION


def _resolve_exports_dir(default: str = "exports") -> Path:
    env_dir = os.getenv("EXPORT_DIR")
    if env_dir:
        return Path(env_dir).expanduser().resolve()

    cwd = Path.cwd().resolve()
    candidates = [cwd / "local.db", cwd.parent / "local.db", cwd.parent.parent / "local.db"]
    for db_path in candidates:
        if db_path.exists():
            return (db_path.parent / default).resolve()

    return (cwd / default).resolve()


TSV_COLUMNS = [
    "run_id",
    "tg_chat_id",
    "tg_message_id",
    "topic_id",
    "message_date_utc",
    "ingested_at",
    "message_link",
    "chat",
    "jk",
    "source_type",
    "sender_id",
    "username",
    "sender_kind",
    "is_channel_post",
    "status",
    "reason_category",
    "signal_score",
    "has_question",
    "matched_signals",
    "signal_count",
    "repeat_after_6h",
    "repeat_count_total",
    "author_msg_count_week",
    "author_last_seen_utc",
    "original_text",
    "context_text",
    "parser_version",
    "filter_version",
]


def _mask_username(username: Optional[str]) -> str:
    if not username:
        return ""
    if len(username) <= 3:
        return "@***"
    return f"@{username[0]}***"


def _hash_sender_id(sender_id: Optional[str]) -> str:
    if not sender_id:
        return ""
    hash_val = hashlib.sha256(sender_id.encode()).hexdigest()[:8]
    return f"u_{hash_val}"


def _sanitize_text_pii(text: Optional[str]) -> str:
    if not text:
        return ""

    text = re.sub(
        r'(?:\+7|8)[\s\-\(\)]*9\d{2}[\s\-\(\)]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}',
        '[PHONE]',
        text
    )

    text = re.sub(
        r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}',
        '[EMAIL]',
        text
    )

    text = re.sub(
        r't\.me/[a-zA-Z0-9_]+',
        '[TG_LINK]',
        text
    )

    text = re.sub(
        r'https?://[^\s]+',
        '[URL]',
        text
    )

    return text


def _fmt_dt(dt: Optional[datetime]) -> str:
    if not dt:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc).replace(microsecond=0)
    return dt.isoformat().replace("+00:00", "Z")


def _bool(v: Optional[bool]) -> str:
    return "true" if bool(v) else "false"


def _sanitize_text(s: Optional[str]) -> str:
    if not s:
        return ""
    s = s.replace("\t", " ")
    s = s.replace("\r\n", "⏎ ").replace("\r", "⏎ ").replace("\n", "⏎ ")
    return s


def _sanitize_token(s: Optional[str]) -> str:
    if not s:
        return ""
    return s.replace("\t", " ").replace("\r", " ").replace("\n", " ")


def _status_rank_expr():
    return case(
        (Message.status == "candidate_hot", 0),
        (Message.status == "candidate_warm", 1),
        (Message.status == "post_purchase", 2),
        else_=3,
    )


def _build_message_link(chat: Chat, tg_message_id: int, topic_id: Optional[int] = None) -> str:
    if not chat or not chat.username:
        return ""

    base = f"https://t.me/{chat.username}/{tg_message_id}"
    if topic_id:
        base = f"https://t.me/{chat.username}/{topic_id}/{tg_message_id}"

    return base


@dataclass
class CandidateRow:
    run_id: Optional[int]
    tg_chat_id: str
    tg_message_id: int
    topic_id: Optional[int]
    message_date: Optional[datetime]
    ingested_at: Optional[datetime]
    message_link: str
    chat: str
    jk: str
    source_type: str
    sender_id: str
    username: str
    sender_kind: str
    is_channel_post: bool
    status: str
    reason_category: str
    signal_score: float
    has_question: bool
    matched_signals: List[str]
    signal_count: int
    repeat_after_6h: bool
    repeat_count_total: int
    author_msg_count_week: int
    author_last_seen: Optional[datetime]
    original_text: str
    context_text: str
    parser_version: str
    filter_version: str


@dataclass
class AuthorSummary:
    sender_id: str
    username: str
    best_message: CandidateRow
    message_count: int
    last_seen: Optional[datetime]
    total_score: float
    chats: List[str] = field(default_factory=list)


class CandidateExporter:

    def __init__(self, session: Optional[Session] = None):
        self.session = session or get_session()

    def get_last_run(self) -> Optional[ParserRun]:
        return (
            self.session.query(ParserRun)
            .filter(ParserRun.finished_at.isnot(None))
            .order_by(desc(ParserRun.finished_at))
            .first()
        )

    def get_run_by_id(self, run_id: int) -> Optional[ParserRun]:
        return self.session.query(ParserRun).filter(ParserRun.id == run_id).first()

    def get_candidates(
            self,
            days: int = 7,
            min_score: float = 0.0,
            chat_id: Optional[int] = None,
            jk_name: Optional[str] = None,
            limit: int = 5000,
            run_id: Optional[int] = None,
            only_new_since: Optional[datetime] = None,
            exclude_not_user: bool = True,
            include_statuses: Optional[List[str]] = None,
    ) -> List[CandidateRow]:
        q = self.session.query(Message).join(Chat, Chat.id == Message.chat_id)

        if include_statuses:
            q = q.filter(Message.status.in_(include_statuses))
        else:
            q = q.filter(Message.status.in_(["candidate_hot", "candidate_warm", "post_purchase"]))

        if exclude_not_user:
            q = q.filter(Message.sender_kind == "user")
            q = q.filter(Message.is_channel_post == False)

        if min_score is not None:
            q = q.filter(Message.signal_score >= float(min_score))

        if chat_id:
            q = q.filter(Message.chat_id == chat_id)

        if jk_name:
            q = q.filter(Chat.jk_name == jk_name)

        if days:
            cutoff = datetime.now(timezone.utc) - timedelta(days=int(days))
            q = q.filter(Message.message_date >= cutoff)

        if run_id is not None:
            q = q.filter(Message.run_id == run_id)

        if only_new_since:
            q = q.filter(Message.ingested_at > only_new_since)

        q = (
            q.order_by(
                _status_rank_expr(),
                desc(Message.signal_score),
                desc(Message.ingested_at),
            )
            .limit(limit)
        )

        rows: List[CandidateRow] = []
        for m in q.all():
            chat_obj = m.chat
            chat_title = chat_obj.title if chat_obj else ""
            jk = chat_obj.jk_name if chat_obj else ""

            msg_link = _build_message_link(chat_obj, m.tg_message_id, m.topic_id)

            matched = m.matched_signals or []
            if not isinstance(matched, list):
                matched = [str(matched)]

            signal_count = len(matched)
            repeat_total = m.author_candidate_count_21d_total or 0

            context = m.context_text or ""

            rows.append(
                CandidateRow(
                    run_id=m.run_id,
                    tg_chat_id=str(m.tg_chat_id),
                    tg_message_id=m.tg_message_id,
                    topic_id=m.topic_id,
                    message_date=m.message_date,
                    ingested_at=m.ingested_at,
                    message_link=msg_link,
                    chat=str(chat_title or ""),
                    jk=str(jk or ""),
                    source_type=str(m.source_type or "group"),
                    sender_id=str(m.sender_id or ""),
                    username=str(m.username or ""),
                    sender_kind=str(m.sender_kind or "unknown"),
                    is_channel_post=bool(m.is_channel_post),
                    status=str(m.status or ""),
                    reason_category=str(m.reason_category or ""),
                    signal_score=float(m.signal_score or 0.0),
                    has_question=bool(m.has_question_mark),
                    matched_signals=[str(x) for x in matched],
                    signal_count=int(signal_count),
                    repeat_after_6h=bool(m.repeat_after_6h),
                    repeat_count_total=int(repeat_total),
                    author_msg_count_week=0,
                    author_last_seen=None,
                    original_text=str(m.text or ""),
                    context_text=context,
                    parser_version=PARSER_VERSION,
                    filter_version=str(m.filter_version or ""),
                )
            )

        return rows

    def deduplicate_by_author(
            self,
            rows: List[CandidateRow],
            period_days: int = 7
    ) -> List[AuthorSummary]:
        author_map: Dict[str, AuthorSummary] = {}

        for row in rows:
            sid = row.sender_id
            if not sid:
                continue

            if sid not in author_map:
                author_map[sid] = AuthorSummary(
                    sender_id=sid,
                    username=row.username,
                    best_message=row,
                    message_count=1,
                    last_seen=row.message_date,
                    total_score=row.signal_score,
                    chats=[row.chat] if row.chat else [],
                )
            else:
                summary = author_map[sid]
                summary.message_count += 1
                summary.total_score += row.signal_score

                if row.username and not summary.username:
                    summary.username = row.username

                if row.message_date and (not summary.last_seen or row.message_date > summary.last_seen):
                    summary.last_seen = row.message_date

                if row.signal_score > summary.best_message.signal_score:
                    summary.best_message = row

                if row.chat and row.chat not in summary.chats:
                    summary.chats.append(row.chat)

        summaries = sorted(
            author_map.values(),
            key=lambda x: x.total_score,
            reverse=True
        )

        return summaries

    def export_tsv(
            self,
            out_dir: Optional[str] = None,
            run_id: Union[str, int] = "LAST",
            days: int = 7,
            min_score: float = 0.0,
            chat_id: Optional[int] = None,
            jk_name: Optional[str] = None,
            limit: int = 5000,
            only_new: bool = True,
            only_new_since: Optional[datetime] = None,
            sanitize: bool = False,
            deduplicate: bool = False,
    ) -> str:
        out_path = Path(out_dir).expanduser().resolve() if out_dir else _resolve_exports_dir("exports")
        out_path.mkdir(parents=True, exist_ok=True)

        run_obj: Optional[ParserRun] = None
        if run_id == "LAST":
            run_obj = self.get_last_run()
        elif isinstance(run_id, int):
            run_obj = self.get_run_by_id(run_id)

        filter_run_id: Optional[int] = None
        if only_new and run_obj:
            filter_run_id = run_obj.id

        today = datetime.now(timezone.utc).date().isoformat()
        run_tag = f"{filter_run_id:03d}" if filter_run_id is not None else str(run_id)

        suffix = ""
        if sanitize:
            suffix += "_sanitized"
        if deduplicate:
            suffix += "_dedup"

        filename = f"candidates_{today}_run_{run_tag}{suffix}.tsv"
        file_path = (out_path / filename).resolve()

        rows = self.get_candidates(
            days=days,
            min_score=min_score,
            chat_id=chat_id,
            jk_name=jk_name,
            limit=limit,
            run_id=filter_run_id,
            only_new_since=(only_new_since if (only_new and filter_run_id is None) else None),
        )

        if deduplicate:
            summaries = self.deduplicate_by_author(rows, period_days=days)
            rows = [s.best_message for s in summaries]
            for i, s in enumerate(summaries):
                rows[i].author_msg_count_week = s.message_count
                rows[i].author_last_seen = s.last_seen

        with open(file_path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
            writer.writerow(TSV_COLUMNS)

            for r in rows:
                if sanitize:
                    username = _mask_username(r.username)
                    sender_id = _hash_sender_id(r.sender_id)
                    original_text = _sanitize_text_pii(r.original_text)
                    context_text = _sanitize_text_pii(r.context_text)
                else:
                    username = r.username
                    sender_id = r.sender_id
                    original_text = r.original_text
                    context_text = r.context_text

                writer.writerow([
                    str(r.run_id or ""),
                    _sanitize_token(r.tg_chat_id),
                    str(r.tg_message_id),
                    str(r.topic_id or ""),
                    _fmt_dt(r.message_date),
                    _fmt_dt(r.ingested_at),
                    _sanitize_token(r.message_link),
                    _sanitize_token(r.chat),
                    _sanitize_token(r.jk),
                    _sanitize_token(r.source_type),
                    _sanitize_token(sender_id),
                    _sanitize_token(username),
                    _sanitize_token(r.sender_kind),
                    _bool(r.is_channel_post),
                    _sanitize_token(r.status),
                    _sanitize_token(r.reason_category),
                    str(r.signal_score),
                    _bool(r.has_question),
                    _sanitize_token("|".join(_sanitize_token(x) for x in r.matched_signals)),
                    str(r.signal_count),
                    _bool(r.repeat_after_6h),
                    str(r.repeat_count_total),
                    str(r.author_msg_count_week),
                    _fmt_dt(r.author_last_seen),
                    _sanitize_text(original_text),
                    _sanitize_text(context_text),
                    _sanitize_token(r.parser_version),
                    _sanitize_token(r.filter_version),
                ])

        print(f"[EXPORT] TSV saved: {file_path}")
        print(
            f"[EXPORT] rows: {len(rows)} (only_new={only_new}, run_filter={filter_run_id}, sanitize={sanitize}, dedup={deduplicate})")
        return str(file_path)

    def export_authors_summary(
            self,
            out_dir: Optional[str] = None,
            days: int = 7,
            limit: int = 500,
            sanitize: bool = False,
    ) -> str:
        out_path = Path(out_dir).expanduser().resolve() if out_dir else _resolve_exports_dir("exports")
        out_path.mkdir(parents=True, exist_ok=True)

        rows = self.get_candidates(days=days, limit=limit * 5)
        summaries = self.deduplicate_by_author(rows, period_days=days)[:limit]

        today = datetime.now(timezone.utc).date().isoformat()
        suffix = "_sanitized" if sanitize else ""
        filename = f"authors_summary_{today}{suffix}.tsv"
        file_path = (out_path / filename).resolve()

        columns = [
            "sender_id", "username", "message_count", "total_score",
            "last_seen_utc", "chats", "best_status", "best_text"
        ]

        with open(file_path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
            writer.writerow(columns)

            for s in summaries:
                if sanitize:
                    sender_id = _hash_sender_id(s.sender_id)
                    username = _mask_username(s.username)
                    best_text = _sanitize_text_pii(s.best_message.original_text)
                else:
                    sender_id = s.sender_id
                    username = s.username
                    best_text = s.best_message.original_text

                writer.writerow([
                    _sanitize_token(sender_id),
                    _sanitize_token(username),
                    str(s.message_count),
                    str(round(s.total_score, 2)),
                    _fmt_dt(s.last_seen),
                    _sanitize_token("|".join(s.chats)),
                    _sanitize_token(s.best_message.status),
                    _sanitize_text(best_text)[:200],
                ])

        print(f"[EXPORT] Authors summary saved: {file_path}")
        print(f"[EXPORT] authors: {len(summaries)}")
        return str(file_path)


if __name__ == "__main__":
    import sys

    exporter = CandidateExporter()

    args = sys.argv[1:]

    sanitize = "--sanitize" in args
    deduplicate = "--dedup" in args

    if "authors" in args:
        exporter.export_authors_summary(sanitize=sanitize)
    else:
        exporter.export_tsv(
            run_id="LAST",
            only_new=True,
            limit=5000,
            sanitize=sanitize,
            deduplicate=deduplicate,
        )