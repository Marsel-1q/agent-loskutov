"""
E2E test: fetches LIVE schedule from Google Sheets, then verifies
the agent proposes correct times for each subject.
Run: .venv/bin/python tests/test_live_schedule_slots.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

from assistant_loskutov.kb.service import KnowledgeBaseService
from assistant_loskutov.dialog.orchestrator import DialogOrchestrator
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


def main():
    # 1. Fetch LIVE schedule from Google Sheets
    print(f"\n{'='*70}")
    print("📋 ШАГИ: загрузка ЖИВОГО расписания из Google Sheets")
    print(f"{'='*70}")

    from assistant_loskutov.core.settings import get_settings
    settings = get_settings()
    kb_service = KnowledgeBaseService(spreadsheet_id=settings.kb_spreadsheet_id)
    snapshot = kb_service.get_snapshot()

    print(f"\n  {INFO} Загружено {len(snapshot.schedule)} слотов из листа 'Расписание':\n")
    for item in snapshot.schedule:
        day = getattr(item, "day_of_week", "?")
        print(f"    • {(item.subject or '?'):20s}  {day:15s}  {item.time}")

    # Build expected times per subject (lowercased)
    subject_times: dict[str, list[str]] = {}
    for item in snapshot.schedule:
        subj = item.subject.strip().lower()
        subject_times.setdefault(subj, []).append(item.time.strip())

    print(f"\n  {INFO} Предметы и слоты: {subject_times}")

    # 2. For each subject, simulate a client asking about trial
    llm = OpenAIService(
        OpenAIConfig(
            api_key=os.environ["OPENAI_API_KEY"],
            model=os.environ.get("OPENAI_MODEL", "gpt-4o"),
            base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            timeout_seconds=float(os.environ.get("OPENAI_TIMEOUT_SECONDS", "60")),
        )
    )

    class _LiveKB:
        def get_snapshot(self):
            return snapshot

    # Test scenarios: subject → (exam_type, client message)
    scenarios = [
        ("история", "ЕГЭ", "Здравствуйте, хочу подготовиться к ЕГЭ по истории"),
        ("обществознание", "ЕГЭ", "Здравствуйте, мне нужна подготовка к ЕГЭ по обществознанию"),
        ("математика", "ЕГЭ", "Здравствуйте, готовлюсь к ЕГЭ по математике профиль"),
        ("русский язык", "ОГЭ", "Здравствуйте, нужна подготовка к ОГЭ по русскому языку"),
        ("биология", "ЕГЭ", "Здравствуйте, хочу подготовиться к ЕГЭ по биологии"),
        ("литература", "ЕГЭ", "Здравствуйте, нужна подготовка к ЕГЭ по литературе"),
        ("физика", "ЕГЭ", "Здравствуйте, готовлюсь к ЕГЭ по физике"),
    ]

    results = []
    for subject, exam_type, client_msg in scenarios:
        if subject not in subject_times:
            print(f"\n  {INFO} Пропускаю {subject} — нет слотов в расписании")
            continue

        valid_times = subject_times[subject]
        meta = {"exam_type": exam_type, "subject": subject}
        if subject == "математика":
            meta["math_level"] = "профиль"

        orch = DialogOrchestrator(
            kb_service=_LiveKB(),
            llm_service=llm,
            llm_rewrite_funnel_enabled=True,
        )

        result = orch.generate_draft(
            client_msg, current_state="NEW", meta=meta, source="whatsapp", history=[],
        )

        print(f"\n{'='*70}")
        print(f"📋 {subject.upper()} ({exam_type})")
        print(f"{'='*70}")
        print(f"  Клиент: {client_msg}")
        print(f"  State: → {result.stored_state}")
        print(f"  LLM used: {result.llm_used}")
        print(f"  Допустимые слоты: {valid_times}")
        print(f"  Draft:\n")
        for line in result.draft_text.split("\n"):
            print(f"    │ {line}")
        print()

        # Check: any time in draft_text must be from valid_times
        import re
        _RE_TIME = re.compile(r"\b([01]?\d|2[0-3])\s*[:.]\s*([0-5]\d)\b")
        found_times = []
        for match in _RE_TIME.finditer(result.draft_text):
            h, m = int(match.group(1)), int(match.group(2))
            found_times.append(f"{h:02d}:{m:02d}")

        passed = total = 0
        total += 1
        if _check(
            f"Время в draft ({found_times}) ⊆ допустимые ({valid_times})",
            all(t in valid_times for t in found_times) if found_times else True,
            f"Найдено недопустимое время! found={found_times}, valid={valid_times}",
        ):
            passed += 1

        total += 1
        if _check(
            "Draft содержит хотя бы одно время",
            len(found_times) > 0,
            f"Нет времени в draft: {result.draft_text[:100]}",
        ):
            passed += 1

        results.append({"subject": subject, "passed": passed, "total": total,
                        "found_times": found_times, "valid_times": valid_times})

    # ИТОГ
    print(f"\n{'='*70}")
    print("📊 ИТОГИ")
    print(f"{'='*70}")
    total_passed = sum(r["passed"] for r in results)
    total_checks = sum(r["total"] for r in results)
    print(f"  Пройдено: {total_passed}/{total_checks}")
    for r in results:
        status = PASS if r["passed"] == r["total"] else FAIL
        print(f"  {status} {r['subject']:20s} → предложено: {r['found_times']}, допустимо: {r['valid_times']}")
    if total_passed == total_checks:
        print(f"\n  {PASS} ВСЕ ПРЕДМЕТЫ ПРЕДЛАГАЮТ ПРАВИЛЬНЫЕ СЛОТЫ!")
    else:
        print(f"\n  {FAIL} Есть предметы с неправильными слотами!")
    return total_passed == total_checks


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
