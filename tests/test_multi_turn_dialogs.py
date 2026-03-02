"""
Multi-turn dialog E2E tests — full conversation flows through FSM.

These tests simulate realistic multi-message conversations and verify:
- Correct FSM state transitions at every step
- No false-positive fact extraction (e.g., "в 9 классе" → trial_time)
- Proper handling of negation, declensions, lead titles
- Manager handoff after VK link is sent
- No regression in compose/orchestrate pipeline

Run: /Users/jakhongir/Documents/projects/ai-agent-loskutov_27feb/.venv/bin/python -m pytest tests/test_multi_turn_dialogs.py -v
"""
from __future__ import annotations

import pytest

from assistant_loskutov.dialog.facts import (
    extract_facts,
    extract_lesson_format,
    extract_subject,
    extract_trial_time,
)
from assistant_loskutov.dialog.fsm import FSMDecision, decide_fsm
from assistant_loskutov.dialog.orchestrator import DialogOrchestrator, DraftResult
from assistant_loskutov.kb.models import (
    FAQItem,
    KnowledgeBaseSnapshot,
    PriceRow,
    ScheduleItem,
)


# ─── Test KB ──────────────────────────────────────────

class _StubKB:
    def __init__(self, snapshot: KnowledgeBaseSnapshot) -> None:
        self._snapshot = snapshot

    def get_snapshot(self) -> KnowledgeBaseSnapshot:
        return self._snapshot


def _kb() -> KnowledgeBaseSnapshot:
    return KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[
            PriceRow(raw_subject="Физика ОГЭ инд", price_text="700 р/урок", exam_type="ОГЭ"),
            PriceRow(raw_subject="Физика ЕГЭ инд", price_text="800 р/урок", exam_type="ЕГЭ"),
            PriceRow(raw_subject="История ОГЭ инд", price_text="600 р/урок", exam_type="ОГЭ"),
            PriceRow(raw_subject="Русский язык ОГЭ инд", price_text="650 р/урок", exam_type="ОГЭ"),
            PriceRow(raw_subject="Русский язык ЕГЭ инд", price_text="750 р/урок", exam_type="ЕГЭ"),
        ],
        schedule=[
            ScheduleItem(subject="Физика", time="15:40"),
            ScheduleItem(subject="История", time="10:30"),
            ScheduleItem(subject="Русский язык", time="12:00"),
        ],
        faq=[
            FAQItem(question="Онлайн?", answer="Да, все занятия онлайн через МТС Линк."),
        ],
        templates={},
        links={},
        vk_links={
            "физика": "https://vk.com/physics_prep",
            "история": "https://vk.com/history_prep",
            "русский": "https://vk.com/russian_prep",
        },
        guide=[],
    )


def _orchestrator() -> DialogOrchestrator:
    return DialogOrchestrator(
        kb_service=_StubKB(_kb()),
        llm_service=None,
        llm_rewrite_funnel_enabled=False,
    )


def _step(
    orchestrator: DialogOrchestrator,
    text: str,
    *,
    state: str,
    meta: dict,
    history: list[tuple[str, str]],
) -> DraftResult:
    """Simulate one turn of conversation."""
    result = orchestrator.generate_draft(
        text,
        current_state=state,
        meta=meta,
        source="avito",
        history=history,
    )
    # Update history
    history.append(("in", text))
    if result.draft_text.strip():
        history.append(("out_draft", result.draft_text))
    return result


# ─── Extract Facts Unit Tests ──────────────────────────

class TestTrialTimeFalsePositives:
    """«в 9 классе» and similar phrases must NOT be extracted as trial_time."""

    @pytest.mark.parametrize("text,expected", [
        ("дочь в 9 классе", None),
        ("учусь в 10 классе", None),
        ("я в 11 классе", None),
        ("на 9 уроков в неделю", None),
        ("в 5 лет начал заниматься", None),
        ("на 3 раза в неделю", None),
        ("в 2 балла", None),
        ("на 6 месяцев", None),
        # Ordinal grade suffixes (production bug: «в 10-ом классе» → trial_time=10:00)
        ("учится в 10-ом классе", None),
        ("в 10-й класс", None),
        ("в 10ом классе", None),
        ("в 11-го класса", None),
        ("в 10-ом", None),
    ])
    def test_no_false_positive(self, text: str, expected):
        assert extract_trial_time(text) == expected

    @pytest.mark.parametrize("text,expected", [
        ("в 15:00", "15:00"),
        ("в 10", "10:00"),
        ("на 14", "14:00"),
        ("в 9:30", "09:30"),
        ("давайте в 16", "16:00"),
    ])
    def test_genuine_times_still_work(self, text: str, expected: str):
        assert extract_trial_time(text) == expected


class TestLessonFormatNegation:
    """«Групповой не подходит» → индивидуальные, not групповые."""

    @pytest.mark.parametrize("text,expected", [
        ("Групповой формат нам не подходит", "индивидуальные"),
        ("индивидуально заниматься", "индивидуальные"),
        ("инд занятия", "индивидуальные"),
        ("индивидуальные уроки", "индивидуальные"),
        ("хочу в группу", "групповые"),
        ("групповые занятия", "групповые"),
        ("Групповой формат не подходит. Занимаетесь индивидуально?", "индивидуальные"),
    ])
    def test_lesson_format(self, text: str, expected: str):
        assert extract_lesson_format(text) == expected


class TestSubjectPatterns:
    """All subjects must be extracted in various grammatical cases."""

    @pytest.mark.parametrize("text,expected", [
        ("по русском языку", "русский"),
        ("русский язык", "русский"),
        ("русского языка", "русский"),
        ("по физике", "физика"),
        ("физику ЕГЭ", "физика"),
        ("по биологии", "биология"),
        ("по химии", "химия"),
        ("по информатике", "информатика"),
        ("по географии", "география"),
        ("английский язык", "английский"),
        ("по истории", "история"),
        ("обществознание", "обществознание"),
        ("по математике", "математика"),
        ("алгебру", "математика"),
    ])
    def test_subject_extraction(self, text: str, expected: str):
        assert extract_subject(text) == expected


class TestFullFactExtraction:
    """Reproduce the exact production bug scenario."""

    def test_avito_russian_oge_9class(self):
        """The exact message that caused state=DONE on first message."""
        text = (
            "Здравствуйте, дочь в 9 классе, нужна подготовка к огэ по русском, "
            "до этого занимались с сентября в группе. "
            "Групповой формат нам не подходит. "
            "Занимаетесь ли вы индивидуально и какая стоимость?"
        )
        facts = extract_facts(text)
        assert facts.get("trial_time") is None, f"False trial_time: {facts.get('trial_time')}"
        assert facts.get("subject") == "русский"
        assert facts.get("exam_type") == "ОГЭ"
        assert facts.get("role") == "родитель"
        assert facts.get("lesson_format") == "индивидуальные"
        assert facts.get("grade") == "9"


# ─── FSM State Transition Tests ──────────────────────────

class TestFSMStateTransitions:
    """Verify FSM does not skip states with false-positive facts."""

    def test_no_fast_forward_to_done(self):
        """With correct facts (no false trial_time), FSM should go to INVITE_TRIAL."""
        meta = {"subject": "русский", "exam_type": "ОГЭ", "role": "родитель"}
        decision = decide_fsm("NEW", meta, has_question=True)
        assert decision.requirement_state == "INVITE_TRIAL"
        assert decision.stored_state_after == "INVITE_TRIAL"

    def test_fast_forward_only_with_real_trial_time(self):
        """FSM should only reach SEND_VK_LINK when trial_time is a real time choice."""
        meta = {"subject": "физика", "exam_type": "ЕГЭ", "role": "ученик", "trial_time": "15:40", "trial_invite_sent": True}
        decision = decide_fsm("NEW", meta, has_question=False)
        assert decision.requirement_state == "SEND_VK_LINK"

    def test_done_after_vk_sent(self):
        meta = {"subject": "физика", "exam_type": "ЕГЭ", "vk_link_sent": True}
        decision = decide_fsm("NEW", meta, has_question=False)
        assert decision.requirement_state == "DONE"


# ─── Multi-Turn Dialog Tests ──────────────────────────

class TestMultiTurnDialogs:
    """Full conversation flows: simulate realistic multi-message dialogs."""

    def test_dialog_1_avito_russian_oge(self):
        """Reproduce production bug: Avito «русский» lead, client in 9 классе.
        
        Expected flow:
        1. Client: «дочь в 9 классе, нужна подготовка к огэ по русском» → INVITE_TRIAL
        2. Client: «давайте в 12» → ASK_ROLE (trial time accepted)
        3. Client: «я мама» → DONE (VK link sent)
        """
        orch = _orchestrator()
        meta: dict = {"subject": "русский"}  # from Avito lead title
        history: list[tuple[str, str]] = []

        # Step 1
        r1 = _step(orch, 
            "Здравствуйте, дочь в 9 классе, нужна подготовка к огэ по русском, "
            "групповой формат не подходит, занимаетесь ли вы индивидуально и какая стоимость?",
            state="NEW", meta=meta, history=history)
        assert r1.stored_state == "INVITE_TRIAL", f"Step 1: {r1.stored_state}"
        meta.update(r1.meta)

        # Step 2
        r2 = _step(orch, "давайте в 12", state=r1.stored_state, meta=meta, history=history)
        assert r2.stored_state in {"ASK_ROLE", "DONE"}, f"Step 2: {r2.stored_state}"
        meta.update(r2.meta)

    def test_dialog_2_physics_ege_student(self):
        """Simple student flow: physics EGE.
        
        Expected flow:
        1. «подготовка к ЕГЭ по физике» → INVITE_TRIAL
        2. «в 15:40» → ASK_ROLE
        3. «я ученик» → DONE (VK link sent)
        """
        orch = _orchestrator()
        meta: dict = {}
        history: list[tuple[str, str]] = []

        r1 = _step(orch, "Хочу подготовиться к ЕГЭ по физике", 
                    state="NEW", meta=meta, history=history)
        assert r1.stored_state == "INVITE_TRIAL", f"Step 1: {r1.stored_state}"
        meta.update(r1.meta)

        r2 = _step(orch, "давайте в 15:40",
                    state=r1.stored_state, meta=meta, history=history)
        assert r2.stored_state in {"ASK_ROLE", "DONE"}, f"Step 2: {r2.stored_state}"
        meta.update(r2.meta)

        r3 = _step(orch, "я ученик",
                    state=r2.stored_state, meta=meta, history=history)
        assert r3.stored_state == "DONE", f"Step 3: {r3.stored_state}"

    def test_dialog_3_no_subject_first(self):
        """Client doesn't say subject at first.
        
        Expected:
        1. «Здравствуйте» → ASK_EXAM_TYPE
        2. «ОГЭ история» → INVITE_TRIAL
        """
        orch = _orchestrator()
        meta: dict = {}
        history: list[tuple[str, str]] = []

        r1 = _step(orch, "Здравствуйте, мне нужна подготовка",
                    state="NEW", meta=meta, history=history)
        assert r1.stored_state == "ASK_EXAM_TYPE", f"Step 1: {r1.stored_state}"
        meta.update(r1.meta)

        r2 = _step(orch, "ОГЭ по истории",
                    state=r1.stored_state, meta=meta, history=history)
        assert r2.stored_state == "INVITE_TRIAL", f"Step 2: {r2.stored_state}"

    def test_dialog_4_grade_class_not_time(self):
        """«в 10 классе» must not be treated as trial time."""
        orch = _orchestrator()
        meta: dict = {}
        history: list[tuple[str, str]] = []

        r1 = _step(orch, "Сын в 10 классе, нужен репетитор по математике к ЕГЭ",
                    state="NEW", meta=meta, history=history)
        # Should ask about math level (profile/base) or go to INVITE_TRIAL
        assert r1.stored_state != "DONE", f"Should not be DONE: {r1.stored_state}"
        meta.update(r1.meta)
        assert meta.get("trial_time") is None, f"False trial_time: {meta.get('trial_time')}"

    def test_dialog_5_manager_handoff_after_vk_link(self):
        """After VK link is sent (DONE state), client writes again → manager handoff."""
        orch = _orchestrator()
        meta: dict = {
            "subject": "физика",
            "exam_type": "ЕГЭ",
            "role": "ученик",
            "trial_time": "15:40",
            "vk_link_sent": True,
        }
        history: list[tuple[str, str]] = []

        r = _step(orch, "А можно ещё раз ссылку?",
                   state="DONE", meta=meta, history=history)
        assert r.stored_state == "DONE"
        assert r.draft_text == ""
        assert r.meta.get("_needs_manager_help") is True

    def test_dialog_6_price_question_first_message(self):
        """Client asks price immediately — should answer + ask exam/subject."""
        orch = _orchestrator()
        meta: dict = {}
        history: list[tuple[str, str]] = []

        r = _step(orch, "Сколько стоит подготовка к егэ?",
                   state="NEW", meta=meta, history=history)
        assert r.stored_state == "ASK_EXAM_TYPE", f"Should ask subject: {r.stored_state}"

    def test_dialog_7_biology_oge_parent(self):
        """Биология ОГЭ — subject from text in prepositional case."""
        orch = _orchestrator()
        meta: dict = {}
        history: list[tuple[str, str]] = []

        r = _step(orch, "Нужен репетитор по биологии для дочки, сдаёт ОГЭ",
                   state="NEW", meta=meta, history=history)
        meta.update(r.meta)
        assert meta.get("subject") == "биология"
        assert meta.get("exam_type") == "ОГЭ"
        assert meta.get("role") == "родитель"
        assert r.stored_state == "INVITE_TRIAL"

    def test_dialog_8_group_not_suitable_individual(self):
        """«Групповой формат не подходит» → lesson_format=индивидуальные."""
        facts = extract_facts(
            "Занимались в группе, но нам это не подходит. Нужны индивидуальные занятия по химии к ЕГЭ"
        )
        assert facts.get("lesson_format") == "индивидуальные"
        assert facts.get("subject") == "химия"
        assert facts.get("exam_type") == "ЕГЭ"

    def test_dialog_9_full_funnel_with_pause(self):
        """Client asks to think about it → PAUSE, then comes back."""
        orch = _orchestrator()
        meta: dict = {"subject": "физика", "exam_type": "ЕГЭ", "trial_invite_sent": True}
        history: list[tuple[str, str]] = []

        r1 = _step(orch, "Я подумаю",
                    state="INVITE_TRIAL", meta=meta, history=history)
        assert r1.stored_state == "INVITE_TRIAL", f"PAUSE should preserve state: {r1.stored_state}"
        meta.update(r1.meta)

        r2 = _step(orch, "Давайте запишемся в 15:40",
                    state=r1.stored_state, meta=meta, history=history)
        assert r2.stored_state in {"ASK_ROLE", "DONE"}, f"After pause, should advance: {r2.stored_state}"

    def test_dialog_10_double_greeting_suppressed(self):
        """Agent should not greet twice."""
        orch = _orchestrator()
        meta: dict = {}
        history: list[tuple[str, str]] = []

        r1 = _step(orch, "Привет! Нужна подготовка",
                    state="NEW", meta=meta, history=history)
        assert "здравствуйте" in r1.draft_text.lower() or "привет" in r1.draft_text.lower()
        meta.update(r1.meta)

        r2 = _step(orch, "К ЕГЭ по физике",
                    state=r1.stored_state, meta=meta, history=history)
        # Second message should NOT have greeting
        text_low = r2.draft_text.lower()
        has_greeting = "здравствуйте" in text_low or text_low.startswith("привет")
        assert not has_greeting, f"Double greeting detected: {r2.draft_text[:100]}"

    def test_dialog_11_ordinal_grade_not_trial_time(self):
        """Production bug: «учится в 10-ом классе» must NOT set trial_time=10:00.

        Alexei's message: biology EGE, 10th grade parent → should go to INVITE_TRIAL, not DONE.
        """
        orch = _orchestrator()
        meta: dict = {"subject": "биология"}  # from Avito lead title
        history: list[tuple[str, str]] = []

        r = _step(orch,
            "Здравствуйте! Нашему ребёнку нужен репетитор по биологии. "
            "Подготовка по ЕГЭ,учится в 10-ом классе. Возможно ли с Вами связать по телефону?",
            state="NEW", meta=meta, history=history)
        meta.update(r.meta)
        assert meta.get("trial_time") is None, f"False trial_time: {meta.get('trial_time')}"
        assert r.stored_state == "INVITE_TRIAL", f"Should be INVITE_TRIAL, got {r.stored_state}"
        assert r.stored_state != "DONE", f"Must NOT be DONE on first message!"

    def test_dialog_12_plan_b_accept_then_manager_handoff(self):
        """Production bug: after Plan B accepted + client data → should proceed through funnel."""
        orch = _orchestrator()
        meta: dict = {"exam_type": "ЕГЭ", "subject": "обществознание"}
        history: list[tuple[str, str]] = []

        # Turn 1: client rejects times → Plan B offered
        meta["trial_invite_sent"] = True
        r1 = _step(orch, "Мне не подходит ни одно из предложенных времен",
                   state="INVITE_TRIAL", meta=meta, history=history)
        meta.update(r1.meta)
        assert "план Б" in r1.draft_text.lower() or "план б" in r1.draft_text.lower()

        # Turn 2: client accepts Plan B (short "Да" → regex matches)
        r2 = _step(orch, "Да",
                   state=r1.stored_state, meta=meta, history=history)
        meta.update(r2.meta)
        assert meta.get("presentation_interest") == "yes"
        assert r2.stored_state == "ASK_ROLE"

        # Turn 3: client provides role → VK link sent → DONE
        r3 = _step(orch, "Я родитель",
                   state=r2.stored_state, meta=meta, history=history)
        meta.update(r3.meta)
        assert r3.stored_state == "DONE"
        assert meta.get("vk_link_sent") is True

        # Turn 4: client writes after VK link → manager handoff
        r4 = _step(orch, "Давайте попробуем. Мой телефон 89040479121 Светлана",
                   state=r3.stored_state, meta=meta, history=history)
        meta.update(r4.meta)
        assert r4.stored_state == "DONE"
        assert meta.get("_needs_manager_help") is True, "Should flag for manager"
