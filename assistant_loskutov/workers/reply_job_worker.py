from __future__ import annotations

import logging
import os
import socket
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Callable

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from assistant_loskutov.bitrix.events import NormalizedBitrixEvent
from assistant_loskutov.bitrix.service import BitrixService
from assistant_loskutov.core.deps import get_bitrix_service, get_kb_service, get_llm_service
from assistant_loskutov.core.settings import Settings, get_settings
from assistant_loskutov.db.models import Conversation, Message, ReplyJob
from assistant_loskutov.db.session import SessionLocal
from assistant_loskutov.kb.service import KnowledgeBaseService
from assistant_loskutov.llm.openai_service import OpenAIService
from assistant_loskutov.services.bitrix_publish_service import publish_draft_to_bitrix
from assistant_loskutov.services.history_sync_service import sync_bitrix_history
from assistant_loskutov.services.reply_generation_service import build_generation_meta, generate_reply_draft
from assistant_loskutov.services.reply_scheduler_service import (
    REPLY_JOB_DONE,
    REPLY_JOB_FAILED,
    REPLY_JOB_PENDING,
    REPLY_JOB_PROCESSING,
    REPLY_JOB_RETRY,
)

logger = logging.getLogger(__name__)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


@dataclass(frozen=True)
class WorkerStats:
    claimed: int
    completed: int
    retried: int
    failed: int


def parse_retry_schedule(value: str) -> list[int]:
    schedule: list[int] = []
    for chunk in value.split(","):
        piece = chunk.strip()
        if not piece:
            continue
        if piece.isdigit():
            delay = int(piece)
            if delay > 0:
                schedule.append(delay)
    return schedule or [10, 30, 120, 300, 600]


class ReplyJobWorker:
    def __init__(
        self,
        *,
        session_factory: sessionmaker,
        settings: Settings,
        kb_service: KnowledgeBaseService | None,
        llm_service: OpenAIService | None,
        bitrix_service: BitrixService | None,
        alert_client_factory: Callable[[], httpx.Client] | None = None,
        worker_id: str | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._kb_service = kb_service
        self._llm_service = llm_service
        self._bitrix_service = bitrix_service
        self._retry_schedule = parse_retry_schedule(settings.reply_retry_schedule_seconds)
        self._worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}"
        self._alert_client_factory = alert_client_factory or (lambda: httpx.Client(timeout=5.0))

    def retry_delay_for(self, attempts: int) -> int:
        index = max(0, attempts - 1)
        if index >= len(self._retry_schedule):
            return self._retry_schedule[-1]
        return self._retry_schedule[index]

    def _requeue_stale_processing_jobs(self, db: Session, now: datetime) -> int:
        stale_before = now - timedelta(seconds=max(1, self._settings.reply_worker_lock_timeout_seconds))
        stale_jobs = db.scalars(
            select(ReplyJob)
            .where(
                ReplyJob.status == REPLY_JOB_PROCESSING,
                ReplyJob.locked_at.is_not(None),
                ReplyJob.locked_at < stale_before,
            )
            .with_for_update(skip_locked=True)
        ).all()
        for job in stale_jobs:
            delay = self.retry_delay_for(max(1, int(job.attempts or 1)))
            job.status = REPLY_JOB_RETRY
            job.due_at = now + timedelta(seconds=delay)
            job.locked_by = None
            job.locked_at = None
            job.last_error = "Worker lock timeout exceeded"
        return len(stale_jobs)

    def _claim_due_jobs(self, db: Session, now: datetime, limit: int = 20) -> list[str]:
        due_jobs = db.scalars(
            select(ReplyJob)
            .where(
                ReplyJob.status.in_([REPLY_JOB_PENDING, REPLY_JOB_RETRY]),
                ReplyJob.due_at <= now,
            )
            .order_by(ReplyJob.due_at.asc())
            .with_for_update(skip_locked=True)
            .limit(limit)
        ).all()
        claimed_ids: list[str] = []
        for job in due_jobs:
            job.status = REPLY_JOB_PROCESSING
            job.locked_by = self._worker_id
            job.locked_at = now
            job.attempts = int(job.attempts or 0) + 1
            claimed_ids.append(job.id)
        return claimed_ids

    def _load_history_without_current_batch(self, db: Session, *, conversation_id: str, job_id: str) -> list[tuple[str, str]]:
        rows = db.execute(
            select(Message.direction, Message.text)
            .where(
                Message.conversation_id == conversation_id,
                ~(
                    (Message.reply_job_id == job_id)
                    & (Message.direction == "in")
                ),
            )
            .order_by(Message.created_at.desc())
            .limit(15)
        ).all()
        return [(row[0], row[1]) for row in reversed(rows)]

    def _mark_job_retry_or_failed(
        self,
        *,
        job_id: str,
        error: Exception,
    ) -> tuple[bool, int, str]:
        error_text = str(error)
        with self._session_factory() as db:
            now = datetime.now(UTC)
            job = db.scalar(
                select(ReplyJob)
                .where(ReplyJob.id == job_id)
                .with_for_update()
                .limit(1)
            )
            if job is None:
                db.rollback()
                return False, 0, error_text

            attempts = int(job.attempts or 0)
            if attempts < self._settings.reply_worker_max_attempts:
                delay = self.retry_delay_for(max(1, attempts))
                job.status = REPLY_JOB_RETRY
                job.due_at = now + timedelta(seconds=delay)
            else:
                job.status = REPLY_JOB_FAILED
            job.last_error = error_text
            job.locked_by = None
            job.locked_at = None
            db.commit()
            return job.status == REPLY_JOB_FAILED, attempts, error_text

    def _send_alert(self, *, job_id: str, conversation_id: str, attempts: int, error_text: str) -> None:
        logger.error(
            "ALERT reply_job_failed job_id=%s conversation_id=%s attempts=%s error=%s",
            job_id,
            conversation_id,
            attempts,
            error_text,
        )
        if not self._settings.alerts_webhook_url:
            return

        payload = {
            "event": "reply_job_failed",
            "job_id": job_id,
            "conversation_id": conversation_id,
            "attempts": attempts,
            "error": error_text,
            "timestamp": datetime.now(UTC).isoformat(),
        }
        try:
            with self._alert_client_factory() as client:
                response = client.post(self._settings.alerts_webhook_url, json=payload)
                response.raise_for_status()
        except Exception:  # noqa: BLE001
            logger.exception("Failed to send alert webhook for reply job %s", job_id)

    def _process_job(self, *, job_id: str) -> tuple[bool, bool]:
        with self._session_factory() as db:
            now = datetime.now(UTC)
            job = db.scalar(
                select(ReplyJob)
                .where(ReplyJob.id == job_id)
                .with_for_update()
                .limit(1)
            )
            if job is None:
                db.rollback()
                return False, False
            if job.status != REPLY_JOB_PROCESSING:
                db.rollback()
                return False, False

            conversation = db.scalar(
                select(Conversation)
                .where(Conversation.id == job.conversation_id)
                .with_for_update()
                .limit(1)
            )
            if conversation is None:
                raise RuntimeError(f"Reply job conversation not found: {job.conversation_id}")

            inbound_messages = db.scalars(
                select(Message)
                .where(
                    Message.reply_job_id == job.id,
                    Message.direction == "in",
                )
                .order_by(Message.created_at.asc())
            ).all()
            if not inbound_messages:
                raise RuntimeError(f"Reply job has no inbound messages: {job.id}")

            aggregated_text = "\n".join(message.text for message in inbound_messages if message.text.strip()).strip()
            if not aggregated_text:
                raise RuntimeError(f"Reply job contains empty inbound batch: {job.id}")

            event = NormalizedBitrixEvent(
                openline_chat_id=conversation.openline_chat_id,
                text=aggregated_text,
                external_message_id=inbound_messages[-1].external_message_id,
                lead_id=conversation.lead_id,
                source=conversation.source,
                author_id=None,
                is_external=True,
            )
            history_payload: dict[str, str] = {}
            conversation_meta = conversation.meta if isinstance(conversation.meta, dict) else {}
            openlines_user_code = conversation_meta.get("openlines_user_code")
            if isinstance(openlines_user_code, str) and openlines_user_code.strip():
                history_payload["openlines_user_code"] = openlines_user_code.strip()
            try:
                sync_bitrix_history(
                    db=db,
                    conversation=conversation,
                    event=event,
                    payload=history_payload,
                    bitrix_service=self._bitrix_service,
                    timeout_seconds=self._settings.bitrix_timeout_seconds,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to fetch Bitrix chat history in worker for job %s: %s", job.id, exc)

            history = self._load_history_without_current_batch(
                db,
                conversation_id=conversation.id,
                job_id=job.id,
            )

            crm_entity_type = conversation.meta.get("crm_entity_type") if isinstance(conversation.meta, dict) else None
            crm_entity_id = conversation.meta.get("crm_entity_id") if isinstance(conversation.meta, dict) else None
            generation_meta = build_generation_meta(
                conversation=conversation,
                crm_entity_type=crm_entity_type if isinstance(crm_entity_type, str) else None,
                crm_entity_id=crm_entity_id if isinstance(crm_entity_id, str) else None,
                bitrix_service=self._bitrix_service,
            )

            generated = generate_reply_draft(
                db,
                conversation=conversation,
                incoming_text=aggregated_text,
                history=history,
                source=conversation.source,
                meta=generation_meta,
                kb_service=self._kb_service,
                llm_service=self._llm_service,
                reply_job=job,
            )

            publish_result = publish_draft_to_bitrix(
                bitrix_service=self._bitrix_service,
                settings=self._settings,
                conversation=conversation,
                draft_text=generated.draft.draft_text,
                incoming_text=aggregated_text,
                handoff_reason=generated.handoff_reason,
                previous_state=generated.previous_state,
                crm_entity_type=crm_entity_type if isinstance(crm_entity_type, str) else None,
                crm_entity_id=crm_entity_id if isinstance(crm_entity_id, str) else None,
            )
            # Lead already taken by a manager — skip silently
            if publish_result.skipped_assigned_lead:
                logger.info("Reply job %s skipped — lead assigned to manager", job.id)
                job.status = REPLY_JOB_DONE
                job.locked_by = None
                job.locked_at = None
                job.last_error = None
                job.draft_message_id = generated.draft_message.id
                db.commit()
                return True, False
            # Retry only when comment publish itself failed.
            if not publish_result.bitrix_published and publish_result.bitrix_error:
                raise RuntimeError(publish_result.bitrix_error)
            if publish_result.bitrix_error and publish_result.bitrix_published:
                logger.warning(
                    "Reply job %s published comment but got non-fatal Bitrix update error: %s",
                    job.id,
                    publish_result.bitrix_error,
                )

            window_started_at_utc = _as_utc(job.window_started_at)
            batch_size = len(inbound_messages)

            job.status = REPLY_JOB_DONE
            job.locked_by = None
            job.locked_at = None
            job.last_error = None
            job.draft_message_id = generated.draft_message.id
            job.bitrix_comment_id = publish_result.bitrix_comment_id
            db.commit()

            latency_ms = int((datetime.now(UTC) - window_started_at_utc).total_seconds() * 1000)
            logger.info(
                "reply_job_batch_size=%s reply_job_end_to_end_latency_ms=%s job_id=%s conversation_id=%s",
                batch_size,
                max(0, latency_ms),
                job.id,
                conversation.id,
            )
            return True, False

    def run_once(self, *, limit: int = 20) -> WorkerStats:
        now = datetime.now(UTC)
        with self._session_factory() as db:
            self._requeue_stale_processing_jobs(db, now)
            claimed_ids = self._claim_due_jobs(db, now, limit=limit)
            db.commit()

        completed = 0
        retried = 0
        failed = 0
        for job_id in claimed_ids:
            try:
                ok, _already_done = self._process_job(job_id=job_id)
                if ok:
                    completed += 1
            except Exception as exc:  # noqa: BLE001
                is_failed, attempts, error_text = self._mark_job_retry_or_failed(job_id=job_id, error=exc)
                if is_failed:
                    failed += 1
                    with self._session_factory() as db:
                        conversation_id = db.scalar(
                            select(ReplyJob.conversation_id).where(ReplyJob.id == job_id).limit(1)
                        )
                    self._send_alert(
                        job_id=job_id,
                        conversation_id=conversation_id or "-",
                        attempts=attempts,
                        error_text=error_text,
                    )
                else:
                    retried += 1

        with self._session_factory() as db:
            pending_count = db.scalar(
                select(func.count()).select_from(ReplyJob).where(ReplyJob.status == REPLY_JOB_PENDING)
            )
            retry_count = db.scalar(
                select(func.count()).select_from(ReplyJob).where(ReplyJob.status == REPLY_JOB_RETRY)
            )
            failed_count = db.scalar(
                select(func.count()).select_from(ReplyJob).where(ReplyJob.status == REPLY_JOB_FAILED)
            )
            logger.info(
                "reply_jobs_pending_count=%s reply_jobs_retry_count=%s reply_jobs_failed_count=%s",
                pending_count or 0,
                retry_count or 0,
                failed_count or 0,
            )

        return WorkerStats(
            claimed=len(claimed_ids),
            completed=completed,
            retried=retried,
            failed=failed,
        )

    def run_forever(self) -> None:
        poll_seconds = max(0.1, float(self._settings.reply_worker_poll_seconds))
        logger.info("Reply job worker started (poll=%ss, worker_id=%s)", poll_seconds, self._worker_id)
        while True:
            try:
                self.run_once(limit=20)
            except Exception:  # noqa: BLE001
                logger.exception("Reply job worker loop failed")
            time.sleep(poll_seconds)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    settings = get_settings()
    worker = ReplyJobWorker(
        session_factory=SessionLocal,
        settings=settings,
        kb_service=get_kb_service(),
        llm_service=get_llm_service(),
        bitrix_service=get_bitrix_service(),
    )
    worker.run_forever()


if __name__ == "__main__":
    main()
