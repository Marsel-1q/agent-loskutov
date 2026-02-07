from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from assistant_loskutov.core.settings import Settings
from assistant_loskutov.db.models import Conversation, Message, ReplyJob
from assistant_loskutov.services.reply_scheduler_service import (
    REPLY_JOB_PENDING,
    schedule_reply_job,
)


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        reply_debounce_seconds=15,
        reply_early_flush_seconds=5,
        reply_max_wait_seconds=60,
    )


def _naive_utc(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def test_schedule_creates_new_reply_job(db_sessionmaker):
    settings = _settings()
    now = datetime(2026, 2, 6, 12, 0, tzinfo=UTC)

    with db_sessionmaker() as db:
        conversation = Conversation(openline_chat_id="chat-1")
        db.add(conversation)
        db.flush()
        inbound = Message(conversation_id=conversation.id, direction="in", text="Здравствуйте")
        db.add(inbound)
        db.flush()

        job = schedule_reply_job(
            db,
            conversation=conversation,
            inbound_message=inbound,
            incoming_text=inbound.text,
            settings=settings,
            now=now,
        )
        db.commit()

        assert job.status == REPLY_JOB_PENDING
        assert job.message_count == 1
        assert inbound.reply_job_id == job.id
        assert job.window_started_at == _naive_utc(now)
        assert job.last_message_at == _naive_utc(now)
        assert job.due_at == _naive_utc(now + timedelta(seconds=15))
        assert job.max_due_at == _naive_utc(now + timedelta(seconds=60))


def test_schedule_second_message_shifts_due_at(db_sessionmaker):
    settings = _settings()
    t0 = datetime(2026, 2, 6, 12, 0, tzinfo=UTC)
    t1 = t0 + timedelta(seconds=7)

    with db_sessionmaker() as db:
        conversation = Conversation(openline_chat_id="chat-2")
        db.add(conversation)
        db.flush()

        first = Message(conversation_id=conversation.id, direction="in", text="Привет")
        db.add(first)
        db.flush()
        job = schedule_reply_job(
            db,
            conversation=conversation,
            inbound_message=first,
            incoming_text=first.text,
            settings=settings,
            now=t0,
        )

        second = Message(conversation_id=conversation.id, direction="in", text="Хочу записаться")
        db.add(second)
        db.flush()
        same_job = schedule_reply_job(
            db,
            conversation=conversation,
            inbound_message=second,
            incoming_text=second.text,
            settings=settings,
            now=t1,
        )
        db.commit()

        assert same_job.id == job.id
        assert same_job.message_count == 2
        assert same_job.due_at == _naive_utc(t1 + timedelta(seconds=15))
        assert second.reply_job_id == job.id


def test_schedule_early_flush_when_facts_are_complete(db_sessionmaker):
    settings = _settings()
    t0 = datetime(2026, 2, 6, 12, 0, tzinfo=UTC)
    t1 = t0 + timedelta(seconds=4)

    with db_sessionmaker() as db:
        conversation = Conversation(openline_chat_id="chat-3")
        db.add(conversation)
        db.flush()

        first = Message(conversation_id=conversation.id, direction="in", text="Здравствуйте")
        db.add(first)
        db.flush()
        job = schedule_reply_job(
            db,
            conversation=conversation,
            inbound_message=first,
            incoming_text=first.text,
            settings=settings,
            now=t0,
        )

        second = Message(conversation_id=conversation.id, direction="in", text="по ОГЭ математика")
        db.add(second)
        db.flush()
        updated = schedule_reply_job(
            db,
            conversation=conversation,
            inbound_message=second,
            incoming_text=second.text,
            settings=settings,
            now=t1,
        )
        db.commit()

        assert updated.id == job.id
        assert updated.facts_json.get("exam_type") == "ОГЭ"
        assert updated.facts_json.get("subject") == "математика"
        assert updated.due_at == _naive_utc(t1 + timedelta(seconds=5))


def test_schedule_respects_max_wait_limit(db_sessionmaker):
    settings = _settings()
    t0 = datetime(2026, 2, 6, 12, 0, tzinfo=UTC)
    t_last = t0 + timedelta(seconds=59)

    with db_sessionmaker() as db:
        conversation = Conversation(openline_chat_id="chat-4")
        db.add(conversation)
        db.flush()

        first = Message(conversation_id=conversation.id, direction="in", text="Привет")
        db.add(first)
        db.flush()
        job = schedule_reply_job(
            db,
            conversation=conversation,
            inbound_message=first,
            incoming_text=first.text,
            settings=settings,
            now=t0,
        )

        second = Message(conversation_id=conversation.id, direction="in", text="по ОГЭ математика")
        db.add(second)
        db.flush()
        updated = schedule_reply_job(
            db,
            conversation=conversation,
            inbound_message=second,
            incoming_text=second.text,
            settings=settings,
            now=t_last,
        )
        db.commit()

        assert updated.id == job.id
        assert updated.max_due_at == _naive_utc(t0 + timedelta(seconds=60))
        assert updated.due_at == _naive_utc(t0 + timedelta(seconds=60))

        persisted = db.scalar(select(ReplyJob).where(ReplyJob.id == updated.id).limit(1))
        assert persisted is not None
        assert persisted.message_count == 2
