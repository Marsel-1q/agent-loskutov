from __future__ import annotations

import re
from typing import Any


STAGE_IN_WORK = "ВЗЯТО В РАБОТУ"
STAGE_WAIT_VK = "ЖДЕМ ДОБАВЛЕНИЯ"
STAGE_ASK_RELEVANCE = "СПРОСИЛИ ПРО АКТУАЛЬНОСТЬ"
STAGE_CONTACT_LATER = "СВЯЗАТЬСЯ ПОЗЖЕ"
STAGE_IGNORED = "УШЛИ В ИГНОР"
STAGE_MIDDLE_SCHOOL = "5-8 КЛАССЫ"
STAGE_REFUSAL = "ОТКАЗ"

_RE_NON_EXAM = re.compile(
    r"\b(впр|олимпиад|вуз|университет|колледж|сессия|курсов(ая|ой)|диплом|переводные|"
    r"вступительные|олимп)\b",
    re.IGNORECASE,
)
_RE_LESSON_CONTEXT = re.compile(r"\b(урок|занят|подготов|пробн|пробник|егэ|огэ)\b", re.IGNORECASE)
_RE_CONTACT_LATER = re.compile(
    r"\b(связ(аться|аться)|свяж(итесь|емся)|напишите|позвоните)\s*(позже|потом)\b"
    r"|\b(позже|потом|подума(ю|ем)|пока\s*не\s*знаю|не\s*сейчас|через\s*\d+\s*(час(а|ов)?|дн(я|ей)?|недел(ю|и)?|месяц(а|ев)?))\b",
    re.IGNORECASE,
)
_RE_SHORT_NO = re.compile(r"^\s*(нет|неа)\s*[!?.…]*\s*$", re.IGNORECASE)
_RE_REFUSAL = re.compile(
    r"\b(не\s*надо|не\s*нужно|не\s*интерес(но|ует)|неинтересно|передумал(и)?|"
    r"отказ(ываюсь|ались)?|не\s*будем|не\s*хотим|нет,\s*спасибо|не\s*актуально)\b",
    re.IGNORECASE,
)


def _parse_grade(meta: dict[str, Any]) -> int | None:
    value = meta.get("grade")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        parsed = int(value.strip())
        return parsed if 1 <= parsed <= 11 else None
    return None


def _subject_key(meta: dict[str, Any]) -> str | None:
    value = meta.get("subject")
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower()
    return normalized or None


def compute_lead_stage_name(incoming_text: str, *, meta: dict[str, Any], current_state: str | None = None) -> str:
    if meta.get("vk_link_sent"):
        return STAGE_WAIT_VK

    grade = _parse_grade(meta)
    subject = _subject_key(meta)
    if grade is not None and grade < 9:
        if subject and subject != "математика":
            return STAGE_MIDDLE_SCHOOL
        return STAGE_REFUSAL

    lowered = incoming_text.strip().lower()
    has_lesson_context = bool(_RE_LESSON_CONTEXT.search(lowered)) or bool(current_state and current_state != "NEW")

    if not meta.get("exam_type") and _RE_NON_EXAM.search(lowered):
        return STAGE_REFUSAL

    if current_state == "INVITE_TRIAL" and _RE_SHORT_NO.match(incoming_text):
        return STAGE_REFUSAL

    if has_lesson_context and _RE_REFUSAL.search(lowered):
        return STAGE_REFUSAL

    if has_lesson_context and _RE_CONTACT_LATER.search(lowered):
        return STAGE_CONTACT_LATER

    return STAGE_IN_WORK
