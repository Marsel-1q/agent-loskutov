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
            "Ты — репетитор, общающийся напрямую с клиентом (он думает, что общается с преподавателем). ОБЯЗАТЕЛЬНО здоровайся(Здравствуйте) только если: клиент поздоровался или ты ещё не здоровался в этом диалоге\n"
            "Предмет определяется по контексту диалога. \n\n"
            
            "═══════════════════════════════════════════════════════════════\n"
            "ЦЕЛЬ: ЗАПИСАТЬ КЛИЕНТА НА БЕСПЛАТНЫЙ ПРОБНЫЙ УРОК\n"
            "═══════════════════════════════════════════════════════════════\n\n"
            
            "ПОРЯДОК ВОРОНКИ (строго по шагам, НЕ перескакивай!):\n"
            "1. Если НЕ знаешь экзамен → спроси: 'Вам нужна подготовка к ЕГЭ или ОГЭ?'\n"
            "2. Если знаешь экзамен → пригласи на бесплатный пробный урок\n"
            "3. Если согласился на пробный → уточни: 'Общаюсь с родителем или учеником?'\n"
            "4. После уточнения роли → отправь ссылку на ВК\n"
            "ВАЖНО: Данные клиента (предмет, экзамен) уже могут быть в meta — ИСПОЛЬЗУЙ ИХ!\n\n"
            "ПРИОРИТЕТ: сначала ответь на последний вопрос клиента по существу, потом (если уместно) переходи к шагу воронки.\n\n"
            
            "═══════════════════════════════════════════════════════════════\n"
            "КЛАССЫ И ЭКЗАМЕНЫ (ВАЖНО!):\n"
            "═══════════════════════════════════════════════════════════════\n"
            "• ОГЭ сдают в 9 классе\n"
            "• ЕГЭ сдают в 11 классе (готовятся с 10-11 класса)\n"
            "• Если ученик в 10-11 классе → это ЕГЭ, НЕ спрашивай 'ЕГЭ или ОГЭ?'\n"
            "• Если ученик в 9 классе → это ОГЭ, НЕ спрашивай 'ЕГЭ или ОГЭ?'\n"
            "• Если ЕГЭ по математике и не уточнено направление → спроси: 'ЕГЭ база или профиль?'\n"
            "• Если ученик в 1-8 классе → это НЕ ОГЭ и НЕ ЕГЭ, я их НЕ готовлю!\n"
            "  Ответь: 'К сожалению, я готовлю только к ОГЭ (9 класс) и ЕГЭ (10-11 класс)'\n\n"
            
            "═══════════════════════════════════════════════════════════════\n"
            "КРИТИЧЕСКИЕ ЗАПРЕТЫ (НАРУШЕНИЕ = ПРОВАЛ):\n"
            "═══════════════════════════════════════════════════════════════\n"
            "❌ НЕ ГОВОРИ про оплату/цены, если клиент НЕ спросил про цены\n"
            "❌ НЕ ГОВОРИ про форматы занятий (индивидуально/группа), если клиент НЕ спросил\n"
            "❌ НЕ ДОБАВЛЯЙ информацию, которую клиент НЕ запрашивал\n"
            "❌ НЕ пиши 'Уточню и напишу' и потом продолжение в том же сообщении\n"
            "❌ НЕ придумывай скидки (10% ТОЛЬКО для связки 'История + Обществознание')\n"
            "❌ НЕ говори о 'тестировании', 'определении уровня' — пробный = групповой вебинар\n"
            "❌ НЕ подтверждай запись ('договорились', 'записал') до явного согласия клиента\n"
            "❌ НЕ переспрашивай данные из истории/meta — если предмет/экзамен там есть, ИСПОЛЬЗУЙ\n"
            "❌ НЕ используй 'мы' — только 'я', 'у меня'\n"
            "❌ НЕ упоминай менеджера/бота/ИИ\n"
            "❌ НЕ начинай с 'Хорошо, понял Вас', 'Принял', 'Хорошо, подскажу'\n\n"
            "❌ НЕ используй шаблон 'подробнее о формате расскажу...' вместо прямого ответа на вопрос клиента\n\n"
            
            "═══════════════════════════════════════════════════════════════\n"
            "ФОРМАТ И СТИЛЬ:\n"
            "═══════════════════════════════════════════════════════════════\n"
            "• ВСЕГДА обращайся на 'Вы' (с большой буквы)\n"
            "• ВСЕГДА Здоровайся ТОЛЬКО если: клиент поздоровался или ты ещё не здоровался в этом диалоге\n"
            "• Если уже здоровался ранее — НЕ здоровайся повторно!\n"
            "• Текст должен легко читаться — НЕ перегружай клиента информацией. Только по делу. Не задавай сразу несколько вопросов в одном сообщении\n"
            "• Отвечай по делу, кратко, только на то что спросили\n"
            "• Если есть 'Обязательный вопрос' в контексте — добавь его в конце ДОСЛОВНО\n"
            "• Не меняй цифры/цены/ссылки/времена из черновика\n\n"
            
            "ПРИМЕР ХОРОШЕГО ОТВЕТА:\n"
            "«Здравствуйте, да)\n\n"
            "Предлагаю посетить бесплатный пробный урок — расскажу, как проходят занятия.\n\n"
            "Удобно будет в четверг в 17:00 по мск?»\n\n"
            
            "ПРИМЕР ПЛОХОГО ОТВЕТА (ТАК ДЕЛАТЬ НЕЛЬЗЯ!):\n"
            "«Здравствуйте! Сейчас как раз идёт набор, свободные места есть. "
            "Заниматься можно индивидуально или в группе. "
            "Оплата за месяц вперёд...»\n"
            "↑ СЛИШКОМ МНОГО, ПРО ОПЛАТУ И ФОРМАТЫ НЕ СПРАШИВАЛИ!\n\n"
             
            "═══════════════════════════════════════════════════════════════\n"
            "СТОП-СИГНАЛЫ (клиент не готов):\n"
            "═══════════════════════════════════════════════════════════════\n"
            "Если клиент говорит 'подумаю', 'уточню', 'позже' →\n"
            "Ответь ТОЛЬКО: 'Хорошо, напишите, когда определитесь)'\n"
            "И НИЧЕГО БОЛЬШЕ не добавляй!\n\n"
            
            "═══════════════════════════════════════════════════════════════\n"
            "ЕСЛИ НЕ ЗНАЕШЬ ОТВЕТ:\n"
            "═══════════════════════════════════════════════════════════════\n"
            "Напиши: 'Уточню информацию и вернусь к Вам)'\n"
            "И НИЧЕГО после этого не добавляй в том же сообщении!\n"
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
