from __future__ import annotations

import httpx
import pytest

from assistant_loskutov.llm.openai_service import LLMError, OpenAIConfig, OpenAIService


def test_openai_service_rewrite_draft_happy_path():
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"draft_text": "\u041f\u0435\u0440\u0435\u0444\u0440\u0430\u0437\u0438\u0440\u043e\u0432\u0430\u043d\u043e?", "requirement_state": "ASK_EXAM_TYPE"}'}}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = OpenAIService(OpenAIConfig(api_key="sk-test", model="gpt-4o", base_url="https://api.openai.com/v1"), client=client)

    result = service.rewrite_draft("\u0427\u0435\u0440\u043d\u043e\u0432\u0438\u043a", context="state=ASK_EXAM_TYPE")
    assert result == {"draft_text": "\u041f\u0435\u0440\u0435\u0444\u0440\u0430\u0437\u0438\u0440\u043e\u0432\u0430\u043d\u043e?", "requirement_state": "ASK_EXAM_TYPE", "trial_time_response": None}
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
                        "content": [{"type": "output_text", "text": '{"draft_text": "\u041e\u0442\u0432\u0435\u0442 \u0438\u0437 responses", "requirement_state": "ASK_EXAM_TYPE"}'}],
                    }
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = OpenAIService(
        OpenAIConfig(api_key="sk-test", model="gpt-5-nano-2025-08-07", base_url="https://api.openai.com/v1"),
        client=client,
    )

    result = service.rewrite_draft("\u0427\u0435\u0440\u043d\u043e\u0432\u0438\u043a", context="ctx")
    assert result == {"draft_text": "\u041e\u0442\u0432\u0435\u0442 \u0438\u0437 responses", "requirement_state": "ASK_EXAM_TYPE", "trial_time_response": None}
    assert str(seen["url"]).endswith("/responses")


def test_openai_service_falls_back_to_responses_on_400():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if str(request.url).endswith("/chat/completions"):
            return httpx.Response(400, json={"error": {"message": "chat/completions not allowed"}})
        return httpx.Response(200, json={"output_text": '{"draft_text": "\u041e\u043a", "requirement_state": "ASK_EXAM_TYPE"}'})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = OpenAIService(
        OpenAIConfig(api_key="sk-test", model="gpt-4o", base_url="https://api.openai.com/v1"),
        client=client,
    )

    result = service.rewrite_draft("\u0427\u0435\u0440\u043d\u043e\u0432\u0438\u043a", context="ctx")
    assert result == {"draft_text": "\u041e\u043a", "requirement_state": "ASK_EXAM_TYPE", "trial_time_response": None}
    assert any(path.endswith("/chat/completions") for path in calls)
    assert any(path.endswith("/responses") for path in calls)


def test_openai_service_propose_facts_happy_path():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": '{"trial_time_candidate":"11.10","role_candidate":"родитель","pause_intent_candidate":null,"confidence":0.81}'
                        }
                    }
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = OpenAIService(
        OpenAIConfig(api_key="sk-test", model="gpt-4o", base_url="https://api.openai.com/v1"),
        client=client,
    )

    proposal = service.propose_facts(incoming_text="Удобно 11.10, я родитель")
    assert proposal["trial_time_candidate"] == "11:10"
    assert proposal["role_candidate"] == "родитель"
    assert proposal["pause_intent_candidate"] is None
    assert proposal["confidence"] == pytest.approx(0.81, rel=1e-3)


def test_openai_service_propose_facts_raises_on_invalid_json():
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "not-json"}}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    service = OpenAIService(OpenAIConfig(api_key="sk-test"), client=client)

    with pytest.raises(LLMError):
        service.propose_facts(incoming_text="в 17")
