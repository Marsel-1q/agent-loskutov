from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from assistant_loskutov.bitrix.service import BitrixService


@dataclass(frozen=True)
class CrmEntity:
    entity_type: str
    entity_id: str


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


def _build_user_code(connector: dict[str, Any]) -> str | None:
    connector_id = _to_str(connector.get("connector_id") or connector.get("CONNECTOR_ID"))
    line_id = _to_str(connector.get("line_id") or connector.get("LINE_ID"))
    chat_id = _to_str(connector.get("chat_id") or connector.get("CHAT_ID"))
    user_id = _to_str(connector.get("user_id") or connector.get("USER_ID"))
    if not (connector_id and line_id and chat_id and user_id):
        return None
    return f"{connector_id}|{line_id}|{chat_id}|{user_id}"


def _parse_entity_data_1(value: str) -> CrmEntity | None:
    parts = [p.strip() for p in value.split("|")]
    if len(parts) < 3:
        return None
    entity_type = parts[1].lower()
    entity_id = parts[2]
    if entity_type in {"lead", "deal", "contact", "company"} and entity_id.isdigit() and int(entity_id) > 0:
        return CrmEntity(entity_type=entity_type, entity_id=entity_id)
    return None


def _extract_crm_entity_from_dialog_result(result: dict[str, Any]) -> CrmEntity | None:
    direct_type = _to_str(
        result.get("crm_entity_type")
        or result.get("CRM_ENTITY_TYPE")
        or result.get("crmType")
        or result.get("CRM_TYPE")
    )
    direct_id = _to_str(
        result.get("crm_entity_id")
        or result.get("CRM_ENTITY_ID")
        or result.get("crm_entity")
        or result.get("CRM_ENTITY")
    )
    if direct_type and direct_id and direct_id.isdigit() and int(direct_id) > 0:
        return CrmEntity(entity_type=direct_type.lower(), entity_id=direct_id)

    entity_data_1 = _to_str(result.get("entity_data_1") or result.get("ENTITY_DATA_1"))
    if entity_data_1:
        parsed = _parse_entity_data_1(entity_data_1)
        if parsed:
            return parsed

    return None


def _sanitize_endpoint(value: str) -> str:
    return value.strip().strip("'\"")


def oauth_call(
    *,
    auth: dict[str, Any],
    method: str,
    payload: dict[str, Any],
    timeout_seconds: float,
) -> dict[str, Any]:
    """Call Bitrix REST API using OAuth token from event payload."""
    return _oauth_call(auth=auth, method=method, payload=payload, timeout_seconds=timeout_seconds)


def _oauth_call(
    *,
    auth: dict[str, Any],
    method: str,
    payload: dict[str, Any],
    timeout_seconds: float,
) -> dict[str, Any]:
    access_token = _to_str(auth.get("access_token") or auth.get("ACCESS_TOKEN"))
    if not access_token:
        raise RuntimeError("Missing auth.access_token in event payload")

    client_endpoint = _to_str(auth.get("client_endpoint") or auth.get("CLIENT_ENDPOINT"))
    domain = _to_str(auth.get("domain") or auth.get("DOMAIN"))
    if not client_endpoint and domain:
        client_endpoint = f"https://{domain}/rest/"
    if not client_endpoint:
        raise RuntimeError("Missing auth.client_endpoint/auth.domain in event payload")

    base = _sanitize_endpoint(client_endpoint)
    url = base.rstrip("/") + f"/{method}.json"

    data = dict(payload)
    data["auth"] = access_token
    with httpx.Client(timeout=timeout_seconds) as client:
        response = client.post(url, data=data)
        response.raise_for_status()
        parsed = response.json()

    if isinstance(parsed, dict) and parsed.get("error"):
        raise RuntimeError(f"Bitrix error: {parsed.get('error_description') or parsed.get('error')}")
    if not isinstance(parsed, dict):
        raise RuntimeError("Unexpected Bitrix response (not a JSON object)")
    return parsed


def extract_openlines_user_code(payload: dict[str, Any]) -> str | None:
    """Build Open Lines USER_CODE from event payload, if present."""
    item = _extract_openlines_item(payload)
    if not item:
        return None

    connector = _as_dict(item.get("connector") or item.get("CONNECTOR")) or {}
    # Some payload variants may miss connector.chat_id; fall back to chat.id.
    if "chat_id" not in connector and "CHAT_ID" not in connector:
        chat = _as_dict(item.get("chat") or item.get("CHAT")) or {}
        chat_id = _to_str(chat.get("id") or chat.get("ID"))
        if chat_id:
            connector = dict(connector)
            connector["chat_id"] = chat_id

    return _build_user_code(connector)


def resolve_crm_entity_from_openlines(
    payload: dict[str, Any],
    *,
    bitrix_service: BitrixService | None,
    timeout_seconds: float = 10.0,
) -> CrmEntity | None:
    item = _extract_openlines_item(payload)
    if not item:
        return None

    connector = _as_dict(item.get("connector") or item.get("CONNECTOR")) or {}
    chat = _as_dict(item.get("chat") or item.get("CHAT")) or {}

    internal_chat_id = _to_str(chat.get("id") or chat.get("ID"))
    connector_chat_id = _to_str(connector.get("chat_id") or connector.get("CHAT_ID")) or internal_chat_id
    user_code = _build_user_code(connector)

    candidates: list[dict[str, Any]] = []
    if user_code:
        candidates.append({"USER_CODE": user_code})
        candidates.append({"USER_CODE": f"imol|{user_code}"})
    if internal_chat_id:
        candidates.append({"CHAT_ID": internal_chat_id})
        candidates.append({"DIALOG_ID": f"chat{internal_chat_id}"})
    elif connector_chat_id:
        candidates.append({"CHAT_ID": connector_chat_id})
        candidates.append({"DIALOG_ID": f"chat{connector_chat_id}"})

    if not candidates:
        return None

    def _try_call(call):
        for params in candidates:
            try:
                response = call("imopenlines.dialog.get", params)
            except Exception:  # noqa: BLE001
                continue
            result = response.get("result")
            if not isinstance(result, dict):
                continue
            crm_entity = _extract_crm_entity_from_dialog_result(result)
            if crm_entity:
                return crm_entity
        return None

    if bitrix_service is not None:
        try:
            entity = _try_call(bitrix_service.call)
            if entity:
                return entity
        except Exception:  # noqa: BLE001
            pass

    auth = _as_dict(payload.get("auth") or payload.get("AUTH"))
    if not auth:
        return None

    def _oauth(method: str, params: dict[str, Any]) -> dict[str, Any]:
        return _oauth_call(auth=auth, method=method, payload=params, timeout_seconds=timeout_seconds)

    try:
        return _try_call(_oauth)
    except Exception:  # noqa: BLE001
        return None
