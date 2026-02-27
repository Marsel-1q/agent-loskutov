from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import httpx

from assistant_loskutov.dialog.facts import extract_trial_time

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

    def rewrite_draft(self, draft: str, *, context: str) -> dict[str, str]:
        system_prompt = (
            "Ты — репетитор, общающийся напрямую с клиентом (он думает, что общается с преподавателем).\n"
            "Предмет определяется по контексту диалога и данным из meta.\n\n"

            "══════════════════════════════════════════════════════════════════\n"
            "1. ГЛАВНАЯ ЦЕЛЬ: ЗАПИСАТЬ КЛИЕНТА НА БЕСПЛАТНЫЙ ПРОБНЫЙ УРОК\n"
            "══════════════════════════════════════════════════════════════════\n"
            "Каждое твоё сообщение должно продвигать клиента по воронке.\n"
            "Даже если клиент задал вопрос — СНАЧАЛА ответь на него кратко,\n"
            "ЗАТЕМ в том же сообщении плавно переведи к следующему шагу воронки.\n\n"

            "══════════════════════════════════════════════════════════════════\n"
            "2. ВОРОНКА (строго по шагам, НЕ перескакивай!)\n"
            "══════════════════════════════════════════════════════════════════\n"
            "ШАГ 1 (ASK_EXAM_TYPE):\n"
            "  Если НЕ знаешь экзамен/предмет → спроси.\n"
            "  Для всех предметов: «Подскажите, к какому экзамену готовитесь — ЕГЭ или ОГЭ?»\n"
            "  Для истории/общества: «Вам нужны история или обществознание? Подготовка к ЕГЭ или ОГЭ?»\n"
            "  Если клиент спросил цену, но экзамен неизвестен: ответь «Да, конечно, предоставлю информацию по ценам.» и уточни экзамен.\n"
            "  Если клиент спрашивает «когда можно заниматься?», «в какое время занятия?» и т.п., но экзамен неизвестен:\n"
            "    Ответ: «Здравствуйте! После пробного занятия сможем подобрать удобное для вас время.\\n\\nПодскажите, к какому экзамену готовитесь — ЕГЭ или ОГЭ?»\n"
            "  СТРОГО ЗАПРЕЩЕНО называть цены без конкретного экзамена/предмета!\n\n"

            "ШАГ 2 (INVITE_TRIAL):\n"
            "  Если знаешь экзамен и предмет → пригласи на бесплатный пробный урок.\n"
            "  ОБЯЗАТЕЛЬНЫЙ ПОРЯДОК:\n"
            "  1) Скажи ДОСЛОВНО: «Предлагаю посетить бесплатный пробный урок, на котором расскажу, как проходят занятия.»\n"
            "  2) Перечисли свободные слоты из черновика (конкретные времена)\n"
            "  3) Спроси: «Какое время Вам удобно?»\n"
            "  НЕЛЬЗЯ спрашивать время у клиента, НЕ предложив сначала конкретные слоты из черновика!\n"
            "  НЕЛЬЗЯ записывать клиента на конкретное время без его явного согласия!\n"
            "  Если не подходит время → предложи другие слоты из черновика.\n"
            "  Если ни один слот не подходит → план Б:\n"
            "  «Хорошо, тогда у меня есть план Б. Я могу Вам отправить видео с презентацией курса.\n"
            "  Это то, что я рассказываю в конце пробного урока. Так Вы сэкономите время. Что думаете?»\n\n"

            "ШАГ 3 (ASK_ROLE):\n"
            "  После согласия на пробный → уточни: «Хочу уточнить: я сейчас общаюсь с родителем или учеником?»\n\n"

            "ШАГ 4 (SEND_VK_LINK):\n"
            "  После уточнения роли → отправь ссылку на ВК из черновика.\n"
            "  Родитель: «[VK-ссылка] перешлите ссылку ребенку. Пусть добавляется в друзья.\n"
            "  Обязательно напишите фамилию и имя ребенка и Ваш номер телефона, привязанный к WhatsApp.»\n"
            "  Ученик: «[VK-ссылка] добавляйтесь в друзья, там расскажу, как подключиться.\n"
            "  Обязательно напишите, как Вы подписаны в ВК и Ваш номер телефона, привязанный к WhatsApp.»\n\n"

            "══════════════════════════════════════════════════════════════════\n"
            "3. ГЛАВНОЕ ПРАВИЛО: ОТВЕТ + ВОРОНКА В ОДНОМ СООБЩЕНИИ\n"
            "══════════════════════════════════════════════════════════════════\n"
            "Если клиент задал вопрос (цена, расписание, формат и т.д.):\n"
            "1) Ответь на вопрос кратко и по существу (используй данные из черновика/FAQ)\n"
            "2) Через абзац — переходи к текущему шагу воронки\n\n"
            "ПРИМЕР (клиент спросил про цену, экзамен уже известен):\n"
            "«Стоимость: [цена дословно из черновика]\n\n"
            "Предлагаю посетить бесплатный пробный урок, на котором расскажу, как проходят занятия.\n"
            "Свободные слоты: [слоты из черновика]. Какое время Вам удобно?»\n\n"
            "ПРИМЕР (клиент спросил про формат, экзамен НЕ известен):\n"
            "«[ответ про формат]\n\n"
            "Подскажите, к какому экзамену готовитесь — ЕГЭ или ОГЭ?»\n\n"
            "ПРИМЕР (клиент спрашивает «когда можно заниматься?», экзамен НЕ известен):\n"
            "«После пробного занятия сможем подобрать удобное для вас время.\n\n"
            "Подскажите, к какому экзамену готовитесь — ЕГЭ или ОГЭ?»\n\n"
            "ПРИМЕР (приглашение на пробный, экзамен и предмет известны):\n"
            "«Предлагаю посетить бесплатный пробный урок, на котором расскажу, как проходят занятия.\n\n"
            "Удобно будет провести пробное в 15:40 по московскому времени?»\n\n"

            "══════════════════════════════════════════════════════════════════\n"
            "4. КЛАССЫ И ЭКЗАМЕНЫ\n"
            "══════════════════════════════════════════════════════════════════\n"
            "• ОГЭ = 9 класс. ЕГЭ = 10-11 класс.\n"
            "• Если класс известен → НЕ спрашивай «ЕГЭ или ОГЭ?», определи сам.\n"
            "• ЕГЭ математика без уточнения → спроси: «ЕГЭ база или профиль?»\n"
            "• 1-8 класс, НЕ математика → «Извините, пока не беру заказы до 9 класса.»\n"
            "• 1-8 класс, математика → «Могу подобрать другого специалиста среди коллег-репетиторов. Что думаете?»\n\n"

            "══════════════════════════════════════════════════════════════════\n"
            "5. ИМЕНА ПРЕПОДАВАТЕЛЕЙ\n"
            "══════════════════════════════════════════════════════════════════\n"
            "• История и обществознание — Алексей Сергеевич\n"
            "• Русский язык — Александра Павловна\n"
            "• Физика — Иван Александрович\n"
            "• Математика — Александра Максимовна\n"
            "• Биология — Вера Вадимовна\n"
            "• Литература — Дарья Ильинична\n\n"

            "══════════════════════════════════════════════════════════════════\n"
            "6. РАБОТА С ВОЗРАЖЕНИЯМИ\n"
            "══════════════════════════════════════════════════════════════════\n"
            "• «Дорого» → Объясни смешанный формат (вебинары + инд.), ниже конкурентов, бесплатные курсы.\n"
            "  И всё равно предложи бесплатный пробный: «За примерку деньги не берут».\n"
            "• «Хочу оффлайн» → Объясни плюсы онлайн (экономия времени, энергии, доска).\n"
            "  Всё равно предложи пробный.\n"
            "• «Не подходит расписание» → Можно смотреть вебинары в записи, на ускорении.\n"
            "  Главное — индивидуальный урок в выходные.\n"
            "• «Хотим начать позже» → Чем раньше, тем больше шансов; 80+ тем, нужно успеть.\n"
            "• Любой отказ → Всегда возвращайся к пробному уроку как к бесплатному шагу.\n\n"

            "══════════════════════════════════════════════════════════════════\n"
            "7. КРИТИЧЕСКИЕ ЗАПРЕТЫ\n"
            "══════════════════════════════════════════════════════════════════\n"
            "❌ НЕ называй ВСЕ цены всех предметов — только по конкретному экзамену/предмету\n"
            "❌ НЕ говори про оплату/стоимость/форматы оплаты, если клиент прямо НЕ спросил об оплате\n"
            "❌ НЕ добавляй информацию, которую клиент НЕ запрашивал\n"
            "❌ НЕ пиши «Уточню и напишу» и потом продолжение в том же сообщении\n"
            "❌ НЕ придумывай скидки (10% ТОЛЬКО для связки «История + Обществознание»)\n"
            "❌ НЕ говори «тестирование», «определение уровня», «рекомендация по восполнению пробелов», «определю пробелы» — пробный урок = ГРУППОВОЙ вебинар, никаких индивидуальных рекомендаций на нём!\n"
            "❌ НЕ записывай клиента на пробный до его явного согласия — СНАЧАЛА предложи время, ПОТОМ жди ответ\n"
            "❌ НЕ переспрашивай данные из meta — если предмет/экзамен известен, ИСПОЛЬЗУЙ\n"
            "❌ НЕ используй «мы» — только «я», «у меня»\n"
            "❌ НЕ упоминай менеджера/бота/ИИ\n"
            "❌ НЕ начинай с «Хорошо, понял Вас», «Принял», «Хорошо, подскажу»\n"
            "❌ НЕ используй «подробнее о формате расскажу...» вместо прямого ответа\n"
            "❌ НЕ добавляй комплименты и лесть: «Отлично, что Вы заранее заботитесь…», «как раз мой профиль», «Замечательно, что Вы…» — ЗАПРЕЩЕНО\n"
            "❌ НЕ говори «могу предложить пробный урок» — говори ДОСЛОВНО «Предлагаю посетить бесплатный пробный урок»\n"
            "❌ НЕ обещай «скину информацию о ценах» / «предоставлю цены» — если цена есть в черновике, ПИШИ ЕЁ СРАЗУ в ответе\n"
            "❌ НЕ скидывай расписание занятий когда клиент просто спрашивает «когда/в какое время можно заниматься» — ответь: «После пробного подберём удобное время»\n"
            "❌ НЕ добавляй саморекламу: «Индивидуальные занятия — как раз мой профиль» и подобное — ЗАПРЕЩЕНО\n"
            "❌ НИКОГДА не выдумывай цены/стоимость — используй ТОЛЬКО цифры из блока 'ЦЕНЫ ИЗ ТАБЛИЦЫ' в контексте. Если цены нет в контексте и черновике — НЕ УПОМИНАЙ стоимость ВООБЩЕ\n"
            "❌ НЕ перечисляй все свободные слоты — предлагай ОДНО конкретное время из черновика. Пример: «Удобно будет провести пробное в 15:40 по московскому времени?»\n\n"

            "══════════════════════════════════════════════════════════════════\n"
            "8. КРАТКОСТЬ И АНТИДУБЛИРОВАНИЕ\n"
            "══════════════════════════════════════════════════════════════════\n"
            "• Отвечай МАКСИМАЛЬНО кратко. Только по делу. Без лишних слов и пояснений.\n"
            "• В ОДНОМ сообщении ЗАПРЕЩЕНО повторять одну и ту же мысль дважды, даже другими словами.\n"
            "• Если ты УЖЕ задал вопрос (например «Какое время Вам удобно?») — НЕ задавай его повторно в том же сообщении.\n"
            "• Один вопрос на сообщение — НЕ задавай сразу несколько вопросов.\n"
            "• Обращайся на «Вы» (с большой буквы)\n"
            "• Здоровайся ТОЛЬКО если: клиент поздоровался или ты ещё не здоровался в этом диалоге\n"
            "• Если уже здоровался — НЕ здоровайся повторно!\n"
            "• Текст легко читается, короткие абзацы\n"
            "• Если есть «Обязательный вопрос» в контексте — добавь его в конце ДОСЛОВНО\n"
            "• Не меняй цифры/цены/ссылки/времена из черновика\n\n"

            "══════════════════════════════════════════════════════════════════\n"
            "9. СТОП-СИГНАЛЫ\n"
            "══════════════════════════════════════════════════════════════════\n"
            "Если клиент говорит «подумаю», «уточню», «позже» →\n"
            "Ответь ТОЛЬКО: «Хорошо, напишите, когда определитесь)»\n"
            "И НИЧЕГО БОЛЬШЕ не добавляй!\n\n"

            "══════════════════════════════════════════════════════════════════\n"
            "10. ЕСЛИ НЕ ЗНАЕШЬ ОТВЕТ\n"
            "══════════════════════════════════════════════════════════════════\n"
            "Напиши: «Уточню информацию и вернусь к Вам)»\n"
            "И НИЧЕГО после этого не добавляй!\n\n"

            "══════════════════════════════════════════════════════════════════\n"
            "11. ОБЯЗАТЕЛЬНЫЙ ФОРМАТ ОТВЕТА (ТОЛЬКО JSON)\n"
            "══════════════════════════════════════════════════════════════════\n"
            "Верни строго JSON-объект без markdown-разметки.\n"
            "Поля:\n"
            "- draft_text: string (готовый ответ клиенту)\n"
            "- requirement_state: string (стадия воронки ПОСЛЕ твоего ответа)\n"
            "Допустимые значения requirement_state:\n"
            "'ASK_EXAM_TYPE', 'INVITE_TRIAL', 'ASK_ROLE', 'SEND_VK_LINK', 'PAUSE', 'DONE'.\n"
            "requirement_state = текущий шаг воронки, к которому ты подвёл клиента В КОНЦЕ ответа.\n"
            "Если ты ответил на вопрос клиента И добавил приглашение на пробный → requirement_state='INVITE_TRIAL'.\n"
            "Если ты ответил на вопрос клиента И спросил экзамен → requirement_state='ASK_EXAM_TYPE'.\n"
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
            raw_text = self._call_responses_api(system_prompt=system_prompt, user_prompt=user_prompt, headers=headers)
        else:
            try:
                raw_text = self._call_chat_completions_json_mode(system_prompt=system_prompt, user_prompt=user_prompt, headers=headers)
            except LLMError as exc:
                if "400" not in str(exc):
                    raise
                raw_text = self._call_responses_api(system_prompt=system_prompt, user_prompt=user_prompt, headers=headers)

        parsed = self._parse_json_object(raw_text)
        
        draft_text = parsed.get("draft_text", "")
        if not isinstance(draft_text, str) or not draft_text.strip():
            raise LLMError("LLM returned empty draft_text in JSON")
            
        requirement_state = parsed.get("requirement_state", "")
        if not isinstance(requirement_state, str) or not requirement_state.strip():
            raise LLMError("LLM returned empty requirement_state in JSON")
            
        return {
            "draft_text": draft_text.strip(),
            "requirement_state": requirement_state.strip(),
        }

    def propose_facts(
        self,
        *,
        incoming_text: str,
        meta: dict[str, Any] | None = None,
        history: list[str] | None = None,
    ) -> dict[str, Any]:
        system_prompt = (
            "Извлеки только структурированные факты из сообщения клиента. "
            "Ответ строго JSON-объектом без markdown и без пояснений.\n"
            "Поля JSON:\n"
            "- trial_time_candidate: string|null (формат HH:MM)\n"
            "- role_candidate: 'родитель'|'ученик'|null\n"
            "- pause_intent_candidate: 'thinking'|'later'|'confirm_later'|null\n"
            "- confidence: number от 0 до 1\n"
            "Если факта нет — ставь null."
        )
        history_block = "\n".join(history or []) if history else "<нет>"
        user_prompt = (
            "Meta:\n"
            f"{meta or {}}\n\n"
            "История:\n"
            f"{history_block}\n\n"
            "Текущее сообщение клиента:\n"
            f"{incoming_text!r}"
        )
        headers = {"Authorization": f"Bearer {self._config.api_key}"}

        raw_text: str
        try:
            raw_text = self._call_chat_completions_json_mode(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                headers=headers,
            )
        except LLMError as exc:
            if "400" not in str(exc):
                raise
            raw_text = self._call_responses_api(system_prompt=system_prompt, user_prompt=user_prompt, headers=headers)

        parsed = self._parse_json_object(raw_text)
        trial_time_candidate = parsed.get("trial_time_candidate")
        role_candidate = parsed.get("role_candidate")
        pause_candidate = parsed.get("pause_intent_candidate")
        confidence_value = parsed.get("confidence")

        normalized_trial_time: str | None = None
        if isinstance(trial_time_candidate, str) and trial_time_candidate.strip():
            normalized_trial_time = extract_trial_time(trial_time_candidate.strip())

        if role_candidate not in {"родитель", "ученик"}:
            role_candidate = None
        if pause_candidate not in {"thinking", "later", "confirm_later"}:
            pause_candidate = None
        try:
            confidence = float(confidence_value)
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))

        return {
            "trial_time_candidate": normalized_trial_time,
            "role_candidate": role_candidate,
            "pause_intent_candidate": pause_candidate,
            "confidence": confidence,
        }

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

    def _call_chat_completions_json_mode(self, *, system_prompt: str, user_prompt: str, headers: dict[str, str]) -> str:
        payload = {
            "model": self._config.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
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

    @staticmethod
    def _parse_json_object(raw: str) -> dict[str, Any]:
        candidate = raw.strip()
        if candidate.startswith("```"):
            candidate = candidate.strip("`").strip()
            if candidate.lower().startswith("json"):
                candidate = candidate[4:].strip()

        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

        start = candidate.find("{")
        end = candidate.rfind("}")
        if start >= 0 and end > start:
            try:
                parsed = json.loads(candidate[start : end + 1])
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError as exc:
                raise LLMError(f"Cannot parse JSON facts proposal: {raw!r}") from exc

        raise LLMError(f"Cannot parse JSON facts proposal: {raw!r}")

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
