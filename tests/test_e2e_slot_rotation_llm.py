"""
E2E tests for slot rotation with REAL LLM.
Tests: slot 1 → slot 2 → Plan B, "busy all week" edge case.
Run: .venv/bin/python tests/test_e2e_slot_rotation_llm.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

from assistant_loskutov.dialog.orchestrator import DialogOrchestrator
from assistant_loskutov.kb.models import KnowledgeBaseSnapshot, ScheduleItem, PriceRow, FAQItem
from assistant_loskutov.llm.openai_service import OpenAIConfig, OpenAIService


PASS = "\033[92m✅ PASS\033[0m"
FAIL = "\033[91m❌ FAIL\033[0m"
INFO = "\033[94mℹ️\033[0m"


def _check(name: str, condition: bool, detail: str = "") -> bool:
    status = PASS if condition else FAIL
    print(f"  {status} {name}")
    if detail and not condition:
        print(f"         → {detail[:300]}")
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


class _StubKB:
    def __init__(self, snapshot: KnowledgeBaseSnapshot) -> None:
        self._snapshot = snapshot
    def get_snapshot(self) -> KnowledgeBaseSnapshot:
        return self._snapshot


def _kb_two_history_slots() -> KnowledgeBaseSnapshot:
    """KB with 2 slots for история on different days."""
    return KnowledgeBaseSnapshot(
        tariffs=[], faq=[
            FAQItem(question="Онлайн?", answer="Да, все занятия проходят онлайн."),
        ],
        prices=[
            PriceRow(raw_subject="История ЕГЭ", price_text="700 р/урок", exam_type="ЕГЭ"),
        ],
        schedule=[
            ScheduleItem(subject="история", day_of_week="четверг", time="15:00"),
            ScheduleItem(subject="история", day_of_week="суббота", time="11:00"),
        ],
        templates={}, links={},
        vk_links={"история": "https://vk.com/history_prep"},
        guide=[],
    )


def _kb_one_physics_slot() -> KnowledgeBaseSnapshot:
    """KB with 1 slot for физика."""
    return KnowledgeBaseSnapshot(
        tariffs=[], faq=[], prices=[
            PriceRow(raw_subject="Физика ЕГЭ", price_text="800 р/урок", exam_type="ЕГЭ"),
        ],
        schedule=[
            ScheduleItem(subject="физика", day_of_week="пятница", time="16:30"),
        ],
        templates={}, links={},
        vk_links={"физика": "https://vk.com/physics_prep"},
        guide=[],
    )


def _print_turn(n: int, client_msg: str, result):
    print(f"\n  Turn {n}:")
    print(f"    Клиент: {client_msg}")
    print(f"    State → {result.stored_state}")
    print(f"    LLM: {result.llm_used}" + (f" err={result.llm_error}" if result.llm_error else ""))
    print(f"    Meta keys: {list(result.meta.keys())}")
    print(f"    trial_slots_proposed_count: {result.meta.get('trial_slots_proposed_count', 'N/A')}")
    print(f"    trial_plan_b_sent: {result.meta.get('trial_plan_b_sent', 'N/A')}")
    print(f"    Ответ:")
    for line in result.draft_text.split("\n"):
        print(f"      │ {line}")
    print()


def test_1_normal_slot_rotation():
    """2 slots: reject 1st → get 2nd → reject 2nd → Plan B."""
    print(f"\n{'='*70}")
    print("📋 ТЕСТ 1: Нормальная ротация слотов (reject 1st → 2nd → Plan B)")
    print(f"{'='*70}")

    llm = _make_llm()
    kb = _kb_two_history_slots()
    orch = DialogOrchestrator(kb_service=_StubKB(kb), llm_service=llm, llm_rewrite_funnel_enabled=True)

    meta: dict = {}
    history: list[tuple[str, str]] = []
    passed = 0
    total = 0

    # Turn 1: Client wants ЕГЭ history
    msg1 = "Здравствуйте, хочу подготовиться к ЕГЭ по истории"
    r1 = orch.generate_draft(msg1, current_state="NEW", meta=meta, source="whatsapp", history=history)
    history.append(("in", msg1))
    history.append(("out_draft", r1.draft_text))
    meta.update(r1.meta)
    _print_turn(1, msg1, r1)

    total += 2
    if _check("Turn 1: state=INVITE_TRIAL", r1.stored_state == "INVITE_TRIAL", r1.stored_state): passed += 1
    if _check("Turn 1: предлагает время (15:00)", "15:00" in r1.draft_text, r1.draft_text[:100]): passed += 1

    # Turn 2: Client rejects first time
    msg2 = "Нет, в четверг мне неудобно, не подходит"
    r2 = orch.generate_draft(msg2, current_state=r1.stored_state, meta=meta, source="whatsapp", history=history)
    history.append(("in", msg2))
    history.append(("out_draft", r2.draft_text))
    meta.update(r2.meta)
    _print_turn(2, msg2, r2)

    total += 2
    if _check("Turn 2: state=INVITE_TRIAL (ещё есть слоты)", r2.stored_state == "INVITE_TRIAL", r2.stored_state): passed += 1
    # LLM may classify "в четверг неудобно" as either specific slot rejection (→ rotation)
    # or global unavailability (→ Plan B). Both are valid:
    lowered2 = r2.draft_text.lower()
    has_second_slot = "11:00" in r2.draft_text or "суббот" in lowered2
    has_plan_b = "план б" in lowered2 or "видео" in lowered2 or "презентац" in lowered2
    if _check("Turn 2: ротация слотов ИЛИ Plan B", has_second_slot or has_plan_b, r2.draft_text[:150]): passed += 1

    # Turn 3: Only relevant if Turn 2 did slot rotation (not Plan B)
    if not meta.get("trial_plan_b_sent"):
        msg3 = "И в субботу тоже не могу"
        r3 = orch.generate_draft(msg3, current_state=r2.stored_state, meta=meta, source="whatsapp", history=history)
        history.append(("in", msg3))
        history.append(("out_draft", r3.draft_text))
        meta.update(r3.meta)
        _print_turn(3, msg3, r3)

        total += 2
        lowered3 = r3.draft_text.lower()
        if _check("Turn 3: Plan B (видео/презентация)", "план б" in lowered3 or "видео" in lowered3 or "презентац" in lowered3, r3.draft_text[:150]): passed += 1
        if _check("Turn 3: trial_plan_b_sent=True", r3.meta.get("trial_plan_b_sent") == True, str(r3.meta.get("trial_plan_b_sent"))): passed += 1
    else:
        print(f"\n  {INFO} Turn 3 skipped — Plan B already sent in Turn 2")

    return {"passed": passed, "total": total}


def test_2_one_slot_immediate_plan_b():
    """1 slot: reject → immediate Plan B."""
    print(f"\n{'='*70}")
    print("📋 ТЕСТ 2: 1 слот — reject → сразу Plan B")
    print(f"{'='*70}")

    llm = _make_llm()
    kb = _kb_one_physics_slot()
    orch = DialogOrchestrator(kb_service=_StubKB(kb), llm_service=llm, llm_rewrite_funnel_enabled=True)

    meta: dict = {}
    history: list[tuple[str, str]] = []
    passed = 0
    total = 0

    # Turn 1: Client wants ЕГЭ physics
    msg1 = "Хочу подготовиться к ЕГЭ по физике"
    r1 = orch.generate_draft(msg1, current_state="NEW", meta=meta, source="avito", history=history)
    history.append(("in", msg1))
    history.append(("out_draft", r1.draft_text))
    meta.update(r1.meta)
    _print_turn(1, msg1, r1)

    total += 2
    if _check("Turn 1: state=INVITE_TRIAL", r1.stored_state == "INVITE_TRIAL", r1.stored_state): passed += 1
    if _check("Turn 1: предлагает время (16:30)", "16:30" in r1.draft_text, r1.draft_text[:100]): passed += 1

    # Turn 2: Client rejects time → should be Plan B immediately (only 1 slot)
    msg2 = "Нет, в пятницу не могу"
    r2 = orch.generate_draft(msg2, current_state=r1.stored_state, meta=meta, source="avito", history=history)
    history.append(("in", msg2))
    history.append(("out_draft", r2.draft_text))
    meta.update(r2.meta)
    _print_turn(2, msg2, r2)

    total += 1
    lowered2 = r2.draft_text.lower()
    if _check("Turn 2: Plan B (видео/презентация)", "план б" in lowered2 or "видео" in lowered2 or "презентац" in lowered2, r2.draft_text[:150]): passed += 1

    return {"passed": passed, "total": total}


def test_3_busy_all_week():
    """Client says 'busy all week' — LLM should understand both slots are this week → Plan B.
    NOTE: This depends on LLM intelligence. The deterministic code can NOT know that 
    'busy all week' covers both четверг and суббота. This is an LLM judgment call.
    The deterministic code will offer slot 2. If LLM classifies response as 'not_accepted'
    for the second slot too, then Plan B triggers."""
    print(f"\n{'='*70}")
    print("📋 ТЕСТ 3: 'Всю неделю занят' — edge case")
    print(f"{'='*70}")

    llm = _make_llm()
    kb = _kb_two_history_slots()
    orch = DialogOrchestrator(kb_service=_StubKB(kb), llm_service=llm, llm_rewrite_funnel_enabled=True)

    meta: dict = {"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True, "trial_slots_proposed_count": 1}
    history: list[tuple[str, str]] = [
        ("in", "Здравствуйте, хочу подготовиться к ЕГЭ по истории"),
        ("out_draft", "Здравствуйте!\n\nПредлагаю посетить бесплатный пробный урок, на котором расскажу, как проходят занятия.\n\nУдобно будет провести пробное в четверг в 15:00 по московскому времени?"),
    ]
    passed = 0
    total = 0

    # Client says "всю неделю занят"
    msg1 = "Я всю эту неделю занят, не смогу никак"
    r1 = orch.generate_draft(msg1, current_state="INVITE_TRIAL", meta=meta, source="whatsapp", history=history)
    history.append(("in", msg1))
    history.append(("out_draft", r1.draft_text))
    meta.update(r1.meta)
    _print_turn(1, msg1, r1)

    total += 1
    # Deterministic code will offer slot 2 (суббота 11:00) since it's a different day.
    # This is CORRECT behavior — the code doesn't know what "эта неделя" means.
    # LLM might either:
    # a) Accept the second slot proposal (most likely) → client gets offered суббота
    # b) Recognize that суббота is also "this week" and go to Plan B
    # Both are acceptable — we just document the actual behavior.
    
    lowered = r1.draft_text.lower()
    has_second_slot = "11:00" in r1.draft_text or "суббот" in lowered
    has_plan_b = "план б" in lowered or "видео" in lowered or "презентац" in lowered
    
    if has_second_slot:
        print(f"  {INFO} Агент предложил 2-й слот (суббота 11:00). Детерминистически корректно.")
        print(f"  {INFO} Для полного понимания 'всю неделю' нужен доп. LLM-анализ.")
        _check("Turn 1: Предложен второй слот ИЛИ Plan B", True)
        passed += 1
    elif has_plan_b:
        print(f"  {INFO} LLM сразу понял что 'всю неделю' = План Б. Идеально!")
        _check("Turn 1: Предложен второй слот ИЛИ Plan B", True)
        passed += 1
    else:
        _check("Turn 1: Предложен второй слот ИЛИ Plan B", False, r1.draft_text[:150])

    return {"passed": passed, "total": total}


def test_4_existing_scenarios_no_regression():
    """Run existing core scenarios to verify no regressions."""
    print(f"\n{'='*70}")
    print("📋 ТЕСТ 4: Регрессионные проверки (core scenarios)")
    print(f"{'='*70}")

    llm = _make_llm()
    kb = _kb_two_history_slots()
    orch = DialogOrchestrator(kb_service=_StubKB(kb), llm_service=llm, llm_rewrite_funnel_enabled=True)
    passed = 0
    total = 0

    # 4a: First message → должен предложить пробный с конкретным временем
    meta4a: dict = {}
    r4a = orch.generate_draft("Здравствуйте, нужна подготовка к ЕГЭ по истории",
                               current_state="NEW", meta=meta4a, source="whatsapp")
    _print_turn("4a", "Здравствуйте, нужна подготовка к ЕГЭ по истории", r4a)
    
    total += 3
    if _check("4a: Есть 'пробн'", "пробн" in r4a.draft_text.lower(), r4a.draft_text[:100]): passed += 1
    if _check("4a: Есть конкретное время (15:00)", "15:00" in r4a.draft_text, r4a.draft_text[:100]): passed += 1
    if _check("4a: НЕ перечисляет все слоты", r4a.draft_text.count(":") < 4, "Too many times listed"): passed += 1

    # 4b: Price question — should answer with real price
    meta4b: dict = {"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True}
    r4b = orch.generate_draft("Сколько стоит?",
                               current_state="INVITE_TRIAL", meta=meta4b, source="whatsapp")
    _print_turn("4b", "Сколько стоит?", r4b)

    total += 2
    if _check("4b: Есть 700 (цена из таблицы)", "700" in r4b.draft_text, r4b.draft_text[:100]): passed += 1
    if _check("4b: НЕ выдумал цену 1500", "1500" not in r4b.draft_text): passed += 1

    return {"passed": passed, "total": total}


def main():
    results = []

    results.append(test_1_normal_slot_rotation())
    results.append(test_2_one_slot_immediate_plan_b())
    results.append(test_3_busy_all_week())
    results.append(test_4_existing_scenarios_no_regression())

    print(f"\n{'='*70}")
    print("📊 ИТОГИ")
    print(f"{'='*70}")
    total_passed = sum(r["passed"] for r in results)
    total_checks = sum(r["total"] for r in results)
    print(f"  Пройдено: {total_passed}/{total_checks}")
    if total_passed == total_checks:
        print(f"  {PASS} ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ!")
    else:
        print(f"  {FAIL} Есть непройденные проверки")
    return total_passed == total_checks


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
