"""Tests for two additional bug fixes.

Bug 4: Duplicate exam-type question after non-exam refusal
Bug 5: "Записываю на 15:40" after Plan B acceptance (stale trial_time)
"""
from __future__ import annotations

from assistant_loskutov.dialog.style import ensure_ends_with_question, question_for_state
from assistant_loskutov.dialog.orchestrator import DialogOrchestrator
from assistant_loskutov.kb.models import KnowledgeBaseSnapshot, ScheduleItem


class _StubKB:
    def __init__(self, snapshot: KnowledgeBaseSnapshot):
        self._snapshot = snapshot

    def get_snapshot(self) -> KnowledgeBaseSnapshot:
        return self._snapshot


def _snapshot(**kw) -> KnowledgeBaseSnapshot:
    return KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=kw.get("schedule", []),
        faq=[],
        templates={},
        links={},
        vk_links={"история": "https://vk.com/history"},
    )


# ────────────────────────────────────────────────────────────────────
# Bug 4: No duplicate exam question when text already mentions ЕГЭ/ОГЭ
# ────────────────────────────────────────────────────────────────────

def test_no_duplicate_exam_question_when_text_mentions_ege_oge():
    """If LLM text already mentions 'ЕГЭ или ОГЭ', don't append exam question."""
    text = "Извините, я занимаюсь только подготовкой к экзаменам по литературе — ЕГЭ или ОГЭ."
    result = ensure_ends_with_question(text, state="ASK_EXAM_TYPE")
    # Should NOT duplicate the question
    count = result.lower().count("егэ или огэ")
    assert count == 1, f"Should have exactly 1 mention of 'ЕГЭ или ОГЭ', got {count}: {result}"


def test_exam_question_appended_when_not_in_text():
    """Normal case: text doesn't mention ЕГЭ/ОГЭ → question IS appended."""
    text = "Здравствуйте! Расскажу подробнее о подготовке."
    result = ensure_ends_with_question(text, state="ASK_EXAM_TYPE")
    assert "егэ или огэ" in result.lower(), f"Should append exam question, got: {result}"


def test_exam_question_not_duplicated_with_oge_ili_ege():
    """Reverse order: 'ОГЭ или ЕГЭ' also counts."""
    text = "Я готовлю только к ОГЭ или ЕГЭ, другие экзамены не беру."
    result = ensure_ends_with_question(text, state="ASK_EXAM_TYPE")
    # Text mentions "ОГЭ или ЕГЭ" but required has "ЕГЭ или ОГЭ" — key_phrases catches both
    assert result.count("?") <= 1, f"Should not append duplicate question: {result}"


# ────────────────────────────────────────────────────────────────────
# Bug 5: After Plan B acceptance, no stale "Записываю на X"
# ────────────────────────────────────────────────────────────────────

def test_plan_b_acceptance_clears_trial_time():
    """After client accepts Plan B, trial_time should be cleared from meta."""
    kb = _snapshot(schedule=[ScheduleItem(subject="История", time="15:40")])
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Да, давайте",
        current_state="INVITE_TRIAL",
        meta={
            "exam_type": "ЕГЭ",
            "subject": "история",
            "trial_time": "15:40",
            "trial_invite_sent": True,
            "trial_plan_b_sent": True,
        },
        source="whatsapp",
    )

    # trial_time should be cleared (client rejected it, chose video instead)
    assert result.meta.get("trial_time") is None, \
        f"trial_time should be cleared after Plan B, got: {result.meta.get('trial_time')}"
    # Should NOT say "Записываю на 15:40"
    assert "записываю на 15:40" not in result.draft_text.lower(), \
        f"Should NOT reference rejected time: {result.draft_text}"
    # presentation_interest should be yes
    assert result.meta.get("presentation_interest") == "yes"


def test_plan_b_acceptance_advances_to_ask_role():
    """After Plan B acceptance, state should advance to ASK_ROLE (need role for VK link)."""
    kb = _snapshot(schedule=[ScheduleItem(subject="История", time="15:40")])
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Да, давайте",
        current_state="INVITE_TRIAL",
        meta={
            "exam_type": "ЕГЭ",
            "subject": "история",
            "trial_time": "15:40",
            "trial_invite_sent": True,
            "trial_plan_b_sent": True,
        },
        source="whatsapp",
    )

    assert result.stored_state == "ASK_ROLE", \
        f"Should advance to ASK_ROLE, got {result.stored_state}"
    # Should ask about role
    assert "родителем или учеником" in result.draft_text.lower(), \
        f"Should ask role, got: {result.draft_text}"
