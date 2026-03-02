from __future__ import annotations

from assistant_loskutov.dialog.fsm import decide_fsm


def test_fsm_requires_math_level_for_ege_math():
    decision = decide_fsm(
        "NEW",
        {"exam_type": "ЕГЭ", "subject": "математика"},
        has_question=False,
    )
    assert decision.requirement_state == "ASK_EXAM_TYPE"


def test_fsm_moves_forward_when_math_level_is_known():
    decision = decide_fsm(
        "NEW",
        {"exam_type": "ЕГЭ", "subject": "математика", "math_level": "профиль"},
        has_question=False,
    )
    assert decision.requirement_state == "INVITE_TRIAL"


def test_fsm_moves_to_ask_role_after_trial_choice_if_role_missing():
    decision = decide_fsm(
        "INVITE_TRIAL",
        {"exam_type": "ЕГЭ", "subject": "история", "trial_time": "11:10", "trial_invite_sent": True},
        has_question=False,
    )
    assert decision.requirement_state == "ASK_ROLE"


def test_fsm_moves_to_send_vk_link_when_role_is_known():
    decision = decide_fsm(
        "ASK_ROLE",
        {"exam_type": "ЕГЭ", "subject": "история", "trial_time": "11:10", "role": "родитель", "trial_invite_sent": True},
        has_question=False,
    )
    assert decision.requirement_state == "SEND_VK_LINK"


def test_fsm_does_not_stick_to_faq_mode_when_current_state_is_faq_answering():
    decision = decide_fsm(
        "FAQ_ANSWERING",
        {"exam_type": "ЕГЭ", "subject": "история", "trial_time": "15:40", "trial_invite_sent": True},
        has_question=False,
    )
    assert decision.response_state == "ASK_ROLE"
    assert decision.requirement_state == "ASK_ROLE"
