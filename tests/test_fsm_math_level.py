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
