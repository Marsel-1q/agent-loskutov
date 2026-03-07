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


# ────────────────────────────────────────────────────────
# Bug 3 tests: refusal + contradictory exam question
# ────────────────────────────────────────────────────────

class TestBug3RefusalNoExamQuestion:
    """When agent refuses (college/university/etc), it must NOT append 'к какому экзамену готовитесь'."""

    def test_college_inflected_form_triggers_refusal(self):
        """'я учусь в колледже' → stored_state=DONE, no exam question."""
        orch = DialogOrchestrator(kb_service=None, llm_service=None, llm_rewrite_funnel_enabled=False)
        orch._kb_service = type("FakeKB", (), {"get_snapshot": lambda self: _make_kb_with_slots()})()

        result = orch.generate_draft(
            "я учусь в колледже, нам преподаватель сказал что нужно найти репетитора",
            current_state="NEW",
            meta={},
            source="whatsapp",
        )
        assert result.stored_state == "DONE", f"Should refuse with DONE, got {result.stored_state}"
        lowered = result.draft_text.lower()
        assert "к какому экзамену" not in lowered, (
            f"Should NOT ask about exam after refusal, got: {result.draft_text}"
        )
        assert "егэ или огэ" not in lowered or "только" in lowered, (
            f"Should NOT ask exam type question, got: {result.draft_text}"
        )

    def test_university_inflected_triggers_refusal(self):
        """'поступаю в университет' → stored_state=DONE."""
        orch = DialogOrchestrator(kb_service=None, llm_service=None, llm_rewrite_funnel_enabled=False)
        orch._kb_service = type("FakeKB", (), {"get_snapshot": lambda self: _make_kb_with_slots()})()

        result = orch.generate_draft(
            "мне нужен репетитор для подготовки к экзаменам в университете",
            current_state="NEW",
            meta={},
            source="whatsapp",
        )
        assert result.stored_state == "DONE", f"Should refuse with DONE, got {result.stored_state}"

    def test_ensure_ends_with_question_does_not_append_to_refusal(self):
        """ensure_ends_with_question must not append question to refusal text."""
        refusal = "Извините, такие заказы не беру, занимаюсь только подготовкой к ОГЭ и ЕГЭ"
        result = ensure_ends_with_question(refusal, state="ASK_EXAM_TYPE")
        assert "к какому экзамену" not in result.lower(), (
            f"Should NOT append exam question to refusal, got: {result}"
        )
        assert result.strip() == refusal.strip()

    def test_ensure_ends_with_question_still_appends_normally(self):
        """Normal (non-refusal) text should still get the question appended."""
        normal = "Спасибо за уточнение! Я готовлю к экзаменам ЕГЭ и ОГЭ по истории и обществознанию."
        result = ensure_ends_with_question(normal, state="ASK_EXAM_TYPE")
        assert "к какому экзамену" in result.lower() or "егэ или огэ" in result.lower(), (
            f"Normal text should still get exam question, got: {result}"
        )

    def test_diploma_inflected_triggers_refusal(self):
        """'пишу дипломную работу' → stored_state=DONE."""
        orch = DialogOrchestrator(kb_service=None, llm_service=None, llm_rewrite_funnel_enabled=False)
        orch._kb_service = type("FakeKB", (), {"get_snapshot": lambda self: _make_kb_with_slots()})()

        result = orch.generate_draft(
            "нужна помощь с написанием дипломной работы по истории",
            current_state="NEW",
            meta={},
            source="whatsapp",
        )
        assert result.stored_state == "DONE", f"Should refuse with DONE, got {result.stored_state}"

    def test_college_with_explicit_ege_does_not_refuse(self):
        """'Заканчиваю колледж' + 'ЕГЭ' → should NOT refuse (exam_type is set)."""
        orch = DialogOrchestrator(kb_service=None, llm_service=None, llm_rewrite_funnel_enabled=False)
        orch._kb_service = type("FakeKB", (), {"get_snapshot": lambda self: _make_kb_with_slots()})()

        result = orch.generate_draft(
            "Заканчиваю колледж, хочу готовиться к ЕГЭ по истории",
            current_state="NEW",
            meta={},
            source="whatsapp",
        )
        assert result.stored_state != "DONE", (
            f"With explicit ЕГЭ, should NOT refuse, got {result.stored_state}"
        )
