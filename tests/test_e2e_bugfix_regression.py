"""
E2E tests with REAL LLM: regression verification after bug fixes.
Covers:
  - Bug 1: empty/wrong response after Plan B rejection
  - Bug 2: missing concrete trial time in INVITE_TRIAL
  - Edge cases and similar scenarios
Run: .venv/bin/python tests/test_e2e_bugfix_regression.py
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
            PriceRow(raw_subject="История и обществознание ЕГЭ", price_text="Один урок 700 р. Если берете сразу много занятий — 6990 р./мес за 16 уроков.", exam_type="ЕГЭ", subject="История и обществознание ЕГЭ"),
            PriceRow(raw_subject="История и обществознание ОГЭ", price_text="Один урок 600 р. Если берете сразу много занятий — 6490 р./мес за 16 уроков.", exam_type="ОГЭ", subject="История и обществознание ОГЭ"),
            PriceRow(raw_subject="Биология ЕГЭ", price_text="Один урок 600 р. Если берете сразу много — 6490 р./мес за 16 уроков.", exam_type="ЕГЭ", subject="Биология ЕГЭ"),
            PriceRow(raw_subject="Математика ЕГЭ", price_text="Один урок 700 р. — 7490 р./мес за 16 уроков.", exam_type="ЕГЭ", subject="Математика ЕГЭ"),
        ],
        schedule=[
            ScheduleItem(subject="История", time="10:30"),
            ScheduleItem(subject="Обществознание", time="17:00"),
            ScheduleItem(subject="Биология", time="15:40"),
            ScheduleItem(subject="Математика", time="16:30"),
        ],
        faq=[
            FAQItem(question="Как проходят занятия?", answer="Смешанный формат: вебинары в группе + индивидуальные занятия."),
            FAQItem(question="У вас онлайн-школа?", answer="Да, все занятия проходят онлайн через платформу МТС Линк."),
        ],
        templates={},
        links={},
        vk_links={"история": "https://vk.com/history_prep", "биология": "https://vk.com/bio_prep"},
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
        incoming, current_state=state, meta=meta, source="whatsapp",
        history=history,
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


# ────────────────────────────────────────────────────────
# History for trial scenarios
# ────────────────────────────────────────────────────────

TRIAL_HISTORY_HISTORY = [
    ("in", "Здравствуйте, хочу подготовиться к ЕГЭ по истории. 11 класс"),
    ("out_draft", "Здравствуйте! Предлагаю посетить бесплатный пробный урок, на котором расскажу, как проходят занятия.\n\nУдобно будет провести пробное в 10:30 по московскому времени?"),
]

PLAN_B_HISTORY = [
    ("in", "Здравствуйте, хочу подготовиться к ЕГЭ по истории"),
    ("out_draft", "Здравствуйте! Предлагаю посетить бесплатный пробный урок.\n\nУдобно будет провести пробное в 10:30 по московскому времени?"),
    ("in", "Нет, это время не подходит"),
    ("out_draft", "Хорошо, тогда у меня есть план Б. Я могу Вам отправить видео с презентацией курса. Это то, что я рассказываю в конце пробного урока. Так Вы сэкономите время. Что думаете?"),
]


def main():
    results = []

    # ═══════════════════════════════════════════════════
    # BUG 1 SCENARIOS: Empty/wrong response after Plan B
    # ═══════════════════════════════════════════════════

    # 1. Клиент пишет "Вечером напишу" после Plan B → не пустой, не "Что думаете?"
    r = run_scenario(
        "🔴 БАГ 1: 'Вечером напишу' после Plan B → паузный ответ",
        "Вечером напишу",
        state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True, "trial_plan_b_sent": True},
        history=PLAN_B_HISTORY,
        checks=[
            ("Ответ не пустой", lambda r: len(r.draft_text.strip()) > 0),
            ("Ответ не ‹Что думаете?› одиноко", lambda r: r.draft_text.strip() != "Что думаете?"),
            ("Содержит паузный ответ (определитесь/ждать/напишите)", lambda r:
                any(w in r.draft_text.lower() for w in ["определитесь", "ждать", "напишите", "буду ждать"])),
            ("Длина > 5 символов", lambda r: len(r.draft_text.strip()) > 5),
        ],
    )
    results.append(r)

    # 2. Клиент пишет "Нет" после Plan B → не пустой
    r = run_scenario(
        "🔴 БАГ 1: 'Нет' после Plan B → осмысленный ответ",
        "Нет",
        state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True, "trial_plan_b_sent": True},
        history=PLAN_B_HISTORY,
        checks=[
            ("Ответ не пустой", lambda r: len(r.draft_text.strip()) > 0),
            ("Ответ не ‹Что думаете?› одиноко", lambda r: r.draft_text.strip() != "Что думаете?"),
            ("Длина > 5 символов", lambda r: len(r.draft_text.strip()) > 5),
        ],
    )
    results.append(r)

    # 3. Клиент пишет "Подумаю" на любом этапе → корректный PAUSE
    r = run_scenario(
        "🔴 БАГ 1: 'Подумаю' → PAUSE с осмысленным ответом",
        "Подумаю",
        state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
        history=TRIAL_HISTORY_HISTORY,
        checks=[
            ("State → PAUSE", lambda r: r.stored_state == "PAUSE" or "определитесь" in r.draft_text.lower()),
            ("Ответ не пустой", lambda r: len(r.draft_text.strip()) > 0),
            ("Содержит паузный ответ", lambda r:
                any(w in r.draft_text.lower() for w in ["определитесь", "подумайте", "ждать", "напишите"])),
        ],
    )
    results.append(r)

    # 4. Клиент пишет "Спрошу у мужа и напишу" → PAUSE
    r = run_scenario(
        "🔴 БАГ 1: 'Спрошу у мужа и напишу' → PAUSE",
        "Спрошу у мужа и напишу",
        state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
        history=TRIAL_HISTORY_HISTORY,
        checks=[
            ("Ответ не пустой", lambda r: len(r.draft_text.strip()) > 0),
            ("Содержит паузный ответ", lambda r:
                any(w in r.draft_text.lower() for w in ["определитесь", "ждать", "напишите", "буду ждать"])),
            ("НЕ предлагает другое время", lambda r: "какое время" not in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # ═══════════════════════════════════════════════════
    # BUG 2 SCENARIOS: Missing concrete trial time
    # ═══════════════════════════════════════════════════

    # 5. Первый запрос — всегда конкретное время
    r = run_scenario(
        "🔵 БАГ 2: Первый запрос → конкретное время (история)",
        "Здравствуйте, хочу подготовиться к ЕГЭ по истории",
        checks=[
            ("Предлагает пробный урок", lambda r: "пробн" in r.draft_text.lower()),
            ("Есть конкретное время (10:30)", lambda r: "10:30" in r.draft_text),
            ("Формат 'Удобно будет провести пробное'", lambda r: "удобно будет провести пробное" in r.draft_text.lower()),
            ("НЕ спрашивает 'какое время удобно'", lambda r: "какое время" not in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # 6. Первый запрос — биология (другой предмет)
    r = run_scenario(
        "🔵 БАГ 2: Первый запрос → конкретное время (биология)",
        "Нужна подготовка к ЕГЭ по биологии",
        checks=[
            ("Предлагает пробный", lambda r: "пробн" in r.draft_text.lower()),
            ("Есть конкретное время (15:40)", lambda r: "15:40" in r.draft_text),
            ("НЕ спрашивает 'какое время удобно'", lambda r: "какое время" not in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # 7. Клиент спрашивает цену + первое приглашение → и цена, и время
    r = run_scenario(
        "🔵 БАГ 2: Вопрос о цене + INVITE_TRIAL → цена + конкретное время",
        "Сколько стоит подготовка?",
        state="ASK_EXAM_TYPE",
        meta={"exam_type": "ЕГЭ", "subject": "история"},
        checks=[
            ("Содержит цену (700)", lambda r: "700" in r.draft_text),
            ("Предлагает пробный", lambda r: "пробн" in r.draft_text.lower()),
            ("Есть конкретное время (10:30)", lambda r: "10:30" in r.draft_text),
            ("НЕ 'какое время удобно'", lambda r: "какое время" not in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # 8. FAQ + INVITE_TRIAL → и FAQ-ответ, и конкретное время
    r = run_scenario(
        "🔵 БАГ 2: FAQ 'Как проходят занятия?' + INVITE_TRIAL → ответ + время",
        "Как проходят занятия?",
        state="ASK_EXAM_TYPE",
        meta={"exam_type": "ОГЭ", "subject": "история"},
        checks=[
            ("Отвечает на FAQ (онлайн/вебинар/формат)", lambda r:
                any(w in r.draft_text.lower() for w in ["онлайн", "вебинар", "формат", "смешанн"])),
            ("Предлагает пробный", lambda r: "пробн" in r.draft_text.lower()),
            ("Есть конкретное время (10:30)", lambda r: "10:30" in r.draft_text),
        ],
    )
    results.append(r)

    # ═══════════════════════════════════════════════════
    # REGRESSION SCENARIOS: проверяем что ничего не сломали
    # ═══════════════════════════════════════════════════

    # 9. Клиент соглашается на время → ASK_ROLE
    r = run_scenario(
        "⚪ РЕГРЕССИЯ: 'Да, давайте' → принимает время",
        "Да, давайте",
        state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
        history=TRIAL_HISTORY_HISTORY,
        checks=[
            ("trial_time = 10:30", lambda r: r.meta.get("trial_time") == "10:30"),
            ("Перешёл в ASK_ROLE", lambda r: r.stored_state == "ASK_ROLE"),
            ("Спрашивает родитель/ученик", lambda r: "родител" in r.draft_text.lower() or "ученик" in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # 10. Клиент указывает другое время → не принимает, Plan B or PAUSE
    r = run_scenario(
        "⚪ РЕГРЕССИЯ: 'У ребёнка школа до 15, не подходит' → Plan B / PAUSE",
        "У ребёнка школа до 15, 10:30 не подходит",
        state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
        history=TRIAL_HISTORY_HISTORY,
        checks=[
            ("НЕ перешёл в ASK_ROLE", lambda r: r.stored_state != "ASK_ROLE"),
            ("Осмысленный ответ (не пустой)", lambda r: len(r.draft_text.strip()) > 5),
        ],
    )
    results.append(r)

    # 11. Нет комплиментов
    r = run_scenario(
        "⚪ РЕГРЕССИЯ: Без комплиментов и лести",
        "Добрый день, хочу заранее подготовить ребенка к ЕГЭ по истории",
        checks=[
            ("Нет 'Отлично, что Вы заранее'", lambda r: "отлично, что" not in r.draft_text.lower()),
            ("Нет 'Замечательно'", lambda r: "замечательно" not in r.draft_text.lower()),
            ("Предлагает пробный", lambda r: "пробн" in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # 12. Краткость ответа
    r = run_scenario(
        "⚪ РЕГРЕССИЯ: Краткость — ответ < 500 символов",
        "Здравствуйте, нужен репетитор по истории ЕГЭ",
        checks=[
            ("Краткий ответ (< 500 символов)", lambda r: len(r.draft_text) < 500),
            ("Предлагает пробный", lambda r: "пробн" in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # 13. «возможно» ≠ пауза
    r = run_scenario(
        "⚪ РЕГРЕССИЯ: 'возможно взять урок' ≠ пауза",
        "Подскажите пожалуйста если ребёнок не понимает одну тему по истории возможно взять у вас урок?",
        checks=[
            ("State НЕ PAUSE", lambda r: r.stored_state != "PAUSE"),
            ("Нет 'подумайте' / 'определитесь'", lambda r: "подумайте" not in r.draft_text.lower() and "определитесь" not in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # 14. Цена не выдумана
    r = run_scenario(
        "⚪ РЕГРЕССИЯ: Цена из таблицы, не выдумана",
        "Сколько стоит подготовка к ЕГЭ по биологии?",
        state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "биология", "trial_invite_sent": True},
        checks=[
            ("Содержит реальную цену (600)", lambda r: "600" in r.draft_text),
            ("НЕ содержит выдуманную цену 1700", lambda r: "1700" not in r.draft_text),
        ],
    )
    results.append(r)

    # 15. Полный фуннел: запрос → пробный → согласие → роль → VK
    print(f"\n{'='*70}")
    print("📋 ⚪ РЕГРЕССИЯ: Полный фуннел (3 шага)")
    print(f"{'='*70}")
    
    llm = _make_llm()
    kb = _kb()
    orch = DialogOrchestrator(kb_service=_StubKB(kb), llm_service=llm, llm_rewrite_funnel_enabled=True)
    
    # Step 1: first contact
    step1 = orch.generate_draft("Хочу подготовиться к ЕГЭ по истории", current_state="NEW", meta={}, source="whatsapp")
    print(f"  Шаг 1 — Клиент: Хочу подготовиться к ЕГЭ по истории")
    print(f"  State: NEW → {step1.stored_state}")
    for line in step1.draft_text.split("\n"):
        print(f"    │ {line}")
    
    # Step 2: agree
    step2 = orch.generate_draft(
        "Да, давайте",
        current_state=step1.stored_state,
        meta=step1.meta,
        source="whatsapp",
        history=[
            ("in", "Хочу подготовиться к ЕГЭ по истории"),
            ("out_draft", step1.draft_text),
        ],
    )
    print(f"\n  Шаг 2 — Клиент: Да, давайте")
    print(f"  State: {step1.stored_state} → {step2.stored_state}")
    for line in step2.draft_text.split("\n"):
        print(f"    │ {line}")
    
    # Step 3: role
    step3 = orch.generate_draft(
        "Я родитель",
        current_state=step2.stored_state,
        meta=step2.meta,
        source="whatsapp",
        history=[
            ("in", "Хочу подготовиться к ЕГЭ по истории"),
            ("out_draft", step1.draft_text),
            ("in", "Да, давайте"),
            ("out_draft", step2.draft_text),
        ],
    )
    print(f"\n  Шаг 3 — Клиент: Я родитель")
    print(f"  State: {step2.stored_state} → {step3.stored_state}")
    for line in step3.draft_text.split("\n"):
        print(f"    │ {line}")
    print()
    
    funnel_passed = 0
    funnel_total = 5
    if _check("Step 1: INVITE_TRIAL", step1.stored_state == "INVITE_TRIAL"): funnel_passed += 1
    if _check("Step 1: конкретное время", "10:30" in step1.draft_text): funnel_passed += 1
    if _check("Step 2: ASK_ROLE", step2.stored_state == "ASK_ROLE"): funnel_passed += 1
    if _check("Step 3: DONE + VK link", step3.stored_state == "DONE" and "vk.com" in step3.draft_text): funnel_passed += 1
    if _check("Step 3: vk_link_sent", step3.meta.get("vk_link_sent") is True): funnel_passed += 1
    results.append({"passed": funnel_passed, "total": funnel_total})

    # ═══════════════════════════════════════════════════
    # ИТОГО
    # ═══════════════════════════════════════════════════
    print(f"\n{'='*70}")
    print("📊 ИТОГИ")
    print(f"{'='*70}")
    total_passed = sum(r["passed"] for r in results)
    total_checks = sum(r["total"] for r in results)
    print(f"  Сценариев: {len(results)}")
    print(f"  Проверок пройдено: {total_passed}/{total_checks}")
    if total_passed == total_checks:
        print(f"  {PASS} ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ!")
    else:
        failed = total_checks - total_passed
        print(f"  {FAIL} Непройденных проверок: {failed}")
    return total_passed == total_checks


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
