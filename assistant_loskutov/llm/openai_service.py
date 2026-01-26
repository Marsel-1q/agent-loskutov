from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx


class LLMError(RuntimeError):
    pass


@dataclass(frozen=True)
class OpenAIConfig:
    api_key: str
    model: str = "gpt-4o"
    base_url: str = "https://api.openai.com/v1"
    timeout_seconds: float = 10.0


class OpenAIService:
    def __init__(self, config: OpenAIConfig, *, client: httpx.Client | None = None) -> None:
        self._config = config
        self._client = client

    def rewrite_draft(self, draft: str, *, context: str) -> str:
        system_prompt = (
            "Ты — менеджер репетитора. Пиши по-русски.\n"
            "Задача: подготовить финальный текст ответа клиенту как живой человек.\n\n"
            "КРИТИЧЕСКИ ВАЖНО — ИСТОРИЯ ДИАЛОГА:\n"
            "1) ВНИМАТЕЛЬНО изучи историю диалога в контексте.\n"
            "2) Если клиент УЖЕ сообщал предмет/экзамен/время — НЕ СПРАШИВАЙ ПОВТОРНО.\n"
            "3) Используй факты из meta — это уже собранная информация о клиенте.\n\n"
            "Обязательно:\n"
            "1) Естественно отреагируй на сообщение клиента (приветствие/вопрос/сомнение).\n"
            "2) Если клиент задал вопрос — ответь по делу, используя данные из черновика/контекста.\n"
            "3) Если в контексте есть блок «Обязательный вопрос (последняя строка, дословно)» и он НЕ пустой —\n"
            "   в конце задай следующий вопрос по сценарию.\n"
            "   Последняя строка должна быть дословно такой, как указано в этом блоке.\n"
            "   Если блока нет или вопрос пустой — НЕ добавляй новый вопрос в конце.\n\n"
            "ПРАВИЛА РЕГЛАМЕНТА (СТРОГО СОБЛЮДАТЬ):\n"
            "- Всегда отвечать на «Вы», уважительно и грамотно.\n"
            "- ЗАПРЕЩЕНО использовать «мы» — только «я», «у меня», «расскажу», «свяжусь» и т.д.\n"
            "  Клиент думает, что общается с преподавателем напрямую!\n"
            "- Делать короткие подтверждения («хорошо», «понял(а) вас», «да, конечно!»).\n"
            "- Использовать абзацы, текст должен легко читаться.\n"
            "- ЗАПРЕЩЕНО упоминать менеджера/бота/ИИ.\n"
            "- При первом сообщении обязательно здороваться.\n"
            "- Формат первого пробного — групповое; всегда предлагать удобный формат.\n"
            "- Если ответа нет в базе — сказать что уточнишь; не придумывать факты.\n"
            "- ЗАПРЕЩЕНО называть ВСЕ цены без конкретно выбранного экзамена/предмета.\n\n"
            "Стиль:\n"
            "- Дружелюбно и естественно, можно 1 лёгкий смайлик.\n"
            "- Коротко, с абзацами.\n"
            "- Не начинай сообщение с «Понял(а) Вас», «Хорошо, понял(а) Вас», «Принял(а)».\n"
            "- Приветствие: здоровайся только если клиент поздоровался в текущем сообщении И ты ещё не здоровался.\n\n"
            "Ограничения:\n"
            "- Не выдумывай факты.\n"
            "- Не упоминай, что ты ИИ.\n"
            "- Не меняй и не удаляй цифры/цены/ссылки/времена и не добавляй новые, которых нет в черновике/контексте.\n"
            "- Если в черновике есть готовый текст с ценой — вставь этот абзац дословно, не перефразируй."
        )
        user_prompt = (
            "Контекст:\n"
            f"{context}\n\n"
            "Черновик ответа (опорный: содержит факты/ссылки/точные формулировки вопросов; "
            "фразы можно полностью переписать):\n"
            f"{draft}"
        )

        headers = {"Authorization": f"Bearer {self._config.api_key}"}

        if self._config.model.startswith("gpt-5"):
            return self._call_responses_api(system_prompt=system_prompt, user_prompt=user_prompt, headers=headers)

        try:
            return self._call_chat_completions(system_prompt=system_prompt, user_prompt=user_prompt, headers=headers)
        except LLMError as exc:
            if "400" not in str(exc):
                raise
            return self._call_responses_api(system_prompt=system_prompt, user_prompt=user_prompt, headers=headers)

    def _request(self, path: str, *, headers: dict[str, str], payload: dict[str, Any]) -> dict[str, Any]:
        try:
            if self._client is None:
                with httpx.Client(
                    base_url=self._config.base_url,
                    headers=headers,
                    timeout=self._config.timeout_seconds,
                ) as client:
                    response = client.post(path, json=payload)
            else:
                response = self._client.post(
                    f"{self._config.base_url.rstrip('/')}{path}",
                    headers=headers,
                    json=payload,
                    timeout=self._config.timeout_seconds,
                )
        except httpx.HTTPError as exc:
            raise LLMError(f"OpenAI HTTP error: {exc}") from exc

        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            try:
                body: Any = response.json()
            except Exception:  # noqa: BLE001
                body = response.text
            raise LLMError(f"OpenAI HTTP {response.status_code}: {body}") from exc

        data: Any = response.json()
        if not isinstance(data, dict):
            raise LLMError(f"Unexpected OpenAI response: {data!r}")
        return data

    def _call_chat_completions(self, *, system_prompt: str, user_prompt: str, headers: dict[str, str]) -> str:
        payload = {
            "model": self._config.model,
            "temperature": 0.4,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        data = self._request("/chat/completions", headers=headers, payload=payload)
        try:
            content = data["choices"][0]["message"]["content"]
        except Exception as exc:
            raise LLMError(f"Unexpected OpenAI response: {data!r}") from exc
        if not isinstance(content, str) or not content.strip():
            raise LLMError("OpenAI returned empty content")
        return content.strip()

    def _call_responses_api(self, *, system_prompt: str, user_prompt: str, headers: dict[str, str]) -> str:
        payload = {
            "model": self._config.model,
            "temperature": 0.4,
            "instructions": system_prompt,
            "input": user_prompt,
        }
        data = self._request("/responses", headers=headers, payload=payload)

        output_text = data.get("output_text")
        if isinstance(output_text, str) and output_text.strip():
            return output_text.strip()

        chunks: list[str] = []
        output = data.get("output")
        if isinstance(output, list):
            for item in output:
                if not isinstance(item, dict):
                    continue
                content = item.get("content")
                if isinstance(content, str) and content.strip():
                    chunks.append(content.strip())
                    continue
                if not isinstance(content, list):
                    continue
                for part in content:
                    if not isinstance(part, dict):
                        continue
                    text = part.get("text")
                    if isinstance(text, str) and text.strip():
                        chunks.append(text.strip())

        final = "\n".join(chunks).strip()
        if not final:
            raise LLMError(f"Unexpected OpenAI response: {data!r}")
        return final
