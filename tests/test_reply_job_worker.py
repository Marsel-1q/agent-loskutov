from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from assistant_loskutov.bitrix.service import BitrixService
from assistant_loskutov.core.settings import Settings
from assistant_loskutov.db.models import Conversation, Message, ReplyJob
from assistant_loskutov.services.reply_scheduler_service import (
    REPLY_JOB_DONE,
    REPLY_JOB_FAILED,
    REPLY_JOB_PENDING,
    REPLY_JOB_PROCESSING,
    REPLY_JOB_RETRY,
)
from assistant_loskutov.workers.reply_job_worker import ReplyJobWorker


def _worker_settings(**overrides) -> Settings:
    defaults = {
        "reply_worker_poll_seconds": 1.0,
        "reply_worker_max_attempts": 5,
        "reply_worker_lock_timeout_seconds": 90,
        "reply_retry_schedule_seconds": "1,2,3",
        "reply_debounce_enabled": True,
        "reply_debounce_seconds": 15,
        "reply_early_flush_seconds": 5,
        "reply_max_wait_seconds": 60,
    }
    defaults.update(overrides)
    return Settings(_env_file=None, **defaults)


class _BitrixCommentOkLeadUpdateFail(BitrixService):
    def __init__(self) -> None:
        pass

    def add_timeline_comment(self, *, entity_type: str, entity_id: str, comment: str, hidden: bool = True):  # type: ignore[override]
        return 777

    def update_lead_fields(self, *, lead_id: str, fields: dict):  # type: ignore[override]
        raise RuntimeError("lead.update failed for test")


def test_worker_processes_due_job_to_done(db_sessionmaker):
    now = datetime.now(UTC)
    with db_sessionmaker() as db:
        conversation = Conversation(openline_chat_id="chat-worker-1")
        db.add(conversation)
        db.flush()

        job = ReplyJob(
            conversation_id=conversation.id,
            status=REPLY_JOB_PENDING,
            window_started_at=now - timedelta(seconds=5),
            last_message_at=now - timedelta(seconds=5),
            due_at=now - timedelta(seconds=1),
            max_due_at=now + timedelta(seconds=50),
            message_count=1,
            facts_json={},
        )
        db.add(job)
        db.flush()

        db.add(
            Message(
                conversation_id=conversation.id,
                reply_job_id=job.id,
                direction="in",
                text="Здравствуйте, хочу на ОГЭ по математике",
            )
        )
        db.commit()
        job_id = job.id

    worker = ReplyJobWorker(
        session_factory=db_sessionmaker,
        settings=_worker_settings(),
        kb_service=None,
        llm_service=None,
        bitrix_service=None,
    )
    stats = worker.run_once()
    assert stats.claimed == 1
    assert stats.completed == 1

    with db_sessionmaker() as db:
        saved_job = db.scalar(select(ReplyJob).where(ReplyJob.id == job_id).limit(1))
        assert saved_job is not None
        assert saved_job.status == REPLY_JOB_DONE
        assert saved_job.draft_message_id is not None
        out_draft = db.scalar(select(Message).where(Message.id == saved_job.draft_message_id).limit(1))
        assert out_draft is not None
        assert out_draft.direction == "out_draft"
        assert out_draft.reply_job_id == job_id


def test_worker_retries_job_on_error(db_sessionmaker):
    now = datetime.now(UTC)
    with db_sessionmaker() as db:
        conversation = Conversation(openline_chat_id="chat-worker-2")
        db.add(conversation)
        db.flush()
        job = ReplyJob(
            conversation_id=conversation.id,
            status=REPLY_JOB_PENDING,
            window_started_at=now - timedelta(seconds=5),
            last_message_at=now - timedelta(seconds=5),
            due_at=now - timedelta(seconds=1),
            max_due_at=now + timedelta(seconds=50),
            message_count=0,
            facts_json={},
        )
        db.add(job)
        db.commit()
        job_id = job.id

    worker = ReplyJobWorker(
        session_factory=db_sessionmaker,
        settings=_worker_settings(reply_worker_max_attempts=3, reply_retry_schedule_seconds="10,30,60"),
        kb_service=None,
        llm_service=None,
        bitrix_service=None,
    )
    stats = worker.run_once()
    assert stats.claimed == 1
    assert stats.retried == 1

    with db_sessionmaker() as db:
        saved_job = db.scalar(select(ReplyJob).where(ReplyJob.id == job_id).limit(1))
        assert saved_job is not None
        assert saved_job.status == REPLY_JOB_RETRY
        assert saved_job.attempts == 1
        assert saved_job.last_error


def test_worker_marks_failed_after_max_attempts(db_sessionmaker):
    now = datetime.now(UTC)
    with db_sessionmaker() as db:
        conversation = Conversation(openline_chat_id="chat-worker-3")
        db.add(conversation)
        db.flush()
        job = ReplyJob(
            conversation_id=conversation.id,
            status=REPLY_JOB_PENDING,
            window_started_at=now - timedelta(seconds=5),
            last_message_at=now - timedelta(seconds=5),
            due_at=now - timedelta(seconds=1),
            max_due_at=now + timedelta(seconds=50),
            message_count=0,
            facts_json={},
        )
        db.add(job)
        db.commit()
        job_id = job.id

    worker = ReplyJobWorker(
        session_factory=db_sessionmaker,
        settings=_worker_settings(reply_worker_max_attempts=1, alerts_webhook_url=None),
        kb_service=None,
        llm_service=None,
        bitrix_service=None,
    )
    stats = worker.run_once()
    assert stats.claimed == 1
    assert stats.failed == 1

    with db_sessionmaker() as db:
        saved_job = db.scalar(select(ReplyJob).where(ReplyJob.id == job_id).limit(1))
        assert saved_job is not None
        assert saved_job.status == REPLY_JOB_FAILED
        assert saved_job.attempts == 1
        assert saved_job.last_error


def test_worker_requeues_stale_processing_job(db_sessionmaker):
    now = datetime.now(UTC)
    with db_sessionmaker() as db:
        conversation = Conversation(openline_chat_id="chat-worker-4")
        db.add(conversation)
        db.flush()
        job = ReplyJob(
            conversation_id=conversation.id,
            status=REPLY_JOB_PROCESSING,
            window_started_at=now - timedelta(seconds=120),
            last_message_at=now - timedelta(seconds=120),
            due_at=now - timedelta(seconds=60),
            max_due_at=now + timedelta(seconds=50),
            message_count=1,
            facts_json={},
            attempts=1,
            locked_by="other-worker",
            locked_at=now - timedelta(seconds=120),
        )
        db.add(job)
        db.commit()
        job_id = job.id

    worker = ReplyJobWorker(
        session_factory=db_sessionmaker,
        settings=_worker_settings(reply_worker_lock_timeout_seconds=30, reply_retry_schedule_seconds="10"),
        kb_service=None,
        llm_service=None,
        bitrix_service=None,
    )
    worker.run_once()

    with db_sessionmaker() as db:
        saved_job = db.scalar(select(ReplyJob).where(ReplyJob.id == job_id).limit(1))
        assert saved_job is not None
        assert saved_job.status == REPLY_JOB_RETRY
        assert saved_job.locked_by is None
        assert saved_job.locked_at is None


def test_worker_marks_done_when_comment_published_but_lead_update_failed(db_sessionmaker):
    now = datetime.now(UTC)
    with db_sessionmaker() as db:
        conversation = Conversation(openline_chat_id="chat-worker-5", lead_id="123")
        db.add(conversation)
        db.flush()
        job = ReplyJob(
            conversation_id=conversation.id,
            status=REPLY_JOB_PENDING,
            window_started_at=now - timedelta(seconds=5),
            last_message_at=now - timedelta(seconds=5),
            due_at=now - timedelta(seconds=1),
            max_due_at=now + timedelta(seconds=50),
            message_count=1,
            facts_json={},
        )
        db.add(job)
        db.flush()
        db.add(
            Message(
                conversation_id=conversation.id,
                reply_job_id=job.id,
                direction="in",
                text="Здравствуйте",
            )
        )
        db.commit()
        job_id = job.id

    settings = _worker_settings(
        bitrix_lead_field_state="UF_STATE",
        bitrix_lead_stage_updates_enabled=False,
    )
    worker = ReplyJobWorker(
        session_factory=db_sessionmaker,
        settings=settings,
        kb_service=None,
        llm_service=None,
        bitrix_service=_BitrixCommentOkLeadUpdateFail(),
    )
    stats = worker.run_once()
    assert stats.claimed == 1
    assert stats.completed == 1
    assert stats.retried == 0

    with db_sessionmaker() as db:
        saved_job = db.scalar(select(ReplyJob).where(ReplyJob.id == job_id).limit(1))
        assert saved_job is not None
        assert saved_job.status == REPLY_JOB_DONE
