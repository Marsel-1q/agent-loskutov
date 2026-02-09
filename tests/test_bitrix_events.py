from __future__ import annotations

from sqlalchemy import func, select

from assistant_loskutov.db.models import Conversation, Message


def test_bitrix_events_creates_conversation_and_message(client, db_sessionmaker):
    payload = {
        "openline_chat_id": "chat-1",
        "external_message_id": "msg-1",
        "text": "Здравствуйте!",
        "source": "whatsapp",
        "lead_id": "123",
    }
    response = client.post("/bitrix/events", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["duplicate"] is False
    assert body["conversation_id"]
    assert body["message_id"]
    assert body["draft_message_id"]
    assert body["draft_text"]
    assert body["state"]
    assert body["llm_used"] is False
    assert body["llm_error"] is None
    assert body["kb_tariffs_count"] is None

    with db_sessionmaker() as db:
        conversation = db.scalar(select(Conversation).where(Conversation.openline_chat_id == "chat-1").limit(1))
        assert conversation is not None
        assert conversation.lead_id == "123"
        assert conversation.source == "whatsapp"
        assert conversation.last_client_message_at is not None
        assert conversation.state == "ASK_EXAM_TYPE"

        message = db.scalar(select(Message).where(Message.external_message_id == "msg-1").limit(1))
        assert message is not None
        assert message.text == "Здравствуйте!"
        assert message.direction == "in"

        draft_message = db.scalar(
            select(Message).where(Message.conversation_id == conversation.id, Message.direction == "out_draft").limit(1)
        )
        assert draft_message is not None
        assert draft_message.text


def test_bitrix_events_is_idempotent_by_external_message_id(client):
    payload = {
        "openline_chat_id": "chat-1",
        "external_message_id": "msg-dup",
        "text": "Первое сообщение",
    }
    response1 = client.post("/bitrix/events", json=payload)
    assert response1.status_code == 200
    assert response1.json()["duplicate"] is False

    response2 = client.post("/bitrix/events", json=payload)
    assert response2.status_code == 200
    assert response2.json()["duplicate"] is True


def test_bitrix_events_skips_payload_without_text(client, db_sessionmaker):
    payload = {
        "openline_chat_id": "chat-no-text",
        "external_message_id": "msg-no-text",
        "source": "whatsapp",
    }
    response = client.post("/bitrix/events", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["conversation_id"] is None
    assert body["message_id"] is None

    with db_sessionmaker() as db:
        conversations = db.scalar(select(func.count()).select_from(Conversation))
        messages = db.scalar(select(func.count()).select_from(Message))
        assert conversations == 0
        assert messages == 0
