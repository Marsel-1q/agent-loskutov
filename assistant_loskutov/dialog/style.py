from __future__ import annotations


def question_for_state(state: str, *, meta: dict | None = None) -> str:
    meta = meta or {}
    if state == "ASK_EXAM_TYPE":
        exam_type = meta.get("exam_type")
        subject = meta.get("subject")
        math_level = meta.get("math_level")
        subject_is_math = str(subject or "").strip().lower() == "математика"
        if subject_is_math and not str(math_level or "").strip() and not str(exam_type or "").strip():
            return "Подскажите, пожалуйста, по математике нужна подготовка к ОГЭ или ЕГЭ? Если ЕГЭ — база или профиль?"
        if (
            str(exam_type or "").strip().upper() == "ЕГЭ"
            and subject_is_math
            and not str(math_level or "").strip()
        ):
            return "Подскажите, пожалуйста, по математике нужен ЕГЭ база или профиль?"
        if exam_type and not subject:
            return "Подскажите, по какому предмету готовитесь?"
        if subject and not exam_type:
            return "Подскажите, к какому экзамену готовитесь — ЕГЭ или ОГЭ?"
        return "Подскажите, к какому экзамену готовитесь — ЕГЭ или ОГЭ, и по какому предмету?"
    if state == "INVITE_TRIAL":
        if meta.get("trial_plan_b_sent") and meta.get("presentation_interest") != "yes":
            if meta.get("presentation_interest") == "no":
                # Клиент отказался от обоих вариантов — не навязываемся
                return ""
            return "Что думаете?"
        return "Подскажите, пожалуйста, какое время Вам удобно для бесплатного пробного урока?"
    if state == "ASK_ROLE":
        return "Хочу уточнить: я сейчас общаюсь с родителем или учеником?"
    if state == "SEND_VK_LINK":
        role = str(meta.get("role") or "").strip().lower()
        if "род" in role:
            return "Подскажите, пожалуйста, фамилию и имя ребенка и Ваш номер телефона, привязанный к WhatsApp?"
        if "уч" in role:
            return "Подскажите, пожалуйста, как Вы подписаны в ВК и какой номер телефона привязан к WhatsApp?"
        return "Подскажите, пожалуйста, как Вы подписаны в ВК и какой номер телефона привязан к WhatsApp?"
    if state == "DONE":
        # Nothing to ask when all requirements are satisfied.
        return ""
    if state == "PAUSE":
        # Клиент хочет паузу — не задаём вопросов, даём пространство
        return ""
    return "Подскажите, чем могу помочь?"


# Markers that indicate the text is a polite refusal — never append funnel questions
_REFUSAL_MARKERS = [
    "не беру",
    "такие заказы не беру",
    "не веду",
    "только подготовк",
    "только к огэ и егэ",
    "только к егэ и огэ",
    "занимаюсь только подготовкой",
    "не берем",
    "не занимаюсь",
    "не готовлю",
]


def ensure_ends_with_question(text: str, *, state: str, meta: dict | None = None) -> str:
    required_question = question_for_state(state, meta=meta)

    lines = [line.rstrip() for line in text.splitlines()]
    while lines and not lines[-1].strip():
        lines.pop()

    # Refusal detection: if the text is a polite refusal, don't append funnel questions
    text_lower = text.lower()
    if any(marker in text_lower for marker in _REFUSAL_MARKERS):
        return "\n".join(lines).rstrip()

    if state == "ASK_EXAM_TYPE":
        # Remove stray questions from other funnel stages if they leaked into text.
        allow_markers = ("экзамен", "предмет", "база", "профиль", "огэ", "егэ")
        cleaned_lines: list[str] = []
        for line in lines:
            lowered = line.strip().lower()
            if "?" in lowered and not any(marker in lowered for marker in allow_markers):
                continue
            cleaned_lines.append(line)
        lines = cleaned_lines

    if not lines:
        return required_question
    if not required_question.strip():
        return "\n".join(lines).rstrip()

    # Check if the required question (or similar) already exists ANYWHERE in the text
    # This prevents duplicates when LLM rephrases the question slightly
    def _normalize(value: str) -> str:
        return value.strip().lower().rstrip("!?.,")

    full_text_normalized = _normalize(text)
    required_normalized = _normalize(required_question)
    
    # Key phrases that indicate the question is already asked
    key_phrases = [
        "родителем или учеником",
        "какому экзамену готовитесь",
        "готовитесь к егэ или огэ",
        "какое время вам удобно",
        "какое время удобно",
        "удобно ли",
        "удобно будет",
        "подскажите пожалуйста какое время",
        "по какому предмету",
        "егэ база или профиль",
        "как вы подписаны в вк",
        "фамилию и имя ребенка",
        "дайте знать",
        "когда определитесь",
        "буду ждать",
        "время вам удобно",
        "какой слот удобен",
        "записываю на",
        "егэ или огэ",
    ]
    
    # Check if required question or its key phrase is in the text
    if required_normalized in full_text_normalized:
        return "\n".join(lines).rstrip()

    # If the text already proposes a specific trial time (ending with "?"), the
    # required question about preferred time is redundant.
    if "удобно будет провести пробное" in full_text_normalized:
        return "\n".join(lines).rstrip()

    for phrase in key_phrases:
        if phrase in required_normalized and phrase in full_text_normalized:
            return "\n".join(lines).rstrip()

    last_line = lines[-1].strip()
    if last_line == required_question:
        return "\n".join(lines).rstrip()

    if required_question in last_line or _normalize(last_line) == required_normalized:
        lines[-1] = required_question
        return "\n".join(lines).rstrip()

    return f"{'\n'.join(lines).rstrip()}\n\n{required_question}"
