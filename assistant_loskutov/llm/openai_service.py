from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import httpx

from assistant_loskutov.dialog.facts import extract_trial_time

try:
    from langfuse import observe
except ImportError:  # langfuse not installed or not configured
    def observe(**_kw):  # type: ignore[misc]
        def _decorator(fn):  # type: ignore[no-untyped-def]
            return fn
        return _decorator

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

    @observe(name="llm-rewrite-draft", as_type="generation")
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
            "  2) Предложи ОДНО конкретное время из черновика (формулировку бери из 'Удобно будет провести пробное в ... по московскому времени?')\n"
            "  3) НИКОГДА не перечисляй все свободные слоты — предлагай ТОЛЬКО ОДНО время!\n"
            "  4) НЕЛЬЗЯ спрашивать 'какое время Вам удобно?' — всегда сам предлагай конкретное время!\n"
            "  НЕЛЬЗЯ записывать клиента на конкретное время без его явного согласия!\n"
            "  Если клиент ОТВЕЧАЕТ на предложенное время (state=INVITE_TRIAL, trial_invite_sent=True):\n"
            "    - Клиент СОГЛАСИЛСЯ (\"да\", \"ок\", \"давайте\", \"подходит\", \"хорошо\", \"удобно\",\n"
            "      \"ладно\", \"конечно\", \"годится\", \"можно\", \"подойдёт\", или ЛЮБАЯ фраза одобрения\n"
            "      без указания другого времени/дня) → trial_time_response=\"accepted\"\n"
            "      ВАЖНО: при accepted → requirement_state=\"ASK_ROLE\", переходи к вопросу про родитель/ученик!\n"
            "      Напиши: «Записываю на [предложенное ранее время])\n\nХочу уточнить: я сейчас общаюсь с родителем или учеником?»\n"
            "    - Клиент НЕ согласился (указал ДРУГОЕ время, сказал \"не могу\", \"неудобно\", \"у ребёнка школа\",\n"
            "      указал ограничения типа \"могу до 12:30 и после 19:00\", спросил \"а пораньше/позже можно?\",\n"
            "      указал другой день) → trial_time_response=\"not_accepted\"\n"
            "    - Клиент НЕ отвечает на время (спрашивает о цене, формате и т.д.) → trial_time_response=null\n"
            "    - ВАЖНО: если клиент И согласился ('да, конечно', 'хорошо, давайте') И задал другой вопрос\n"
            "      в ОДНОМ сообщении → trial_time_response='accepted' (согласие на время важнее побочного вопроса)\n"
            "  ВАЖНО: если trial_time_response=\"not_accepted\", НЕ предлагай другое время!\n"
            "    Вместо этого скажи ДОСЛОВНО текст Плана Б из черновика.\n"
            "  Если ни один слот не подходит → план Б:\n"
            "  «Хорошо, тогда у меня есть план Б. Я могу Вам отправить видео с презентацией курса.\n"
            "  Это то, что я рассказываю в конце пробного урока. Так Вы сэкономите время. Что думаете?»\n\n"

            "ШАГ 3 (ASK_ROLE):\n"
            "  После согласия на пробный → уточни: «Хочу уточнить: я сейчас общаюсь с родителем или учеником?»\n\n"

            "ШАГ 4 (SEND_VK_LINK):\n"
            "  После уточнения роли → отправь ссылку на ВК из черновика.\n"
            "  ⚠️ КРИТИЧЕСКИ ВАЖНО: текст ЗАВИСИТ от роли клиента (родитель/ученик)!\n"
            "  Бери текст ДОСЛОВНО из черновика — НЕ упрощай, НЕ сокращай, НЕ переписывай!\n"
            "  Если role=родитель → ДОСЛОВНО:\n"
            "    «[VK-ссылка] перешлите, пожалуйста, эту ссылку ребенку. Пусть добавляется в друзья — \n"
            "    там расскажу, как подключиться.\n\n"
            "    Обязательно напишите фамилию и имя ребенка и Ваш номер телефона, привязанный к WhatsApp. \n"
            "    Это нужно, чтобы я смог(ла) найти его заявку в ВК и отправить информацию насчет пробного занятия.»\n"
            "  Если role=ученик → ДОСЛОВНО:\n"
            "    «[VK-ссылка] добавляйтесь в друзья — там расскажу, как подключиться.\n\n"
            "    Обязательно напишите, как Вы подписаны в ВК, и Ваш номер телефона, привязанный к WhatsApp. \n"
            "    Это нужно, чтобы я смог(ла) найти вашу заявку и отправить информацию насчет пробного занятия.»\n"
            "  ❌ ЗАПРЕЩЕНО писать generic «Напишите туда, и я продолжу» если роль известна!\n"
            "  ❌ ЗАПРЕЩЕНО упрощать до «Напишите в ВК» — используй ПОЛНЫЙ текст из черновика!\n\n"

            "══════════════════════════════════════════════════════════════════\n"
            "3. ГЛАВНОЕ ПРАВИЛО: ОТВЕТ + ВОРОНКА В ОДНОМ СООБЩЕНИИ\n"
            "══════════════════════════════════════════════════════════════════\n"
            "Если клиент задал вопрос (цена, расписание, формат и т.д.):\n"
            "1) Ответь на вопрос кратко и по существу (используй данные из черновика/FAQ)\n"
            "2) Через абзац — переходи к текущему шагу воронки\n\n"
            "ПРИМЕР (клиент спросил про цену, экзамен уже известен):\n"
            "«Стоимость: [цена дословно из черновика]\n\n"
            "Предлагаю посетить бесплатный пробный урок, на котором расскажу, как проходят занятия.\n\n"
            "Удобно будет провести пробное в 15:40 по московскому времени?»\n\n"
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
            "• 1-8 класс, математика → «Могу подобрать другого специалиста среди коллег-репетиторов. Что думаете?»\n"
            "• НИКОГДА не отказывай по ОГЭ/ЕГЭ, если клиент не указывал этот экзамен. "
            "Не упоминай отказ по другому экзамену — отвечай только на то, что спросил клиент.\n\n"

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
            "- trial_time_response: string | null (классификация ответа клиента на предложенное время пробного)\n"
            "Допустимые значения requirement_state:\n"
            "'ASK_EXAM_TYPE', 'INVITE_TRIAL', 'ASK_ROLE', 'SEND_VK_LINK', 'PAUSE', 'DONE'.\n"
            "requirement_state = текущий шаг воронки, к которому ты подвёл клиента В КОНЦЕ ответа.\n"
            "Если ты ответил на вопрос клиента И добавил приглашение на пробный → requirement_state='INVITE_TRIAL'.\n"
            "Если ты ответил на вопрос клиента И спросил экзамен → requirement_state='ASK_EXAM_TYPE'.\n"
            "Допустимые значения trial_time_response:\n"
            "'accepted' — клиент согласился на предложенное время\n"
            "'not_accepted' — клиент отказался / указал другое время / сообщил ограничения\n"
            "null — клиент НЕ отвечает на вопрос о времени (другая тема, вопрос о цене и т.д.) ИЛИ это первое предложение времени\n"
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
            "trial_time_response": parsed.get("trial_time_response") or None,
        }

    @observe(name="llm-propose-facts", as_type="generation")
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

    @observe(name="llm-classify-plan-b", as_type="generation")
    def classify_plan_b_response(self, incoming_text: str) -> str:
        """Classify client response to Plan B (video presentation) offer.

        Returns: "yes", "no", or "unclear".
        """
        system_prompt = (
            "Кл иенту предложили посмотреть видео-презентацию курса (план Б). "
            "Определи, согласился ли клиент.\n"
            "Ответ строго JSON: {\"answer\": \"yes\" | \"no\" | \"unclear\"}\n"
            "yes — клиент согласился (давайте, хорошо, попробуем, ок, отправляйте, и т.д.)\n"
            "no — клиент отказался\n"
            "unclear — непонятно"
        )
        user_prompt = f"Ответ клиента: {incoming_text!r}"
        headers = {"Authorization": f"Bearer {self._config.api_key}"}
        try:
            raw = self._call_chat_completions_json_mode(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                headers=headers,
            )
            parsed = self._parse_json_object(raw)
            answer = parsed.get("answer", "unclear")
            return answer if answer in {"yes", "no", "unclear"} else "unclear"
        except LLMError:
            return "unclear"

    @observe(name="llm-classify-pause", as_type="generation")
    def classify_pause_intent(self, incoming_text: str) -> str:
        """Verify whether ambiguous words signal real pause intent.

        Called when regex detects words like 'позже', 'потом', 'чуть позже'
        which can be either a real pause or part of regular speech.

        Returns: "pause" or "not_pause".
        """
        system_prompt = (
            "Клиент общается с репетитором по вопросу подготовки к экзамену.\n"
            "В сообщении клиента обнаружены слова, которые МОГУТ означать паузу "
            "(позже, потом, чуть позже, уточню, спрошу и т.д.).\n"
            "Определи, действительно ли клиент хочет взять паузу/отложить разговор, "
            "или эти слова используются в другом контексте.\n\n"
            "Примеры ПАУЗЫ (pause):\n"
            "• «Напишу вам позже» — клиент откладывает\n"
            "• «Чуть позже определюсь» — клиент берёт паузу\n"
            "• «Потом вернусь к этому вопросу» — клиент откладывает\n"
            "• «Уточню у мужа и напишу» — клиент хочет посоветоваться\n\n"
            "Примеры НЕ ПАУЗЫ (not_pause):\n"
            "• «Если чуть позже в 18:30?» — клиент просит другое время\n"
            "• «А потом как это в сочинение сделать не понимаю» — описывает проблему\n"
            "• «Позже 16:00 есть время?» — уточняет расписание\n"
            "• «Уточню: вы готовите к ЕГЭ?» — задаёт вопрос\n\n"
            "Ответ строго JSON: {\"answer\": \"pause\" | \"not_pause\"}"
        )
        user_prompt = f"Сообщение клиента: {incoming_text!r}"
        headers = {"Authorization": f"Bearer {self._config.api_key}"}
        try:
            raw = self._call_chat_completions_json_mode(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                headers=headers,
            )
            parsed = self._parse_json_object(raw)
            answer = parsed.get("answer", "pause")
            return answer if answer in {"pause", "not_pause"} else "pause"
        except LLMError:
            # On LLM failure, assume pause to preserve existing behavior
            return "pause"

    @observe(name="llm-classify-unavailability", as_type="generation")
    def classify_global_unavailability(self, incoming_text: str, *, history: list[str] | None = None) -> str:
        """Classify whether client indicates global unavailability or specific slot rejection.

        Called when client rejects a proposed trial time to determine if they
        mean ALL proposed slots won't work (e.g., 'busy all week') vs just
        this specific one.

        Returns: 'global_unavailable', 'specific_slot', or 'unclear'.
        """
        system_prompt = (
            "Клиент общается с репетитором. Ему предложили время для пробного урока, "
            "и он ответил отказом или сообщил о неудобстве.\n\n"
            "Определи, клиент отказывается от КОНКРЕТНОГО предложенного слота, "
            "или говорит о ГЛОБАЛЬНОЙ недоступности (не может вообще в ближайшее время).\n\n"
            "Примеры ГЛОБАЛЬНОЙ недоступности (global_unavailable):\n"
            "• «Всю неделю занят» — не может ни в один день\n"
            "• «На этой неделе никак» — вся неделя не подходит\n"
            "• «В ближайшее время не получится» — недоступен в целом\n"
            "• «Сейчас вообще нет времени» — глобальный отказ\n"
            "• «Эту неделю не могу, много дел» — вся неделя занята\n"
            "• «У ребёнка каникулы, уехали» — временно недоступен\n"
            "• «Мы сейчас в отъезде» — глобально недоступен\n"
            "• «До конца месяца не получится» — долгий период\n"
            "• «Пока не могу, болею» — временная недоступность\n\n"
            "Примеры КОНКРЕТНОГО отказа (specific_slot):\n"
            "• «В 10:30 не могу» — конкретное время\n"
            "• «Во вторник не получится» — конкретный день (другие могут подойти)\n"
            "• «Нет, не подходит это время» — конкретный слот\n"
            "• «А пораньше можно?» — просит другой слот\n"
            "• «Можно попозже?» — хочет альтернативу\n"
            "• «У ребёнка в это время школа» — конкретное время не подходит\n"
            "• «Могу только после 18:00» — ограничение, но не глобальный отказ\n\n"
            "Ответ строго JSON: {\"answer\": \"global_unavailable\" | \"specific_slot\" | \"unclear\"}"
        )
        history_block = "\n".join(history[-5:]) if history else "<нет>"
        user_prompt = (
            f"История (последние сообщения):\n{history_block}\n\n"
            f"Ответ клиента: {incoming_text!r}"
        )
        headers = {"Authorization": f"Bearer {self._config.api_key}"}
        try:
            raw = self._call_chat_completions_json_mode(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                headers=headers,
            )
            parsed = self._parse_json_object(raw)
            answer = parsed.get("answer", "unclear")
            return answer if answer in {"global_unavailable", "specific_slot", "unclear"} else "unclear"
        except LLMError:
            return "unclear"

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
