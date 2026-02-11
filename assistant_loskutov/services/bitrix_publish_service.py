from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from assistant_loskutov.bitrix.service import BitrixService
from assistant_loskutov.core.settings import Settings
from assistant_loskutov.db.models import Conversation
from assistant_loskutov.dialog.lead_stage import compute_lead_stage_name
from assistant_loskutov.dialog.priority import compute_priority

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BitrixPublishResult:
    bitrix_comment_id: str | None
    bitrix_published: bool
    bitrix_error: str | None
    bitrix_lead_updated: bool


def publish_draft_to_bitrix(
    *,
    bitrix_service: BitrixService | None,
    settings: Settings,
    conversation: Conversation,
    draft_text: str,
    incoming_text: str,
    handoff_reason: str | None,
    previous_state: str | None,
    crm_entity_type: str | None,
    crm_entity_id: str | None,
) -> BitrixPublishResult:
    if bitrix_service is None:
        return BitrixPublishResult(
            bitrix_comment_id=None,
            bitrix_published=False,
            bitrix_error=None,
            bitrix_lead_updated=False,
        )

    entity_type = crm_entity_type or ("lead" if conversation.lead_id else None)
    entity_id = crm_entity_id or conversation.lead_id
    if entity_type is None or entity_id is None:
        return BitrixPublishResult(
            bitrix_comment_id=None,
            bitrix_published=False,
            bitrix_error=(
                "Cannot publish draft: failed to resolve CRM entity (lead/deal) for this message. "
                "Ensure BITRIX_WEBHOOK_URL has `imopenlines` scope (so we can call imopenlines.dialog.get), "
                "or that the event payload includes auth[access_token]."
            ),
            bitrix_lead_updated=False,
        )

    state = conversation.state
    meta = dict(conversation.meta or {})
    priority = conversation.priority or compute_priority(incoming_text, meta=meta)
    comment_lines: list[str] = [
        f"🤖 Draft-ответ (state={state}, priority={priority or '-'}):",
        draft_text,
    ]
    if handoff_reason:
        if handoff_reason.strip().lower() == "нужна помощь менеджера":
            comment_lines.append("\n⚠️ Нужна помощь менеджера")
        else:
            comment_lines.append(f"\n⚠️ Нужен менеджер: {handoff_reason}")
    comment_text = "\n\n".join(line for line in comment_lines if line.strip())

    bitrix_comment_id: str | int | None = None
    bitrix_error: str | None = None
    lead_updated = False

    try:
        bitrix_comment_id = bitrix_service.add_timeline_comment(
            entity_type=entity_type,
            entity_id=entity_id,
            comment=comment_text,
            hidden=settings.bitrix_draft_comment_hidden,
        )
        logger.info(
            "Published Bitrix timeline comment: entity_type=%s entity_id=%s comment_id=%s hidden=%s",
            entity_type,
            entity_id,
            bitrix_comment_id,
            settings.bitrix_draft_comment_hidden,
        )
    except Exception as exc:  # noqa: BLE001
        bitrix_error = str(exc)

    if entity_type == "lead":
        field_map: dict[str, str | None] = {
            "state": settings.bitrix_lead_field_state,
            "exam_type": settings.bitrix_lead_field_exam_type,
            "subject": settings.bitrix_lead_field_subject,
            "role": settings.bitrix_lead_field_role,
            "need_human": settings.bitrix_lead_field_need_human,
            "priority": settings.bitrix_lead_field_priority,
        }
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
                stage_name = compute_lead_stage_name(incoming_text, meta=meta, current_state=previous_state)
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

    return BitrixPublishResult(
        bitrix_comment_id=str(bitrix_comment_id) if bitrix_comment_id is not None else None,
        # Comment publish is the primary action; lead update/stage errors are secondary.
        bitrix_published=bitrix_comment_id is not None,
        bitrix_error=bitrix_error,
        bitrix_lead_updated=lead_updated,
    )
