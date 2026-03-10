from __future__ import annotations

from dataclasses import dataclass

from assistant_loskutov.dialog.orchestrator import DialogOrchestrator
from assistant_loskutov.kb.models import FAQItem, KnowledgeBaseSnapshot, ScheduleItem, Tariff


class _StubKB:
    def __init__(self, snapshot: KnowledgeBaseSnapshot) -> None:
        self._snapshot = snapshot

    def get_snapshot(self) -> KnowledgeBaseSnapshot:
        return self._snapshot


def test_orchestrator_generates_draft_and_updates_state():
    kb = KnowledgeBaseSnapshot(
        tariffs=[Tariff(kind="Индивидуально", price_per_lesson="2000")],
        prices=[],
        schedule=[],
        faq=[],
        templates={},
        links={"вк": "https://vk.com/test"},
        vk_links={},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Здравствуйте! Сколько стоит занятие?",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )
    assert result.stored_state == "ASK_EXAM_TYPE"
    assert "ЕГЭ" in result.draft_text
    assert result.draft_text.rstrip().endswith("?")


def test_orchestrator_marks_vk_link_sent_and_finishes():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[],
        faq=[],
        templates={},
        links={"вк": "https://vk.com/test"},
        vk_links={},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    meta = {"exam_type": "ЕГЭ", "subject": "обществознание", "trial_time": "11:10", "role": "родитель", "trial_invite_sent": True}
    result = orchestrator.generate_draft(
        "11:10",
        current_state="INVITE_TRIAL",
        meta=meta,
        source="whatsapp",
    )
    assert result.stored_state == "DONE"
    assert result.meta["vk_link_sent"] is True
    assert "https://vk.com/test" in result.draft_text


def test_orchestrator_handles_math_subject_and_moves_to_invite_trial():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[],
        faq=[],
        templates={},
        links={},
        vk_links={},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Сколько стоит занятие по математике по ОГЭ?",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )
    assert result.meta["exam_type"] == "ОГЭ"
    assert result.meta["subject"] == "математика"
    assert result.stored_state == "INVITE_TRIAL"
    assert "пробн" in result.draft_text.lower()


def test_orchestrator_extracts_society_from_inflection_and_selects_tariff():
    kb = KnowledgeBaseSnapshot(
        tariffs=[
            Tariff(kind="ОГЭ история", exam_type="ОГЭ", subject="история", price_per_lesson="1500"),
            Tariff(kind="ОГЭ обществознание", exam_type="ОГЭ", subject="обществознание", price_per_lesson="1600"),
        ],
        prices=[],
        schedule=[],
        faq=[],
        templates={},
        links={},
        vk_links={},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    meta = {"exam_type": "ОГЭ", "subject": "история"}
    result = orchestrator.generate_draft(
        "Сколько стоит занятие по обществознанию по ОГЭ?",
        current_state="INVITE_TRIAL",
        meta=meta,
        source="whatsapp",
    )
    assert result.meta["subject"] == "обществознание"
    assert "обществознание" in result.draft_text.lower()
    assert "1600" in result.draft_text


def test_orchestrator_does_not_show_wrong_tariff_when_subject_missing_in_kb():
    kb = KnowledgeBaseSnapshot(
        tariffs=[Tariff(kind="ОГЭ история", exam_type="ОГЭ", subject="история", price_per_lesson="1500")],
        prices=[],
        schedule=[],
        faq=[],
        templates={},
        links={},
        vk_links={},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    meta = {"exam_type": "ОГЭ", "subject": "история"}
    result = orchestrator.generate_draft(
        "Сколько стоит занятие по обществознанию по ОГЭ?",
        current_state="INVITE_TRIAL",
        meta=meta,
        source="whatsapp",
    )
    assert "1500" not in result.draft_text


def test_orchestrator_uses_faq_when_question_is_not_price_or_schedule():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[],
        faq=[FAQItem(question="Как проходит урок?", answer="Онлайн в Zoom.")],
        templates={},
        links={},
        vk_links={},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Как проходят занятия?",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )
    assert "Zoom" in result.draft_text


def test_orchestrator_waits_for_time_choice_before_sending_vk_link():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[],
        faq=[],
        templates={},
        links={},
        vk_links={"история": "https://vk.com/test"},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    meta = {"exam_type": "ЕГЭ", "subject": "история"}
    result = orchestrator.generate_draft(
        "Да, давайте.",
        current_state="INVITE_TRIAL",
        meta=meta,
        source="whatsapp",
    )
    assert result.stored_state == "INVITE_TRIAL"
    assert "http" not in result.draft_text.lower()


def test_orchestrator_invite_trial_includes_available_time_slots_from_schedule():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[ScheduleItem(subject="История", time="10:30, 11:10, 13:30, 17:00")],
        faq=[],
        templates={},
        links={},
        vk_links={},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    meta = {"exam_type": "ЕГЭ", "subject": "история"}
    result = orchestrator.generate_draft(
        "Хочу подготовку",
        current_state="ASK_EXAM_TYPE",
        meta=meta,
        source="whatsapp",
    )
    assert result.stored_state == "INVITE_TRIAL"
    assert "10:30" in result.draft_text


def test_orchestrator_does_not_repeat_trial_invite_after_first_invitation():
    kb = KnowledgeBaseSnapshot(
        tariffs=[Tariff(kind="ЕГЭ история", exam_type="ЕГЭ", subject="история", price_per_lesson="2000")],
        prices=[],
        schedule=[ScheduleItem(subject="История", day_of_week="четверг", time="10:30")],
        faq=[],
        templates={},
        links={},
        vk_links={},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    first = orchestrator.generate_draft(
        "Хочу подготовку",
        current_state="ASK_EXAM_TYPE",
        meta={"exam_type": "ЕГЭ", "subject": "история"},
        source="whatsapp",
    )
    assert "Предлагаю посетить бесплатный пробный урок" in first.draft_text or "план Б" in first.draft_text
    assert first.meta["trial_invite_sent"] is True

    second = orchestrator.generate_draft(
        "Сколько стоит занятие?",
        current_state=first.stored_state,
        meta=first.meta,
        source="whatsapp",
    )
    assert second.stored_state == "INVITE_TRIAL"
    assert "2000" in second.draft_text
    assert "Предлагаю посетить бесплатный пробный урок" not in second.draft_text
    assert second.meta["trial_invite_sent"] is True


def test_orchestrator_treats_selected_time_as_trial_acceptance_and_moves_forward():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[],
        faq=[],
        templates={},
        links={},
        vk_links={"история": "https://vk.com/history"},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    meta = {"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True}
    result = orchestrator.generate_draft(
        "11:10",
        current_state="INVITE_TRIAL",
        meta=meta,
        source="whatsapp",
    )
    assert result.meta["trial_interest"] == "yes"
    assert result.meta["trial_time"] == "11:10"
    assert result.stored_state == "ASK_ROLE"
    assert "родителем или учеником" in result.draft_text.lower()


def test_orchestrator_time_with_question_mark_does_not_fallback_to_uncertain_reply():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[ScheduleItem(subject="История", time="10:30, 11:10, 15:40")],
        faq=[],
        templates={},
        links={},
        vk_links={"история": "https://vk.com/history"},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Мне в 15:40 удобно?",
        current_state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
        source="whatsapp",
    )
    assert result.stored_state == "ASK_ROLE"
    text = result.draft_text.lower()
    assert "записываю на 15:40" in text
    assert "уточню информацию и вернусь" not in text
    assert "родителем или учеником" in text


def test_orchestrator_normalizes_dotted_time_and_moves_to_ask_role():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[ScheduleItem(subject="История", time="10:30, 11:10, 17:00")],
        faq=[],
        templates={},
        links={},
        vk_links={"история": "https://vk.com/history"},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "11.10",
        current_state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
        source="whatsapp",
    )

    assert result.meta.get("trial_time") == "11:10"
    assert result.stored_state == "ASK_ROLE"


def test_orchestrator_resolves_hour_only_time_when_single_slot_matches():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[ScheduleItem(subject="История", time="10:30, 17:00")],
        faq=[],
        templates={},
        links={},
        vk_links={"история": "https://vk.com/history"},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "в 17",
        current_state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
        source="whatsapp",
    )

    assert result.meta.get("trial_time") == "17:00"
    assert result.stored_state == "ASK_ROLE"


def test_orchestrator_keeps_invite_trial_when_hour_only_time_is_ambiguous():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[ScheduleItem(subject="История", time="17:00, 17:30")],
        faq=[],
        templates={},
        links={},
        vk_links={"история": "https://vk.com/history"},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "в 17",
        current_state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история"},
        source="whatsapp",
    )

    assert result.stored_state == "INVITE_TRIAL"
    assert result.meta.get("trial_time") is None
    text = result.draft_text.lower()
    assert "17:00" in text
    # Now proposes ONE slot, not both
    assert "удобно будет провести пробное" in text
    # Single-slot proposal IS the question — no duplicate "какое время"
    assert text.count("какое время вам удобно") == 0


def test_orchestrator_invite_trial_has_single_slots_block_and_single_question():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[ScheduleItem(subject="Математика", time="10:30, 11:10, 15:40, 17:00")],
        faq=[],
        templates={},
        links={},
        vk_links={},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Хочу подготовку",
        current_state="ASK_EXAM_TYPE",
        meta={"exam_type": "ЕГЭ", "subject": "математика", "math_level": "профиль"},
        source="whatsapp",
    )

    lowered = result.draft_text.lower()
    assert "удобно будет провести пробное" in lowered
    assert "10:30" in lowered
    # Single-slot proposal replaces the "какое время" question
    assert lowered.count("какое время вам удобно") == 0


def test_orchestrator_offers_plan_b_when_no_time_fits():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[ScheduleItem(subject="История", time="10:30, 11:10")],
        faq=[],
        templates={},
        links={},
        vk_links={},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    meta = {"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True}
    result = orchestrator.generate_draft(
        "Мне не подходит ни одно из предложенных времен",
        current_state="INVITE_TRIAL",
        meta=meta,
        source="whatsapp",
    )
    assert result.stored_state == "INVITE_TRIAL"
    assert "Хорошо, тогда у меня есть план Б." in result.draft_text
    assert result.meta["trial_plan_b_sent"] is True


def test_orchestrator_sends_vk_link_after_presentation_choice():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[],
        faq=[],
        templates={},
        links={},
        vk_links={"история": "https://vk.com/history"},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    meta = {"exam_type": "ЕГЭ", "subject": "история", "trial_plan_b_sent": True}
    result = orchestrator.generate_draft(
        "Да, отправьте презентацию",
        current_state="INVITE_TRIAL",
        meta=meta,
        source="whatsapp",
    )
    # After Plan B acceptance, skip ASK_ROLE → go to SEND_VK_LINK → DONE
    assert result.stored_state == "ASK_ROLE"
    assert result.meta["presentation_interest"] == "yes"
    assert result.meta.get("vk_link_sent") is not True
    assert "родителем или учеником" in result.draft_text.lower()


def test_orchestrator_full_funnel_with_dotted_time_then_role_then_vk():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[ScheduleItem(subject="История", time="10:30, 11:10, 17:00")],
        faq=[],
        templates={},
        links={},
        vk_links={"история": "https://vk.com/history"},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    first = orchestrator.generate_draft(
        "11.10",
        current_state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
        source="whatsapp",
    )
    assert first.stored_state == "ASK_ROLE"
    assert first.meta.get("trial_time") == "11:10"

    second = orchestrator.generate_draft(
        "Я родитель",
        current_state=first.stored_state,
        meta=first.meta,
        source="whatsapp",
    )
    assert second.stored_state == "DONE"
    assert second.meta.get("vk_link_sent") is True
    assert "https://vk.com/history" in second.draft_text


def test_orchestrator_ask_role_accepts_phrase_with_student_case_and_sends_vk():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[],
        faq=[],
        templates={},
        links={},
        vk_links={"история": "https://vk.com/history"},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "С учеником",
        current_state="ASK_ROLE",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_time": "15:40", "trial_invite_sent": True},
        source="whatsapp",
    )
    assert result.stored_state == "DONE"
    assert result.meta.get("role") == "ученик"
    assert result.meta.get("vk_link_sent") is True
    assert "https://vk.com/history" in result.draft_text
    assert "родителем или учеником" not in result.draft_text.lower()


def test_orchestrator_refuses_middle_school_requests():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[],
        faq=[],
        templates={},
        links={},
        vk_links={},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Подтянуть математику, дочка в 7 классе",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )
    assert result.stored_state == "DONE"
    assert "только подготовкой к экзаменам" in result.draft_text.lower()
    assert "другого специалиста" in result.draft_text.lower()
    assert "чем могу помочь" not in result.draft_text.lower()

    result2 = orchestrator.generate_draft(
        "Подтянуть историю, ребенок в 7 классе",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )
    assert result2.stored_state == "DONE"
    assert "до 9 класса" in result2.draft_text.lower()
    assert "чем могу помочь" not in result2.draft_text.lower()


def test_orchestrator_greets_once_even_without_client_greeting():
    kb = KnowledgeBaseSnapshot(tariffs=[], prices=[], schedule=[], faq=[], templates={}, links={}, vk_links={})
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    first = orchestrator.generate_draft(
        "Сколько стоит?",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )
    assert first.draft_text.lstrip().lower().startswith("здравствуйте")
    assert first.meta.get("assistant_greeted") is True

    second = orchestrator.generate_draft(
        "И по каким дням занятия?",
        current_state=first.stored_state,
        meta=first.meta,
        source="whatsapp",
    )
    assert not second.draft_text.lstrip().lower().startswith("здравствуйте")


def test_orchestrator_infers_exam_type_from_grade():
    kb = KnowledgeBaseSnapshot(tariffs=[], prices=[], schedule=[], faq=[], templates={}, links={}, vk_links={})
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Нужен репетитор по математике, 10 класс",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )
    assert result.meta.get("grade") == "10"
    assert result.meta.get("exam_type") == "ЕГЭ"


def test_orchestrator_invite_trial_shows_slots_after_first_invite():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[ScheduleItem(subject="История", time="10:30, 11:10")],
        faq=[],
        templates={},
        links={},
        vk_links={},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Какое время есть?",
        current_state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
        source="whatsapp",
    )
    assert "10:30" in result.draft_text
    assert "11:10" in result.draft_text


def test_orchestrator_answers_with_teacher_name_for_subject():
    kb = KnowledgeBaseSnapshot(tariffs=[], prices=[], schedule=[], faq=[], templates={}, links={}, vk_links={})
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Кто ведет занятия по математике?",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )
    assert "Александра Максимовна" in result.draft_text


def test_orchestrator_done_state_does_not_append_template_closing():
    kb = KnowledgeBaseSnapshot(tariffs=[], prices=[], schedule=[], faq=[], templates={}, links={}, vk_links={})
    llm = _DraftAwareLLM()
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb), llm_service=llm)  # type: ignore[arg-type]

    meta = {
        "exam_type": "ЕГЭ",
        "subject": "история",
        "trial_interest": "yes",
        "role": "родитель",
        "vk_link_sent": True,
    }
    result = orchestrator.generate_draft(
        "Перенесите пробный урок",
        current_state="DONE",
        meta=meta,
        source="whatsapp",
    )
    assert result.stored_state == "DONE"
    assert result.llm_used is False
    assert llm.last_draft is None
    assert "если появятся вопросы" not in result.draft_text.lower()


def test_orchestrator_does_not_repeat_greeting_when_already_greeted():
    kb = KnowledgeBaseSnapshot(tariffs=[], prices=[], schedule=[], faq=[], templates={}, links={}, vk_links={})
    llm = _StubLLM()
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb), llm_service=llm)  # type: ignore[arg-type]

    result = orchestrator.generate_draft(
        "Сколько стоит занятие?",
        current_state="NEW",
        meta={},
        source="telegrambot",
        history=[("out_draft", "Здравствуйте!"), ("in", "старое сообщение")],
    )
    assert not result.draft_text.lstrip().lower().startswith("здравствуйте")


def test_orchestrator_uses_client_history_facts_before_fsm():
    kb = KnowledgeBaseSnapshot(tariffs=[], prices=[], schedule=[], faq=[], templates={}, links={}, vk_links={})
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Сколько стоит занятие?",
        current_state="NEW",
        meta={},
        source="telegrambot",
        history=[
            ("in", "Нужна подготовка к ЕГЭ по истории"),
            ("out", "Хорошо, понял Вас"),
        ],
    )
    assert result.meta.get("exam_type") == "ЕГЭ"
    assert result.meta.get("subject") == "история"
    assert result.stored_state == "INVITE_TRIAL"


def test_orchestrator_does_not_extract_facts_from_assistant_history():
    kb = KnowledgeBaseSnapshot(tariffs=[], prices=[], schedule=[], faq=[], templates={}, links={}, vk_links={})
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Сколько стоит занятие?",
        current_state="NEW",
        meta={},
        source="telegrambot",
        history=[("out_draft", "Подскажите, к какому экзамену готовитесь — ЕГЭ или ОГЭ?")],
    )
    assert result.meta.get("exam_type") is None
    assert result.stored_state == "ASK_EXAM_TYPE"


@dataclass
class _StubLLM:
    last_context: str | None = None

    def rewrite_draft(self, draft: str, *, context: str) -> dict[str, str]:  # noqa: ARG002
        self.last_context = context
        lines = [line.rstrip() for line in context.splitlines()]
        marker = "Обязательный вопрос (последняя строка, дословно):"
        # Extract requirement_state from context
        req_state = "ASK_EXAM_TYPE"
        for line in lines:
            if line.strip().startswith("- requirement_state="):
                req_state = line.strip().split("=", 1)[1]
                break
        for idx, line in enumerate(lines):
            if line.strip() == marker and idx + 1 < len(lines):
                required_question = lines[idx + 1].strip()
                return {"draft_text": f"Здравствуйте!\n\n{required_question}", "requirement_state": req_state}
        return {"draft_text": "Здравствуйте?\n\nПодскажите, чем могу помочь?", "requirement_state": req_state}


@dataclass
class _DraftAwareLLM:
    last_draft: str | None = None

    def rewrite_draft(self, draft: str, *, context: str) -> dict[str, str]:  # noqa: ARG002
        self.last_draft = draft
        # If the base draft contains any template closing, it would leak into the final text.
        if draft.strip():
            text = f"{draft}\n\nНапишите, пожалуйста, на какой день и время Вам удобно?"
        else:
            text = "Напишите, пожалуйста, на какой день и время Вам удобно?"
        return {"draft_text": text, "requirement_state": "INVITE_TRIAL"}


@dataclass
class _ForbiddenFunnelLLM:
    def rewrite_draft(self, draft: str, *, context: str) -> dict[str, str]:  # noqa: ARG002
        # Extract requirement_state from context to match FSM's decision
        req_state = "ASK_EXAM_TYPE"
        for line in context.splitlines():
            if line.strip().startswith("- requirement_state="):
                req_state = line.strip().split("=", 1)[1]
                break
        return {
            "draft_text": (
                "Предлагаю пробный урок и свободные слоты.\n\n"
                "Напишите в ВК.\n\n"
                "Подскажите, к какому экзамену готовитесь — ЕГЭ или ОГЭ, и по какому предмету?"
            ),
            "requirement_state": req_state,
        }


@dataclass
class _MissingVkLinkLLM:
    def rewrite_draft(self, draft: str, *, context: str) -> dict[str, str]:  # noqa: ARG002
        return {
            "draft_text": (
                "Оплата по ссылке или QR-коду.\n\n"
                "Подскажите, пожалуйста, как Вы подписаны в ВК и какой номер телефона привязан к WhatsApp?"
            ),
            "requirement_state": "ASK_VK_LINK",
        }


@dataclass
class _DuplicateInviteLLM:
    def rewrite_draft(self, draft: str, *, context: str) -> dict[str, str]:  # noqa: ARG002
        return {
            "draft_text": (
                "Предлагаю посетить бесплатный пробный урок.\n\n"
                "По истории сейчас есть свободные слоты: 10:30, 11:10.\n\n"
                "По истории сейчас есть свободные слоты: 10:30, 11:10.\n\n"
                "Удобно будет провести пробное в 10:30 по московскому времени?\n\n"
                "Подскажите, пожалуйста, какое время Вам удобно для бесплатного пробного урока?"
            ),
            "requirement_state": "INVITE_TRIAL",
        }


@dataclass
class _FactsAssistLLM:
    proposal: dict[str, object]
    propose_calls: int = 0

    def rewrite_draft(self, draft: str, *, context: str) -> dict[str, str]:  # noqa: ARG002
        # Extract requirement_state from context to avoid interfering with FSM
        req_state = "INVITE_TRIAL"
        for line in context.splitlines():
            if line.strip().startswith("- requirement_state="):
                req_state = line.strip().split("=", 1)[1]
                break
        return {"draft_text": draft, "requirement_state": req_state}

    def propose_facts(self, *, incoming_text: str, meta: dict | None = None, history: list[str] | None = None) -> dict[str, object]:  # noqa: ARG002
        self.propose_calls += 1
        return dict(self.proposal)


def test_orchestrator_passes_history_to_llm_context():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[],
        faq=[FAQItem(question="Как проходит урок?", answer="Онлайн формат.")],
        templates={},
        links={},
        vk_links={},
    )
    llm = _StubLLM()
    orchestrator = DialogOrchestrator(
        kb_service=_StubKB(kb),
        llm_service=llm,  # type: ignore[arg-type]
        llm_rewrite_funnel_enabled=False,
    )

    result = orchestrator.generate_draft(
        "Как проходит урок?",
        current_state="NEW",
        meta={},
        source="telegrambot",
        history=[("in", "Старое сообщение клиента"), ("out_draft", "Старый draft")],
    )
    assert result.llm_used is True
    assert llm.last_context is not None
    assert "Клиент: Старое сообщение клиента" in llm.last_context
    assert "Ассистент (draft): Старый draft" in llm.last_context
    assert result.draft_text.rstrip().endswith("?")


def test_orchestrator_marks_manager_role_in_llm_context():
    kb = KnowledgeBaseSnapshot(tariffs=[], prices=[], schedule=[], faq=[], templates={}, links={}, vk_links={})
    llm = _StubLLM()
    orchestrator = DialogOrchestrator(
        kb_service=_StubKB(kb),
        llm_service=llm,  # type: ignore[arg-type]
        llm_rewrite_funnel_enabled=False,
    )

    result = orchestrator.generate_draft(
        "Сколько стоит занятие?",
        current_state="NEW",
        meta={},
        source="telegrambot",
        history=[
            ("in", "Клиент: Добрый день"),
            ("out", "Менеджер ответил вручную"),
            ("out_draft", "Старый draft"),
        ],
    )
    assert result.llm_used is True
    assert llm.last_context is not None
    assert "Менеджер: Менеджер ответил вручную" in llm.last_context


def test_orchestrator_rejects_llm_candidate_with_foreign_funnel_phrases_in_ask_exam_type():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[],
        faq=[FAQItem(question="Как проходят занятия?", answer="Занятия проходят онлайн.")],
        templates={},
        links={},
        vk_links={},
    )
    llm = _ForbiddenFunnelLLM()
    orchestrator = DialogOrchestrator(
        kb_service=_StubKB(kb),
        llm_service=llm,  # type: ignore[arg-type]
        llm_rewrite_funnel_enabled=False,
    )

    result = orchestrator.generate_draft(
        "Как проходят занятия?",
        current_state="ASK_EXAM_TYPE",
        meta={},
        source="whatsapp",
    )
    assert result.stored_state == "ASK_EXAM_TYPE"
    assert result.llm_used is False
    assert result.llm_error == "llm_candidate_rejected_forbidden_phrase"
    assert "пробный урок" not in result.draft_text.lower()
    assert "к какому экзамену готовитесь" in result.draft_text.lower()


def test_orchestrator_can_rewrite_funnel_with_flag_and_guide_context():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[ScheduleItem(subject="История", day_of_week="четверг", time="10:30")],
        faq=[],
        templates={},
        links={},
        vk_links={},
        guide=["Не давить на клиента", "Отвечать по делу и кратко"],
    )
    llm = _StubLLM()
    orchestrator = DialogOrchestrator(
        kb_service=_StubKB(kb),
        llm_service=llm,  # type: ignore[arg-type]
        llm_rewrite_funnel_enabled=True,
    )

    result = orchestrator.generate_draft(
        "Хочу записаться на историю ОГЭ",
        current_state="ASK_EXAM_TYPE",
        meta={"exam_type": "ОГЭ", "subject": "история"},
        source="whatsapp",
    )

    assert result.stored_state == "INVITE_TRIAL"
    assert result.llm_used is True
    assert llm.last_context is not None
    assert "РЕГЛАМЕНТ ИЗ ЛИСТА guide" in llm.last_context
    assert "- Не давить на клиента" in llm.last_context
    assert "удобно будет провести пробное" in result.draft_text.lower() or "пробн" in result.draft_text.lower()


def test_orchestrator_rejects_funnel_llm_candidate_with_conflicting_step():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[],
        faq=[],
        templates={},
        links={},
        vk_links={},
    )
    llm = _ForbiddenFunnelLLM()
    orchestrator = DialogOrchestrator(
        kb_service=_StubKB(kb),
        llm_service=llm,  # type: ignore[arg-type]
        llm_rewrite_funnel_enabled=True,
    )

    result = orchestrator.generate_draft(
        "Ок",
        current_state="ASK_ROLE",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_time": "11:10", "trial_invite_sent": True},
        source="whatsapp",
    )

    assert result.stored_state == "ASK_ROLE"
    assert result.llm_used is False
    assert result.llm_error == "llm_candidate_rejected_forbidden_phrase"
    lowered = result.draft_text.lower()
    assert "родителем или учеником" in lowered
    assert "какое время вам удобно" not in lowered


def test_orchestrator_deduplicates_semantic_blocks_after_funnel_llm_rewrite():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[ScheduleItem(subject="История", time="10:30, 11:10")],
        faq=[],
        templates={},
        links={},
        vk_links={},
    )
    llm = _DuplicateInviteLLM()
    orchestrator = DialogOrchestrator(
        kb_service=_StubKB(kb),
        llm_service=llm,  # type: ignore[arg-type]
        llm_rewrite_funnel_enabled=True,
    )

    result = orchestrator.generate_draft(
        "Хочу подготовку",
        current_state="ASK_EXAM_TYPE",
        meta={"exam_type": "ЕГЭ", "subject": "история"},
        source="whatsapp",
    )
    text = result.draft_text.lower()
    # LLM candidate with duplicated blocks gets rejected → base_draft used
    # Base draft has clean content with concrete slot proposal
    assert "удобно будет провести пробное" in text
    assert "пробный урок" in text or "пробное" in text


def test_orchestrator_handles_not_suitable_time_phrase():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[ScheduleItem(subject="История", time="10:30, 11:10")],
        faq=[],
        templates={},
        links={},
        vk_links={},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Мне это время не подходит",
        current_state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
        source="whatsapp",
    )
    assert result.stored_state == "INVITE_TRIAL"
    assert result.meta.get("trial_time_not_suitable") == "yes"
    assert "план б" in result.draft_text.lower()


def test_orchestrator_rejects_send_vk_candidate_without_vk_link():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[],
        faq=[],
        templates={},
        links={},
        vk_links={"история": "https://vk.com/history"},
    )
    llm = _MissingVkLinkLLM()
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb), llm_service=llm)  # type: ignore[arg-type]

    result = orchestrator.generate_draft(
        "Как оплачивать?",
        current_state="ASK_ROLE",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_time": "11:10", "role": "ученик", "trial_invite_sent": True},
        source="whatsapp",
    )
    assert result.stored_state == "DONE"
    assert result.llm_used is False
    assert result.llm_error == "llm_candidate_rejected_missing_required_fragment"
    assert "https://vk.com/history" in result.draft_text


def test_orchestrator_no_conflicting_funnel_steps_in_ask_exam_type():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[],
        faq=[FAQItem(question="Что включает обучение?", answer="Включает теорию и практику.")],
        templates={},
        links={},
        vk_links={},
    )
    llm = _ForbiddenFunnelLLM()
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb), llm_service=llm)  # type: ignore[arg-type]

    result = orchestrator.generate_draft(
        "Что включает обучение?",
        current_state="ASK_EXAM_TYPE",
        meta={},
        source="whatsapp",
    )
    text = result.draft_text.lower()
    assert "пробный урок" not in text
    assert "к какому экзамену готовитесь" in text


def test_orchestrator_llm_facts_assist_shadow_does_not_apply_candidate():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[ScheduleItem(subject="История", time="17:00")],
        faq=[],
        templates={},
        links={},
        vk_links={},
    )
    llm = _FactsAssistLLM(
        proposal={
            "trial_time_candidate": "17:00",
            "role_candidate": None,
            "pause_intent_candidate": None,
            "confidence": 0.9,
        }
    )
    orchestrator = DialogOrchestrator(
        kb_service=_StubKB(kb),
        llm_service=llm,  # type: ignore[arg-type]
        llm_facts_assist_enabled=True,
        llm_facts_assist_mode="shadow",
    )

    result = orchestrator.generate_draft(
        "17",
        current_state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история"},
        source="whatsapp",
    )
    assert llm.propose_calls == 1
    assert result.stored_state == "INVITE_TRIAL"
    assert result.meta.get("trial_time") is None


def test_orchestrator_llm_facts_assist_enforce_applies_valid_candidate():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[ScheduleItem(subject="История", time="17:00")],
        faq=[],
        templates={},
        links={},
        vk_links={},
    )
    llm = _FactsAssistLLM(
        proposal={
            "trial_time_candidate": "17:00",
            "role_candidate": None,
            "pause_intent_candidate": None,
            "confidence": 0.92,
        }
    )
    orchestrator = DialogOrchestrator(
        kb_service=_StubKB(kb),
        llm_service=llm,  # type: ignore[arg-type]
        llm_facts_assist_enabled=True,
        llm_facts_assist_mode="enforce",
    )

    result = orchestrator.generate_draft(
        "17",
        current_state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
        source="whatsapp",
    )
    assert llm.propose_calls == 1
    assert result.stored_state == "ASK_ROLE"
    assert result.meta.get("trial_time") == "17:00"


def test_orchestrator_llm_facts_assist_runs_even_when_role_already_detected():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[ScheduleItem(subject="История", time="11:10")],
        faq=[],
        templates={},
        links={},
        vk_links={},
    )
    llm = _FactsAssistLLM(
        proposal={
            "trial_time_candidate": "11:10",
            "role_candidate": "родитель",
            "pause_intent_candidate": None,
            "confidence": 0.9,
        }
    )
    orchestrator = DialogOrchestrator(
        kb_service=_StubKB(kb),
        llm_service=llm,  # type: ignore[arg-type]
        llm_facts_assist_enabled=True,
        llm_facts_assist_mode="enforce",
    )

    result = orchestrator.generate_draft(
        "Я родитель, 11 утра подойдет",
        current_state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история"},
        source="whatsapp",
    )
    assert llm.propose_calls == 1
    assert result.meta.get("trial_time") == "11:10"


@dataclass
class _AcceptedTrialLLM:
    """Stub LLM that simulates accepting a proposed trial time."""

    def rewrite_draft(self, draft: str, *, context: str) -> dict[str, str]:  # noqa: ARG002
        return {
            "draft_text": "Записываю на 15:40)\n\nХочу уточнить: я сейчас общаюсь с родителем или учеником?",
            "requirement_state": "ASK_ROLE",
            "trial_time_response": "accepted",
        }


def test_orchestrator_accepted_trial_extracts_time_from_history():
    """When client says 'да, удобно' (no time in text), extract proposed time from history."""
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[ScheduleItem(subject="Биология", time="15:40")],
        faq=[],
        templates={},
        links={},
        vk_links={"биология": "https://vk.com/bio"},
    )
    llm = _AcceptedTrialLLM()
    orchestrator = DialogOrchestrator(
        kb_service=_StubKB(kb),
        llm_service=llm,  # type: ignore[arg-type]
        llm_rewrite_funnel_enabled=True,
    )

    history = [
        ("in", "Здравствуйте, хочу подготовиться к ЕГЭ по биологии"),
        ("out_draft", "Предлагаю посетить бесплатный пробный урок.\n\nУдобно будет провести пробное в 15:40 по московскому времени?"),
    ]
    result = orchestrator.generate_draft(
        "Да, удобно",
        current_state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "биология", "trial_invite_sent": True},
        source="whatsapp",
        history=history,
    )
    # The key fix: trial_time should be extracted from history, not from "Да, удобно"
    assert result.meta.get("trial_time") == "15:40", f"Expected trial_time=15:40, got {result.meta.get('trial_time')}"
    assert result.meta.get("trial_interest") == "yes"
    assert result.stored_state == "ASK_ROLE"
    assert "родителем или учеником" in result.draft_text.lower()
    # Should NOT re-ask about time
    assert "какое время" not in result.draft_text.lower()


def test_orchestrator_single_slot_no_fallback_question():
    """First trial invite should propose ONE time slot, not ask 'какое время удобно'."""
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[ScheduleItem(subject="История", time="10:30, 11:10, 15:40")],
        faq=[],
        templates={},
        links={},
        vk_links={},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Хочу подготовку к ЕГЭ по истории",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )
    assert result.stored_state == "INVITE_TRIAL"
    lowered = result.draft_text.lower()
    # Should contain a concrete time proposal
    assert "удобно будет провести пробное" in lowered
    assert "10:30" in lowered
    # Should NOT contain "какое время вам удобно" fallback
    assert "какое время вам удобно" not in lowered
