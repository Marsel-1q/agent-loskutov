"""
E2E test for BOTH trial invitation fixes with REAL LLM calls.

Problem 1: Agent should propose ONE specific time, NOT list all slots
Problem 2: Agent should recognize client acceptance ("да, удобно") and move to ASK_ROLE

Run: .venv/bin/python tests/test_e2e_trial_fixes.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

from assistant_loskutov.dialog.orchestrator import DialogOrchestrator
from assistant_loskutov.kb.models import FAQItem, KnowledgeBaseSnapshot, PriceRow, ScheduleItem
from assistant_loskutov.llm.openai_service import OpenAIConfig, OpenAIService


class _StubKB:
    def __init__(self, snapshot: KnowledgeBaseSnapshot) -> None:
        self._snapshot = snapshot

    def get_snapshot(self) -> KnowledgeBaseSnapshot:
        return self._snapshot


def _make_llm() -> OpenAIService:
    return OpenAIService(
        OpenAIConfig(
            api_key=os.environ["OPENAI_API_KEY"],
            model=os.environ.get("OPENAI_MODEL", "gpt-4o"),
            base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            timeout_seconds=float(os.environ.get("OPENAI_TIMEOUT_SECONDS", "60")),
        )
    )


def _kb() -> KnowledgeBaseSnapshot:
    return KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[
            PriceRow(raw_subject="Биология ЕГЭ", price_text="Один урок 600 р.", exam_type="ЕГЭ", subject="Биология ЕГЭ"),
            PriceRow(raw_subject="История ЕГЭ", price_text="Один урок 700 р.", exam_type="ЕГЭ", subject="История ЕГЭ"),
        ],
        schedule=[
            ScheduleItem(subject="Биология", time="15:40"),
            ScheduleItem(subject="История", time="10:30"),
            ScheduleItem(subject="Обществознание", time="17:00"),
        ],
        faq=[],
        templates={},
        links={},
        vk_links={"биология": "https://vk.com/bio_prep", "история": "https://vk.com/history_prep"},
    )


PASS = "\033[92m✅ PASS\033[0m"
FAIL = "\033[91m❌ FAIL\033[0m"


def _check(name: str, condition: bool, detail: str = "") -> bool:
    status = PASS if condition else FAIL
    print(f"  {status} {name}")
    if detail and not condition:
        print(f"         → {detail[:300]}")
    return condition


def _make_orchestrator():
    return DialogOrchestrator(
        kb_service=_StubKB(_kb()),
        llm_service=_make_llm(),
        llm_rewrite_funnel_enabled=True,
    )


def _print_result(title: str, result, incoming: str, state: str):
    print(f"\n{'='*70}")
    print(f"📋 {title}")
    print(f"{'='*70}")
    print(f"  Клиент: {incoming}")
    print(f"  State: {state} → {result.stored_state}")
    print(f"  LLM used: {result.llm_used}")
    if result.llm_error:
        print(f"  LLM error: {result.llm_error}")
    print(f"  Meta: trial_time={result.meta.get('trial_time')} trial_interest={result.meta.get('trial_interest')}")
    print(f"        trial_invite_sent={result.meta.get('trial_invite_sent')} trial_time_not_suitable={result.meta.get('trial_time_not_suitable')}")
    print(f"  Draft:\n")
    for line in result.draft_text.split("\n"):
        print(f"    │ {line}")
    print()


# ────────────────────────────────────────────────────────────────────
# Scenario 1: First contact → agent proposes ONE time, not a list
# ────────────────────────────────────────────────────────────────────
def test_single_slot_proposal():
    print("\n" + "━"*70)
    print("🔬 ТЕСТ 1: Агент предлагает ОДНО конкретное время, НЕ список слотов")
    print("━"*70)

    orc = _make_orchestrator()
    result = orc.generate_draft(
        "Хочу подготовку",
        current_state="ASK_EXAM_TYPE",
        meta={"exam_type": "ЕГЭ", "subject": "биология"},
        source="whatsapp",
    )
    _print_result("Первый контакт → одиночный слот", result, "Хочу подготовку (exam+subject known)", "ASK_EXAM_TYPE")

    lowered = result.draft_text.lower()
    checks = []
    checks.append(_check("Предлагает пробный урок", "пробн" in lowered, f"Draft: {result.draft_text[:200]}"))
    checks.append(_check("Есть конкретное время 15:40", "15:40" in lowered, f"Draft: {result.draft_text[:200]}"))
    checks.append(_check("Формат 'удобно будет провести пробное'", "удобно будет провести пробное" in lowered, f"Draft: {result.draft_text[:200]}"))
    checks.append(_check("НЕ перечисляет 'свободные слоты'", "свободные слоты" not in lowered, f"Draft: {result.draft_text[:200]}"))
    checks.append(_check("НЕ спрашивает 'какое время удобно'", "какое время" not in lowered, f"Draft: {result.draft_text[:200]}"))
    checks.append(_check("Одно 'удобно', не больше", lowered.count("удобно") <= 1, f"Count: {lowered.count('удобно')}"))
    checks.append(_check("State = INVITE_TRIAL", result.stored_state == "INVITE_TRIAL"))
    checks.append(_check("trial_invite_sent = True", result.meta.get("trial_invite_sent") is True))

    return all(checks), result


# ────────────────────────────────────────────────────────────────────
# Scenario 2: Client says "да, удобно" → agent recognizes agreement
# ────────────────────────────────────────────────────────────────────
def test_client_accepts_time():
    print("\n" + "━"*70)
    print("🔬 ТЕСТ 2: Клиент отвечает 'да, удобно' → агент распознаёт согласие")
    print("━"*70)

    history = [
        ("in", "Здравствуйте, хочу подготовиться к ЕГЭ по биологии"),
        ("out_draft", "Здравствуйте!\n\nПредлагаю посетить бесплатный пробный урок, на котором расскажу, как проходят занятия.\n\nУдобно будет провести пробное в 15:40 по московскому времени?"),
    ]
    meta = {"exam_type": "ЕГЭ", "subject": "биология", "trial_invite_sent": True, "assistant_greeted": True}

    orc = _make_orchestrator()
    result = orc.generate_draft(
        "Да, подходит",
        current_state="INVITE_TRIAL",
        meta=meta,
        source="whatsapp",
        history=history,
    )
    _print_result("Клиент: 'Да, подходит' → ASK_ROLE", result, "Да, подходит", "INVITE_TRIAL")

    lowered = result.draft_text.lower()
    checks = []
    checks.append(_check("trial_time = 15:40 (из истории)", result.meta.get("trial_time") == "15:40",
                         f"trial_time={result.meta.get('trial_time')}"))
    checks.append(_check("trial_interest = 'yes'", result.meta.get("trial_interest") == "yes"))
    checks.append(_check("State = ASK_ROLE", result.stored_state == "ASK_ROLE",
                         f"state={result.stored_state}"))
    checks.append(_check("Спрашивает про родителя/ученика", "родител" in lowered or "учени" in lowered,
                         f"Draft: {result.draft_text[:200]}"))
    checks.append(_check("НЕ спрашивает повторно про время", "какое время" not in lowered,
                         f"Draft: {result.draft_text[:200]}"))
    checks.append(_check("НЕ содержит 'план б'", "план б" not in lowered))
    checks.append(_check("LLM использован", result.llm_used))

    return all(checks), result


# ────────────────────────────────────────────────────────────────────
# Scenario 3: Client says "да, давайте в 15:40" → same but with time
# ────────────────────────────────────────────────────────────────────
def test_client_accepts_with_time():
    print("\n" + "━"*70)
    print("🔬 ТЕСТ 3: Клиент отвечает 'да, давайте в 15:40' → согласие с временем")
    print("━"*70)

    history = [
        ("in", "Здравствуйте, хочу подготовиться к ЕГЭ по биологии"),
        ("out_draft", "Предлагаю посетить бесплатный пробный урок.\n\nУдобно будет провести пробное в 15:40 по московскому времени?"),
    ]
    meta = {"exam_type": "ЕГЭ", "subject": "биология", "trial_invite_sent": True, "assistant_greeted": True}

    orc = _make_orchestrator()
    result = orc.generate_draft(
        "Да, давайте в 15:40",
        current_state="INVITE_TRIAL",
        meta=meta,
        source="whatsapp",
        history=history,
    )
    _print_result("Клиент: 'Да, давайте в 15:40' → ASK_ROLE", result, "Да, давайте в 15:40", "INVITE_TRIAL")

    lowered = result.draft_text.lower()
    checks = []
    checks.append(_check("trial_time = 15:40", result.meta.get("trial_time") == "15:40",
                         f"trial_time={result.meta.get('trial_time')}"))
    checks.append(_check("State = ASK_ROLE", result.stored_state == "ASK_ROLE",
                         f"state={result.stored_state}"))
    checks.append(_check("Спрашивает про родителя/ученика", "родител" in lowered or "учени" in lowered,
                         f"Draft: {result.draft_text[:200]}"))
    checks.append(_check("НЕ переспрашивает про время", "какое время" not in lowered))

    return all(checks), result


# ────────────────────────────────────────────────────────────────────
# Scenario 4: Client says "не могу" → Plan B (regression check)
# ────────────────────────────────────────────────────────────────────
def test_client_rejects_time():
    print("\n" + "━"*70)
    print("🔬 ТЕСТ 4: Клиент: 'не получится' → Plan B (регрессия)")
    print("━"*70)

    history = [
        ("in", "Здравствуйте, хочу подготовиться к ЕГЭ по биологии"),
        ("out_draft", "Предлагаю посетить бесплатный пробный урок.\n\nУдобно будет провести пробное в 15:40 по московскому времени?"),
    ]
    meta = {"exam_type": "ЕГЭ", "subject": "биология", "trial_invite_sent": True, "assistant_greeted": True}

    orc = _make_orchestrator()
    result = orc.generate_draft(
        "Не, не получится в это время, у ребенка школа",
        current_state="INVITE_TRIAL",
        meta=meta,
        source="whatsapp",
        history=history,
    )
    _print_result("Клиент: 'не получится' → Plan B", result, "Не, не получится в это время, у ребенка школа", "INVITE_TRIAL")

    lowered = result.draft_text.lower()
    checks = []
    checks.append(_check("Содержит Plan B (видео/презентац)", any(w in lowered for w in ["план б", "видео", "презентац"]),
                         f"Draft: {result.draft_text[:200]}"))
    checks.append(_check("trial_time_not_suitable = 'yes'", result.meta.get("trial_time_not_suitable") == "yes"))
    checks.append(_check("НЕ предлагает другое время", "свободные слоты" not in lowered))

    return all(checks), result


# ────────────────────────────────────────────────────────────────────
# Scenario 5: Client asks about price (not about time) → no Plan B
# ────────────────────────────────────────────────────────────────────
def test_client_asks_price_not_plan_b():
    print("\n" + "━"*70)
    print("🔬 ТЕСТ 5: Клиент спрашивает о цене → НЕ Plan B")
    print("━"*70)

    history = [
        ("in", "Здравствуйте, хочу подготовиться к ЕГЭ по биологии"),
        ("out_draft", "Предлагаю посетить бесплатный пробный урок.\n\nУдобно будет провести пробное в 15:40 по московскому времени?"),
    ]
    meta = {"exam_type": "ЕГЭ", "subject": "биология", "trial_invite_sent": True, "assistant_greeted": True}

    orc = _make_orchestrator()
    result = orc.generate_draft(
        "А сколько стоит подготовка?",
        current_state="INVITE_TRIAL",
        meta=meta,
        source="whatsapp",
        history=history,
    )
    _print_result("Клиент: 'Сколько стоит?' → НЕ Plan B", result, "А сколько стоит подготовка?", "INVITE_TRIAL")

    lowered = result.draft_text.lower()
    checks = []
    checks.append(_check("НЕ содержит Plan B", "план б" not in lowered))
    checks.append(_check("Содержит цену (600)", "600" in result.draft_text))
    checks.append(_check("trial_time_not_suitable != 'yes'", result.meta.get("trial_time_not_suitable") != "yes"))

    return all(checks), result


# ────────────────────────────────────────────────────────────────────
# Scenario 6: Full funnel: first contact → accept → role → VK
# ────────────────────────────────────────────────────────────────────
def test_full_funnel():
    print("\n" + "━"*70)
    print("🔬 ТЕСТ 6: Полный фаннел: первый контакт → согласие → роль → VK")
    print("━"*70)

    orc = _make_orchestrator()

    # Step 1: First contact
    r1 = orc.generate_draft(
        "Здравствуйте, хочу подготовиться к ЕГЭ по истории",
        current_state="NEW",
        meta={},
        source="whatsapp",
    )
    _print_result("Шаг 1: Первый контакт", r1, "Здравствуйте, хочу подготовиться к ЕГЭ по истории", "NEW")

    checks = []
    checks.append(_check("[Шаг 1] Предлагает пробный урок", "пробн" in r1.draft_text.lower()))
    checks.append(_check("[Шаг 1] state=INVITE_TRIAL", r1.stored_state == "INVITE_TRIAL"))
    checks.append(_check("[Шаг 1] 10:30 в тексте", "10:30" in r1.draft_text))

    # Step 2: Client accepts
    history2 = [
        ("in", "Здравствуйте, хочу подготовиться к ЕГЭ по истории"),
        ("out_draft", r1.draft_text),
    ]
    r2 = orc.generate_draft(
        "Да, удобно!",
        current_state=r1.stored_state,
        meta=r1.meta,
        source="whatsapp",
        history=history2,
    )
    _print_result("Шаг 2: Клиент соглашается", r2, "Да, удобно!", r1.stored_state)

    checks.append(_check("[Шаг 2] trial_time=10:30", r2.meta.get("trial_time") == "10:30",
                         f"trial_time={r2.meta.get('trial_time')}"))
    checks.append(_check("[Шаг 2] state=ASK_ROLE", r2.stored_state == "ASK_ROLE",
                         f"state={r2.stored_state}"))
    checks.append(_check("[Шаг 2] Спрашивает про роль", "родител" in r2.draft_text.lower() or "учени" in r2.draft_text.lower(),
                         f"Draft: {r2.draft_text[:200]}"))

    # Step 3: Client says role
    r3 = orc.generate_draft(
        "Я мама",
        current_state=r2.stored_state,
        meta=r2.meta,
        source="whatsapp",
    )
    _print_result("Шаг 3: Клиент назвал роль", r3, "Я мама", r2.stored_state)

    checks.append(_check("[Шаг 3] state=DONE", r3.stored_state == "DONE",
                         f"state={r3.stored_state}"))
    checks.append(_check("[Шаг 3] VK ссылка в тексте", "vk.com" in r3.draft_text.lower(),
                         f"Draft: {r3.draft_text[:200]}"))

    return all(checks), r3


def main():
    print("\n" + "█"*70)
    print("  E2E ТЕСТЫ: ФИКСЫ ПРИГЛАШЕНИЯ НА ПРОБНОЕ (РЕАЛЬНЫЙ LLM)")
    print("█"*70)

    results = []
    test_fns = [
        test_single_slot_proposal,
        test_client_accepts_time,
        test_client_accepts_with_time,
        test_client_rejects_time,
        test_client_asks_price_not_plan_b,
        test_full_funnel,
    ]

    for fn in test_fns:
        try:
            passed, _ = fn()
            results.append(passed)
        except Exception as e:
            print(f"\n  💥 EXCEPTION in {fn.__name__}: {e}")
            results.append(False)

    # Summary
    print(f"\n{'█'*70}")
    print("📊 ИТОГИ E2E ТЕСТОВ")
    print(f"{'█'*70}")
    for i, (fn, ok) in enumerate(zip(test_fns, results), 1):
        status = PASS if ok else FAIL
        print(f"  {status} Тест {i}: {fn.__name__}")

    total_passed = sum(results)
    total = len(results)
    print(f"\n  Пройдено: {total_passed}/{total}")
    if total_passed == total:
        print(f"\n  {PASS} ВСЕ E2E ТЕСТЫ ПРОЙДЕНЫ!")
    else:
        print(f"\n  {FAIL} Есть непройденные тесты")
    return total_passed == total


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
