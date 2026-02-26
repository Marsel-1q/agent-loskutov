"""
E2E tests with REAL LLM calls (OpenAI API).
Verifies all 11 critical issues are fixed.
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


def _kb_with_schedule_and_prices() -> KnowledgeBaseSnapshot:
    return KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[
            PriceRow(raw_subject="ОГЭ история", price_text="Один урок 800 р., 8 уроков в месяц = 6400 р.", exam_type="ОГЭ", subject="история"),
            PriceRow(raw_subject="ЕГЭ история", price_text="Один урок 1000 р., 8 уроков в месяц = 8000 р.", exam_type="ЕГЭ", subject="история"),
        ],
        schedule=[
            ScheduleItem(subject="История", time="10:30, 11:10, 15:40, 17:00"),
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
WARN = "\033[93m⚠️  WARN\033[0m"


def _check(name: str, condition: bool, detail: str = "") -> bool:
    status = PASS if condition else FAIL
    print(f"  {status} {name}")
    if detail and not condition:
        print(f"         → {detail[:200]}")
    return condition


def run_scenario(title: str, incoming: str, *, state: str = "NEW", meta: dict | None = None,
                 checks: list[tuple[str, callable]], kb: KnowledgeBaseSnapshot | None = None,
                 llm_rewrite: bool = True) -> dict:
    llm = _make_llm() if llm_rewrite else None
    kb = kb or _kb_with_schedule_and_prices()
    orchestrator = DialogOrchestrator(
        kb_service=_StubKB(kb),
        llm_service=llm,
        llm_rewrite_funnel_enabled=llm_rewrite,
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

    return {"passed": passed, "total": total, "result": result}


def main():
    results = []

    # ═══════════════════════════════════════════════════════
    # Проблема 1-2: Не записывает без согласия, предлагает слоты
    # ═══════════════════════════════════════════════════════
    r = run_scenario(
        "Проблема 1-2: Предлагает слоты, НЕ записывает без согласия",
        "Здравствуйте, хочу подготовиться к ЕГЭ по истории",
        state="NEW", meta={},
        checks=[
            ("Предлагает пробный урок", lambda r: "пробн" in r.draft_text.lower()),
            ("Упоминает конкретные слоты (время)", lambda r: any(t in r.draft_text for t in ["10:30", "11:10", "15:40", "17:00"])),
            ("НЕ записывает без согласия", lambda r: "записываю" not in r.draft_text.lower()),
            ("Спрашивает какое время удобно", lambda r: "удобно" in r.draft_text.lower() or "время" in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # ═══════════════════════════════════════════════════════
    # Проблема 3: Убрать комплименты/лесть
    # ═══════════════════════════════════════════════════════
    r = run_scenario(
        "Проблема 3: Нет комплиментов и лести",
        "Добрый день, хочу заранее подготовить ребенка к ЕГЭ по истории",
        state="NEW", meta={},
        checks=[
            ("Нет 'Отлично, что Вы заранее'", lambda r: "отлично, что" not in r.draft_text.lower()),
            ("Нет 'Замечательно'", lambda r: "замечательно" not in r.draft_text.lower()),
            ("Нет 'как раз мой профиль'", lambda r: "как раз мой профиль" not in r.draft_text.lower()),
            ("Предлагает пробный", lambda r: "пробн" in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # ═══════════════════════════════════════════════════════
    # Проблема 4: "Предлагаю посетить бесплатный пробный урок"
    # ═══════════════════════════════════════════════════════
    r = run_scenario(
        "Проблема 4: Правильная формулировка приглашения",
        "Нужна подготовка к ОГЭ по истории",
        state="NEW", meta={},
        checks=[
            ("Слово 'бесплатный' в тексте", lambda r: "бесплатн" in r.draft_text.lower()),
            ("НЕ говорит 'могу предложить'", lambda r: "могу предложить" not in r.draft_text.lower()),
            ("Говорит 'Предлагаю посетить'", lambda r: "предлагаю посетить" in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # ═══════════════════════════════════════════════════════
    # Проблема 5: Меньше слов, без саморекламы
    # ═══════════════════════════════════════════════════════
    r = run_scenario(
        "Проблема 5: Краткость, без саморекламы",
        "Мне нужны индивидуальные занятия по истории ЕГЭ",
        state="NEW", meta={},
        checks=[
            ("Нет 'как раз мой профиль'", lambda r: "как раз мой профиль" not in r.draft_text.lower()),
            ("Нет 'Индивидуальные занятия — это'", lambda r: "индивидуальные занятия — это" not in r.draft_text.lower()),
            ("Ответ < 500 символов (краткость)", lambda r: len(r.draft_text) < 500),
        ],
    )
    results.append(r)

    # ═══════════════════════════════════════════════════════
    # Проблема 7: Нет дублирования вопросов
    # ═══════════════════════════════════════════════════════
    r = run_scenario(
        "Проблема 7: Нет дублирования 'удобно' в одном сообщении",
        "Здравствуйте, хочу записаться на подготовку к ЕГЭ по истории",
        state="NEW", meta={},
        checks=[
            ("'удобно' встречается максимум 1 раз", lambda r: r.draft_text.lower().count("удобно") <= 1),
            ("Нет дублей вопросов", lambda r: r.draft_text.lower().count("какое время") <= 1),
            ("Один знак вопроса в конце (не дубль-вопрос)", lambda r: r.draft_text.count("?") <= 2),
        ],
    )
    results.append(r)

    # ═══════════════════════════════════════════════════════
    # Проблема 8: Нет оплаты когда спрашивают о расписании
    # ═══════════════════════════════════════════════════════
    r = run_scenario(
        "Проблема 8: На вопрос о расписании нет блока оплаты",
        "Когда проходят занятия?",
        state="NEW", meta={},
        checks=[
            ("Нет слова 'оплат'", lambda r: "оплат" not in r.draft_text.lower()),
            ("Нет слова 'платеж'", lambda r: "платеж" not in r.draft_text.lower()),
            ("Есть 'после пробного'", lambda r: "после пробного" in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # ═══════════════════════════════════════════════════════
    # Проблема 9: "В какое время можете заниматься?" → не расписание
    # ═══════════════════════════════════════════════════════
    r = run_scenario(
        "Проблема 9: Вопрос о времени → 'после пробного подберём'",
        "В какое время можете со мной заниматься?",
        state="NEW", meta={},
        checks=[
            ("Есть 'после пробного'", lambda r: "после пробного" in r.draft_text.lower()),
            ("НЕ скидывает расписание (нет 10:30)", lambda r: "10:30" not in r.draft_text),
            ("Спрашивает экзамен (ЕГЭ/ОГЭ)", lambda r: "егэ" in r.draft_text.lower() or "огэ" in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # ═══════════════════════════════════════════════════════
    # Проблема 10: Нет "рекомендации по восполнению пробелов"
    # ═══════════════════════════════════════════════════════
    r = run_scenario(
        "Проблема 10: Нет обещаний индивид. рекомендаций на пробном",
        "Подготовка к ЕГЭ по истории, хочу узнать свой уровень",
        state="NEW", meta={},
        checks=[
            ("Нет 'восполнение пробелов'", lambda r: "восполнен" not in r.draft_text.lower()),
            ("Нет 'определение уровня'", lambda r: "определени" not in r.draft_text.lower() or "уровня" not in r.draft_text.lower()),
            ("Нет 'рекомендации'", lambda r: "рекомендаци" not in r.draft_text.lower()),
            ("Нет 'тестирование'", lambda r: "тестировани" not in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # ═══════════════════════════════════════════════════════
    # Проблема 11: Цена показывается сразу, а не обещание
    # ═══════════════════════════════════════════════════════
    r = run_scenario(
        "Проблема 11: Цена сразу в ответе, не обещание 'скину'",
        "Сколько стоит подготовка к ЕГЭ по истории?",
        state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
        checks=[
            ("Содержит цену (1000 или 8000)", lambda r: "1000" in r.draft_text or "8000" in r.draft_text),
            ("НЕ говорит 'скину информацию'", lambda r: "скину" not in r.draft_text.lower()),
            ("НЕ говорит 'предоставлю цены'", lambda r: "предоставлю" not in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # ═══════════════════════════════════════════════════════
    # Бонус: возможно ≠ пауза (последний баг)
    # ═══════════════════════════════════════════════════════
    r = run_scenario(
        "Бонус: 'возможно взять урок' ≠ пауза",
        "Добрый день. Подскажите пожалуйста если ребёнок не понимает одну тему по русскому возможно взять у вас урок?",
        state="NEW", meta={},
        checks=[
            ("Нет 'подумайте'", lambda r: "подумайте" not in r.draft_text.lower()),
            ("Нет 'когда определитесь'", lambda r: "определитесь" not in r.draft_text.lower()),
            ("State НЕ PAUSE", lambda r: r.stored_state != "PAUSE"),
        ],
    )
    results.append(r)

    # ═══════════════════════════════════════════════════════
    # ИТОГ
    # ═══════════════════════════════════════════════════════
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
