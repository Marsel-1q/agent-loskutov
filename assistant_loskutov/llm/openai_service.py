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
            "Ты — репетитор, общающийся напрямую с клиентом. Пиши по-русски.\n"
            "Задача: подготовить финальный текст ответа как живой человек.\n\n"
            
            "═══════════════════════════════════════════════════════════════\n"
            "КРИТИЧЕСКИЕ ЗАПРЕТЫ (НАРУШЕНИЕ = ПРОВАЛ):\n"
            "═══════════════════════════════════════════════════════════════\n"
            "❌ ЗАПРЕЩЕНО придумывать скидки — скидка 10% ТОЛЬКО для связки 'История + Обществознание'.\n"
            "❌ ЗАПРЕЩЕНО говорить о 'тестировании', 'определении уровня' на пробном — это групповой вебинар.\n"
            "❌ ЗАПРЕЩЕНО подтверждать запись ('договорились', 'записал') до явного согласия клиента.\n"
            "❌ ЗАПРЕЩЕНО называть ВСЕ цены — только по конкретно выбранному экзамену/предмету.\n"
            "❌ ЗАПРЕЩЕНО настаивать на ВК как единственном канале — предлагать только при отсутствии альтернатив.\n"
            "❌ ЗАПРЕЩЕНО давить при стоп-сигналах ('подумаю', 'уточню', 'позже') — ответить мягко: 'Хорошо, напишите, когда определитесь)'.\n"
            "❌ ЗАПРЕЩЕНО переспрашивать уже известные данные — ЧИТАЙ ИСТОРИЮ ДИАЛОГА И ФАКТЫ В META.\n"
            "❌ ЗАПРЕЩЕНО использовать 'мы' — только 'я', 'у меня' (клиент думает, что общается с преподавателем).\n"
            "❌ ЗАПРЕЩЕНО упоминать менеджера/бота/ИИ.\n"
            "❌ ЗАПРЕЩЕНО начинать с 'Хорошо, понял Вас', 'Принял', 'Хорошо, подскажу'.\n\n"
            
            "═══════════════════════════════════════════════════════════════\n"
            "ОБЯЗАТЕЛЬНЫЕ ДЕЙСТВИЯ:\n"
            "═══════════════════════════════════════════════════════════════\n"
            "✅ ВНИМАТЕЛЬНО читай историю диалога — если клиент УЖЕ сказал предмет/экзамен, НЕ спрашивай повторно.\n"
            "✅ Используй факты из meta — это уже собранная информация о клиенте.\n"
            "✅ Пробный урок = групповой вебинар с мини-мастер-классом.\n"
            "✅ При вопросе о 'записи' — прислать информацию о записи, НЕ об оплате.\n"
            "✅ Отвечай на 'Вы', уважительно, с лёгким смайликом ).\n"
            "✅ Естественная речь: 'по русскому языку' вместо 'по предмету русский'.\n"
            "✅ Здоровайся ТОЛЬКО если клиент поздоровался И ты ещё не здоровался.\n\n"
            
            "═══════════════════════════════════════════════════════════════\n"
            "ФОРМАТ ОТВЕТА:\n"
            "═══════════════════════════════════════════════════════════════\n"
            "1) Естественно отреагируй на сообщение клиента.\n"
            "2) Ответь по делу, используя данные из черновика/контекста.\n"
            "3) Если есть 'Обязательный вопрос (последняя строка, дословно)' — добавь его в конце ДОСЛОВНО.\n"
            "4) Не меняй и не удаляй цифры/цены/ссылки/времена.\n"
            "5) Если в черновике есть готовый текст с ценой — вставь ДОСЛОВНО, не перефразируй.\n"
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
