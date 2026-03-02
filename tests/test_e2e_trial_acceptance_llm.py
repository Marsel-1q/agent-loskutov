"""
E2E test with REAL LLM for trial acceptance context fix.
Tests the specific bug: client agrees to trial time + asks about Telegram/messenger.
Run: .venv/bin/python tests/test_e2e_trial_acceptance_llm.py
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
            PriceRow(raw_subject="История и обществознание ЕГЭ", price_text="Один урок 700 р.", exam_type="ЕГЭ"),
        ],
        schedule=[
            ScheduleItem(subject="История", time="18:15"),
            ScheduleItem(subject="Обществознание", time="17:00"),
        ],
        faq=[],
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
    print(f"  Meta trial_time: {result.meta.get('trial_time')}")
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


TRIAL_HISTORY = [
    ("in", "Здравствуйте, хочу подготовиться к ЕГЭ по истории. Я в 10 классе"),
    ("out_draft", "Здравствуйте! Предлагаю посетить бесплатный пробный урок. Удобно будет провести пробное во вторник в 18:15 по московскому времени?"),
]


def main():
    results = []

    # 1. ГЛАВНЫЙ БАГ: «Да, конечно. Можете дать телеграмм?»
    r = run_scenario(
        "БАГ-ФИК: 'Да, конечно. Можете дать телеграмм?' → принимает время",
        "Да, конечно. Можете дать свой телеграмм или другой удобный вам мессенджер?",
        state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
        history=TRIAL_HISTORY,
        checks=[
            ("trial_time = 18:15", lambda r: r.meta.get("trial_time") == "18:15"),
            ("Не застрял в INVITE_TRIAL", lambda r: r.stored_state != "INVITE_TRIAL"),
            ("НЕ спрашивает 'какое время удобно'", lambda r: "какое время" not in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # 2. Простое «Да» 
    r = run_scenario(
        "Простое 'Да' → принимает время", 
        "Да",
        state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
        history=TRIAL_HISTORY,
        checks=[
            ("trial_time = 18:15", lambda r: r.meta.get("trial_time") == "18:15"),
            ("Не застрял в INVITE_TRIAL", lambda r: r.stored_state != "INVITE_TRIAL"),
        ],
    )
    results.append(r)

    # 3. «Нет, не подходит» → НЕ принимает
    r = run_scenario(
        "'Нет, не подходит' → остаётся в INVITE_TRIAL / план Б",
        "Нет, не подходит это время",
        state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
        history=TRIAL_HISTORY,
        checks=[
            ("НЕ перешёл в ASK_ROLE", lambda r: r.stored_state != "ASK_ROLE"),
            ("Нет ложного trial_time", lambda r: r.meta.get("trial_time") is None or r.stored_state in ("INVITE_TRIAL", "DONE")),
        ],
    )
    results.append(r)

    # 4. Обычный первый запрос — не регрессия
    r = run_scenario(
        "Обычный запрос — регрессия не сломана",
        "Здравствуйте, хочу подготовиться к ЕГЭ по истории",
        checks=[
            ("Предлагает пробный", lambda r: "пробн" in r.draft_text.lower()),
            ("Конкретное время 18:15", lambda r: "18:15" in r.draft_text),
            ("НЕ спрашивает 'какое время удобно'", lambda r: "какое время" not in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # 5. Вопрос о цене в INVITE_TRIAL — регрессия
    r = run_scenario(
        "Вопрос о цене в INVITE_TRIAL — цена + пробное",
        "Сколько стоит занятие?",
        state="INVITE_TRIAL",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": False},
        checks=[
            ("Содержит цену (700)", lambda r: "700" in r.draft_text),
            ("Содержит пробное", lambda r: "пробн" in r.draft_text.lower()),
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
