"""Tests: context-aware trial acceptance detection.

When current_state == INVITE_TRIAL and trial_invite_sent == True, short
affirmative client responses ("Да, конечно", "ок", "давайте") should be
recognized as trial acceptance — even without "пробный" or HH:MM in text.
"""
from __future__ import annotations

from dataclasses import dataclass

from assistant_loskutov.dialog.orchestrator import DialogOrchestrator, _extract_proposed_time_from_history
from assistant_loskutov.kb.models import KnowledgeBaseSnapshot, PriceRow, ScheduleItem


@dataclass
class _StubKB:
    snapshot: KnowledgeBaseSnapshot

    def get_snapshot(self) -> KnowledgeBaseSnapshot:
        return self.snapshot


def _snapshot(
    *,
    schedule: list[ScheduleItem] | None = None,
) -> KnowledgeBaseSnapshot:
    return KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=schedule or [],
        faq=[],
        templates={},
        links={},
        vk_links={},
    )


def _history_with_trial_proposal(time: str = "18:15") -> list[tuple[str, str]]:
    """Simulate history where agent proposed a trial time."""
    return [
        ("in", "Здравствуйте, хочу подготовиться к ЕГЭ по истории"),
        ("out_draft", f"Здравствуйте! Предлагаю посетить бесплатный пробный урок. Удобно будет провести пробное в {time} по московскому времени?"),
    ]


# --- Test 1: plain "Да, конечно" after trial invite ---

def test_plain_yes_after_trial_invite_advances_to_ask_role():
    """'Да, конечно' after trial invite → trial_time extracted, state → ASK_ROLE."""
    kb = _snapshot(schedule=[ScheduleItem(subject="История", time="18:15")])
    orchestrator = DialogOrchestrator(
        kb_service=_StubKB(kb),
        llm_rewrite_funnel_enabled=False,
    )

    history = _history_with_trial_proposal("18:15")
    result = orchestrator.generate_draft(
        "Да, конечно",
        current_state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
        source="whatsapp",
        history=history,
    )

    assert result.meta.get("trial_time") == "18:15", f"trial_time not set, meta={result.meta}"
    assert result.stored_state == "ASK_ROLE", f"Expected ASK_ROLE, got {result.stored_state}"
    assert "родителем или учеником" in result.draft_text.lower(), \
        f"Should ask parent/student, got: {result.draft_text}"


# --- Test 2: "Да, конечно. Можете дать телеграмм?" (agreement + question) ---

def test_yes_plus_question_still_advances():
    """'Да, конечно. Можете дать телеграмм?' → acceptance + question, still advances."""
    kb = _snapshot(schedule=[ScheduleItem(subject="История", time="18:15")])
    orchestrator = DialogOrchestrator(
        kb_service=_StubKB(kb),
        llm_rewrite_funnel_enabled=False,
    )

    history = _history_with_trial_proposal("18:15")
    result = orchestrator.generate_draft(
        "Да, конечно. Можете дать свой телеграмм или другой удобный вам мессенджер?",
        current_state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
        source="whatsapp",
        history=history,
    )

    assert result.meta.get("trial_time") == "18:15", f"trial_time not set, meta={result.meta}"
    assert result.stored_state == "ASK_ROLE", f"Expected ASK_ROLE, got {result.stored_state}"


# --- Test 3: "Нет, не подходит" → stays in INVITE_TRIAL ---

def test_rejection_does_not_falsely_accept():
    """'Нет, не подходит' → should NOT accept, stays in INVITE_TRIAL."""
    kb = _snapshot(schedule=[ScheduleItem(subject="История", time="18:15")])
    orchestrator = DialogOrchestrator(
        kb_service=_StubKB(kb),
        llm_rewrite_funnel_enabled=False,
    )

    history = _history_with_trial_proposal("18:15")
    result = orchestrator.generate_draft(
        "Нет, не подходит это время",
        current_state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
        source="whatsapp",
        history=history,
    )

    # Should NOT advance — stays in INVITE_TRIAL or triggers Plan B
    assert result.stored_state in ("INVITE_TRIAL", "DONE"), \
        f"Should not advance past INVITE_TRIAL, got {result.stored_state}"


# --- Test 4: short affirmatives: "ок", "давайте", "хорошо" ---

def test_short_affirmatives_accepted():
    """Various short affirmatives after trial invite → acceptance."""
    for phrase in ["ок", "давайте", "хорошо", "конечно", "Ага"]:
        kb = _snapshot(schedule=[ScheduleItem(subject="История", time="10:30")])
        orchestrator = DialogOrchestrator(
            kb_service=_StubKB(kb),
            llm_rewrite_funnel_enabled=False,
        )

        history = _history_with_trial_proposal("10:30")
        result = orchestrator.generate_draft(
            phrase,
            current_state="INVITE_TRIAL",
            meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
            source="whatsapp",
            history=history,
        )

        assert result.meta.get("trial_time") == "10:30", \
            f"'{phrase}': trial_time not set, meta={result.meta}"
        assert result.stored_state == "ASK_ROLE", \
            f"'{phrase}': Expected ASK_ROLE, got {result.stored_state}"


# --- Test 5: _extract_proposed_time_from_history finds time in out_draft ---

def test_extract_proposed_time_from_history_finds_draft():
    history = [
        ("in", "Готовлюсь к ЕГЭ по истории"),
        ("out_draft", "Удобно будет провести пробное в 15:40 по московскому времени?"),
    ]
    assert _extract_proposed_time_from_history(history) == "15:40"


def test_extract_proposed_time_returns_none_without_time():
    history = [
        ("in", "Готовлюсь к ЕГЭ"),
        ("out_draft", "Подскажите, к какому экзамену готовитесь?"),
    ]
    assert _extract_proposed_time_from_history(history) is None
