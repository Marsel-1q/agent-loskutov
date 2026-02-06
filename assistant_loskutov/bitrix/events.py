from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl


@dataclass(frozen=True)
class NormalizedBitrixEvent:
    openline_chat_id: str
    text: str
    external_message_id: str | None
    lead_id: str | None
    source: str | None
    author_id: str | None = None
    is_external: bool = True


class BitrixEventParseError(ValueError):
    pass


_RE_BRACKETS = re.compile(r"\[([^\]]*)\]")


def _as_dict(value: Any) -> dict[str, Any] | None:
    return value if isinstance(value, dict) else None


def _as_list(value: Any) -> list[Any] | None:
    return value if isinstance(value, list) else None


def _is_openlines_item(value: dict[str, Any]) -> bool:
    return ("connector" in value or "CONNECTOR" in value) and ("message" in value or "MESSAGE" in value)


def _to_str(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    return None


def _set_nested(container: dict[str, Any], path: list[str], value: Any) -> None:
    current: dict[str, Any] = container
    for part in path[:-1]:
        existing = current.get(part)
        if not isinstance(existing, dict):
            existing = {}
            current[part] = existing
        current = existing
    current[path[-1]] = value


def _unflatten_bracket_keys(flat: dict[str, Any]) -> dict[str, Any]:
    nested: dict[str, Any] = {}
    for key, value in flat.items():
        if "[" not in key:
            nested[key] = value
            continue
        head, _, _ = key.partition("[")
        parts = [head] + [p for p in _RE_BRACKETS.findall(key)]
        parts = [p for p in parts if p != ""]
        if not parts:
            continue
        _set_nested(nested, parts, value)
    return nested


def _walk_values(obj: Any) -> list[tuple[str, Any]]:
    items: list[tuple[str, Any]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            items.append((str(k), v))
            items.extend(_walk_values(v))
    elif isinstance(obj, list):
        for v in obj:
            items.extend(_walk_values(v))
    return items


def _first_str_by_keys(payload: Any, keys: set[str]) -> str | None:
    normalized_keys = {re.sub(r"[^a-z0-9]", "", key.lower()) for key in keys}
    for key, value in _walk_values(payload):
        key_norm = re.sub(r"[^a-z0-9]", "", key.lower())
        if key_norm not in normalized_keys:
            continue
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (int, float)):
            return str(value)
    return None


def _extract_openlines_item(payload: dict[str, Any]) -> dict[str, Any] | None:
    def _find(value: Any) -> dict[str, Any] | None:
        candidate = _as_dict(value)
        if candidate is not None:
            if _is_openlines_item(candidate):
                return candidate
            for nested in candidate.values():
                found = _find(nested)
                if found is not None:
                    return found

        nested_list = _as_list(value)
        if nested_list is not None:
            for nested in nested_list:
                found = _find(nested)
                if found is not None:
                    return found
        return None

    direct = _as_dict(payload.get("DATA"))
    if direct and _is_openlines_item(direct):
        return direct

    data = _as_dict(payload.get("data"))
    if not data:
        return _find(payload)

    return _find(data.get("DATA")) or _find(payload)


def parse_request_body(content_type: str | None, body: bytes) -> dict[str, Any]:
    if not body:
        return {}

    content_type_value = (content_type or "").lower()
    if "application/json" in content_type_value:
        try:
            decoded = json.loads(body.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise BitrixEventParseError(f"Invalid JSON: {exc}") from exc
        if isinstance(decoded, dict):
            return decoded
        raise BitrixEventParseError("JSON body must be an object")

    decoded_text = body.decode("utf-8", errors="replace")
    pairs = parse_qsl(decoded_text, keep_blank_values=True)
    flat: dict[str, Any] = {}
    for k, v in pairs:
        if k in flat:
            continue
        flat[k] = v
    return _unflatten_bracket_keys(flat)


def normalize_bitrix_event(payload: dict[str, Any]) -> NormalizedBitrixEvent:
    openline_chat_id = (
        payload.get("openline_chat_id")
        or payload.get("chat_id")
        or _first_str_by_keys(payload, {"CHAT_ID", "chat_id", "openline_chat_id"})
    )
    text = payload.get("text") or payload.get("message") or _first_str_by_keys(payload, {"TEXT", "text", "MESSAGE", "message"})
    external_message_id = payload.get("external_message_id") or payload.get("message_id")
    if external_message_id is None:
        message_obj = payload.get("message") or payload.get("MESSAGE")
        if isinstance(message_obj, dict):
            external_message_id = (
                message_obj.get("external_message_id")
                or message_obj.get("message_id")
                or message_obj.get("id")
                or message_obj.get("ID")
            )
    if external_message_id is None:
        external_message_id = _first_str_by_keys(payload, {"MESSAGE_ID", "message_id", "external_message_id"})
    lead_id = payload.get("lead_id") or _first_str_by_keys(payload, {"LEAD_ID", "lead_id", "crm_entity_id", "ENTITY_ID"})
    source = payload.get("source") or _first_str_by_keys(payload, {"SOURCE", "source", "connector_id", "CONNECTOR_ID"})

    author_id = _to_str(payload.get("author_id") or _first_str_by_keys(payload, {"AUTHOR_ID", "author_id", "user_id", "USER_ID"}))
    is_external = True

    openlines_item = _extract_openlines_item(payload)
    if openlines_item:
        connector = _as_dict(openlines_item.get("connector") or openlines_item.get("CONNECTOR")) or {}
        chat = _as_dict(openlines_item.get("chat") or openlines_item.get("CHAT")) or {}
        message = _as_dict(openlines_item.get("message") or openlines_item.get("MESSAGE")) or {}

        openline_chat_id = openline_chat_id or _to_str(connector.get("chat_id")) or _to_str(chat.get("id"))
        text = text or _to_str(message.get("text"))

        connector_id = _to_str(connector.get("connector_id"))
        line_id = _to_str(connector.get("line_id"))
        message_id = _to_str(message.get("id"))

        # Ironclad logic: compare author_id with client_id (from connector)
        client_id = _to_str(connector.get("user_id") or connector.get("USER_ID"))
        msg_author_id = _to_str(message.get("user_id") or message.get("USER_ID"))
        author_id = author_id or msg_author_id

        if client_id and msg_author_id and client_id != msg_author_id:
            is_external = False

        if external_message_id is None and message_id:
            parts = ["ol"]
            if connector_id:
                parts.append(connector_id)
            if line_id:
                parts.append(line_id)
            if openline_chat_id:
                parts.append(str(openline_chat_id))
            parts.append(message_id)
            external_message_id = ":".join(parts)

        source = source or connector_id

    if not isinstance(openline_chat_id, str) or not openline_chat_id.strip():
        raise BitrixEventParseError("Missing openline_chat_id/chat_id in Bitrix event")
    if not isinstance(text, str) or not text.strip():
        raise BitrixEventParseError("Missing text/message in Bitrix event")

    openline_chat_id = openline_chat_id.strip()
    text = text.strip()
    external_message_id = external_message_id.strip() if isinstance(external_message_id, str) and external_message_id.strip() else None
    lead_id = lead_id.strip() if isinstance(lead_id, str) and lead_id.strip() else None
    source = source.strip() if isinstance(source, str) and source.strip() else None

    return NormalizedBitrixEvent(
        openline_chat_id=openline_chat_id,
        text=text,
        external_message_id=external_message_id,
        lead_id=lead_id,
        source=source,
        author_id=author_id,
        is_external=is_external,
    )
