"""Regression tests for bugs from screenshots:
- Bug 1: empty/wrong response after Plan B rejection 
- Bug 2: missing concrete trial time in INVITE_TRIAL
"""
from assistant_loskutov.dialog.compose import compose_base_draft, PLAN_B_PRESENTATION_TEXT
from assistant_loskutov.dialog.style import question_for_state, ensure_ends_with_question
from assistant_loskutov.dialog.fsm import decide_fsm
from assistant_loskutov.dialog.orchestrator import DialogOrchestrator
from assistant_loskutov.kb.models import KnowledgeBaseSnapshot, ScheduleItem


def _make_kb_with_slots():
    """Create a KB snapshot with trial schedule slots."""
    return KnowledgeBaseSnapshot(
        tariffs=[],
        schedule=[
            ScheduleItem(subject="история", day_of_week="четверг", time="15:00", lesson_format="онлайн"),
            ScheduleItem(subject="математика", day_of_week="пятница", time="16:30", lesson_format="онлайн"),
        ],
        faq=[],
        prices=[],
        links={},
        vk_links={},
        templates={},
        guide=[],
    )


# ────────────────────────────────────────────────────────
# Bug 1 tests: PAUSE / Plan B rejection
# ────────────────────────────────────────────────────────

class TestBug1PlanBRejection:
    """After Plan B sent, agent should not respond with empty or 'Что думаете?'."""

    def test_compose_never_returns_empty(self):
        """compose_base_draft should never return an empty string."""
        kb = _make_kb_with_slots()
        meta = {
            "exam_type": "ОГЭ",
            "subject": "история",
            "trial_invite_sent": True,
            "trial_plan_b_sent": True,
        }
        result = compose_base_draft(
            "Вечером напишу",
            source=None,
            current_state="INVITE_TRIAL",
            response_state="INVITE_TRIAL",
            requirement_state="INVITE_TRIAL",
            meta=meta,
            kb=kb,
        )
        assert result.strip(), "compose_base_draft must never return empty"

    def test_question_for_state_no_repeat_after_presentation_rejected(self):
        """After client rejects Plan B (presentation_interest=no), don't ask 'Что думаете?'."""
        meta = {"trial_plan_b_sent": True, "presentation_interest": "no"}
        q = question_for_state("INVITE_TRIAL", meta=meta)
        assert q == "", "should return empty when client rejected both options"

    def test_question_for_state_plan_b_pending(self):
        """When Plan B just sent (no response yet), 'Что думаете?' is correct."""
        meta = {"trial_plan_b_sent": True}
        q = question_for_state("INVITE_TRIAL", meta=meta)
        assert q == "Что думаете?"

    def test_pause_compose_gives_text(self):
        """PAUSE should always produce non-empty deterministic text."""
        kb = _make_kb_with_slots()
        for intent in ("thinking", "later", "confirm_later"):
            meta = {
                "exam_type": "ОГЭ",
                "subject": "история",
                "pause_intent": intent,
            }
            result = compose_base_draft(
                "подумаю",
                source=None,
                current_state="INVITE_TRIAL",
                response_state="PAUSE",
                requirement_state="PAUSE",
                meta=meta,
                kb=kb,
            )
            assert result.strip(), f"PAUSE with intent={intent} should produce text"
            assert "определитесь" in result or "ждать" in result or "подумайте" in result

    def test_pause_fsm_with_pause_intent(self):
        """FSM should return PAUSE when pause_intent is present."""
        meta = {"exam_type": "ОГЭ", "subject": "история", "pause_intent": "confirm_later"}
        decision = decide_fsm("INVITE_TRIAL", meta, has_question=False)
        assert decision.requirement_state == "PAUSE"
        assert decision.skip_funnel is True


# ────────────────────────────────────────────────────────
# Bug 2 tests: concrete trial time proposal
# ────────────────────────────────────────────────────────

class TestBug2TrialTimeProposal:
    """INVITE_TRIAL should always propose a concrete time, not generic 'какое время удобно?'."""

    def test_compose_invite_trial_includes_slot_proposal(self):
        """First invite to trial should include concrete time proposal."""
        kb = _make_kb_with_slots()
        meta = {"exam_type": "ОГЭ", "subject": "история"}
        result = compose_base_draft(
            "Нужна подготовка к ОГЭ по истории",
            source=None,
            current_state="NEW",
            response_state="INVITE_TRIAL",
            requirement_state="INVITE_TRIAL",
            meta=meta,
            kb=kb,
        )
        assert "удобно будет провести пробное" in result.lower(), (
            f"Should include concrete slot proposal, got: {result!r}"
        )

    def test_compose_invite_trial_with_faq_includes_slot(self):
        """Even when answering FAQ (response_state=FAQ_ANSWERING), trial invite should have time."""
        kb = _make_kb_with_slots()
        meta = {"exam_type": "ОГЭ", "subject": "история"}
        result = compose_base_draft(
            "Сколько стоит?",
            source=None,
            current_state="ASK_EXAM_TYPE",
            response_state="FAQ_ANSWERING",
            requirement_state="INVITE_TRIAL",
            meta=meta,
            kb=kb,
        )
        # Should have trial invite text with concrete proposal
        assert "пробный урок" in result.lower() or "пробное" in result.lower(), (
            f"Should invite to trial, got: {result!r}"
        )

    def test_orchestrator_invite_trial_first_contact(self):
        """Full orchestrator: first contact with known exam+subject → concrete time proposal."""
        orch = DialogOrchestrator(
            kb_service=None,
            llm_service=None,
            llm_rewrite_funnel_enabled=False,
        )
        # Patch KB
        orch._kb_service = type("FakeKB", (), {"get_snapshot": lambda self: _make_kb_with_slots()})()
        
        result = orch.generate_draft(
            "Здравствуйте, сын в 9 классе. Нужна подготовка к ОГЭ по истории",
            current_state="NEW",
            meta={},
            source=None,
        )
        assert result.stored_state == "INVITE_TRIAL"
        text_lower = result.draft_text.lower()
        assert "пробн" in text_lower, f"Should invite to trial, got: {result.draft_text!r}"
        assert "15:00" in text_lower or "удобно будет провести" in text_lower, (
            f"Should propose concrete time, got: {result.draft_text!r}"
        )
