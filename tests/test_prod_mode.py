"""Tests for agent prod mode: direct messaging, handoff (comment-only), lead assignment skip, backward compat."""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from assistant_loskutov.bitrix.service import BitrixService
from assistant_loskutov.core.deps import get_bitrix_service, get_kb_service, get_llm_service
from assistant_loskutov.core.settings import get_settings
from assistant_loskutov.db.session import get_db_session
from assistant_loskutov.main import app


@dataclass
class _BitrixMock:
    service: BitrixService
    seen: list[tuple[str, dict[str, str]]]


def _make_mock(*, assigned_by_id: str = "1") -> _BitrixMock:
    """Create a Bitrix mock that responds to all needed endpoints."""
    seen: list[tuple[str, dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.content.decode()
        parsed = {k: v[0] for k, v in parse_qs(body).items()}
        seen.append((str(request.url), parsed))
        url = str(request.url)
        if url.endswith("crm.timeline.comment.add.json"):
            return httpx.Response(200, json={"result": 777})
        if url.endswith("crm.status.list.json"):
            return httpx.Response(200, json={
                "result": [
                    {"ENTITY_ID": "STATUS", "STATUS_ID": "IN_WORK", "NAME": "ВЗЯТО В РАБОТУ"},
                ]
            })
        if url.endswith("crm.lead.update.json"):
            return httpx.Response(200, json={"result": True})
        if url.endswith("crm.lead.get.json"):
            result_data = {"ID": "123", "TITLE": "Тест"}
            if assigned_by_id is not None:
                result_data["ASSIGNED_BY_ID"] = assigned_by_id
            return httpx.Response(200, json={"result": result_data})
        if url.endswith("im.message.add.json"):
            return httpx.Response(200, json={"result": 999})
        if url.endswith("imopenlines.dialog.get.json"):
            # Always return the same internal id regardless of the params
            # This simulates that all dialog resolution methods lead to the same dialog
            return httpx.Response(200, json={"result": {"id": 12345, "chat_id": 12345}})
        return httpx.Response(404, json={"error": "UNKNOWN"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = BitrixService("https://example.bitrix24.ru/rest/1/TOKEN/", client=client)
    return _BitrixMock(service=service, seen=seen)


def _setup_overrides(db_sessionmaker, bitrix_mock: _BitrixMock):
    """Install FastAPI dependency overrides."""
    def _override_get_db_session():
        db: Session = db_sessionmaker()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db_session] = _override_get_db_session
    app.dependency_overrides[get_kb_service] = lambda: None
    app.dependency_overrides[get_llm_service] = lambda: None
    app.dependency_overrides[get_bitrix_service] = lambda: bitrix_mock.service


def _post_event(test_client: TestClient) -> dict:
    payload = {
        "openline_chat_id": "chat-1",
        "external_message_id": "msg-1",
        "text": "Здравствуйте!",
        "source": "whatsapp",
        "lead_id": "123",
    }
    response = test_client.post("/bitrix/events", json=payload)
    assert response.status_code == 200
    return response.json()


# --- Test 1: Prod mode sends direct message + comment ---
def test_prod_mode_sends_message_and_comment(db_sessionmaker, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("AGENT_PROD_MODE", "true")
    monkeypatch.setenv("BITRIX_BOT_USER_ID", "1")  # lead ASSIGNED_BY_ID=1 = bot's own user
    monkeypatch.setenv("BITRIX_LEAD_FIELD_STATE", "UF_STATE")
    monkeypatch.setenv("BITRIX_LEAD_FIELD_NEED_HUMAN", "UF_NEED_HUMAN")
    monkeypatch.setenv("BITRIX_LEAD_FIELD_PRIORITY", "UF_PRIORITY")

    mock = _make_mock(assigned_by_id="1")  # assigned to bot = agent can proceed
    _setup_overrides(db_sessionmaker, mock)

    try:
        with TestClient(app) as client:
            body = _post_event(client)
            assert body["status"] == "ok"
            assert body["bitrix_published"] is True
            assert body["bitrix_message_sent"] is True
            assert body["skipped_assigned_lead"] is False

        # Verify im.message.add was called
        im_calls = [url for url, _ in mock.seen if url.endswith("im.message.add.json")]
        assert len(im_calls) == 1, f"Expected 1 im.message.add call, got {len(im_calls)}"

        # Verify crm.timeline.comment.add was also called
        comment_calls = [url for url, _ in mock.seen if url.endswith("crm.timeline.comment.add.json")]
        assert len(comment_calls) == 1
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()


# --- Test 2: Prod mode with handoff → comment only, no direct message ---
def test_prod_mode_handoff_comment_only(db_sessionmaker, monkeypatch):
    """When handoff is triggered, prod mode should still only post a comment."""
    get_settings.cache_clear()
    monkeypatch.setenv("AGENT_PROD_MODE", "true")
    monkeypatch.setenv("BITRIX_BOT_USER_ID", "1")
    monkeypatch.setenv("BITRIX_LEAD_FIELD_STATE", "UF_STATE")
    monkeypatch.setenv("BITRIX_LEAD_FIELD_NEED_HUMAN", "UF_NEED_HUMAN")
    monkeypatch.setenv("BITRIX_LEAD_FIELD_PRIORITY", "UF_PRIORITY")

    mock = _make_mock(assigned_by_id="1")
    _setup_overrides(db_sessionmaker, mock)

    try:
        with TestClient(app) as client:
            # We issue a greeting → the draft is generated, no handoff by default
            # Handoff is controlled by orchestrator, so we test publish_draft_to_bitrix directly
            pass

        # Test publish_draft_to_bitrix directly with handoff_reason
        from assistant_loskutov.services.bitrix_publish_service import publish_draft_to_bitrix
        from assistant_loskutov.db.models import Conversation

        settings = get_settings()
        conv = Conversation(openline_chat_id="chat-1", lead_id="123", state="ASK_EXAM_TYPE")

        result = publish_draft_to_bitrix(
            bitrix_service=mock.service,
            settings=settings,
            conversation=conv,
            draft_text="Перевожу вас на менеджера",
            incoming_text="Позвоните мне",
            handoff_reason="Клиент просит позвонить",
            previous_state="NEW",
            crm_entity_type="lead",
            crm_entity_id="123",
        )

        assert result.bitrix_published is True
        assert result.bitrix_message_sent is False  # No direct message when handoff!
        assert result.skipped_assigned_lead is False

        # im.message.add should NOT have been called
        im_calls = [url for url, _ in mock.seen if url.endswith("im.message.add.json")]
        assert len(im_calls) == 0, f"im.message.add should not be called on handoff, got {len(im_calls)}"
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()


# --- Test 3a: Prod mode processes NEW lead (not assigned) ---
def test_prod_mode_processes_new_lead(db_sessionmaker, monkeypatch):
    """New lead with ASSIGNED_BY_ID=None should be processed (not skipped)."""
    get_settings.cache_clear()
    monkeypatch.setenv("AGENT_PROD_MODE", "true")
    monkeypatch.setenv("BITRIX_BOT_USER_ID", "1")
    monkeypatch.setenv("BITRIX_LEAD_FIELD_STATE", "UF_STATE")
    monkeypatch.setenv("BITRIX_LEAD_FIELD_NEED_HUMAN", "UF_NEED_HUMAN")
    monkeypatch.setenv("BITRIX_LEAD_FIELD_PRIORITY", "UF_PRIORITY")

    mock = _make_mock(assigned_by_id=None)  # New lead, not assigned
    _setup_overrides(db_sessionmaker, mock)

    try:
        from assistant_loskutov.services.bitrix_publish_service import publish_draft_to_bitrix
        from assistant_loskutov.db.models import Conversation

        settings = get_settings()
        conv = Conversation(openline_chat_id="chat-1", lead_id="123", state="ASK_EXAM_TYPE")

        result = publish_draft_to_bitrix(
            bitrix_service=mock.service,
            settings=settings,
            conversation=conv,
            draft_text="Какой экзамен вас интересует",
            incoming_text="Здравствуйте",
            handoff_reason=None,
            previous_state="NEW",
            crm_entity_type="lead",
            crm_entity_id="123",
        )

        # Should NOT skip - this is a new unassigned lead
        assert result.skipped_assigned_lead is False
        assert result.bitrix_published is True  # Comment should be created
        assert result.bitrix_message_sent is True  # Direct message should be sent in prod mode

        # im.message.add should be called
        im_calls = [url for url, _ in mock.seen if url.endswith("im.message.add.json")]
        assert len(im_calls) == 1

        # Comment should also be created
        comment_calls = [url for url, _ in mock.seen if url.endswith("crm.timeline.comment.add.json")]
        assert len(comment_calls) == 1
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()


# --- Test 3: Prod mode skips lead assigned to manager ---
def test_prod_mode_skips_assigned_lead(db_sessionmaker, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("AGENT_PROD_MODE", "true")
    monkeypatch.setenv("BITRIX_BOT_USER_ID", "1")
    monkeypatch.setenv("BITRIX_LEAD_FIELD_STATE", "UF_STATE")

    mock = _make_mock(assigned_by_id="42")  # assigned to manager with ID=42 (not bot)
    _setup_overrides(db_sessionmaker, mock)

    try:
        from assistant_loskutov.services.bitrix_publish_service import publish_draft_to_bitrix
        from assistant_loskutov.db.models import Conversation

        settings = get_settings()
        conv = Conversation(openline_chat_id="chat-1", lead_id="123", state="ASK_EXAM_TYPE")

        result = publish_draft_to_bitrix(
            bitrix_service=mock.service,
            settings=settings,
            conversation=conv,
            draft_text="Какой экзамен вас интересует",
            incoming_text="Здравствуйте",
            handoff_reason=None,
            previous_state="NEW",
            crm_entity_type="lead",
            crm_entity_id="123",
        )

        assert result.skipped_assigned_lead is True
        assert result.bitrix_published is False
        assert result.bitrix_message_sent is False
        assert result.bitrix_error is None

        # No im.message.add calls
        im_calls = [url for url, _ in mock.seen if url.endswith("im.message.add.json")]
        assert len(im_calls) == 0

        # No comment calls
        comment_calls = [url for url, _ in mock.seen if url.endswith("crm.timeline.comment.add.json")]
        assert len(comment_calls) == 0
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()


# --- Test 4: Test mode backward compatibility (only comments) ---
def test_test_mode_backward_compat(db_sessionmaker, monkeypatch):
    """AGENT_PROD_MODE=false should produce only timeline comments (existing behavior)."""
    get_settings.cache_clear()
    monkeypatch.setenv("AGENT_PROD_MODE", "false")
    monkeypatch.setenv("BITRIX_LEAD_FIELD_STATE", "UF_STATE")
    monkeypatch.setenv("BITRIX_LEAD_FIELD_NEED_HUMAN", "UF_NEED_HUMAN")
    monkeypatch.setenv("BITRIX_LEAD_FIELD_PRIORITY", "UF_PRIORITY")

    mock = _make_mock(assigned_by_id="42")  # even with manager assigned, test mode doesn't check
    _setup_overrides(db_sessionmaker, mock)

    try:
        with TestClient(app) as client:
            body = _post_event(client)
            assert body["status"] == "ok"
            assert body["bitrix_published"] is True
            assert body["bitrix_message_sent"] is False  # No direct message in test mode
            assert body["skipped_assigned_lead"] is False  # No lead check in test mode

        # Only comment call, no im.message.add
        im_calls = [url for url, _ in mock.seen if url.endswith("im.message.add.json")]
        assert len(im_calls) == 0
        comment_calls = [url for url, _ in mock.seen if url.endswith("crm.timeline.comment.add.json")]
        assert len(comment_calls) == 1
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()


# --- Test 5: BitrixService.is_lead_assigned_to_manager ---
def test_is_lead_assigned_to_manager():
    """Unit test for the is_lead_assigned_to_manager method."""
    mock = _make_mock(assigned_by_id="42")
    service = mock.service

    # Assigned to manager (42 != bot user 1)
    assert service.is_lead_assigned_to_manager("123", bot_user_id="1") is True

    # Assigned to bot (1 == bot user 1) → not a manager
    mock2 = _make_mock(assigned_by_id="1")
    assert mock2.service.is_lead_assigned_to_manager("123", bot_user_id="1") is False

    # No bot_user_id specified — any assignment counts
    mock3 = _make_mock(assigned_by_id="1")
    assert mock3.service.is_lead_assigned_to_manager("123") is True


def test_is_lead_assigned_to_manager_new_lead_no_assignment():
    """New lead with no ASSIGNED_BY_ID (None/null) should NOT be considered assigned."""
    mock = _make_mock(assigned_by_id=None)  # New lead, not assigned yet
    service = mock.service

    # New lead with ASSIGNED_BY_ID=None should return False (not assigned)
    assert service.is_lead_assigned_to_manager("123", bot_user_id="1") is False

    # Also test with empty string
    mock2 = _make_mock(assigned_by_id="")
    assert mock2.service.is_lead_assigned_to_manager("123", bot_user_id="1") is False

    # Also test with "0"
    mock3 = _make_mock(assigned_by_id="0")
    assert mock3.service.is_lead_assigned_to_manager("123", bot_user_id="1") is False

    # Also test with numeric 0
    mock4 = _make_mock(assigned_by_id=0)
    assert mock4.service.is_lead_assigned_to_manager("123", bot_user_id="1") is False


# --- Test 6: BitrixService.send_message_to_chat ---
def test_send_message_to_chat():
    """Unit test for the send_message_to_chat method."""
    mock = _make_mock()
    result = mock.service.send_message_to_chat(dialog_id="chat123", message="Привет!")
    assert result == 999

    im_calls = [(url, data) for url, data in mock.seen if url.endswith("im.message.add.json")]
    assert len(im_calls) == 1
    _, data = im_calls[0]
    assert data["DIALOG_ID"] == "chat123"
    assert data["MESSAGE"] == "Привет!"


# --- Test 7: _resolve_dialog_id uses openlines_user_code from conversation meta ---
def test_resolve_dialog_id_uses_user_code_from_meta():
    """When conversation.meta has openlines_user_code, it should be used for dialog resolution."""
    from assistant_loskutov.db.models import Conversation
    from assistant_loskutov.services.bitrix_publish_service import _resolve_dialog_id

    mock = _make_mock()
    # Conversation with numeric openline_chat_id but with openlines_user_code in meta
    conv = Conversation(
        openline_chat_id="6007426762",  # Numeric chat_id
        lead_id="123",
        meta={"openlines_user_code": "telegrambot|1|6007426762|11"},
    )

    # Should use USER_CODE from meta and return correct dialog_id
    dialog_id = _resolve_dialog_id(conv.openline_chat_id, mock.service, conv)
    assert dialog_id == "chat12345", f"Expected chat12345, got {dialog_id}"

    # Verify imopenlines.dialog.get was called with USER_CODE
    dialog_calls = [(url, data) for url, data in mock.seen if url.endswith("imopenlines.dialog.get.json")]
    assert len(dialog_calls) == 1
    _, data = dialog_calls[0]
    assert data["USER_CODE"] == "telegrambot|1|6007426762|11"


# --- Test 8: _resolve_dialog_id falls back to CHAT_ID when no user_code in meta ---
def test_resolve_dialog_id_falls_back_to_chat_id():
    """When no openlines_user_code in meta, should resolve via CHAT_ID."""
    from assistant_loskutov.db.models import Conversation
    from assistant_loskutov.services.bitrix_publish_service import _resolve_dialog_id

    mock = _make_mock()
    conv = Conversation(
        openline_chat_id="6007426762",  # Numeric chat_id
        lead_id="123",
        meta={},  # No user_code
    )

    dialog_id = _resolve_dialog_id(conv.openline_chat_id, mock.service, conv)
    assert dialog_id == "chat12345", f"Expected chat12345, got {dialog_id}"

    # Verify imopenlines.dialog.get was called with CHAT_ID
    dialog_calls = [(url, data) for url, data in mock.seen if url.endswith("imopenlines.dialog.get.json")]
    assert len(dialog_calls) == 1
    _, data = dialog_calls[0]
    assert data["CHAT_ID"] == "6007426762"


# --- Test 9: _resolve_dialog_id handles chatXXX format ---
def test_resolve_dialog_id_chat_format():
    """When openline_chat_id is already in 'chatXXX' format."""
    from assistant_loskutov.db.models import Conversation
    from assistant_loskutov.services.bitrix_publish_service import _resolve_dialog_id

    mock = _make_mock()
    conv = Conversation(
        openline_chat_id="chat123",
        lead_id="123",
        meta={},
    )

    dialog_id = _resolve_dialog_id(conv.openline_chat_id, mock.service, conv)
    assert dialog_id == "chat12345", f"Expected chat12345, got {dialog_id}"

    # Verify imopenlines.dialog.get was called with DIALOG_ID
    dialog_calls = [(url, data) for url, data in mock.seen if url.endswith("imopenlines.dialog.get.json")]
    assert len(dialog_calls) == 1
    _, data = dialog_calls[0]
    assert data["DIALOG_ID"] == "chat123"
