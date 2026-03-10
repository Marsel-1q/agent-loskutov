"""
E2E test for global unavailability detection with REAL LLM.
Tests: 'busy all week' → immediate Plan B, specific slot rejection → rotation.
Run: .venv/bin/python tests/test_global_unavailability.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

from assistant_loskutov.dialog.orchestrator import DialogOrchestrator
from assistant_loskutov.kb.models import KnowledgeBaseSnapshot, PriceRow, ScheduleItem
from assistant_loskutov.llm.openai_service import OpenAIConfig, OpenAIService


PASS = "\033[92m✅ PASS\033[0m"
FAIL = "\033[91m❌ FAIL\033[0m"
INFO = "\033[94mℹ️\033[0m"


def _check(name: str, condition: bool, detail: str = "") -> bool:
    status = PASS if condition else FAIL
    print(f"  {status} {name}")
    if detail and not condition:
        print(f"         → {detail[:200]}")
    return condition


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


def _kb_two_slots() -> KnowledgeBaseSnapshot:
    """KB with 2 history slots on different days."""
    return KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[
            PriceRow(raw_subject="История ЕГЭ", price_text="700 р.", exam_type="ЕГЭ"),
        ],
        schedule=[
            ScheduleItem(subject="История", day_of_week="четверг", time="10:30"),
            ScheduleItem(subject="История", day_of_week="среда", time="12:00"),
        ],
        faq=[],
        templates={},
        links={},
        vk_links={"история": "https://vk.com/history_prep"},
    )


_HISTORY_AFTER_PROPOSAL = [
    ("in", "Здравствуйте, хочу подготовиться к ЕГЭ по истории"),
    ("out_draft", "Здравствуйте! Предлагаю посетить бесплатный пробный урок. Удобно будет провести пробное в четверг в 10:30 по московскому времени?"),
]


def _print_turn(n: int, client_msg: str, result):
    print(f"\n  Turn {n}:")
    print(f"  Клиент: {client_msg}")
    print(f"  State: → {result.stored_state}")
    print(f"  LLM used: {result.llm_used}")
    print(f"  Meta: plan_b_sent={result.meta.get('trial_plan_b_sent')}, "
          f"slots_proposed={result.meta.get('trial_slots_proposed_count')}")
    for line in result.draft_text.split("\n"):
        print(f"    │ {line}")


def run_scenario(title, incoming, *, kb=None, state="INVITE_TRIAL", meta=None, history=None,
                 checks):
    llm = _make_llm()
    orchestrator = DialogOrchestrator(
        kb_service=_StubKB(kb or _kb_two_slots()),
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
    print(f"  LLM used: {result.llm_used}")
    print(f"  Meta plan_b_sent: {result.meta.get('trial_plan_b_sent')}")
    print(f"  Meta slots_proposed: {result.meta.get('trial_slots_proposed_count')}")
    print(f"  Draft:\n")
    for line in result.draft_text.split("\n"):
        print(f"    │ {line}")
    print()

    passed = total = 0
    for check_name, check_fn in checks:
        total += 1
        if _check(check_name, check_fn(result)):
            passed += 1
    return {"passed": passed, "total": total}


def main():
    results = []

    # 1. GLOBAL: "Всю неделю занят" → immediate Plan B
    r = run_scenario(
        "GLOBAL: 'Всю неделю занят' → сразу Plan B",
        "Всю неделю занят, не получится никак",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True,
              "trial_slots_proposed_count": 1},
        history=_HISTORY_AFTER_PROPOSAL,
        checks=[
            ("Plan B sent", lambda r: r.meta.get("trial_plan_b_sent") is True),
            ("Содержит план Б текст", lambda r: "план б" in r.draft_text.lower() or "видео" in r.draft_text.lower() or "презентац" in r.draft_text.lower()),
        ],
    )
    results.append(r)

    # 2. GLOBAL: "Эту неделю не могу никак" → immediate Plan B
    r = run_scenario(
        "GLOBAL: 'Эту неделю не могу никак' → сразу Plan B",
        "Эту неделю не могу никак, у ребёнка олимпиада",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True,
              "trial_slots_proposed_count": 1},
        history=_HISTORY_AFTER_PROPOSAL,
        checks=[
            ("Plan B sent", lambda r: r.meta.get("trial_plan_b_sent") is True),
        ],
    )
    results.append(r)

    # 3. GLOBAL: "В ближайшее время не получится" → immediate Plan B
    r = run_scenario(
        "GLOBAL: 'В ближайшее время не получится' → сразу Plan B",
        "В ближайшее время не получится, мы сейчас в отъезде",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True,
              "trial_slots_proposed_count": 1},
        history=_HISTORY_AFTER_PROPOSAL,
        checks=[
            ("Plan B sent", lambda r: r.meta.get("trial_plan_b_sent") is True),
        ],
    )
    results.append(r)

    # 4. SPECIFIC: "Нет, 10:30 не подходит" → slot rotation (NOT Plan B immediately)
    r = run_scenario(
        "SPECIFIC: 'Нет, 10:30 не подходит' → ротация слотов, НЕ Plan B",
        "Нет, 10:30 не подходит, слишком рано",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True,
              "trial_slots_proposed_count": 1},
        history=_HISTORY_AFTER_PROPOSAL,
        checks=[
            ("Plan B NOT sent (slot rotation)", lambda r: r.meta.get("trial_plan_b_sent") is not True),
            ("Slots proposed > 1 (rotated)", lambda r: int(r.meta.get("trial_slots_proposed_count", 0)) > 1),
        ],
    )
    results.append(r)

    # 5. BORDERLINE: "А пораньше можно?" — could be specific or global depending on LLM
    r = run_scenario(
        "BORDERLINE: 'А пораньше можно?' → rotation OR Plan B (both acceptable)",
        "А пораньше можно?",
        meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True,
              "trial_slots_proposed_count": 1},
        history=_HISTORY_AFTER_PROPOSAL,
        checks=[
            ("Rotated OR Plan B (either is OK)", lambda r: (
                int(r.meta.get("trial_slots_proposed_count", 0)) > 1
                or r.meta.get("trial_plan_b_sent") is True
            )),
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
