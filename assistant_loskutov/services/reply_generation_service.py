from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from assistant_loskutov.bitrix.lead_parser import extract_subject_from_title
from assistant_loskutov.bitrix.service import BitrixService
from assistant_loskutov.db.models import Conversation, Message, ReplyJob
from assistant_loskutov.dialog.handoff import detect_handoff_reason, detect_uncertainty_handoff_reason
from assistant_loskutov.dialog.orchestrator import DialogOrchestrator, DraftResult
from assistant_loskutov.dialog.priority import compute_priority
from assistant_loskutov.kb.service import KnowledgeBaseService
from assistant_loskutov.llm.openai_service import OpenAIService

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReplyGenerationResult:
    draft: DraftResult
    draft_message: Message
    handoff_reason: str | None
    previous_state: str | None


def build_generation_meta(
    *,
    conversation: Conversation,
    crm_entity_type: str | None,
    crm_entity_id: str | None,
    bitrix_service: BitrixService | None,
) -> dict[str, Any]:
    meta = dict(conversation.meta or {})
    if crm_entity_type and crm_entity_id:
        meta["crm_entity_type"] = crm_entity_type
        meta["crm_entity_id"] = crm_entity_id

    if crm_entity_type == "lead" and crm_entity_id and bitrix_service and not meta.get("subject"):
        try:
            lead_info = bitrix_service.get_lead(crm_entity_id)
            if lead_info:
                lead_title = lead_info.get("TITLE", "")
                subject_from_title = extract_subject_from_title(lead_title)
                if subject_from_title:
                    meta["subject"] = subject_from_title
                    logger.info("Extracted subject '%s' from lead title '%s'", subject_from_title, lead_title)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to extract subject from lead: %s", exc)

    return meta


def generate_reply_draft(
    db: Session,
    *,
    conversation: Conversation,
    incoming_text: str,
    history: list[tuple[str, str]],
    source: str | None,
    meta: dict[str, Any],
    kb_service: KnowledgeBaseService | None,
    llm_service: OpenAIService | None,
    reply_job: ReplyJob | None = None,
) -> ReplyGenerationResult:
    previous_state = conversation.state
    handoff_reason = detect_handoff_reason(incoming_text)

    if reply_job is not None:
        external_draft_id = f"out_draft_job:{reply_job.id}"
        existing_draft_message = db.scalar(
            select(Message)
            .where(
                Message.external_message_id == external_draft_id,
                Message.direction == "out_draft",
            )
            .limit(1)
        )
        if existing_draft_message is not None:
            existing_draft = DraftResult(
                draft_text=existing_draft_message.text,
                stored_state=conversation.state,
                meta=dict(conversation.meta or {}),
                llm_used=False,
                llm_error=None,
            )
            return ReplyGenerationResult(
                draft=existing_draft,
                draft_message=existing_draft_message,
                handoff_reason=handoff_reason,
                previous_state=previous_state,
            )
    else:
        external_draft_id = None

    orchestrator = DialogOrchestrator(kb_service=kb_service, llm_service=llm_service)
    draft = orchestrator.generate_draft(
        incoming_text,
        current_state=conversation.state,
        meta=meta,
        source=source or conversation.source,
        history=history,
    )
    draft_meta_clean = dict(draft.meta or {})
    needs_manager_help = bool(draft_meta_clean.pop("_needs_manager_help", False))
    if handoff_reason is None:
        handoff_reason = detect_uncertainty_handoff_reason(draft.draft_text)
    if handoff_reason is None and needs_manager_help:
        handoff_reason = "Нужна помощь менеджера"
    clean_draft = DraftResult(
        draft_text=draft.draft_text,
        stored_state=draft.stored_state,
        meta=draft_meta_clean,
        llm_used=draft.llm_used,
        llm_error=draft.llm_error,
    )
    conversation.state = clean_draft.stored_state
    conversation.meta = clean_draft.meta
    conversation.need_human = handoff_reason is not None
    conversation.priority = compute_priority(incoming_text, meta=clean_draft.meta)
    if conversation.first_draft_reply_at is None:
        conversation.first_draft_reply_at = datetime.now(UTC)

    draft_message = Message(
        conversation_id=conversation.id,
        direction="out_draft",
        external_message_id=external_draft_id,
        text=clean_draft.draft_text,
        reply_job_id=reply_job.id if reply_job else None,
    )
    db.add(draft_message)
    db.flush()

    return ReplyGenerationResult(
        draft=clean_draft,
        draft_message=draft_message,
        handoff_reason=handoff_reason,
        previous_state=previous_state,
    )
