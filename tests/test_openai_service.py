from __future__ import annotations

import httpx
import pytest

from assistant_loskutov.llm.openai_service import LLMError, OpenAIConfig, OpenAIService


def test_openai_service_rewrite_draft_happy_path():
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"choices": [{"message": {"content": "Перефразировано?"}}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = OpenAIService(OpenAIConfig(api_key="sk-test", model="gpt-4o", base_url="https://api.openai.com/v1"), client=client)

    text = service.rewrite_draft("Черновик", context="state=ASK_EXAM_TYPE")
    assert text == "Перефразировано?"
    assert seen["auth"] == "Bearer sk-test"
    assert str(seen["url"]).endswith("/chat/completions")


def test_openai_service_raises_on_http_error():
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = OpenAIService(OpenAIConfig(api_key="sk-test"), client=client)

    with pytest.raises(LLMError):
        service.rewrite_draft("Черновик", context="x")


def test_openai_service_uses_responses_api_for_gpt5_models():
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(
            200,
            json={
                "output": [
                    {
                        "content": [{"type": "output_text", "text": "Ответ из responses"}],
                    }
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = OpenAIService(
        OpenAIConfig(api_key="sk-test", model="gpt-5-nano-2025-08-07", base_url="https://api.openai.com/v1"),
        client=client,
    )

    text = service.rewrite_draft("Черновик", context="ctx")
    assert text == "Ответ из responses"
    assert str(seen["url"]).endswith("/responses")


def test_openai_service_falls_back_to_responses_on_400():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if str(request.url).endswith("/chat/completions"):
            return httpx.Response(400, json={"error": {"message": "chat/completions not allowed"}})
        return httpx.Response(200, json={"output_text": "Ок"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = OpenAIService(
        OpenAIConfig(api_key="sk-test", model="gpt-4o", base_url="https://api.openai.com/v1"),
        client=client,
    )

    assert service.rewrite_draft("Черновик", context="ctx") == "Ок"
    assert any(path.endswith("/chat/completions") for path in calls)
    assert any(path.endswith("/responses") for path in calls)
