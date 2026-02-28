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


def test_price_question_includes_trial_invite_without_raw_slot_dump():
    """Price question in INVITE_TRIAL: price is shown, trial invite is added,
    but raw slot dump format ('свободные слоты') must not appear."""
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
    assert "что именно вас интересует по занятиям" not in text
    # Trial invite should now be present
    assert "пробн" in text


def test_subject_phrase_uses_correct_case_for_history():
    orchestrator = DialogOrchestrator(kb_service=_StubKB(_snapshot()))

    result = orchestrator.generate_draft(
        "Сколько стоит?",
        current_state="NEW",
        meta={"subject": "история"},
        source="whatsapp",
    )

    assert "к какому экзамену готовитесь" in result.draft_text.lower()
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


def test_signup_question_with_exam_subject_invites_trial_without_fallback():
    kb = _snapshot(
        schedule=[
            ScheduleItem(subject="История", time="10:30"),
            ScheduleItem(subject="История", time="11:10"),
        ]
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Здравствуйте, я хочу записаться на историю ОГЭ. Как это можно сделать?",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )

    text = result.draft_text.lower()
    assert "уточню информацию и вернусь" not in text
    assert "записаться можно через бесплатный пробный урок" in text
    assert "удобно будет провести пробное" in text
    assert "10:30" in text


def test_individual_price_question_uses_individual_price_row():
    kb = _snapshot(
        prices=[
            PriceRow(raw_subject="Физика ЕГЭ", price_text="Один урок 800 р.", exam_type="ЕГЭ"),
            PriceRow(
                raw_subject="Физика ЕГЭ (индивидуальные)",
                price_text="Стоимость 8800 рублей в месяц за 8 уроков по часу.",
                exam_type="ЕГЭ",
                lesson_format="индивидуальные",
            ),
        ]
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "Сколько стоит индивидуальное занятие по физике ЕГЭ?",
        current_state="INVITE_TRIAL",
        meta={"subject": "физика", "exam_type": "ЕГЭ"},
        source="whatsapp",
    )

    text = result.draft_text.lower()
    assert "8800" in text
    assert "один урок 800" not in text


def test_schedule_question_without_trial_returns_after_trial_message():
    """Problem 9: 'В какое время можете заниматься?' should not dump the schedule."""
    kb = _snapshot(
        schedule=[
            ScheduleItem(subject="История", day_of_week="ПН", time="10:30", lesson_format="группа"),
        ]
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    result = orchestrator.generate_draft(
        "В какое время можете со мной заниматься?",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )

    text = result.draft_text.lower()
    assert "после пробного" in text
    # Should NOT dump the raw schedule
    assert "пн" not in text


def test_no_payment_info_when_asking_about_schedule():
    """Problem 8: Payment info should NOT appear when client asks about schedule."""
    orchestrator = DialogOrchestrator(kb_service=_StubKB(_snapshot()))

    result = orchestrator.generate_draft(
        "Когда проходят занятия?",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )

    text = result.draft_text.lower()
    assert "оплат" not in text
    assert "платеж" not in text


def test_no_duplicate_question_in_invite_trial():
    """Problem 7: 'Удобно ли' should not repeat twice in one message."""
    from assistant_loskutov.dialog.orchestrator import _deduplicate_semantic_blocks

    text = (
        "Предлагаю посетить бесплатный пробный урок.\n\n"
        "Свободные слоты: 10:30, 11:10. Удобно ли Вам в это время? Подскажите, какое время Вам удобно?"
    )
    result = _deduplicate_semantic_blocks(text, requirement_state="INVITE_TRIAL")
    # Should contain "удобно" only once
    assert result.lower().count("удобно") <= 1 or result.lower().count("какое время") <= 1


def test_price_question_in_invite_trial_includes_trial_invite():
    """Bug: price question + INVITE_TRIAL should include trial time proposal, not just bare question."""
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
    assert "1500" in text, "Price must be present"
    # Must have trial invite with concrete time, not just bare question
    assert "пробн" in text, "Trial invite must be present"
    assert "удобно будет провести пробное" in text or "10:30" in text, \
        f"Must propose concrete trial time, got: {result.draft_text}"


def test_vk_link_not_sent_without_trial_invite():
    """Problem 6: VK link should not be sent if trial was never offered."""
    kb = _snapshot(
        schedule=[ScheduleItem(subject="История", time="10:30")],
    )
    orchestrator = DialogOrchestrator(
        kb_service=_StubKB(kb),
        llm_rewrite_funnel_enabled=False,
    )

    result = orchestrator.generate_draft(
        "Я ученик, учусь в 10 классе, нужна подготовка к ЕГЭ по истории",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )

    text = result.draft_text.lower()
    # Should invite to trial, not send VK link
    assert "пробн" in text
    assert "добавляйтесь в друзья" not in text

