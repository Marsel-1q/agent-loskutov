from __future__ import annotations

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from assistant_loskutov.api.schemas import BitrixEventOut
from assistant_loskutov.bitrix.crm_activity import is_crm_activity_event
from assistant_loskutov.bitrix.events import BitrixEventParseError, normalize_bitrix_event, parse_request_body
from assistant_loskutov.bitrix.openlines import extract_openlines_user_code, resolve_crm_entity_from_openlines
from assistant_loskutov.bitrix.service import BitrixService
from assistant_loskutov.core.deps import get_bitrix_service, get_kb_service, get_llm_service
from assistant_loskutov.core.settings import get_settings
from assistant_loskutov.db.models import Conversation, Message
from assistant_loskutov.db.session import get_db_session
from assistant_loskutov.dialog.handoff import detect_handoff_reason
from assistant_loskutov.dialog.orchestrator import DialogOrchestrator, DraftResult
from assistant_loskutov.kb.service import KnowledgeBaseService
from assistant_loskutov.llm.openai_service import OpenAIService
from assistant_loskutov.services.bitrix_publish_service import BitrixPublishResult, publish_draft_to_bitrix
from assistant_loskutov.services.history_sync_service import load_recent_history, sync_bitrix_history
from assistant_loskutov.services.reply_generation_service import build_generation_meta, generate_reply_draft
from assistant_loskutov.services.reply_scheduler_service import schedule_reply_job

router = APIRouter()
logger = logging.getLogger(__name__)


def _kb_counts(kb_service: KnowledgeBaseService | None) -> tuple[int | None, int | None, int | None]:
    if kb_service is None:
        return None, None, None
    snapshot = kb_service.get_snapshot()
    return len(snapshot.tariffs), len(snapshot.prices), len(snapshot.vk_links)


@router.get("/health")
def health() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "ok",
        "kb_configured": "yes" if bool(settings.kb_spreadsheet_id) else "no",
        "llm_configured": "yes" if bool(settings.openai_api_key) else "no",
        "llm_model": settings.openai_model,
    }


@router.post("/bitrix/events", response_model=BitrixEventOut)
async def bitrix_events(
    request: Request,
    db: Session = Depends(get_db_session),
    kb_service: KnowledgeBaseService | None = Depends(get_kb_service),
    llm_service: OpenAIService | None = Depends(get_llm_service),
    bitrix_service: BitrixService | None = Depends(get_bitrix_service),
) -> BitrixEventOut:
    settings = get_settings()
    try:
        payload = parse_request_body(request.headers.get("content-type"), await request.body())
    except BitrixEventParseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # CRM Activity events are intentionally ignored: OpenLines contains cleaner client text.
    if is_crm_activity_event(payload):
        logger.info("Skipping CRM Activity event - processing only OpenLines events")
        return BitrixEventOut(status="ok")

    crm_entity_type: str | None = None
    crm_entity_id: str | None = None
    db_error: str | None = None

    try:
        event = normalize_bitrix_event(payload)
    except BitrixEventParseError as exc:
        if "Missing text/message" in str(exc):
            logger.info("Skipping Bitrix event without text/message payload")
            return BitrixEventOut(status="ok")
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    openlines_user_code = extract_openlines_user_code(payload)
    resolved = resolve_crm_entity_from_openlines(
        payload,
        bitrix_service=bitrix_service,
        timeout_seconds=settings.bitrix_timeout_seconds,
    )
    if resolved:
        crm_entity_type = resolved.entity_type
        crm_entity_id = resolved.entity_id
    if event.lead_id:
        crm_entity_type = crm_entity_type or "lead"
        crm_entity_id = crm_entity_id or event.lead_id

    if not event.is_external:
        logger.info("Ignoring non-external message (author_id=%s, chat_id=%s)", event.author_id, event.openline_chat_id)
        return BitrixEventOut(status="ok")

    conversation: Conversation | None = None
    inbound_message: Message | None = None
    draft_message: Message | None = None
    draft: DraftResult | None = None
    handoff_reason: str | None = None
    previous_state: str | None = None
    publish_result = BitrixPublishResult(
        bitrix_comment_id=None,
        bitrix_published=False,
        bitrix_message_sent=False,
        bitrix_error=None,
        bitrix_lead_updated=False,
        skipped_assigned_lead=False,
    )

    try:
        if event.external_message_id:
            existing = db.scalar(
                select(Message.id).where(Message.external_message_id == event.external_message_id).limit(1)
            )
            if existing is not None:
                return BitrixEventOut(status="ok", duplicate=True)

        conversation = db.scalar(
            select(Conversation).where(Conversation.openline_chat_id == event.openline_chat_id).limit(1)
        )
        lead_id_for_conversation = event.lead_id
        if crm_entity_type == "lead" and crm_entity_id:
            lead_id_for_conversation = crm_entity_id

        if conversation is None:
            conversation = Conversation(
                openline_chat_id=event.openline_chat_id,
                lead_id=lead_id_for_conversation,
                source=event.source,
            )
            db.add(conversation)
            db.flush()
        else:
            if lead_id_for_conversation and conversation.lead_id != lead_id_for_conversation:
                conversation.lead_id = lead_id_for_conversation
            if event.source and conversation.source != event.source:
                conversation.source = event.source

        previous_state = conversation.state
        conversation.last_client_message_at = datetime.now(UTC)
        base_meta = dict(conversation.meta or {})
        meta_changed = False
        if crm_entity_type and crm_entity_id:
            if base_meta.get("crm_entity_type") != crm_entity_type:
                base_meta["crm_entity_type"] = crm_entity_type
                meta_changed = True
            if base_meta.get("crm_entity_id") != crm_entity_id:
                base_meta["crm_entity_id"] = crm_entity_id
                meta_changed = True
        if openlines_user_code and base_meta.get("openlines_user_code") != openlines_user_code:
            base_meta["openlines_user_code"] = openlines_user_code
            meta_changed = True
        if meta_changed:
            conversation.meta = base_meta

        history = load_recent_history(db, conversation_id=conversation.id, limit=15)
        if event.openline_chat_id and (
            bitrix_service is not None
            or isinstance(payload.get("auth"), dict)
            or isinstance(payload.get("AUTH"), dict)
        ):
            try:
                history = sync_bitrix_history(
                    db=db,
                    conversation=conversation,
                    event=event,
                    payload=payload,
                    bitrix_service=bitrix_service,
                    timeout_seconds=settings.bitrix_timeout_seconds,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to fetch Bitrix chat history: %s", exc)

        inbound_message = Message(
            conversation_id=conversation.id,
            direction="in",
            external_message_id=event.external_message_id,
            text=event.text,
        )
        db.add(inbound_message)
        db.flush()

        if settings.reply_debounce_enabled:
            job = schedule_reply_job(
                db,
                conversation=conversation,
                inbound_message=inbound_message,
                incoming_text=event.text,
                settings=settings,
            )
            db.commit()
            kb_tariffs_count, kb_prices_count, kb_vk_links_count = _kb_counts(kb_service)
            return BitrixEventOut(
                status="ok",
                conversation_id=conversation.id,
                message_id=inbound_message.id,
                queued=True,
                reply_job_id=job.id,
                reply_due_at=job.due_at,
                state=conversation.state,
                llm_used=False,
                llm_error=None,
                kb_tariffs_count=kb_tariffs_count,
                kb_prices_count=kb_prices_count,
                kb_vk_links_count=kb_vk_links_count,
                bitrix_published=False,
                bitrix_lead_updated=False,
            )

        generation_meta = build_generation_meta(
            conversation=conversation,
            crm_entity_type=crm_entity_type or (base_meta.get("crm_entity_type") if isinstance(base_meta.get("crm_entity_type"), str) else None),
            crm_entity_id=crm_entity_id or (base_meta.get("crm_entity_id") if isinstance(base_meta.get("crm_entity_id"), str) else None),
            bitrix_service=bitrix_service,
        )
        generated = generate_reply_draft(
            db,
            conversation=conversation,
            incoming_text=event.text,
            history=history,
            source=event.source or conversation.source,
            meta=generation_meta,
            kb_service=kb_service,
            llm_service=llm_service,
            reply_job=None,
        )
        draft = generated.draft
        draft_message = generated.draft_message
        handoff_reason = generated.handoff_reason
        previous_state = generated.previous_state
        db.commit()
    except IntegrityError:
        db.rollback()
        return BitrixEventOut(status="ok", duplicate=True)
    except OperationalError as exc:
        db.rollback()
        db_error = str(exc)
        previous_state = "NEW"
        draft = DialogOrchestrator(kb_service=kb_service, llm_service=llm_service).generate_draft(
            event.text,
            current_state="NEW",
            meta={"crm_entity_type": crm_entity_type, "crm_entity_id": crm_entity_id},
            source=event.source,
        )
        handoff_reason = detect_handoff_reason(event.text)

    if conversation is not None and draft is not None:
        meta = conversation.meta if isinstance(conversation.meta, dict) else {}
        publish_result = publish_draft_to_bitrix(
            bitrix_service=bitrix_service,
            settings=settings,
            conversation=conversation,
            draft_text=draft.draft_text,
            incoming_text=event.text,
            handoff_reason=handoff_reason,
            previous_state=previous_state,
            crm_entity_type=crm_entity_type or (meta.get("crm_entity_type") if isinstance(meta.get("crm_entity_type"), str) else None),
            crm_entity_id=crm_entity_id or (meta.get("crm_entity_id") if isinstance(meta.get("crm_entity_id"), str) else None),
        )
        logger.info(
            "[PUBLISH] chat_id=%s lead_id=%s mode=%s handoff=%s "
            "message_sent=%s comment_published=%s comment_id=%s "
            "skipped_assigned_lead=%s lead_updated=%s error=%s draft_len=%d",
            conversation.openline_chat_id,
            conversation.lead_id or "-",
            "PROD" if settings.agent_prod_mode else "TEST",
            handoff_reason or "-",
            publish_result.bitrix_message_sent,
            publish_result.bitrix_published,
            publish_result.bitrix_comment_id or "-",
            publish_result.skipped_assigned_lead,
            publish_result.bitrix_lead_updated,
            publish_result.bitrix_error or "-",
            len(draft.draft_text),
        )

    bitrix_error = publish_result.bitrix_error
    if db_error and not bitrix_error:
        bitrix_error = f"DB error: {db_error}"
    elif db_error and bitrix_error:
        bitrix_error = f"{bitrix_error}; DB error: {db_error}"

    kb_tariffs_count, kb_prices_count, kb_vk_links_count = _kb_counts(kb_service)
    return BitrixEventOut(
        status="ok",
        conversation_id=conversation.id if conversation else None,
        message_id=inbound_message.id if inbound_message else None,
        queued=False,
        reply_job_id=None,
        reply_due_at=None,
        draft_message_id=draft_message.id if draft_message else None,
        draft_text=draft.draft_text if draft else None,
        state=conversation.state if conversation else (draft.stored_state if draft else None),
        llm_used=draft.llm_used if draft else False,
        llm_error=draft.llm_error if draft else None,
        kb_tariffs_count=kb_tariffs_count,
        kb_prices_count=kb_prices_count,
        kb_vk_links_count=kb_vk_links_count,
        bitrix_comment_id=publish_result.bitrix_comment_id,
        bitrix_published=publish_result.bitrix_published,
        bitrix_message_sent=publish_result.bitrix_message_sent,
        bitrix_error=bitrix_error,
        bitrix_lead_updated=publish_result.bitrix_lead_updated,
        skipped_assigned_lead=publish_result.skipped_assigned_lead,
    )


@router.post("/events/bind", response_model=BitrixEventOut, include_in_schema=False)
async def bitrix_events_bind_alias(
    request: Request,
    db: Session = Depends(get_db_session),
    kb_service: KnowledgeBaseService | None = Depends(get_kb_service),
    llm_service: OpenAIService | None = Depends(get_llm_service),
    bitrix_service: BitrixService | None = Depends(get_bitrix_service),
) -> BitrixEventOut:
    return await bitrix_events(
        request=request,
        db=db,
        kb_service=kb_service,
        llm_service=llm_service,
        bitrix_service=bitrix_service,
    )
