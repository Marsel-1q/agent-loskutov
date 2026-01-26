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


@pytest.fixture()
def bitrix_mock():
    seen: list[tuple[str, dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.content.decode()
        parsed = {k: v[0] for k, v in parse_qs(body).items()}
        seen.append((str(request.url), parsed))
        if str(request.url).endswith("crm.timeline.comment.add.json"):
            return httpx.Response(200, json={"result": 777})
        if str(request.url).endswith("crm.status.list.json"):
            return httpx.Response(
                200,
                json={
                    "result": [
                        {"ENTITY_ID": "STATUS", "STATUS_ID": "IN_WORK", "NAME": "ВЗЯТО В РАБОТУ"},
                        {"ENTITY_ID": "STATUS", "STATUS_ID": "WAIT_VK", "NAME": "ЖДЕМ ДОБАВЛЕНИЯ"},
                        {"ENTITY_ID": "STATUS", "STATUS_ID": "REFUSAL", "NAME": "ОТКАЗ"},
                    ]
                },
            )
        if str(request.url).endswith("crm.lead.update.json"):
            return httpx.Response(200, json={"result": True})
        if str(request.url).endswith("crm.lead.get.json"):
            return httpx.Response(200, json={"result": {"ID": "123", "TITLE": "Тест - Авито"}})
        if str(request.url).endswith("imopenlines.dialog.get.json"):
            return httpx.Response(200, json={"result": {}})
        return httpx.Response(404, json={"error": "UNKNOWN"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = BitrixService("https://example.bitrix24.ru/rest/1/TOKEN/", client=client)
    return _BitrixMock(service=service, seen=seen)


def test_bitrix_events_publishes_timeline_comment_and_updates_lead_fields(db_sessionmaker, bitrix_mock, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("BITRIX_LEAD_FIELD_STATE", "UF_STATE")
    monkeypatch.setenv("BITRIX_LEAD_FIELD_NEED_HUMAN", "UF_NEED_HUMAN")
    monkeypatch.setenv("BITRIX_LEAD_FIELD_PRIORITY", "UF_PRIORITY")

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
            assert body["bitrix_published"] is True
            assert body["bitrix_comment_id"] == "777"
            assert body["bitrix_lead_updated"] is True

        assert len(bitrix_mock.seen) == 4

        # First call is crm.lead.get (for subject extraction)
        url1_new, _data1_new = bitrix_mock.seen[0]
        assert url1_new.endswith("/crm.lead.get.json")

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
        assert data4["fields[UF_STATE]"] == "ASK_EXAM_TYPE"
        assert data4["fields[UF_NEED_HUMAN]"] == "N"
        assert data4["fields[UF_PRIORITY]"] == "P4"
        assert data4["fields[STATUS_ID]"] == "IN_WORK"
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()


def test_bitrix_events_does_not_move_lead_stage_when_disabled(db_sessionmaker, bitrix_mock, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("BITRIX_LEAD_STAGE_UPDATES_ENABLED", "false")
    monkeypatch.setenv("BITRIX_LEAD_FIELD_STATE", "UF_STATE")
    monkeypatch.setenv("BITRIX_LEAD_FIELD_NEED_HUMAN", "UF_NEED_HUMAN")
    monkeypatch.setenv("BITRIX_LEAD_FIELD_PRIORITY", "UF_PRIORITY")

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
            assert body["bitrix_published"] is True
            assert body["bitrix_comment_id"] == "777"
            assert body["bitrix_lead_updated"] is True

        assert len(bitrix_mock.seen) == 3

        url1_new, _data1_new = bitrix_mock.seen[0]
        assert url1_new.endswith("/crm.lead.get.json")

        url2, _data2 = bitrix_mock.seen[1]
        assert url2.endswith("/crm.timeline.comment.add.json")

        url3, data3 = bitrix_mock.seen[2]
        assert url3.endswith("/crm.lead.update.json")
        assert data3["id"] == "123"
        assert data3["fields[UF_STATE]"] == "ASK_EXAM_TYPE"
        assert data3["fields[UF_NEED_HUMAN]"] == "N"
        assert data3["fields[UF_PRIORITY]"] == "P4"
        assert "fields[STATUS_ID]" not in data3
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()
