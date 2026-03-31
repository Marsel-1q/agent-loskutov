from __future__ import annotations

import logging
import time
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class BitrixService:
    def __init__(
        self,
        webhook_url: str,
        *,
        timeout_seconds: float = 10.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.webhook_url = webhook_url
        self.timeout_seconds = timeout_seconds
        self._client = client
        self._lead_status_by_name_cache: dict[str, str] | None = None
        self._lead_status_by_name_cache_expires_at: float = 0.0

    def _method_url(self, method: str) -> str:
        base = self.webhook_url.rstrip("/") + "/"
        suffix = "" if method.endswith(".json") else ".json"
        return f"{base}{method}{suffix}"

    def call(self, method: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        url = self._method_url(method)
        # Log request (including auth token for debugging)
        logger.info("[BITRIX_REQUEST] method=%s url=%s payload=%s", method, url, payload)
        if self._client is None:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                response = client.post(url, data=payload or {})
                response.raise_for_status()
                data = response.json()
        else:
            response = self._client.post(url, data=payload or {}, timeout=self.timeout_seconds)
            response.raise_for_status()
            data = response.json()

        # Log full response for debugging
        logger.info("[BITRIX_RESPONSE] method=%s status=%s response=%s", method, response.status_code, data)

        if isinstance(data, dict) and data.get("error"):
            raise RuntimeError(f"Bitrix error: {data.get('error_description') or data.get('error')}")

        return data

    @staticmethod
    def _flatten_fields(prefix: str, fields: dict[str, Any]) -> dict[str, Any]:
        flattened: dict[str, Any] = {}
        for key, value in fields.items():
            if value is None:
                continue
            flattened[f"{prefix}[{key}]"] = value
        return flattened

    def add_timeline_comment(
        self,
        *,
        entity_type: str,
        entity_id: str,
        comment: str,
        hidden: bool = True,
    ) -> str | int:
        fields: dict[str, Any] = {
            "ENTITY_TYPE": entity_type,
            "ENTITY_ID": entity_id,
            "COMMENT": comment,
        }
        if hidden:
            fields["IS_HIDDEN"] = "Y"
        data = self.call("crm.timeline.comment.add", self._flatten_fields("fields", fields))
        result = data.get("result")
        if result is None:
            raise RuntimeError("Bitrix error: crm.timeline.comment.add returned empty result")
        return result

    def add_lead_timeline_comment(
        self,
        *,
        lead_id: str,
        comment: str,
        hidden: bool = True,
    ) -> str | int:
        return self.add_timeline_comment(entity_type="lead", entity_id=lead_id, comment=comment, hidden=hidden)

    def update_lead_fields(self, *, lead_id: str, fields: dict[str, Any]) -> None:
        payload: dict[str, Any] = {"id": lead_id}
        payload.update(self._flatten_fields("fields", fields))
        self.call("crm.lead.update", payload)

    @staticmethod
    def _normalize_status_name(name: str) -> str:
        return " ".join(name.strip().lower().split())

    def _fetch_lead_status_by_name(self) -> dict[str, str]:
        data = self.call("crm.status.list", {"filter[ENTITY_ID]": "STATUS"})
        result = data.get("result")
        if not isinstance(result, list):
            raise RuntimeError("Bitrix error: crm.status.list returned unexpected result")

        mapping: dict[str, str] = {}
        for item in result:
            if not isinstance(item, dict):
                continue
            name = item.get("NAME")
            if not isinstance(name, str) or not name.strip():
                continue
            status_id = item.get("STATUS_ID") or item.get("ID")
            if not isinstance(status_id, str) or not status_id.strip():
                continue
            key = self._normalize_status_name(name)
            mapping.setdefault(key, status_id)

        return mapping

    def resolve_lead_status_id_by_name(self, name: str, *, cache_ttl_seconds: float = 300.0) -> str | None:
        if not name.strip():
            return None

        now = time.monotonic()
        if self._lead_status_by_name_cache is None or now >= self._lead_status_by_name_cache_expires_at:
            self._lead_status_by_name_cache = self._fetch_lead_status_by_name()
            self._lead_status_by_name_cache_expires_at = now + cache_ttl_seconds

        return self._lead_status_by_name_cache.get(self._normalize_status_name(name))

    def get_lead(self, lead_id: str) -> dict | None:
        """Get lead by ID, returns dict with TITLE, STATUS_ID, etc.
        
        Args:
            lead_id: Lead ID in Bitrix
        
        Returns:
            Lead dict with fields like TITLE, or None if not found/error
        """
        try:
            data = self.call("crm.lead.get", {"id": lead_id})
            result = data.get("result")
            if isinstance(result, dict):
                return result
        except Exception:  # noqa: BLE001
            pass
        return None

    def is_lead_assigned_to_manager(self, lead_id: str, *, bot_user_id: str | None = None) -> bool:
        """Check if lead is assigned to a human manager (ASSIGNED_BY_ID != bot/0).

        Args:
            lead_id: Lead ID in Bitrix
            bot_user_id: Webhook/bot user ID to exclude from "assigned" check

        Returns:
            True if lead is assigned to a real manager, False otherwise
        """
        lead = self.get_lead(lead_id)
        if not lead:
            return False
        assigned_raw = lead.get("ASSIGNED_BY_ID")
        # Handle None, null, empty string, "0", and numeric 0
        if assigned_raw is None or assigned_raw == "":
            return False
        assigned = str(assigned_raw).strip()
        if not assigned or assigned == "0":
            return False
        if bot_user_id and assigned == str(bot_user_id):
            return False
        return True

    def send_message_to_chat(self, *, dialog_id: str, message: str) -> str | int:
        """Send a message to an OpenLines chat via im.message.add.

        Args:
            dialog_id: Dialog ID, e.g. 'chat123'
            message: Message text to send

        Returns:
            Message ID from Bitrix
        """
        data = self.call("im.message.add", {
            "DIALOG_ID": dialog_id,
            "MESSAGE": message,
        })
        result = data.get("result")
        if result is None:
            raise RuntimeError("Bitrix error: im.message.add returned empty result")
        return result

    def get_openlines_dialog(self, dialog_id: str) -> dict | None:
        """Get dialog info including session_id.
        
        Args:
            dialog_id: Format 'chatXXX' or just 'XXX' (chat ID number)
        
        Returns:
            Dialog info dict with session_id, or None if not found/error
        """
        try:
            data = self.call("imopenlines.dialog.get", {"DIALOG_ID": dialog_id})
            result = data.get("result")
            if isinstance(result, dict):
                return result
        except Exception:  # noqa: BLE001
            pass
        return None

    def get_openlines_dialog_raw(self, params: dict) -> dict | None:
        """Get dialog info using arbitrary params (USER_CODE, CHAT_ID, DIALOG_ID)."""
        try:
            data = self.call("imopenlines.dialog.get", params)
            result = data.get("result")
            if isinstance(result, dict):
                return result
        except Exception:  # noqa: BLE001
            pass
        return None

    def get_chat_history(self, chat_id: int, session_id: int, limit: int = 20) -> list[dict]:
        """Fetch message history from Bitrix OpenLines.
        
        Args:
            chat_id: Numeric chat ID
            session_id: Session ID from get_openlines_dialog
            limit: Max messages to fetch (default 20)
        
        Returns:
            List of message dicts with 'author_id', 'text', 'date' keys
        """
        try:
            data = self.call(
                "imopenlines.session.history.get",
                {"CHAT_ID": chat_id, "SESSION_ID": session_id, "LIMIT": limit},
            )
            result = data.get("result")
            if isinstance(result, dict):
                messages = result.get("messages")
                if isinstance(messages, list):
                    return messages
        except Exception:  # noqa: BLE001
            pass
        return []

    def get_dialog_messages(self, dialog_id: str, limit: int = 20) -> list[dict]:
        """Fetch message history from Bitrix IM using im.dialog.messages.get.

        Args:
            dialog_id: Dialog ID (e.g. 'chat123')
            limit: Max messages to fetch (default 20)

        Returns:
            List of message dicts
        """
        data = self.call(
            "im.dialog.messages.get",
            {"DIALOG_ID": dialog_id, "LIMIT": limit},
        )
        result = data.get("result")
        if isinstance(result, dict):
            messages = result.get("messages")
            if isinstance(messages, list):
                return messages
        return []
