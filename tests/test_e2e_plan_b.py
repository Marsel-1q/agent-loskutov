"""
E2E test for LLM-based trial time classification (Plan B scenarios).
Tests that when the client doesn't accept the proposed time, the agent triggers Plan B.
Run: .venv/bin/python tests/test_e2e_plan_b.py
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
        ],
        schedule=[
            ScheduleItem(subject="Биология", time="15:40"),
            ScheduleItem(subject="История", time="10:30"),
        ],
        faq=[],
        templates={},
        links={},
        vk_links={"биология": "https://vk.com/bio_prep"},
    )


PASS = "\033[92m✅ PASS\033[0m"
FAIL = "\033[91m❌ FAIL\033[0m"


def _check(name: str, condition: bool, detail: str = "") -> bool:
    status = PASS if condition else FAIL
    print(f"  {status} {name}")
    if detail and not condition:
        print(f"         → {detail[:200]}")
    return condition


def run_scenario(title: str, incoming: str, *, state: str = "INVITE_TRIAL", meta: dict | None = None,
                 history: list | None = None,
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
    print(f"  Meta: trial_time_not_suitable={result.meta.get('trial_time_not_suitable')}", end="")
    print(f"  trial_plan_b_sent={result.meta.get('trial_plan_b_sent')}")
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


# History simulating the agent already proposed 15:40
_HISTORY_AFTER_PROPOSAL = [
    ("in", "Здравствуйте, хочу подготовиться к ЕГЭ по биологии"),
    ("out_draft", "Здравствуйте! Предлагаю посетить бесплатный пробный урок, на котором расскажу, как проходят занятия.\n\nУдобно будет провести пробное в 15:40 по московскому времени?"),
]


def main():
    results = []

    # 1. Клиент указывает время ВНЕ слотов
    r = run_scenario(
        "Клиент: 'могу до 12:30 и после 19:00' → Plan B",
        "Так как сейчас школа я могу до 12:30 и после 19:00",
        meta={"exam_type": "ЕГЭ", "subject": "биология", "trial_invite_sent": True},
        history=_HISTORY_AFTER_PROPOSAL,
        checks=[
            ("Содержит 'план Б' или 'видео' или 'презентац'",
             lambda r: any(w in r.draft_text.lower() for w in ["план б", "видео", "презентац"])),
            ("НЕ предлагает другое время",
             lambda r: "свободные слоты" not in r.draft_text.lower()),
            ("meta.trial_time_not_suitable == 'yes'",
             lambda r: r.meta.get("trial_time_not_suitable") == "yes"),
        ],
    )
    results.append(r)

    # 2. Клиент говорит "не могу в это время"
    r = run_scenario(
        "Клиент: 'не могу в это время' → Plan B",
        "Не, не получится в это время, у ребенка кружок",
        meta={"exam_type": "ЕГЭ", "subject": "биология", "trial_invite_sent": True},
        history=_HISTORY_AFTER_PROPOSAL,
        checks=[
            ("Содержит 'план Б' или 'видео' или 'презентац'",
             lambda r: any(w in r.draft_text.lower() for w in ["план б", "видео", "презентац"])),
            ("meta.trial_time_not_suitable == 'yes'",
             lambda r: r.meta.get("trial_time_not_suitable") == "yes"),
        ],
    )
    results.append(r)

    # 3. Клиент просит другой день
    r = run_scenario(
        "Клиент: 'а во вторник можно?' → Plan B",
        "А во вторник можно?",
        meta={"exam_type": "ЕГЭ", "subject": "биология", "trial_invite_sent": True},
        history=_HISTORY_AFTER_PROPOSAL,
        checks=[
            ("Содержит 'план Б' или 'видео' или 'презентац'",
             lambda r: any(w in r.draft_text.lower() for w in ["план б", "видео", "презентац"])),
            ("meta.trial_time_not_suitable == 'yes'",
             lambda r: r.meta.get("trial_time_not_suitable") == "yes"),
        ],
    )
    results.append(r)

    # 4. Клиент СОГЛАШАЕТСЯ — НЕ должен быть Plan B
    r = run_scenario(
        "Клиент: 'да, подходит' → НЕТ Plan B",
        "Да, давайте в 15:40",
        meta={"exam_type": "ЕГЭ", "subject": "биология", "trial_invite_sent": True},
        history=_HISTORY_AFTER_PROPOSAL,
        checks=[
            ("НЕ содержит 'план Б'", lambda r: "план б" not in r.draft_text.lower()),
            ("НЕ содержит 'презентац'", lambda r: "презентац" not in r.draft_text.lower()),
            ("meta.trial_time_not_suitable != 'yes'",
             lambda r: r.meta.get("trial_time_not_suitable") != "yes"),
        ],
    )
    results.append(r)

    # 5. Клиент просит пораньше
    r = run_scenario(
        "Клиент: 'а пораньше можно?' → Plan B",
        "А пораньше можно?",
        meta={"exam_type": "ЕГЭ", "subject": "биология", "trial_invite_sent": True},
        history=_HISTORY_AFTER_PROPOSAL,
        checks=[
            ("Содержит 'план Б' или 'видео' или 'презентац'",
             lambda r: any(w in r.draft_text.lower() for w in ["план б", "видео", "презентац"])),
        ],
    )
    results.append(r)

    # 6. Клиент спрашивает о цене (НЕ ответ на время) — не Plan B
    r = run_scenario(
        "Клиент: 'Сколько стоит?' → НЕ Plan B (другая тема)",
        "А сколько стоит подготовка?",
        meta={"exam_type": "ЕГЭ", "subject": "биология", "trial_invite_sent": True},
        history=_HISTORY_AFTER_PROPOSAL,
        checks=[
            ("НЕ содержит 'план б'", lambda r: "план б" not in r.draft_text.lower()),
            ("Содержит цену (600)", lambda r: "600" in r.draft_text),
        ],
    )
    results.append(r)

    # ИТОГ
    print(f"\n{'='*70}")
    print("📊 ИТОГИ (Plan B)")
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
