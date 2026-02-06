from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from assistant_loskutov.api.schemas import BitrixEventOut
from assistant_loskutov.bitrix.crm_activity import (
    compute_activity_external_id,
    extract_activity_owner,
    extract_activity_text,
    extract_crm_activity_id,
    is_crm_activity_event,
    is_incoming_activity,
    is_openlines_activity,
)
from assistant_loskutov.bitrix.events import BitrixEventParseError, normalize_bitrix_event, parse_request_body
from assistant_loskutov.bitrix.lead_parser import extract_subject_from_title
from assistant_loskutov.bitrix.openlines import extract_openlines_user_code, oauth_call, resolve_crm_entity_from_openlines
from assistant_loskutov.bitrix.service import BitrixService
from assistant_loskutov.core.deps import get_bitrix_service, get_kb_service, get_llm_service
from assistant_loskutov.core.settings import get_settings
from assistant_loskutov.db.models import Conversation, Message, MessageDedup
from assistant_loskutov.db.session import get_db_session
from assistant_loskutov.dialog.handoff import detect_handoff_reason
from assistant_loskutov.dialog.lead_stage import compute_lead_stage_name
from assistant_loskutov.dialog.orchestrator import DialogOrchestrator
from assistant_loskutov.dialog.priority import compute_priority
from assistant_loskutov.kb.service import KnowledgeBaseService
from assistant_loskutov.llm.openai_service import OpenAIService

router = APIRouter()
logger = logging.getLogger(__name__)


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

    crm_entity_type: str | None = None
    crm_entity_id: str | None = None
    db_error: str | None = None

    # =========================================================================
    # SKIP CRM ACTIVITY EVENTS
    # Bitrix sends both CRM Activity and OpenLines events for the same message.
    # CRM Activity contains system text, OpenLines contains actual client text.
    # We process only OpenLines to avoid duplicates.
    # =========================================================================
    if is_crm_activity_event(payload):
        logger.info("Skipping CRM Activity event - processing only OpenLines events")
        return BitrixEventOut(status="ok")

    # Process OpenLines events only
    event = normalize_bitrix_event(payload)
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

    # =========================================================================
    # CROSS-EVENT DEDUPLICATION (ATOMIC)
    # Bitrix may send same message via multiple event types (OpenLines + CRM Activity).
    # Uses INSERT ON CONFLICT to atomically check-and-insert (works on both PostgreSQL and SQLite).
    # RETURNING id is NULL if row already existed (conflict).
    # =========================================================================
    import uuid
    from sqlalchemy import text as sql_text
    
    dedup_entity_id = str(crm_entity_id or event.lead_id or event.openline_chat_id)
    text_hash = hashlib.sha256(event.text.encode("utf-8")).hexdigest()[:32]

    dedup_cutoff = datetime.now(UTC) - timedelta(hours=24)
    db.execute(
        sql_text(
            """
            DELETE FROM message_dedup
            WHERE created_at < :cutoff
            """
        ),
        {"cutoff": dedup_cutoff},
    )

    result = db.execute(
        sql_text("""
            INSERT INTO message_dedup (id, entity_id, text_hash, created_at)
            VALUES (:id, :entity_id, :text_hash, :created_at)
            ON CONFLICT (entity_id, text_hash) DO NOTHING
            RETURNING id
        """),
        {
            "id": str(uuid.uuid4()),
            "entity_id": dedup_entity_id,
            "text_hash": text_hash,
            "created_at": datetime.now(UTC),
        }
    )
    inserted_row = result.fetchone()
    db.commit()  # Commit to make visible to other concurrent transactions
    
    if inserted_row is None:
        logger.info(
            "Cross-event duplicate detected (entity_id=%s, text_hash=%s)",
            dedup_entity_id,
            text_hash,
        )
        return BitrixEventOut(status="ok", duplicate=True)

    draft = None
    conversation = None
    inbound_message = None
    draft_message = None
    handoff_reason = None
    previous_state: str | None = None

    try:
        # Deduplication by external_message_id
        if event.external_message_id:
            existing = db.scalar(
                select(Message.id).where(Message.external_message_id == event.external_message_id).limit(1)
            )
            if existing is not None:
                return BitrixEventOut(status="ok", duplicate=True)

        # Additional deduplication: check if same text was received in last 10 seconds
        recent_cutoff = datetime.now(UTC) - timedelta(seconds=10)
        existing_text_match = db.scalar(
            select(Message.id)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(
                Conversation.openline_chat_id == event.openline_chat_id,
                Message.direction == "in",
                Message.text == event.text,
                Message.created_at >= recent_cutoff,
            )
            .limit(1)
        )
        if existing_text_match is not None:
            logger.info("Duplicate message detected by text match (chat_id=%s)", event.openline_chat_id)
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

        history_rows = db.execute(
            select(Message.direction, Message.text)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.created_at.desc())
            .limit(15)
        ).all()

        # Always try to sync with Bitrix OpenLines API to get operator replies sent
        # directly in Bitrix (and not through this agent).
        if event.openline_chat_id and (bitrix_service is not None or isinstance(payload.get("auth"), dict)):
            oauth_auth = payload.get("auth") if isinstance(payload.get("auth"), dict) else payload.get("AUTH")

            def _call(method: str, params: dict) -> dict:
                if isinstance(oauth_auth, dict):
                    return oauth_call(
                        auth=oauth_auth,
                        method=method,
                        payload=params,
                        timeout_seconds=settings.bitrix_timeout_seconds,
                    )
                if bitrix_service is None:
                    raise RuntimeError("Bitrix is not configured")
                return bitrix_service.call(method, params)

            def _to_int(value: object) -> int | None:
                if isinstance(value, int):
                    return value
                if isinstance(value, str) and value.isdigit():
                    return int(value)
                return None

            def _parse_session_id(entity_data_1: object) -> int | None:
                if not isinstance(entity_data_1, str) or not entity_data_1.strip():
                    return None
                parts = [p for p in entity_data_1.split("|")]
                if len(parts) < 6:
                    return None
                candidate = parts[5].strip()
                if candidate.isdigit() and int(candidate) > 0:
                    return int(candidate)
                return None

            def _parse_iso_datetime(value: object) -> datetime | None:
                if not isinstance(value, str) or not value.strip():
                    return None
                raw = value.strip()
                # datetime.fromisoformat does not handle trailing "Z" reliably.
                if raw.endswith("Z"):
                    raw = raw[:-1] + "+00:00"
                try:
                    parsed = datetime.fromisoformat(raw)
                except ValueError:
                    return None
                if parsed.tzinfo is None:
                    return parsed.replace(tzinfo=UTC)
                return parsed.astimezone(UTC)

            try:
                user_code = extract_openlines_user_code(payload)
                dialog_params: dict | None = {"USER_CODE": user_code} if user_code else None

                # Fallbacks for synthetic/manual events (no Open Lines payload).
                if dialog_params is None and isinstance(event.openline_chat_id, str):
                    chat_id_str = event.openline_chat_id.strip()
                    if chat_id_str.isdigit():
                        dialog_params = {"CHAT_ID": int(chat_id_str)}
                    elif chat_id_str.startswith("chat") and chat_id_str[4:].isdigit():
                        dialog_params = {"DIALOG_ID": chat_id_str}

                if dialog_params is None:
                    raise RuntimeError("Cannot resolve Open Lines dialog: missing USER_CODE/CHAT_ID/DIALOG_ID")

                dialog_data = _call("imopenlines.dialog.get", dialog_params)
                dialog_result = dialog_data.get("result")
                if not isinstance(dialog_result, dict):
                    raise RuntimeError("Unexpected imopenlines.dialog.get response: missing result object")

                internal_chat_id = _to_int(dialog_result.get("id") or dialog_result.get("ID"))
                if internal_chat_id is None:
                    raise RuntimeError("imopenlines.dialog.get returned empty chat id")

                session_id = _parse_session_id(dialog_result.get("entity_data_1") or dialog_result.get("ENTITY_DATA_1"))

                bitrix_messages: list[dict] = []
                used_method: str | None = None

                # Prefer full IM history when доступно (gives best context).
                try:
                    im_dialog_id = f"chat{internal_chat_id}"
                    im_data = _call("im.dialog.messages.get", {"DIALOG_ID": im_dialog_id, "LIMIT": 20})
                    im_result = im_data.get("result")
                    if isinstance(im_result, dict) and isinstance(im_result.get("messages"), list):
                        bitrix_messages = im_result["messages"]
                        used_method = "im.dialog.messages.get"
                except Exception as exc:  # noqa: BLE001
                    logger.info("Bitrix IM history is not available (%s). Falling back to Open Lines session history.", exc)

                # Fallback: Open Lines session history (usually доступно with CHAT_ID+SESSION_ID).
                if not bitrix_messages:
                    history_params: dict = {"CHAT_ID": internal_chat_id}
                    if session_id is not None:
                        history_params["SESSION_ID"] = session_id
                    history_data = _call("imopenlines.session.history.get", history_params)
                    history_result = history_data.get("result")
                    message_map = history_result.get("message") if isinstance(history_result, dict) else None
                    if isinstance(message_map, dict):
                        normalized: list[dict] = []
                        for key, value in message_map.items():
                            if not isinstance(value, dict):
                                continue
                            normalized.append(
                                {
                                    "id": value.get("id") or key,
                                    "text": value.get("text") or "",
                                    "author_id": value.get("senderid") or value.get("senderId") or value.get("sender_id") or 0,
                                    "date": value.get("date"),
                                }
                            )
                        # Sort oldest -> newest, then take last N.
                        normalized.sort(
                            key=lambda item: (
                                _parse_iso_datetime(item.get("date")) or datetime.min.replace(tzinfo=UTC),
                                str(item.get("id") or ""),
                            )
                        )
                        bitrix_messages = normalized[-20:]
                        used_method = "imopenlines.session.history.get"

                logger.info(
                    "Fetched %d messages from Bitrix history via %s (chat_id=%s, internal_chat_id=%s, session_id=%s)",
                    len(bitrix_messages),
                    used_method or "-",
                    event.openline_chat_id,
                    internal_chat_id,
                    session_id if session_id is not None else "-",
                )

                existing_external_ids = {
                    row[0]
                    for row in db.execute(
                        select(Message.external_message_id)
                        .where(Message.conversation_id == conversation.id, Message.external_message_id.is_not(None))
                    ).all()
                    if row[0]
                }
                new_messages_count = 0
                client_user_id = str(event.author_id) if event.author_id else None
                event_message_tail = (
                    event.external_message_id.split(":")[-1].strip()
                    if event.external_message_id and ":" in event.external_message_id
                    else event.external_message_id
                )
                for msg in bitrix_messages:
                    msg_text_raw = msg.get("text") or msg.get("TEXT", "")
                    msg_text = str(msg_text_raw).strip() if msg_text_raw is not None else ""
                    if not msg_text:
                        continue

                    msg_id_raw = msg.get("id") or msg.get("ID")
                    msg_id = str(msg_id_raw).strip() if msg_id_raw is not None and str(msg_id_raw).strip() else None
                    history_external_id = f"bxhist:{internal_chat_id}:{msg_id}" if msg_id else None
                    if history_external_id and history_external_id in existing_external_ids:
                        continue

                    msg_author_id = str(msg.get("author_id") or msg.get("AUTHOR_ID") or 0).strip()
                    direction = "in" if client_user_id and msg_author_id == client_user_id else "out"

                    # Avoid duplicating the currently processed inbound message from history sync.
                    if (
                        direction == "in"
                        and msg_id
                        and event_message_tail
                        and msg_id == event_message_tail
                    ):
                        continue

                    created_at = _parse_iso_datetime(msg.get("date") or msg.get("DATE")) or datetime.now(UTC)
                    db.add(
                        Message(
                            conversation_id=conversation.id,
                            direction=direction,
                            external_message_id=history_external_id,
                            text=msg_text,
                            created_at=created_at,
                        )
                    )
                    if history_external_id:
                        existing_external_ids.add(history_external_id)
                    new_messages_count += 1

                if new_messages_count > 0:
                    db.flush()
                    logger.info("Added %d NEW messages from Bitrix for chat %s", new_messages_count, event.openline_chat_id)
                    history_rows = db.execute(
                        select(Message.direction, Message.text)
                        .where(Message.conversation_id == conversation.id)
                        .order_by(Message.created_at.desc())
                        .limit(15)
                    ).all()
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to fetch Bitrix chat history: %s", exc)

        history: list[tuple[str, str]] = [(row[0], row[1]) for row in reversed(history_rows)]


        inbound_message = Message(
            conversation_id=conversation.id,
            direction="in",
            external_message_id=event.external_message_id,
            text=event.text,
        )
        db.add(inbound_message)

        base_meta = dict(conversation.meta or {})
        if crm_entity_type and crm_entity_id:
            base_meta["crm_entity_type"] = crm_entity_type
            base_meta["crm_entity_id"] = crm_entity_id

        # Extract subject from lead title if not already known
        if crm_entity_type == "lead" and crm_entity_id and bitrix_service:
            if not base_meta.get("subject"):
                try:
                    lead_info = bitrix_service.get_lead(crm_entity_id)
                    if lead_info:
                        lead_title = lead_info.get("TITLE", "")
                        subject_from_title = extract_subject_from_title(lead_title)
                        if subject_from_title:
                            base_meta["subject"] = subject_from_title
                            logger.info("Extracted subject '%s' from lead title '%s'", subject_from_title, lead_title)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Failed to extract subject from lead: %s", exc)

        orchestrator = DialogOrchestrator(kb_service=kb_service, llm_service=llm_service)
        draft = orchestrator.generate_draft(
            event.text,
            current_state=conversation.state,
            meta=base_meta,
            source=event.source or conversation.source,
            history=history,
        )
        conversation.state = draft.stored_state
        conversation.meta = draft.meta

        handoff_reason = detect_handoff_reason(event.text)
        conversation.need_human = handoff_reason is not None
        conversation.priority = compute_priority(event.text, meta=draft.meta)
        if conversation.first_draft_reply_at is None:
            conversation.first_draft_reply_at = datetime.now(UTC)

        draft_message = Message(
            conversation_id=conversation.id,
            direction="out_draft",
            text=draft.draft_text,
        )
        db.add(draft_message)

        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return BitrixEventOut(status="ok", duplicate=True)
    except OperationalError as exc:
        db_error = str(exc)
        previous_state = "NEW"
        draft = DialogOrchestrator(kb_service=kb_service, llm_service=llm_service).generate_draft(
            event.text,
            current_state="NEW",
            meta={"crm_entity_type": crm_entity_type, "crm_entity_id": crm_entity_id},
            source=event.source,
        )
        handoff_reason = detect_handoff_reason(event.text)

    bitrix_comment_id: str | int | None = None
    bitrix_error: str | None = None
    lead_updated = False

    entity_type = crm_entity_type or ("lead" if (conversation and conversation.lead_id) else None)
    entity_id = crm_entity_id or (conversation.lead_id if conversation else None)
    if bitrix_service and entity_type and entity_id and draft is not None:
        state = conversation.state if conversation else draft.stored_state
        priority = conversation.priority if conversation else compute_priority(event.text, meta=draft.meta)
        comment_lines: list[str] = [
            f"🤖 Draft-ответ (state={state}, priority={priority or '-'}):",
            draft.draft_text,
        ]
        if handoff_reason:
            comment_lines.append(f"\n⚠️ Нужен менеджер: {handoff_reason}")
        comment_text = "\n\n".join(line for line in comment_lines if line.strip())

        try:
            bitrix_comment_id = bitrix_service.add_timeline_comment(
                entity_type=entity_type,
                entity_id=entity_id,
                comment=comment_text,
                hidden=settings.bitrix_draft_comment_hidden,
            )
        except Exception as exc:  # noqa: BLE001
            bitrix_error = str(exc)

        if entity_type == "lead":
            field_map: dict[str, str] = {
                "state": settings.bitrix_lead_field_state,
                "exam_type": settings.bitrix_lead_field_exam_type,
                "subject": settings.bitrix_lead_field_subject,
                "role": settings.bitrix_lead_field_role,
                "need_human": settings.bitrix_lead_field_need_human,
                "priority": settings.bitrix_lead_field_priority,
            }
            meta = (conversation.meta if conversation else draft.meta) if draft is not None else {}
            update_fields: dict[str, object] = {}
            if field_map["state"]:
                update_fields[field_map["state"]] = state
            if field_map["exam_type"]:
                update_fields[field_map["exam_type"]] = meta.get("exam_type")
            if field_map["subject"]:
                update_fields[field_map["subject"]] = meta.get("subject")
            if field_map["role"]:
                update_fields[field_map["role"]] = meta.get("role")
            if field_map["need_human"]:
                update_fields[field_map["need_human"]] = "Y" if handoff_reason is not None else "N"
            if field_map["priority"]:
                update_fields[field_map["priority"]] = priority

            if bitrix_error is None and settings.bitrix_lead_stage_updates_enabled:
                try:
                    stage_name = compute_lead_stage_name(event.text, meta=meta, current_state=previous_state)
                    stage_id = bitrix_service.resolve_lead_status_id_by_name(stage_name)
                    if stage_id:
                        update_fields["STATUS_ID"] = stage_id
                    else:
                        logger.warning("Bitrix lead status not found by name: %s", stage_name)
                except Exception:  # noqa: BLE001
                    logger.exception("Failed to resolve Bitrix lead status")

            if update_fields and bitrix_error is None:
                try:
                    bitrix_service.update_lead_fields(lead_id=entity_id, fields=update_fields)
                    lead_updated = True
                except Exception as exc:  # noqa: BLE001
                    bitrix_error = str(exc)

    if bitrix_service and bitrix_comment_id is None and bitrix_error is None:
        if entity_type is None or entity_id is None:
            bitrix_error = (
                "Cannot publish draft: failed to resolve CRM entity (lead/deal) for this message. "
                "Ensure BITRIX_WEBHOOK_URL has `imopenlines` scope (so we can call imopenlines.dialog.get), "
                "or that the event payload includes auth[access_token]."
            )
        elif draft is None:
            bitrix_error = "Cannot publish draft: draft generation failed unexpectedly."

    if db_error and not bitrix_error:
        bitrix_error = f"DB error: {db_error}"
    elif db_error and bitrix_error:
        bitrix_error = f"{bitrix_error}; DB error: {db_error}"

    return BitrixEventOut(
        status="ok",
        conversation_id=conversation.id if conversation else None,
        message_id=inbound_message.id if inbound_message else None,
        draft_message_id=draft_message.id if draft_message else None,
        draft_text=draft.draft_text if draft else None,
        state=conversation.state if conversation else (draft.stored_state if draft else None),
        llm_used=draft.llm_used if draft else False,
        llm_error=draft.llm_error if draft else None,
        kb_tariffs_count=len(kb_service.get_snapshot().tariffs) if kb_service else None,
        kb_prices_count=len(kb_service.get_snapshot().prices) if kb_service else None,
        kb_vk_links_count=len(kb_service.get_snapshot().vk_links) if kb_service else None,
        bitrix_comment_id=str(bitrix_comment_id) if bitrix_comment_id is not None else None,
        bitrix_published=bitrix_comment_id is not None and bitrix_error is None,
        bitrix_error=bitrix_error,
        bitrix_lead_updated=lead_updated,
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
