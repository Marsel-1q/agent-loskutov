from __future__ import annotations


def question_for_state(state: str, *, meta: dict | None = None) -> str:
    meta = meta or {}
    if state == "ASK_EXAM_TYPE":
        exam_type = meta.get("exam_type")
        subject = meta.get("subject")
        if exam_type and not subject:
            return "Подскажите, по какому предмету готовитесь?"
        if subject and not exam_type:
            return "Подскажите, к какому экзамену готовитесь — ЕГЭ или ОГЭ?"
        return "Подскажите, к какому экзамену готовитесь — ЕГЭ или ОГЭ, и по какому предмету?"
    if state == "INVITE_TRIAL":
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
    return "Подскажите, чем могу помочь?"


def ensure_ends_with_question(text: str, *, state: str, meta: dict | None = None) -> str:
    required_question = question_for_state(state, meta=meta)

    lines = [line.rstrip() for line in text.splitlines()]
    while lines and not lines[-1].strip():
        lines.pop()

    if not lines:
        return required_question

    last_line = lines[-1].strip()
    if last_line == required_question:
        return "\n".join(lines).rstrip()

    def _normalize(value: str) -> str:
        return value.strip().rstrip("!?.,")

    if required_question in last_line or _normalize(last_line) == _normalize(required_question):
        lines[-1] = required_question
        return "\n".join(lines).rstrip()

    return f"{'\n'.join(lines).rstrip()}\n\n{required_question}"
