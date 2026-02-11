from __future__ import annotations

from dataclasses import dataclass

from assistant_loskutov.dialog.orchestrator import DialogOrchestrator
from assistant_loskutov.kb.models import FAQItem, KnowledgeBaseSnapshot, PriceRow, ScheduleItem


@dataclass
class _StubKB:
    snapshot: KnowledgeBaseSnapshot

    def get_snapshot(self) -> KnowledgeBaseSnapshot:
        return self.snapshot


def _snapshot(
    *,
    prices: list[PriceRow] | None = None,
    schedule: list[ScheduleItem] | None = None,
    faq: list[FAQItem] | None = None,
) -> KnowledgeBaseSnapshot:
    return KnowledgeBaseSnapshot(
        tariffs=[],
        prices=prices or [],
        schedule=schedule or [],
        faq=faq or [],
        templates={},
        links={},
        vk_links={},
    )


def test_math_ege_requires_base_or_profile():
    orchestrator = DialogOrchestrator(kb_service=_StubKB(_snapshot()))

    result = orchestrator.generate_draft(
        "Нужна подготовка по математике к ЕГЭ",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )

    assert result.stored_state == "ASK_EXAM_TYPE"
    assert "база или профиль" in result.draft_text.lower()


def test_price_question_does_not_inject_trial_slots():
    kb = _snapshot(
        prices=[PriceRow(raw_subject="ОГЭ история", price_text="Один урок 1500 р.", exam_type="ОГЭ")],
        schedule=[ScheduleItem(subject="История", time="10:30, 11:10")],
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Сколько стоит занятие?",
        current_state="INVITE_TRIAL",
        meta={"exam_type": "ОГЭ", "subject": "история"},
        source="whatsapp",
    )

    text = result.draft_text.lower()
    assert "1500" in text
    assert "свободные слоты" not in text
    assert "10:30" not in text
    assert "что именно вас интересует по занятиям" not in text
    assert text.count("?") <= 1


def test_subject_phrase_uses_correct_case_for_history():
    orchestrator = DialogOrchestrator(kb_service=_StubKB(_snapshot()))

    result = orchestrator.generate_draft(
        "Сколько стоит?",
        current_state="NEW",
        meta={"subject": "история"},
        source="whatsapp",
    )

    assert "по истории уточню" in result.draft_text.lower()
    assert "по история" not in result.draft_text.lower()


def test_online_question_gets_direct_online_answer():
    kb = _snapshot(
        faq=[
            FAQItem(
                question="У вас онлайн-школа?",
                answer="Нет, у меня индивидуальный подход к каждому ученику. О форматах расскажу на пробном уроке)",
            ),
            FAQItem(
                question="Через какую платформу вы работаете?",
                answer="Работаю через российскую платформу МТС Линк.",
            ),
        ]
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Это онлайн занятия?",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )

    text = result.draft_text.lower()
    assert "онлайн" in text
    assert "индивидуальный подход" not in text
    assert "о форматах расскажу" not in text


def test_oge_request_does_not_pick_10th_grade_faq():
    kb = _snapshot(
        faq=[
            FAQItem(
                question="Как будет проходить подготовка у 10 классов?",
                answer="В 10 классе подготовка идет через вебинары и индивидуальные разборы.",
            )
        ]
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Как будет проходить подготовка к ОГЭ?",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )

    assert "10 класс" not in result.draft_text.lower()
    assert "10 классе" not in result.draft_text.lower()


def test_non_payment_question_does_not_add_payment_block():
    orchestrator = DialogOrchestrator(kb_service=_StubKB(_snapshot()))

    result = orchestrator.generate_draft(
        "Как записаться на занятия?",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )

    text = result.draft_text.lower()
    assert "оплат" not in text
    assert "платеж" not in text
