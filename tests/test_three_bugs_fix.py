"""Tests for three specific bug fixes.

Bug 1: INVITE_TRIAL should propose concrete time slot, NOT ask "какое время удобно?"
Bug 2: First message with all facts should NOT skip to DONE
Bug 3: Historical grade reference ("с 7 класса") should NOT trigger refusal
"""
from __future__ import annotations

from dataclasses import dataclass

from assistant_loskutov.dialog.facts import extract_grade, extract_facts
from assistant_loskutov.dialog.fsm import decide_fsm
from assistant_loskutov.dialog.orchestrator import DialogOrchestrator
from assistant_loskutov.kb.models import KnowledgeBaseSnapshot, ScheduleItem


@dataclass
class _StubKB:
    snapshot: KnowledgeBaseSnapshot

    def get_snapshot(self) -> KnowledgeBaseSnapshot:
        return self.snapshot


def _snapshot(*, schedule: list[ScheduleItem] | None = None) -> KnowledgeBaseSnapshot:
    return KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=schedule or [],
        faq=[],
        templates={},
        links={},
        vk_links={"русский": "https://vk.com/russian_prep"},
    )


# ────────────────────────────────────────────────────────────────────
# Bug 1: INVITE_TRIAL proposes concrete time, NOT "какое время удобно"
# ────────────────────────────────────────────────────────────────────

def test_invite_trial_proposes_concrete_slot_not_generic_question():
    """When schedule has slots, INVITE_TRIAL must propose a specific time."""
    kb = _snapshot(schedule=[ScheduleItem(subject="Русский язык", time="12:00")])
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Хочу подготовку",
        current_state="ASK_EXAM_TYPE",
        meta={"exam_type": "ОГЭ", "subject": "русский"},
        source="whatsapp",
    )

    assert result.stored_state == "INVITE_TRIAL"
    lowered = result.draft_text.lower()
    assert "удобно будет провести пробное" in lowered, \
        f"Should propose concrete time, got: {result.draft_text}"
    assert "12:00" in lowered, \
        f"Should include the slot time, got: {result.draft_text}"
    # Must NOT have generic "какое время удобно"
    assert "какое время вам удобно" not in lowered, \
        f"Should NOT ask generic question, got: {result.draft_text}"


# ────────────────────────────────────────────────────────────────────
# Bug 2: First message with all info should NOT skip to DONE
# ────────────────────────────────────────────────────────────────────

def test_first_message_with_all_facts_stops_at_invite_trial():
    """Client sends exam+subject+time+role in first message → must NOT skip to DONE."""
    kb = _snapshot(schedule=[ScheduleItem(subject="Русский язык", time="12:00")])
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Необходима помощь репетитора по русскому ученику 9 класса "
        "в подготовке ОГЭ. Есть свободное время понедельник 21:10",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )

    assert result.stored_state != "DONE", \
        f"Should NOT skip to DONE on first msg, got {result.stored_state}"
    assert result.stored_state == "INVITE_TRIAL", \
        f"Should stop at INVITE_TRIAL, got {result.stored_state}"
    assert "пробн" in result.draft_text.lower(), \
        "Should offer trial lesson"
    # Must NOT ask for VK/WhatsApp on first message
    assert "как вы подписаны в вк" not in result.draft_text.lower(), \
        "Should NOT ask for VK subscription on first message"


def test_fsm_requires_trial_invite_sent_for_progression():
    """FSM: trial_time without trial_invite_sent → stays at INVITE_TRIAL."""
    meta = {
        "subject": "русский",
        "exam_type": "ОГЭ",
        "role": "ученик",
        "trial_time": "21:10",
        # trial_invite_sent is MISSING
    }
    decision = decide_fsm("NEW", meta, has_question=False)
    assert decision.requirement_state == "INVITE_TRIAL", \
        f"Without trial_invite_sent, should stay at INVITE_TRIAL; got {decision.requirement_state}"


def test_fsm_advances_when_trial_invite_sent():
    """FSM: trial_time + trial_invite_sent=True → advances past INVITE_TRIAL."""
    meta = {
        "subject": "русский",
        "exam_type": "ОГЭ",
        "role": "ученик",
        "trial_time": "21:10",
        "trial_invite_sent": True,
    }
    decision = decide_fsm("NEW", meta, has_question=False)
    assert decision.requirement_state == "SEND_VK_LINK", \
        f"With trial_invite_sent, should advance; got {decision.requirement_state}"


# ────────────────────────────────────────────────────────────────────
# Bug 3: Historical grade → no refusal when exam_type is explicit
# ────────────────────────────────────────────────────────────────────

def test_historical_grade_not_extracted():
    """'начиная с 7 класса были проблемы' → grade should be None."""
    grade = extract_grade("С биологией, начиная с 7 класса, были проблемы")
    assert grade is None, f"Historical 7th grade should not be extracted, got {grade}"


def test_historical_grade_s_class_not_extracted():
    """'с 7 класса' → grade should be None."""
    grade = extract_grade("проблемы с 7 класса")
    assert grade is None, f"'с 7 класса' should not be extracted, got {grade}"


def test_actual_grade_still_extracted():
    """'ученик 9 класса' → grade=9 (actual grade, not historical)."""
    grade = extract_grade("ученик 9 класса")
    assert grade == 9, f"Actual grade should be extracted, got {grade}"


def test_do_grade_still_extracted():
    """'до 7 класса берете?' → grade=7 (question about grade, not historical)."""
    grade = extract_grade("берете учеников до 7 класса?")
    assert grade == 7, f"'до 7 класса' should be extracted, got {grade}"


def test_ege_with_historical_grade_does_not_refuse():
    """Client says ЕГЭ + 'с 7 класса проблемы' → should NOT refuse."""
    kb = _snapshot(schedule=[ScheduleItem(subject="Биология", time="15:40")])
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Подскажите стоимость занятия по подготовке к ЕГЭ-профиль, индивидуально. "
        "Заканчиваю колледж. С биологией, начиная с 7 класса, были проблемы.",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )

    assert result.stored_state != "DONE", \
        f"Should NOT refuse (DONE), got {result.stored_state}"
    assert "не беру заказы" not in result.draft_text.lower(), \
        f"Should NOT refuse, got: {result.draft_text}"
    assert result.meta.get("exam_type") == "ЕГЭ", \
        f"Should have exam_type=ЕГЭ, got {result.meta.get('exam_type')}"


def test_oge_with_grade_9_not_discarded():
    """Client says ОГЭ + grade=9 → grade NOT discarded (correct match)."""
    facts = extract_facts("дочь в 9 классе, готовимся к ОГЭ по русскому")
    assert facts.get("grade") == "9"
    assert facts.get("exam_type") == "ОГЭ"


def test_ege_with_grade_10_not_discarded():
    """Client says ЕГЭ + grade=10 → grade NOT discarded (correct match)."""
    facts = extract_facts("учусь в 10 классе, готовлюсь к ЕГЭ по физике")
    assert facts.get("grade") == "10"
    assert facts.get("exam_type") == "ЕГЭ"
