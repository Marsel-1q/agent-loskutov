from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from assistant_loskutov.bitrix.events import NormalizedBitrixEvent
from assistant_loskutov.bitrix.openlines import extract_openlines_user_code, oauth_call
from assistant_loskutov.bitrix.service import BitrixService
from assistant_loskutov.db.models import Conversation, Message

logger = logging.getLogger(__name__)


def load_recent_history(
    db: Session,
    *,
    conversation_id: str,
    limit: int = 15,
) -> list[tuple[str, str]]:
    rows = db.execute(
        select(Message.direction, Message.text)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.desc())
        .limit(limit)
    ).all()
    return [(row[0], row[1]) for row in reversed(rows)]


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
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _build_bitrix_call(
    *,
    payload: dict[str, Any],
    bitrix_service: BitrixService | None,
    timeout_seconds: float,
):
    oauth_auth = payload.get("auth") if isinstance(payload.get("auth"), dict) else payload.get("AUTH")

    def _call(method: str, params: dict[str, Any]) -> dict[str, Any]:
        if isinstance(oauth_auth, dict):
            return oauth_call(
                auth=oauth_auth,
                method=method,
                payload=params,
                timeout_seconds=timeout_seconds,
            )
        if bitrix_service is None:
            raise RuntimeError("Bitrix is not configured")
        return bitrix_service.call(method, params)

    return _call


def _resolve_dialog_params(payload: dict[str, Any], event: NormalizedBitrixEvent) -> dict[str, Any] | None:
    direct_user_code = payload.get("USER_CODE") or payload.get("user_code") or payload.get("openlines_user_code")
    if isinstance(direct_user_code, str) and direct_user_code.strip():
        return {"USER_CODE": direct_user_code.strip()}

    user_code = extract_openlines_user_code(payload)
    if user_code:
        return {"USER_CODE": user_code}

    chat_id_str = event.openline_chat_id.strip()
    if chat_id_str.isdigit():
        return {"CHAT_ID": int(chat_id_str)}
    if chat_id_str.startswith("chat") and chat_id_str[4:].isdigit():
        return {"DIALOG_ID": chat_id_str}
    return None


def sync_bitrix_history(
    *,
    db: Session,
    conversation: Conversation,
    event: NormalizedBitrixEvent,
    payload: dict[str, Any],
    bitrix_service: BitrixService | None,
    timeout_seconds: float,
    fetch_limit: int = 20,
    history_limit: int = 15,
) -> list[tuple[str, str]]:
    if not event.openline_chat_id:
        return load_recent_history(db, conversation_id=conversation.id, limit=history_limit)

    call = _build_bitrix_call(
        payload=payload,
        bitrix_service=bitrix_service,
        timeout_seconds=timeout_seconds,
    )
    dialog_params = _resolve_dialog_params(payload, event)
    if dialog_params is None:
        raise RuntimeError("Cannot resolve Open Lines dialog: missing USER_CODE/CHAT_ID/DIALOG_ID")

    dialog_data = call("imopenlines.dialog.get", dialog_params)
    dialog_result = dialog_data.get("result")
    if not isinstance(dialog_result, dict):
        raise RuntimeError("Unexpected imopenlines.dialog.get response: missing result object")

    internal_chat_id = _to_int(dialog_result.get("id") or dialog_result.get("ID"))
    if internal_chat_id is None:
        raise RuntimeError("imopenlines.dialog.get returned empty chat id")
    session_id = _parse_session_id(dialog_result.get("entity_data_1") or dialog_result.get("ENTITY_DATA_1"))

    bitrix_messages: list[dict[str, Any]] = []
    used_method: str | None = None

    try:
        im_dialog_id = f"chat{internal_chat_id}"
        im_data = call("im.dialog.messages.get", {"DIALOG_ID": im_dialog_id, "LIMIT": fetch_limit})
        im_result = im_data.get("result")
        if isinstance(im_result, dict) and isinstance(im_result.get("messages"), list):
            bitrix_messages = im_result["messages"]
            used_method = "im.dialog.messages.get"
    except Exception as exc:  # noqa: BLE001
        logger.info("Bitrix IM history is not available (%s). Falling back to Open Lines session history.", exc)

    if not bitrix_messages:
        history_params: dict[str, Any] = {"CHAT_ID": internal_chat_id}
        if session_id is not None:
            history_params["SESSION_ID"] = session_id
        history_data = call("imopenlines.session.history.get", history_params)
        history_result = history_data.get("result")
        message_map = history_result.get("message") if isinstance(history_result, dict) else None
        if isinstance(message_map, dict):
            normalized: list[dict[str, Any]] = []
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
            normalized.sort(
                key=lambda item: (
                    _parse_iso_datetime(item.get("date")) or datetime.min.replace(tzinfo=UTC),
                    str(item.get("id") or ""),
                )
            )
            bitrix_messages = normalized[-fetch_limit:]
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
        try:
            nested = db.begin_nested()  # SAVEPOINT
            db.flush()
            nested.commit()
            logger.info("Added %d NEW messages from Bitrix for chat %s", new_messages_count, event.openline_chat_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Failed to flush Bitrix history messages for chat %s (likely duplicates): %s",
                event.openline_chat_id,
                exc,
            )
            db.rollback()
            # Expunge any pending objects so the session is clean
            db.expire_all()

    return load_recent_history(db, conversation_id=conversation.id, limit=history_limit)
