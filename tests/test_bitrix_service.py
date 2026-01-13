from __future__ import annotations

import httpx
import pytest

from assistant_loskutov.bitrix.service import BitrixService


def test_bitrix_service_builds_method_url_with_json_suffix():
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        return httpx.Response(200, json={"result": 1})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = BitrixService("https://example.bitrix24.ru/rest/1/TOKEN/", client=client)

    data = service.call("crm.lead.add", {"fields": {"TITLE": "test"}})
    assert data == {"result": 1}
    assert seen_urls == ["https://example.bitrix24.ru/rest/1/TOKEN/crm.lead.add.json"]


def test_bitrix_service_raises_on_bitrix_error():
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": "ERROR", "error_description": "boom"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = BitrixService("https://example.bitrix24.ru/rest/1/TOKEN/", client=client)

    with pytest.raises(RuntimeError, match="boom"):
        service.call("crm.lead.add", {})

