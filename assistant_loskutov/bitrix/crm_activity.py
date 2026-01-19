from __future__ import annotations

import json
from typing import Any


SUPPORTED_ACTIVITY_EVENTS = {"ONCRMACTIVITYADD", "ONCRMACTIVITYUPDATE"}


def is_crm_activity_event(payload: dict[str, Any]) -> bool:
    event = payload.get("event") or payload.get("EVENT")
    if not isinstance(event, str):
        return False
    return event.strip().upper() in SUPPORTED_ACTIVITY_EVENTS


def is_incoming_activity(activity: dict[str, Any]) -> bool:
    # 1 - incoming, 2 - outgoing
    direction = str(activity.get("DIRECTION") or activity.get("direction") or "")
    return direction == "1"


def extract_crm_activity_id(payload: dict[str, Any]) -> str | None:
    data = payload.get("data") or payload.get("DATA")
    if not isinstance(data, dict):
        return None
    fields = data.get("FIELDS") or data.get("fields")
    if not isinstance(fields, dict):
        return None
    activity_id = fields.get("ID") or fields.get("id")
    if activity_id is None:
        return None
    if isinstance(activity_id, str) and activity_id.strip():
        return activity_id.strip()
    if isinstance(activity_id, (int, float)):
        return str(int(activity_id))
    return None


def is_openlines_activity(activity: dict[str, Any]) -> bool:
    provider_id = str(activity.get("PROVIDER_ID") or "").upper()
    provider_group_id = str(activity.get("PROVIDER_GROUP_ID") or "").upper()
    provider_type_id = str(activity.get("PROVIDER_TYPE_ID") or "").upper()
    if "IMOPENLINES" in provider_id:
        return True
    if "IMOPENLINES" in provider_group_id:
        return True
    if "IMOPENLINES" in provider_type_id:
        return True
    return False


def extract_activity_owner(activity: dict[str, Any]) -> tuple[str | None, str | None]:
    owner_type_id = activity.get("OWNER_TYPE_ID")
    owner_id = activity.get("OWNER_ID")

    owner_type_str: str | None = None
    if isinstance(owner_type_id, str) and owner_type_id.strip():
        owner_type_str = owner_type_id.strip()
    elif isinstance(owner_type_id, (int, float)):
        owner_type_str = str(int(owner_type_id))

    owner_id_str: str | None = None
    if isinstance(owner_id, str) and owner_id.strip():
        owner_id_str = owner_id.strip()
    elif isinstance(owner_id, (int, float)):
        owner_id_str = str(int(owner_id))

    return owner_type_str, owner_id_str


def extract_activity_text(activity: dict[str, Any]) -> str | None:
    description = activity.get("DESCRIPTION")
    if isinstance(description, str) and description.strip():
        return description.strip()

    provider_data = activity.get("PROVIDER_DATA")
    if isinstance(provider_data, str) and provider_data.strip():
        decoded = _try_parse_json(provider_data)
        if isinstance(decoded, dict):
            for key in ["text", "message", "body", "comment"]:
                value = decoded.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
        return provider_data.strip()

    provider_params = activity.get("PROVIDER_PARAMS")
    if isinstance(provider_params, dict):
        for key in ["TEXT", "text", "MESSAGE", "message", "BODY", "body", "COMMENT", "comment"]:
            value = provider_params.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()

    subject = activity.get("SUBJECT")
    if isinstance(subject, str) and subject.strip():
        return subject.strip()

    return None


def compute_activity_external_id(activity: dict[str, Any], activity_id: str) -> str:
    del activity
    return f"crm_activity:{activity_id}"


def _try_parse_json(value: str) -> Any:
    trimmed = value.strip()
    if not trimmed:
        return None
    if not (trimmed.startswith("{") or trimmed.startswith("[")):
        return None
    try:
        return json.loads(trimmed)
    except json.JSONDecodeError:
        return None
