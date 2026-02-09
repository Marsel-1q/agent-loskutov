from __future__ import annotations

from assistant_loskutov.bitrix.events import NormalizedBitrixEvent
from assistant_loskutov.services.history_sync_service import _resolve_dialog_params


def _event(chat_id: str) -> NormalizedBitrixEvent:
    return NormalizedBitrixEvent(
        openline_chat_id=chat_id,
        text="test",
        external_message_id=None,
        lead_id=None,
        source="telegrambot",
    )


def test_resolve_dialog_params_prefers_direct_user_code_payload():
    params = _resolve_dialog_params({"openlines_user_code": "telegrambot|1|6007426762|11"}, _event("6007426762"))
    assert params == {"USER_CODE": "telegrambot|1|6007426762|11"}


def test_resolve_dialog_params_uses_chat_id_when_user_code_absent():
    params = _resolve_dialog_params({}, _event("6007426762"))
    assert params == {"CHAT_ID": 6007426762}
