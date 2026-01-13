from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from assistant_loskutov.bitrix.service import BitrixService
from assistant_loskutov.core.deps import get_bitrix_service, get_kb_service, get_llm_service
from assistant_loskutov.db.models import Conversation, Message
from assistant_loskutov.db.session import get_db_session
from assistant_loskutov.main import app


def _openlines_form_payload(*, chat_id: str = "6007426762", message_id: str = "29") -> dict[str, str]:
    return {
        "event": "ONOPENLINEMESSAGEADD",
        "data[DATA][connector][connector_id]": "telegrambot",
        "data[DATA][connector][line_id]": "1",
        "data[DATA][connector][chat_id]": chat_id,
        "data[DATA][connector][user_id]": "11",
        "data[DATA][message][id]": message_id,
        "data[DATA][message][text]": "Здарова",
    }


def test_openlines_event_parsing_creates_messages(client, db_sessionmaker):
    response = client.post("/bitrix/events", data=_openlines_form_payload())
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["duplicate"] is False
    assert body["draft_text"]
    assert body["state"] == "ASK_EXAM_TYPE"

    with db_sessionmaker() as db:
        conversation = db.scalar(select(Conversation).where(Conversation.openline_chat_id == "6007426762").limit(1))
        assert conversation is not None
        assert conversation.source == "telegrambot"

        message = db.scalar(
            select(Message).where(Message.external_message_id == "ol:telegrambot:1:6007426762:29").limit(1)
        )
        assert message is not None
        assert message.direction == "in"
        assert message.text == "Здарова"


@dataclass
class _BitrixMock:
    service: BitrixService
    seen: list[tuple[str, dict[str, str]]]


@pytest.fixture()
def bitrix_mock():
    seen: list[tuple[str, dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.content.decode()
        parsed = {k: v[0] for k, v in parse_qs(body).items()}
        seen.append((str(request.url), parsed))

        if str(request.url).endswith("imopenlines.dialog.get.json"):
            return httpx.Response(200, json={"result": {"entity_data_1": "Y|LEAD|123|"}})
        if str(request.url).endswith("crm.timeline.comment.add.json"):
            return httpx.Response(200, json={"result": 777})
        if str(request.url).endswith("crm.status.list.json"):
            return httpx.Response(
                200,
                json={"result": [{"ENTITY_ID": "STATUS", "STATUS_ID": "IN_WORK", "NAME": "ВЗЯТО В РАБОТУ"}]},
            )
        if str(request.url).endswith("crm.lead.update.json"):
            return httpx.Response(200, json={"result": True})
        return httpx.Response(404, json={"error": "UNKNOWN"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = BitrixService("https://example.bitrix24.ru/rest/1/TOKEN/", client=client)
    return _BitrixMock(service=service, seen=seen)


def test_openlines_event_resolves_lead_and_publishes_comment(db_sessionmaker, bitrix_mock):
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

    try:
        with TestClient(app) as client:
            response = client.post("/bitrix/events", data=_openlines_form_payload())
            assert response.status_code == 200
            body = response.json()
            assert body["status"] == "ok"
            assert body["bitrix_published"] is True
            assert body["bitrix_comment_id"] == "777"

        with db_sessionmaker() as db:
            conversation = db.scalar(select(Conversation).where(Conversation.openline_chat_id == "6007426762").limit(1))
            assert conversation is not None
            assert conversation.lead_id == "123"

        assert len(bitrix_mock.seen) == 4
        url1, data1 = bitrix_mock.seen[0]
        assert url1.endswith("/imopenlines.dialog.get.json")
        assert data1["USER_CODE"] == "telegrambot|1|6007426762|11"

        url2, data2 = bitrix_mock.seen[1]
        assert url2.endswith("/crm.timeline.comment.add.json")
        assert data2["fields[ENTITY_TYPE]"] == "lead"
        assert data2["fields[ENTITY_ID]"] == "123"
        assert "Draft-ответ" in data2["fields[COMMENT]"]
        assert data2["fields[IS_HIDDEN]"] == "Y"

        url3, data3 = bitrix_mock.seen[2]
        assert url3.endswith("/crm.status.list.json")
        assert data3["filter[ENTITY_ID]"] == "STATUS"

        url4, data4 = bitrix_mock.seen[3]
        assert url4.endswith("/crm.lead.update.json")
        assert data4["id"] == "123"
        assert data4["fields[STATUS_ID]"] == "IN_WORK"
    finally:
        app.dependency_overrides.clear()


def test_openlines_event_is_idempotent_by_message_id(db_sessionmaker, bitrix_mock):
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

    try:
        with TestClient(app) as client:
            payload = _openlines_form_payload(chat_id="6007426762", message_id="99")
            response1 = client.post("/bitrix/events", data=payload)
            assert response1.status_code == 200
            assert response1.json()["duplicate"] is False

            response2 = client.post("/bitrix/events", data=payload)
            assert response2.status_code == 200
            assert response2.json()["duplicate"] is True
    finally:
        app.dependency_overrides.clear()
