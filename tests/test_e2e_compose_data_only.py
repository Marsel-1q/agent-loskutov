"""
E2E tests for compose data-only refactoring with REAL LLM calls.
Verifies that removing hardcoded 'уточню' phrasing preserves response quality.
Run: .venv/bin/python tests/test_e2e_compose_data_only.py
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
            PriceRow(raw_subject="Физика ОГЭ", price_text="Один урок 700 р.", exam_type="ОГЭ"),
            PriceRow(raw_subject="Физика ЕГЭ", price_text="Один урок 800 р.", exam_type="ЕГЭ"),
            PriceRow(raw_subject="История ОГЭ", price_text="Один урок 600 р.", exam_type="ОГЭ"),
            PriceRow(raw_subject="История ЕГЭ", price_text="Один урок 700 р.", exam_type="ЕГЭ"),
        ],
        schedule=[
            ScheduleItem(subject="Физика", time="15:40"),
            ScheduleItem(subject="История", time="10:30"),
        ],
        faq=[
            FAQItem(question="У вас онлайн-школа?", answer="Да, все занятия проходят онлайн через платформу МТС Линк."),
            FAQItem(question="Как проходят занятия?", answer="Смешанный формат: вебинары в группе + индивидуальные занятия."),
        ],
        templates={},
        links={},
        vk_links={"физика": "https://vk.com/physics_prep", "история": "https://vk.com/history_prep"},
    )


PASS = "\033[92m✅ PASS\033[0m"
FAIL = "\033[91m❌ FAIL\033[0m"


def _check(name: str, condition: bool, detail: str = "") -> bool:
    status = PASS if condition else FAIL
    print(f"  {status} {name}")
    if detail and not condition:
        print(f"         → {detail[:300]}")
    return condition


def run_scenario(title: str, incoming: str, *, state: str = "NEW", meta: dict | None = None,
                 history: list[tuple[str, str]] | None = None,
                 checks: list[tuple[str, callable]]) -> dict:
    llm = _make_llm()
    orchestrator = DialogOrchestrator(
        kb_service=_StubKB(_kb()),
        llm_service=llm,
        llm_rewrite_funnel_enabled=True,
    )
    meta = meta or {}

    result = orchestrator.generate_draft(
        incoming, current_state=state, meta=meta, source="whatsapp", history=history,
    )

    print(f"\n{'='*70}")
    print(f"📋 {title}")
    print(f"{'='*70}")
    print(f"  Клиент: {incoming}")
    print(f"  State: {state} → {result.stored_state}")
    print(f"  LLM used: {result.llm_used} | Error: {result.llm_error}")
    print(f"  🤖 Draft-ответ (state={result.stored_state}):\n")
    for line in result.draft_text.split("\n"):
        print(f"    │ {line}")
    print()

    passed = 0
    total = 0
    for check_name, check_fn in checks:
        total += 1
        detail = f"draft_text: {result.draft_text[:200]}"
        if _check(check_name, check_fn(result), detail):
            passed += 1

    return {"passed": passed, "total": total}


def main():
    results = []

    # ====== СЦЕНАРИЙ 1: Исходный баг — "По физике уточню" + дублирование ======
    r = run_scenario(
        "Баг-фикс: физика + цена → НЕТ дублирования, НЕТ 'уточню'",
        "Сколько стоит занятие по физике?",
        checks=[
            ("State = ASK_EXAM_TYPE", lambda r: r.stored_state == "ASK_EXAM_TYPE"),
            ("Нет 'По физике уточню'", lambda r: "по физике уточню" not in r.draft_text.lower()),
            ("Есть вопрос про ЕГЭ/ОГЭ", lambda r: "егэ" in r.draft_text.lower() and "огэ" in r.draft_text.lower()),
            ("Вопрос НЕ дублируется", lambda r: r.draft_text.lower().count("к какому экзамену готовитесь") <= 1),
            ("Общий вопросительный знак ≤ 2", lambda r: r.draft_text.count("?") <= 2),
            ("Краткость < 300 символов", lambda r: len(r.draft_text) < 300),
        ],
    )
    results.append(r)

    # ====== СЦЕНАРИЙ 2: предмет неизвестен, цена спрошена ======
    r = run_scenario(
        "Цена без предмета/экзамена → спрашивает предмет+экзамен",
        "Здравствуйте, сколько стоит подготовка?",
        checks=[
            ("State = ASK_EXAM_TYPE", lambda r: r.stored_state == "ASK_EXAM_TYPE"),
            ("Нет 'Для точной цены уточню'", lambda r: "для точной цены уточню" not in r.draft_text.lower()),
            ("Есть вопрос про экзамен или предмет", lambda r: "егэ" in r.draft_text.lower() or "предмет" in r.draft_text.lower()),
            ("Нет дублирования вопроса", lambda r: r.draft_text.count("?") <= 2),
        ],
    )
    results.append(r)

    # ====== СЦЕНАРИЙ 3: цена + предмет + экзамен → отвечает ценой ======
    r = run_scenario(
        "Цена с предметом+экзаменом → отвечает конкретной ценой",
        "Сколько стоит физика ЕГЭ?",
        state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "физика", "trial_invite_sent": True},
        checks=[
            ("Содержит цену 800", lambda r: "800" in r.draft_text),
            ("НЕ содержит 'уточню и вернусь'", lambda r: "уточню и вернусь" not in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # ====== СЦЕНАРИЙ 4: просто приветствие, NEW state ======
    r = run_scenario(
        "Простое приветствие без предмета → спрашивает экзамен+предмет",
        "Здравствуйте, мне нужна подготовка",
        checks=[
            ("State = ASK_EXAM_TYPE", lambda r: r.stored_state == "ASK_EXAM_TYPE"),
            ("Есть 'ЕГЭ' или 'ОГЭ'", lambda r: "егэ" in r.draft_text.lower() or "огэ" in r.draft_text.lower()),
            ("Нет дублирования вопроса", lambda r: r.draft_text.lower().count("к какому экзамену") <= 1),
            ("Краткость < 300 символов", lambda r: len(r.draft_text) < 300),
        ],
    )
    results.append(r)

    # ====== СЦЕНАРИЙ 5: предмет + экзамен известны → пробный ======
    r = run_scenario(
        "Предмет+экзамен → FSM определяет предмет и идет далее",
        "Хочу подготовиться к ЕГЭ по физике",
        checks=[
            ("Есть 'ЕГЭ' или 'ОГЭ'", lambda r: "егэ" in r.draft_text.lower() or "огэ" in r.draft_text.lower()),
            ("Нет дублирования", lambda r: r.draft_text.count("?") <= 2),
            ("Нет 'По физике уточню'", lambda r: "по физике уточню" not in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # ====== СЦЕНАРИЙ 6: вопрос про расписание, предмет неизвестен ======
    r = run_scenario(
        "Расписание без предмета → после пробного + спрашивает экзамен",
        "В какое время можно заниматься?",
        checks=[
            ("State = ASK_EXAM_TYPE", lambda r: r.stored_state == "ASK_EXAM_TYPE"),
            ("Есть 'после пробного'", lambda r: "после пробного" in r.draft_text.lower() or "пробн" in r.draft_text.lower()),
            ("Есть вопрос про экзамен", lambda r: "егэ" in r.draft_text.lower() or "огэ" in r.draft_text.lower()),
            ("Нет расписания (пн, вт и т.д.)", lambda r: "пн" not in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # ====== СЦЕНАРИЙ 7: «онлайн» вопрос от нового клиента ======
    r = run_scenario(
        "Онлайн-вопрос → ответ + спрос экзамена",
        "Это онлайн занятия?",
        checks=[
            ("Есть 'онлайн'", lambda r: "онлайн" in r.draft_text.lower()),
            ("State = ASK_EXAM_TYPE", lambda r: r.stored_state == "ASK_EXAM_TYPE"),
            ("Нет дублирования вопроса", lambda r: r.draft_text.count("?") <= 2),
        ],
    )
    results.append(r)

    # ====== СЦЕНАРИЙ 8: второе сообщение — нет повторного приветствия ======
    r = run_scenario(
        "Повторное сообщение — нет 'Здравствуйте' второй раз",
        "А по каким дням?",
        state="ASK_EXAM_TYPE",
        meta={"assistant_greeted": True},
        history=[
            ("out_draft", "Здравствуйте!\n\nПодскажите, к какому экзамену готовитесь — ЕГЭ или ОГЭ?"),
            ("in", "А по каким дням?"),
        ],
        checks=[
            ("Нет 'Ответ на вопрос клиента'", lambda r: "ответ на вопрос клиента" not in r.draft_text.lower()),
            ("Есть вопрос про экзамен", lambda r: "егэ" in r.draft_text.lower() or "огэ" in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # ====== СЦЕНАРИЙ 9: история + физика + цена -> контексно ======
    r = run_scenario(
        "История диалога: предмет из контекста + цена",
        "Сколько стоит?",
        state="ASK_EXAM_TYPE",
        meta={"subject": "история"},
        history=[
            ("in", "Нужна подготовка к ЕГЭ по истории"),
            ("out_draft", "Здравствуйте!\n\nПодскажите, к какому экзамену готовитесь — ЕГЭ или ОГЭ?"),
            ("in", "Сколько стоит?"),
        ],
        checks=[
            ("Нет 'По истории уточню'", lambda r: "по истории уточню" not in r.draft_text.lower()),
            ("Нет 'По физике уточню'", lambda r: "по физике уточню" not in r.draft_text.lower()),
            ("Нет дублирования", lambda r: r.draft_text.count("?") <= 2),
        ],
    )
    results.append(r)

    # ИТОГ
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
        failed = total_checks - total_passed
        print(f"  Непройдено: {failed}")
    return total_passed == total_checks


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
