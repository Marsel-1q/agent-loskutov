from __future__ import annotations

import random
from dataclasses import dataclass

from assistant_loskutov.dialog.orchestrator import DialogOrchestrator
from assistant_loskutov.kb.models import FAQItem, KnowledgeBaseSnapshot, PriceRow, ScheduleItem


@dataclass
class _StubKB:
    snapshot: KnowledgeBaseSnapshot

    def get_snapshot(self) -> KnowledgeBaseSnapshot:
        return self.snapshot


def test_stress_intent_routing_avoids_offtopic_blocks():
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[PriceRow(raw_subject="ОГЭ история", price_text="Один урок 1500 р.", exam_type="ОГЭ")],
        schedule=[ScheduleItem(subject="История", time="10:30, 11:10")],
        faq=[
            FAQItem(question="Через какую платформу вы работаете?", answer="Работаю через МТС Линк."),
            FAQItem(question="Как оплачивать?", answer="Оплата по ссылке или QR-коду."),
        ],
        templates={},
        links={},
        vk_links={},
    )
    orchestrator = DialogOrchestrator(kb_service=_StubKB(kb))

    random.seed(42)
    cases: list[tuple[str, set[str]]] = [
        ("Сколько стоит занятие?", {"price"}),
        ("Какое расписание?", {"schedule"}),
        ("Как оплачивать?", {"payment"}),
        ("Это онлайн занятия?", {"online"}),
        ("Как записаться?", set()),
        ("Здравствуйте", set()),
    ]

    for _ in range(400):
        message, tags = random.choice(cases)
        result = orchestrator.generate_draft(
            message,
            current_state="NEW",
            meta={},
            source="whatsapp",
        )
        text = result.draft_text.lower()

        if "price" not in tags and "payment" not in tags:
            assert "1500" not in text
            assert "стоимость:" not in text

        if "schedule" not in tags:
            assert "расписание:" not in text
