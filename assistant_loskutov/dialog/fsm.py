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


@dataclass(frozen=True)
class FSMDecision:
    response_state: str
    requirement_state: str
    stored_state_after: str
    need_answer_faq: bool


def _has_exam_and_subject(meta: dict[str, Any]) -> bool:
    return bool(meta.get("exam_type")) and bool(meta.get("subject"))


def _vk_sent(meta: dict[str, Any]) -> bool:
    return bool(meta.get("vk_link_sent"))


def decide_fsm(current_state: str, meta: dict[str, Any], *, has_question: bool) -> FSMDecision:
    need_answer_faq = has_question or current_state == STATE_FAQ_ANSWERING

    if not _has_exam_and_subject(meta):
        requirement = STATE_ASK_EXAM_TYPE
    elif meta.get("trial_interest") != "yes":
        requirement = STATE_INVITE_TRIAL
    elif not meta.get("role"):
        requirement = STATE_ASK_ROLE
    elif not _vk_sent(meta):
        requirement = STATE_SEND_VK_LINK
    else:
        requirement = STATE_DONE

    response_state = STATE_FAQ_ANSWERING if need_answer_faq else requirement

    stored_state_after = requirement
    if requirement == STATE_SEND_VK_LINK:
        stored_state_after = STATE_DONE

    return FSMDecision(
        response_state=response_state,
        requirement_state=requirement,
        stored_state_after=stored_state_after,
        need_answer_faq=need_answer_faq,
    )
