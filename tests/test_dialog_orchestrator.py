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

    meta = {"exam_type": "ЕГЭ", "subject": "обществознание", "trial_time": "11:10"}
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
    assert result.draft_text.rstrip().endswith("?")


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
        schedule=[],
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
    assert "Предлагаю посетить бесплатный пробный урок" in first.draft_text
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

    meta = {"exam_type": "ЕГЭ", "subject": "история"}
    result = orchestrator.generate_draft(
        "11:10",
        current_state="INVITE_TRIAL",
        meta=meta,
        source="whatsapp",
    )
    assert result.meta["trial_interest"] == "yes"
    assert result.meta["trial_time"] == "11:10"
    assert result.stored_state == "DONE"
    assert result.meta["vk_link_sent"] is True
    assert "https://vk.com/history" in result.draft_text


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
    assert result.stored_state == "DONE"
    assert result.meta["presentation_interest"] == "yes"
    assert result.meta["vk_link_sent"] is True
    assert "https://vk.com/history" in result.draft_text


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
    assert result.llm_used is True
    assert llm.last_draft == ""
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

    def rewrite_draft(self, draft: str, *, context: str) -> str:  # noqa: ARG002
        self.last_context = context
        lines = [line.rstrip() for line in context.splitlines()]
        marker = "Обязательный вопрос (последняя строка, дословно):"
        for idx, line in enumerate(lines):
            if line.strip() == marker and idx + 1 < len(lines):
                required_question = lines[idx + 1].strip()
                return f"Здравствуйте!\n\n{required_question}"
        return "Здравствуйте?\n\nПодскажите, чем могу помочь?"


@dataclass
class _DraftAwareLLM:
    last_draft: str | None = None

    def rewrite_draft(self, draft: str, *, context: str) -> str:  # noqa: ARG002
        self.last_draft = draft
        # If the base draft contains any template closing, it would leak into the final text.
        if draft.strip():
            return f"{draft}\n\nНапишите, пожалуйста, на какой день и время Вам удобно?"
        return "Напишите, пожалуйста, на какой день и время Вам удобно?"


def test_orchestrator_passes_history_to_llm_context():
    kb = KnowledgeBaseSnapshot(tariffs=[], prices=[], schedule=[], faq=[], templates={}, links={}, vk_links={})
    llm = _StubLLM()
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb), llm_service=llm)  # type: ignore[arg-type]

    result = orchestrator.generate_draft(
        "Привет, как дела?",
        current_state="NEW",
        meta={},
        source="telegrambot",
        history=[("in", "Старое сообщение клиента"), ("out_draft", "Старый draft")],
    )
    assert result.llm_used is True
    assert llm.last_context is not None
    assert "Старое сообщение клиента" in llm.last_context
    assert "Старый draft" in llm.last_context
    assert result.draft_text.rstrip().endswith("?")


def test_orchestrator_marks_manager_role_in_llm_context():
    kb = KnowledgeBaseSnapshot(tariffs=[], prices=[], schedule=[], faq=[], templates={}, links={}, vk_links={})
    llm = _StubLLM()
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb), llm_service=llm)  # type: ignore[arg-type]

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
