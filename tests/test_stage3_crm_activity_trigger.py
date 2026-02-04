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
        if str(request.url).endswith("crm.activity.get.json"):
            return httpx.Response(
                200,
                json={
                    "result": {
                        "ID": "999",
                        "OWNER_TYPE_ID": "1",
                        "OWNER_ID": "123",
                        "PROVIDER_ID": "IMOPENLINES",
                        "DIRECTION": "1",
                        "DESCRIPTION": "Здравствуйте!",
                        "LAST_UPDATED": "2025-12-13T22:00:00+03:00",
                    }
                },
            )
        if str(request.url).endswith("crm.timeline.comment.add.json"):
            return httpx.Response(200, json={"result": 777})
        if str(request.url).endswith("crm.status.list.json"):
            return httpx.Response(
                200,
                json={"result": [{"ENTITY_ID": "STATUS", "STATUS_ID": "IN_WORK", "NAME": "ВЗЯТО В РАБОТУ"}]},
            )
        if str(request.url).endswith("crm.lead.update.json"):
            return httpx.Response(200, json={"result": True})
        if str(request.url).endswith("imopenlines.dialog.get.json"):
            return httpx.Response(200, json={"result": {}})
        if str(request.url).endswith("crm.lead.get.json"):
            return httpx.Response(200, json={"result": {"ID": "123", "TITLE": "Тест - Авито"}})
        return httpx.Response(404, json={"error": "UNKNOWN"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = BitrixService("https://example.bitrix24.ru/rest/1/TOKEN/", client=client)
    return _BitrixMock(service=service, seen=seen)


def test_crm_activity_event_triggers_draft_pipeline(db_sessionmaker, bitrix_mock, monkeypatch):
    """CRM Activity events are now skipped - we only process OpenLines events."""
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
            event_payload = {"event": "ONCRMACTIVITYADD", "data": {"FIELDS": {"ID": "999"}}}
            response = client.post("/bitrix/events", json=event_payload)
            assert response.status_code == 200
            body = response.json()
            # CRM Activity events are now skipped - only OpenLines events are processed
            assert body["status"] == "ok"
            # No further processing - event was skipped (no draft generated)
            assert not body.get("draft_text")  # No draft text
            assert not body.get("conversation_id")  # No conversation created

        # No Bitrix API calls should be made for skipped CRM Activity events
        assert len(bitrix_mock.seen) == 0
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()
