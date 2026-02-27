"""
E2E tests with REAL LLM calls (OpenAI API).
Verifies all fixes including price anti-hallucination and single-slot proposal.
Run: .venv/bin/python tests/test_e2e_real_llm.py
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
            PriceRow(raw_subject="История и обществознание ОГЭ", price_text="Один урок 600 р. Если берете сразу много занятий — 6490 р./мес за 16 уроков.", exam_type="ОГЭ", subject="История и обществознание ОГЭ"),
            PriceRow(raw_subject="История и обществознание ЕГЭ", price_text="Один урок 700 р. Если берете сразу много занятий — 6990 р./мес за 16 уроков.", exam_type="ЕГЭ", subject="История и обществознание ЕГЭ"),
            PriceRow(raw_subject="Биология ОГЭ", price_text="Один урок 500 р. Если берете сразу много — 6490 р./мес за 12 уроков.", exam_type="ОГЭ", subject="Биология ОГЭ"),
            PriceRow(raw_subject="Биология ЕГЭ", price_text="Один урок 600 р. Если берете сразу много — 6490 р./мес за 16 уроков.", exam_type="ЕГЭ", subject="Биология ЕГЭ"),
            PriceRow(raw_subject="Биология ЕГЭ ИНД занятия", price_text="Стоимость 8800 рублей в месяц за 8 уроков по часу.", exam_type="ЕГЭ", subject="Биология ЕГЭ ИНД занятия", lesson_format="индивидуальные"),
        ],
        schedule=[
            ScheduleItem(subject="История", time="10:30"),
            ScheduleItem(subject="Обществознание", time="17:00"),
            ScheduleItem(subject="Биология", time="15:40"),
            ScheduleItem(subject="Математика", time="10:30"),
        ],
        faq=[
            FAQItem(question="У вас онлайн-школа?", answer="Да, все занятия проходят онлайн через платформу МТС Линк."),
            FAQItem(question="Как проходят занятия?", answer="Смешанный формат: вебинары в группе + индивидуальные занятия."),
        ],
        templates={},
        links={},
        vk_links={"история": "https://vk.com/history_prep"},
    )


PASS = "\033[92m✅ PASS\033[0m"
FAIL = "\033[91m❌ FAIL\033[0m"


def _check(name: str, condition: bool, detail: str = "") -> bool:
    status = PASS if condition else FAIL
    print(f"  {status} {name}")
    if detail and not condition:
        print(f"         → {detail[:200]}")
    return condition


def run_scenario(title: str, incoming: str, *, state: str = "NEW", meta: dict | None = None,
                 checks: list[tuple[str, callable]]) -> dict:
    llm = _make_llm()
    orchestrator = DialogOrchestrator(
        kb_service=_StubKB(_kb()),
        llm_service=llm,
        llm_rewrite_funnel_enabled=True,
    )
    meta = meta or {}

    result = orchestrator.generate_draft(
        incoming, current_state=state, meta=meta, source="whatsapp",
    )

    print(f"\n{'='*70}")
    print(f"📋 {title}")
    print(f"{'='*70}")
    print(f"  Клиент: {incoming}")
    print(f"  State: {state} → {result.stored_state}")
    print(f"  LLM used: {result.llm_used}")
    if result.llm_error:
        print(f"  LLM error: {result.llm_error}")
    print(f"  Draft:\n")
    for line in result.draft_text.split("\n"):
        print(f"    │ {line}")
    print()

    passed = 0
    total = 0
    for check_name, check_fn in checks:
        total += 1
        if _check(check_name, check_fn(result)):
            passed += 1

    return {"passed": passed, "total": total}


def main():
    results = []

    # 1. Одиночный слот (не список)
    r = run_scenario(
        "Одиночный слот вместо списка",
        "Здравствуйте, хочу подготовиться к ЕГЭ по истории",
        checks=[
            ("Предлагает пробный урок", lambda r: "пробн" in r.draft_text.lower()),
            ("Нет 'свободные слоты'", lambda r: "свободные слоты" not in r.draft_text.lower()),
            ("Есть конкретное время (10:30)", lambda r: "10:30" in r.draft_text),
            ("Формат 'Удобно будет провести пробное'", lambda r: "удобно будет провести пробное" in r.draft_text.lower()),
            ("НЕ спрашивает 'какое время удобно'", lambda r: "какое время" not in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # 2. Цена не выдумана — берётся из таблицы
    r = run_scenario(
        "Цена берётся из таблицы, не выдумана",
        "Сколько стоит подготовка к ЕГЭ по биологии?",
        state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "биология", "trial_invite_sent": True},
        checks=[
            ("Содержит реальную цену (600)", lambda r: "600" in r.draft_text),
            ("НЕ содержит выдуманную цену 1700", lambda r: "1700" not in r.draft_text),
            ("НЕ содержит выдуманную цену 1500", lambda r: "1500" not in r.draft_text),
        ],
    )
    results.append(r)

    # 3. ИНД занятия — правильная цена 8800
    r = run_scenario(
        "Индивидуальные занятия — правильная цена 8800",
        "Сколько стоят индивидуальные занятия по биологии ЕГЭ?",
        state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "биология", "lesson_format": "индивидуальные", "trial_invite_sent": True},
        checks=[
            ("Содержит 8800", lambda r: "8800" in r.draft_text),
            ("НЕ содержит выдуманную цену", lambda r: "1700" not in r.draft_text and "1100" not in r.draft_text),
        ],
    )
    results.append(r)

    # 4. Без комплиментов
    r = run_scenario(
        "Без комплиментов и лести",
        "Добрый день, хочу заранее подготовить ребенка к ЕГЭ по истории",
        checks=[
            ("Нет 'Отлично, что Вы заранее'", lambda r: "отлично, что" not in r.draft_text.lower()),
            ("Нет 'Замечательно'", lambda r: "замечательно" not in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # 5. Краткость
    r = run_scenario(
        "Краткость — ответ < 500 символов",
        "Мне нужны индивидуальные занятия по истории ЕГЭ",
        checks=[
            ("Краткий ответ (< 500 символов)", lambda r: len(r.draft_text) < 500),
            ("Нет саморекламы", lambda r: "как раз мой профиль" not in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # 6. Нет оплаты на вопрос о расписании
    r = run_scenario(
        "Нет оплаты на вопрос о расписании",
        "Когда проходят занятия?",
        checks=[
            ("Нет слова 'оплат'", lambda r: "оплат" not in r.draft_text.lower()),
            ("Нет слова 'стоимость'", lambda r: "стоимость" not in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # 7. «возможно» ≠ пауза
    r = run_scenario(
        "'возможно взять урок' ≠ пауза",
        "Добрый день. Подскажите пожалуйста если ребёнок не понимает одну тему по русскому возможно взять у вас урок?",
        checks=[
            ("State НЕ PAUSE", lambda r: r.stored_state != "PAUSE"),
            ("Нет 'подумайте'", lambda r: "подумайте" not in r.draft_text.lower()),
            ("Есть адекватный ответ", lambda r: "можно" in r.draft_text.lower() or "да" in r.draft_text.lower() or "урок" in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # 8. Нет дублирования 'удобно'
    r = run_scenario(
        "Нет дублирования 'удобно' в одном сообщении",
        "Здравствуйте, хочу записаться на ОГЭ по биологии",
        checks=[
            ("'удобно' максимум 1 раз", lambda r: r.draft_text.lower().count("удобно") <= 1),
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
    return total_passed == total_checks


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
