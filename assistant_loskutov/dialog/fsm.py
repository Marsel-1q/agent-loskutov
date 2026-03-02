from __future__ import annotations

from dataclasses import dataclass
from typing import Any


STATE_NEW = "NEW"
STATE_FAQ_ANSWERING = "FAQ_ANSWERING"
STATE_ASK_EXAM_TYPE = "ASK_EXAM_TYPE"
STATE_INVITE_TRIAL = "INVITE_TRIAL"
STATE_ASK_ROLE = "ASK_ROLE"
STATE_SEND_VK_LINK = "SEND_VK_LINK"
STATE_DONE = "DONE"
STATE_PAUSE = "PAUSE"


@dataclass(frozen=True)
class FSMDecision:
    response_state: str
    requirement_state: str
    stored_state_after: str
    need_answer_faq: bool
    skip_funnel: bool = False  # True когда не нужно пушить клиента по воронке


def _has_exam_and_subject(meta: dict[str, Any]) -> bool:
    has_exam_and_subject = bool(meta.get("exam_type")) and bool(meta.get("subject"))
    if not has_exam_and_subject:
        return False

    exam_type = str(meta.get("exam_type") or "").strip().upper()
    subject = str(meta.get("subject") or "").strip().lower()
    if exam_type == "ЕГЭ" and subject == "математика":
        return bool(str(meta.get("math_level") or "").strip())
    return True


def _vk_sent(meta: dict[str, Any]) -> bool:
    return bool(meta.get("vk_link_sent"))


def _has_trial_or_presentation_choice(meta: dict[str, Any]) -> bool:
    trial_invite_sent = bool(meta.get("trial_invite_sent"))
    trial_time = meta.get("trial_time")
    has_trial_time = trial_invite_sent and isinstance(trial_time, str) and bool(trial_time.strip())
    has_presentation = meta.get("presentation_interest") == "yes"
    return has_trial_time or has_presentation


def _has_role(meta: dict[str, Any]) -> bool:
    role = meta.get("role")
    return isinstance(role, str) and bool(role.strip())


def _has_pause_intent(meta: dict[str, Any]) -> bool:
    """Проверяет, хочет ли клиент взять паузу."""
    return meta.get("pause_intent") in {"thinking", "later", "confirm_later"}


def decide_fsm(current_state: str, meta: dict[str, Any], *, has_question: bool) -> FSMDecision:
    # FAQ is transient response mode, not a sticky stored state.
    # Even if stale FAQ_ANSWERING leaked into current_state from old data,
    # we answer FAQ only when the current client message is actually a question.
    need_answer_faq = has_question
    
    # Если клиент хочет паузу — не пушим по воронке
    if _has_pause_intent(meta):
        return FSMDecision(
            response_state=STATE_PAUSE,
            requirement_state=STATE_PAUSE,
            stored_state_after=current_state,  # Сохраняем текущее состояние для продолжения позже
            need_answer_faq=need_answer_faq,
            skip_funnel=True,
        )

    if not _has_exam_and_subject(meta):
        requirement = STATE_ASK_EXAM_TYPE
    elif _vk_sent(meta):
        requirement = STATE_DONE
    elif not _has_trial_or_presentation_choice(meta):
        requirement = STATE_INVITE_TRIAL
    elif not _has_role(meta):
        requirement = STATE_ASK_ROLE
    else:
        requirement = STATE_SEND_VK_LINK

    response_state = STATE_FAQ_ANSWERING if need_answer_faq else requirement

    stored_state_after = requirement
    if requirement == STATE_SEND_VK_LINK:
        stored_state_after = STATE_DONE

    return FSMDecision(
        response_state=response_state,
        requirement_state=requirement,
        stored_state_after=stored_state_after,
        need_answer_faq=need_answer_faq,
        skip_funnel=False,
    )
