"""
Targeted test: verify no-slots subjects (Физика, История) get natural Plan B
and DON'T borrow schedule from other subjects.

Run: .venv/bin/python tests/test_no_slots_subjects.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

from assistant_loskutov.core.settings import get_settings
from assistant_loskutov.dialog.orchestrator import DialogOrchestrator
from assistant_loskutov.kb.service import KnowledgeBaseService
from assistant_loskutov.kb.models import KnowledgeBaseSnapshot, ScheduleItem, PriceRow
from assistant_loskutov.llm.openai_service import OpenAIConfig, OpenAIService

PASS = "\033[92m✅ PASS\033[0m"
FAIL = "\033[91m❌ FAIL\033[0m"
INFO = "\033[94mℹ️\033[0m"


def _check(name: str, condition: bool, detail: str = "") -> bool:
    status = PASS if condition else FAIL
    print(f"  {status} {name}")
    if detail and not condition:
        print(f"         → {detail[:400]}")
    return condition


def _make_llm() -> OpenAIService:
    return OpenAIService(
        OpenAIConfig(
            api_key=os.environ["OPENAI_API_KEY"],
            model=os.environ.get("OPENAI_MODEL", "gpt-4o"),
            base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            timeout_seconds=float(os.environ.get("OPENAI_TIMEOUT_SECONDS", "60")),
        )
    )


def _make_schedule_like_google_sheet():
    """Recreate the exact schedule from the user's Google Sheet screenshot."""
    return KnowledgeBaseSnapshot(
        tariffs=[], faq=[],
        prices=[
            PriceRow(raw_subject="История и обществознание ЕГЭ", price_text="700 р/урок", exam_type="ЕГЭ", subject="История и обществознание ЕГЭ"),
            PriceRow(raw_subject="Физика ЕГЭ", price_text="700 р/урок", exam_type="ЕГЭ", subject="Физика ЕГЭ"),
        ],
        schedule=[
            # These subjects have NO time slots (empty in the real sheet)
            ScheduleItem(subject="Математика"),
            ScheduleItem(subject="Физика"),
            ScheduleItem(subject="История"),
            ScheduleItem(subject="Обществознание"),
            # These subjects HAVE time slots
            ScheduleItem(subject="Русский язык ЕГЭ", day_of_week="вторник", time="17:00"),
            ScheduleItem(subject="Русский язык ОГЭ", day_of_week="четверг", time="15:00"),
            ScheduleItem(subject="Биология ЕГЭ", day_of_week="четверг", time="15:30"),
            ScheduleItem(subject="Биология ОГЭ", day_of_week="вторник", time="15:30"),
            ScheduleItem(subject="Литература ЕГЭ", day_of_week="среда", time="18:00"),
            ScheduleItem(subject="Литература ОГЭ", day_of_week="вторник", time="18:30"),
        ],
        templates={}, links={},
        vk_links={"история и обществознание": "https://vk.com/id752935587",
                   "физика": "https://vk.com/ivan_kprnv"},
        guide=[],
    )


class _StubKB:
    def __init__(self, snap):
        self._snapshot = snap
    def get_snapshot(self):
        return self._snapshot


def test_subject_with_no_slots(subject_name: str, exam_type: str):
    """Subject exists in schedule but has NO time → should get natural Plan B, NOT borrow other subjects' times."""
    print(f"\n{'='*70}")
    print(f"📋 ТЕСТ: {subject_name} ({exam_type}) — нет слотов → естественный Plan B")
    print(f"{'='*70}")

    llm = _make_llm()
    snapshot = _make_schedule_like_google_sheet()
    orch = DialogOrchestrator(kb_service=_StubKB(snapshot), llm_service=llm, llm_rewrite_funnel_enabled=True)

    msg = f"Здравствуйте, хочу подготовиться к {exam_type} по {subject_name.lower()}"
    r = orch.generate_draft(msg, current_state="NEW", meta={}, source="whatsapp")

    print(f"\n  Клиент: {msg}")
    print(f"  State → {r.stored_state}")
    print(f"  LLM: {r.llm_used}" + (f" err={r.llm_error}" if r.llm_error else ""))
    print(f"  trial_plan_b_sent: {r.meta.get('trial_plan_b_sent')}")
    print(f"  Ответ:")
    for line in r.draft_text.split("\n"):
        print(f"    │ {line}")
    print()

    passed = 0
    total = 0

    # MUST NOT contain times from other subjects
    other_times = ["17:00", "15:00", "15:30", "18:00", "18:30"]
    total += 1
    has_borrowed_time = any(t in r.draft_text for t in other_times)
    if _check(f"НЕ заимствует чужие слоты ({', '.join(other_times)})", not has_borrowed_time, r.draft_text[:200]):
        passed += 1

    # Should mention Plan B / video / presentation
    total += 1
    lowered = r.draft_text.lower()
    has_plan_b = any(w in lowered for w in ["видео", "презентац", "свободных мест"])
    if _check("Содержит Plan B текст (видео/презентац/свободных мест)", has_plan_b, r.draft_text[:200]):
        passed += 1

    # Should mention that slots are unavailable
    total += 1
    has_no_slots_mention = any(w in lowered for w in ["свободных мест нет", "нет свободных", "мест нет",
                                                        "нет мест", "нет слот", "пока нет"])
    if _check("Объясняет ПОЧЕМУ Plan B (нет свободных мест)", has_no_slots_mention, r.draft_text[:200]):
        passed += 1

    # trial_plan_b_sent should be True
    total += 1
    if _check("meta.trial_plan_b_sent=True", r.meta.get("trial_plan_b_sent") is True, str(r.meta.get("trial_plan_b_sent"))):
        passed += 1

    return {"passed": passed, "total": total}


def test_subject_with_slots():
    """Subject with slots should propose that slot, not Plan B."""
    print(f"\n{'='*70}")
    print("📋 ТЕСТ: Биология ЕГЭ — ЕСТЬ слот → предлагает пробный")
    print(f"{'='*70}")

    llm = _make_llm()
    snapshot = _make_schedule_like_google_sheet()
    orch = DialogOrchestrator(kb_service=_StubKB(snapshot), llm_service=llm, llm_rewrite_funnel_enabled=True)

    msg = "Здравствуйте, хочу подготовиться к ЕГЭ по биологии"
    r = orch.generate_draft(msg, current_state="NEW", meta={}, source="whatsapp")

    print(f"\n  Клиент: {msg}")
    print(f"  State → {r.stored_state}")
    print(f"  LLM: {r.llm_used}")
    print(f"  Ответ:")
    for line in r.draft_text.split("\n"):
        print(f"    │ {line}")
    print()

    passed = 0
    total = 3

    if _check("Предлагает пробный урок", "пробн" in r.draft_text.lower(), r.draft_text[:200]):
        passed += 1
    if _check("Содержит время 15:30 (биология ЕГЭ)", "15:30" in r.draft_text, r.draft_text[:200]):
        passed += 1
    if _check("НЕ содержит Plan B", "план б" not in r.draft_text.lower() and "свободных мест нет" not in r.draft_text.lower()):
        passed += 1

    return {"passed": passed, "total": total}


def main():
    results = []

    results.append(("Физика (нет слотов)", test_subject_with_no_slots("Физика", "ЕГЭ")))
    results.append(("История (нет слотов)", test_subject_with_no_slots("История", "ЕГЭ")))
    results.append(("Биология (есть слот)", test_subject_with_slots()))

    print(f"\n{'='*70}")
    print("📊 ИТОГИ")
    print(f"{'='*70}")
    for name, r in results:
        status = PASS if r["passed"] == r["total"] else FAIL
        print(f"  {status} {name}: {r['passed']}/{r['total']}")

    total_p = sum(r["passed"] for _, r in results)
    total_t = sum(r["total"] for _, r in results)
    print(f"\n  ВСЕГО: {total_p}/{total_t}")
    return total_p == total_t


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
