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
    bitrix_message_sent: bool
    bitrix_error: str | None
    bitrix_lead_updated: bool
    skipped_assigned_lead: bool


_EMPTY_RESULT = BitrixPublishResult(
    bitrix_comment_id=None,
    bitrix_published=False,
    bitrix_message_sent=False,
    bitrix_error=None,
    bitrix_lead_updated=False,
    skipped_assigned_lead=False,
)


def _resolve_dialog_id(
    openline_chat_id: str,
    bitrix_service: BitrixService,
    conversation: Conversation | None = None,
) -> str | None:
    """Resolve openline_chat_id to a numeric dialog_id (chatXXX) for im.message.add.

    Strategy:
      1. If openline_chat_id is 'chat123' or '123', resolve via imopenlines.dialog.get to get internal id
      2. If openline_chat_id is USER_CODE (u2i-*, livechat-*), use it directly
      3. Always prefer openlines_user_code from conversation.meta if available

    Returns:
      dialog_id in format 'chatXXX' or None if resolution fails
    """
    chat_id = openline_chat_id.strip()

    logger.info(
        "[DIALOG_RESOLVE] openline_chat_id=%s conversation.meta=%s",
        chat_id,
        conversation.meta if conversation else None,
    )

    # First, try to get openlines_user_code from conversation meta (most reliable)
    if conversation is not None:
        meta = conversation.meta if isinstance(conversation.meta, dict) else {}
        user_code = meta.get("openlines_user_code")
        if isinstance(user_code, str) and user_code.strip():
            try:
                logger.info("[DIALOG_RESOLVE] Trying USER_CODE=%s", user_code)
                dialog_info = bitrix_service.get_openlines_dialog_raw({"USER_CODE": user_code.strip()})
                logger.info("[DIALOG_RESOLVE] USER_CODE response: %s", dialog_info)
                if dialog_info:
                    internal_id = dialog_info.get("id") or dialog_info.get("ID")
                    if internal_id:
                        result = f"chat{internal_id}"
                        logger.info("[DIALOG_RESOLVE] Resolved to %s via USER_CODE", result)
                        return result
                    logger.warning(
                        "Cannot resolve dialog for USER_CODE=%s: no 'id' in response",
                        user_code,
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to resolve dialog for USER_CODE=%s: %s", user_code, exc)

    # Fallback: resolve by chat_id directly
    try:
        dialog_params: dict[str, str] = {}
        if chat_id.startswith("u2i-") or chat_id.startswith("livechat"):
            dialog_params = {"USER_CODE": chat_id}
        elif chat_id.isdigit():
            # Numeric chat_id — use as CHAT_ID
            dialog_params = {"CHAT_ID": int(chat_id)}
        elif chat_id.startswith("chat") and chat_id[4:].isdigit():
            # Already in 'chatXXX' format — use as DIALOG_ID
            dialog_params = {"DIALOG_ID": chat_id}
        else:
            # Unknown format — try as DIALOG_ID
            dialog_params = {"DIALOG_ID": chat_id}

        logger.info("[DIALOG_RESOLVE] Fallback with params: %s", dialog_params)
        dialog_info = bitrix_service.get_openlines_dialog_raw(dialog_params)
        logger.info("[DIALOG_RESOLVE] Fallback response: %s", dialog_info)
        if not dialog_info:
            logger.warning("Cannot resolve dialog for chat_id=%s: dialog.get returned None", chat_id)
            return None
        internal_id = dialog_info.get("id") or dialog_info.get("ID")
        if internal_id:
            result = f"chat{internal_id}"
            logger.info("[DIALOG_RESOLVE] Resolved to %s via fallback", result)
            return result
        logger.warning("Cannot resolve dialog for chat_id=%s: no 'id' in response", chat_id)
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to resolve dialog_id for chat_id=%s: %s", chat_id, exc)
    return None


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
        return _EMPTY_RESULT

    entity_type = crm_entity_type or ("lead" if conversation.lead_id else None)
    entity_id = crm_entity_id or conversation.lead_id
    if entity_type is None or entity_id is None:
        return BitrixPublishResult(
            bitrix_comment_id=None,
            bitrix_published=False,
            bitrix_message_sent=False,
            bitrix_error=(
                "Cannot publish draft: failed to resolve CRM entity (lead/deal) for this message. "
                "Ensure BITRIX_WEBHOOK_URL has `imopenlines` scope (so we can call imopenlines.dialog.get), "
                "or that the event payload includes auth[access_token]."
            ),
            bitrix_lead_updated=False,
            skipped_assigned_lead=False,
        )

    # --- Prod mode: check if lead is already assigned to a human manager ---
    if settings.agent_prod_mode and entity_type == "lead" and entity_id:
        try:
            is_managed = bitrix_service.is_lead_assigned_to_manager(
                entity_id, bot_user_id=settings.bitrix_bot_user_id
            )
            if is_managed:
                logger.info(
                    "Skipping lead %s — already assigned to a manager (prod mode)",
                    entity_id,
                )
                return BitrixPublishResult(
                    bitrix_comment_id=None,
                    bitrix_published=False,
                    bitrix_message_sent=False,
                    bitrix_error=None,
                    bitrix_lead_updated=False,
                    skipped_assigned_lead=True,
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to check lead assignment for %s: %s", entity_id, exc)
            # On error, proceed cautiously — don't skip

    state = conversation.state
    meta = dict(conversation.meta or {})
    priority = conversation.priority or compute_priority(incoming_text, meta=meta)

    # --- Build timeline comment (always created, in both modes) ---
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
    message_sent = False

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

    # --- Prod mode: send direct message to client (unless handoff) ---
    if settings.agent_prod_mode and not handoff_reason and draft_text.strip():
        dialog_id = _resolve_dialog_id(conversation.openline_chat_id, bitrix_service, conversation)
        if dialog_id is None:
            msg_error = f"Cannot resolve dialog_id for chat {conversation.openline_chat_id}"
            logger.error(msg_error)
            if bitrix_error:
                bitrix_error = f"{bitrix_error}; {msg_error}"
            else:
                bitrix_error = msg_error
        else:
            try:
                bitrix_service.send_message_to_chat(
                    dialog_id=dialog_id,
                    message=draft_text,
                )
                message_sent = True
                logger.info(
                    "Sent direct message to client: dialog_id=%s entity_id=%s",
                    dialog_id,
                    entity_id,
                )
            except Exception as exc:  # noqa: BLE001
                msg_error = f"Failed to send message: {exc}"
                logger.error(msg_error)
                if bitrix_error:
                    bitrix_error = f"{bitrix_error}; {msg_error}"
                else:
                    bitrix_error = msg_error

    # --- Update lead fields ---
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
        bitrix_published=bitrix_comment_id is not None,
        bitrix_message_sent=message_sent,
        bitrix_error=bitrix_error,
        bitrix_lead_updated=lead_updated,
        skipped_assigned_lead=False,
    )
