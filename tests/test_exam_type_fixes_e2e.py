"""
E2E test with real LLM to verify both bug fixes:
1. ОГЭ/ЕГЭ exam type confusion in slot selection
2. Natural Plan B text when no slots available

Run: .venv/bin/python -m pytest tests/test_exam_type_fixes_e2e.py -v -s
"""
from __future__ import annotations

import os
import pytest
from dotenv import load_dotenv

load_dotenv()

from assistant_loskutov.dialog.orchestrator import DialogOrchestrator
from assistant_loskutov.kb.models import KnowledgeBaseSnapshot, ScheduleItem, PriceRow
from assistant_loskutov.llm.openai_service import OpenAIConfig, OpenAIService


class _StubKB:
    def __init__(self, snap):
        self._snapshot = snap
    def get_snapshot(self):
        return self._snapshot


@pytest.fixture
def llm_service():
    return OpenAIService(
        OpenAIConfig(
            api_key=os.environ["OPENAI_API_KEY"],
            model=os.environ.get("OPENAI_MODEL", "gpt-4o"),
            base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            timeout_seconds=float(os.environ.get("OPENAI_TIMEOUT_SECONDS", "60")),
        )
    )


def test_oge_biology_gets_oge_slot_not_ege(llm_service):
    """Bug fix 1: ОГЭ биология should get ОГЭ slot (17:00), NOT ЕГЭ slot (15:30)."""
    snapshot = KnowledgeBaseSnapshot(
        tariffs=[], faq=[], templates={}, links={}, vk_links={},
        prices=[
            PriceRow(raw_subject="Биология ЕГЭ", price_text="700 р/урок", exam_type="ЕГЭ", subject="Биология ЕГЭ"),
            PriceRow(raw_subject="Биология ОГЭ", price_text="600 р/урок", exam_type="ОГЭ", subject="Биология ОГЭ"),
        ],
        schedule=[
            ScheduleItem(subject="Биология ЕГЭ", day_of_week="четверг", time="15:30"),
            ScheduleItem(subject="Биология ОГЭ", day_of_week="вторник", time="17:00"),
        ],
    )

    orch = DialogOrchestrator(
        kb_service=_StubKB(snapshot),
        llm_service=llm_service,
        llm_rewrite_funnel_enabled=True,
    )

    result = orch.generate_draft(
        "Здравствуйте, хочу подготовиться к ОГЭ по биологии",
        current_state="NEW",
        meta={},
        source="whatsapp",
        history=[],
    )

    print(f"\n📋 ОГЭ биология → должен предложить 17:00 (ОГЭ), НЕ 15:30 (ЕГЭ)")
    print(f"State: {result.stored_state}")
    print(f"Draft:\n{result.draft_text}\n")

    # Assertions
    assert "17:00" in result.draft_text, f"Should propose ОГЭ time (17:00), got: {result.draft_text}"
    assert "15:30" not in result.draft_text, f"Should NOT propose ЕГЭ time (15:30), got: {result.draft_text}"
    assert result.meta.get("exam_type") == "ОГЭ"
    assert result.meta.get("subject") == "биология"


def test_ege_biology_gets_ege_slot_not_oge(llm_service):
    """Bug fix 1: ЕГЭ биология should get ЕГЭ slot (15:30), NOT ОГЭ slot (17:00)."""
    snapshot = KnowledgeBaseSnapshot(
        tariffs=[], faq=[], templates={}, links={}, vk_links={},
        prices=[
            PriceRow(raw_subject="Биология ЕГЭ", price_text="700 р/урок", exam_type="ЕГЭ", subject="Биология ЕГЭ"),
            PriceRow(raw_subject="Биология ОГЭ", price_text="600 р/урок", exam_type="ОГЭ", subject="Биология ОГЭ"),
        ],
        schedule=[
            ScheduleItem(subject="Биология ЕГЭ", day_of_week="четверг", time="15:30"),
            ScheduleItem(subject="Биология ОГЭ", day_of_week="вторник", time="17:00"),
        ],
    )

    orch = DialogOrchestrator(
        kb_service=_StubKB(snapshot),
        llm_service=llm_service,
        llm_rewrite_funnel_enabled=True,
    )

    result = orch.generate_draft(
        "Здравствуйте, хочу подготовиться к ЕГЭ по биологии",
        current_state="NEW",
        meta={},
        source="whatsapp",
        history=[],
    )

    print(f"\n📋 ЕГЭ биология → должен предложить 15:30 (ЕГЭ), НЕ 17:00 (ОГЭ)")
    print(f"State: {result.stored_state}")
    print(f"Draft:\n{result.draft_text}\n")

    # Assertions
    assert "15:30" in result.draft_text, f"Should propose ЕГЭ time (15:30), got: {result.draft_text}"
    assert "17:00" not in result.draft_text, f"Should NOT propose ОГЭ time (17:00), got: {result.draft_text}"
    assert result.meta.get("exam_type") == "ЕГЭ"
    assert result.meta.get("subject") == "биология"


def test_no_slots_natural_plan_b_text(llm_service):
    """Bug fix 2: When no slots, should say 'Сейчас пробные занятия не провожу', not 'свободных мест нет'."""
    snapshot = KnowledgeBaseSnapshot(
        tariffs=[], faq=[], templates={}, links={}, vk_links={},
        prices=[
            PriceRow(raw_subject="Физика ЕГЭ", price_text="700 р/урок", exam_type="ЕГЭ", subject="Физика ЕГЭ"),
        ],
        schedule=[
            # Физика exists but has NO time slots
            ScheduleItem(subject="Физика"),
            # Other subjects have slots (should NOT be offered)
            ScheduleItem(subject="Биология ЕГЭ", time="15:30"),
        ],
    )

    orch = DialogOrchestrator(
        kb_service=_StubKB(snapshot),
        llm_service=llm_service,
        llm_rewrite_funnel_enabled=True,
    )

    result = orch.generate_draft(
        "Здравствуйте, хочу подготовиться к ЕГЭ по физике",
        current_state="NEW",
        meta={},
        source="whatsapp",
        history=[],
    )

    print(f"\n📋 Физика (нет слотов) → должен сказать 'Сейчас пробные занятия не провожу'")
    print(f"State: {result.stored_state}")
    print(f"Draft:\n{result.draft_text}\n")

    lowered = result.draft_text.lower()

    # Should use new natural text
    assert "сейчас пробные занятия не провожу" in lowered or "пробные занятия не провожу" in lowered, \
        f"Should say 'Сейчас пробные занятия не провожу', got: {result.draft_text}"

    # Should mention Plan B
    assert "план б" in lowered or "видео" in lowered or "презентац" in lowered, \
        f"Should mention Plan B, got: {result.draft_text}"

    # Should NOT borrow other subjects' times
    assert "15:30" not in result.draft_text, \
        f"Should NOT borrow biology time (15:30), got: {result.draft_text}"

    # Should set trial_plan_b_sent flag
    assert result.meta.get("trial_plan_b_sent") is True, \
        f"Should set trial_plan_b_sent=True, got: {result.meta.get('trial_plan_b_sent')}"


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
