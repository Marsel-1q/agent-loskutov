from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from assistant_loskutov.core.settings import Settings
from assistant_loskutov.db.models import Conversation, Message, ReplyJob
from assistant_loskutov.dialog.facts import extract_facts

REPLY_JOB_PENDING = "PENDING"
REPLY_JOB_PROCESSING = "PROCESSING"
REPLY_JOB_RETRY = "RETRY"
REPLY_JOB_DONE = "DONE"
REPLY_JOB_FAILED = "FAILED"


def _now_utc() -> datetime:
    return datetime.now(UTC)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _is_early_flush_ready(facts: dict[str, str]) -> bool:
    exam_type = facts.get("exam_type")
    subject = facts.get("subject")
    return bool(isinstance(exam_type, str) and exam_type.strip() and isinstance(subject, str) and subject.strip())


def _compute_due_at(
    *,
    now: datetime,
    facts: dict[str, str],
    max_due_at: datetime,
    settings: Settings,
) -> datetime:
    now_utc = _as_utc(now)
    max_due_at_utc = _as_utc(max_due_at)
    base_seconds = settings.reply_debounce_seconds
    if _is_early_flush_ready(facts):
        base_seconds = settings.reply_early_flush_seconds
    due_at = now_utc + timedelta(seconds=max(0, base_seconds))
    return min(due_at, max_due_at_utc)


def schedule_reply_job(
    db: Session,
    *,
    conversation: Conversation,
    inbound_message: Message,
    incoming_text: str,
    settings: Settings,
    now: datetime | None = None,
) -> ReplyJob:
    current_time = now or _now_utc()

    locked_conversation = db.scalar(
        select(Conversation)
        .where(Conversation.id == conversation.id)
        .with_for_update()
        .limit(1)
    )
    if locked_conversation is None:
        raise RuntimeError(f"Conversation not found for scheduling reply job: {conversation.id}")

    job = db.scalar(
        select(ReplyJob)
        .where(
            ReplyJob.conversation_id == locked_conversation.id,
            ReplyJob.status.in_([REPLY_JOB_PENDING, REPLY_JOB_RETRY]),
        )
        .order_by(ReplyJob.created_at.desc())
        .with_for_update()
        .limit(1)
    )

    incoming_facts = extract_facts(incoming_text)

    if job is None:
        max_due_at = current_time + timedelta(seconds=max(0, settings.reply_max_wait_seconds))
        facts = dict(incoming_facts)
        due_at = _compute_due_at(
            now=current_time,
            facts=facts,
            max_due_at=max_due_at,
            settings=settings,
        )
        job = ReplyJob(
            conversation_id=locked_conversation.id,
            status=REPLY_JOB_PENDING,
            window_started_at=current_time,
            last_message_at=current_time,
            due_at=due_at,
            max_due_at=max_due_at,
            message_count=1,
            facts_json=facts,
            attempts=0,
        )
        db.add(job)
        db.flush()
    else:
        facts = dict(job.facts_json or {})
        facts.update(incoming_facts)
        job.facts_json = facts
        job.last_message_at = current_time
        job.message_count = int(job.message_count or 0) + 1
        job.due_at = _compute_due_at(
            now=current_time,
            facts=facts,
            max_due_at=job.max_due_at,
            settings=settings,
        )
        job.status = REPLY_JOB_PENDING
        job.locked_by = None
        job.locked_at = None
        job.last_error = None

    inbound_message.reply_job_id = job.id
    db.flush()
    return job
