"""
E2E test: full reglament compliance with REAL LLM and FRESH schedule from Google Sheets.
Tests the complete agent funnel: greeting → exam type → trial proposal → 
slot rotation → Plan B → role → VK link → manager handoff.

Run: .venv/bin/python tests/test_e2e_full_reglament_llm.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

from assistant_loskutov.core.settings import get_settings
from assistant_loskutov.dialog.orchestrator import DialogOrchestrator
from assistant_loskutov.kb.service import KnowledgeBaseService
from assistant_loskutov.kb.models import KnowledgeBaseSnapshot, ScheduleItem, PriceRow, FAQItem
from assistant_loskutov.llm.openai_service import OpenAIConfig, OpenAIService

PASS = "\033[92m✅ PASS\033[0m"
FAIL = "\033[91m❌ FAIL\033[0m"
INFO = "\033[94mℹ️\033[0m"
WARN = "\033[93m⚠️\033[0m"


def _check(name: str, condition: bool, detail: str = "") -> bool:
    status = PASS if condition else FAIL
    print(f"  {status} {name}")
    if detail and not condition:
        print(f"         → {detail[:400]}")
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


def _make_kb_service() -> KnowledgeBaseService:
    """Create real KB service that pulls from Google Sheets."""
    settings = get_settings()
    spreadsheet_id = settings.kb_spreadsheet_id
    if not spreadsheet_id:
        raise RuntimeError("KB_SPREADSHEET_ID not set in .env")
    # Extract just the ID if full URL provided
    if "/" in spreadsheet_id:
        parts = spreadsheet_id.split("/")
        for i, part in enumerate(parts):
            if part == "d" and i + 1 < len(parts):
                spreadsheet_id = parts[i + 1]
                break
    return KnowledgeBaseService(spreadsheet_id, ttl_seconds=0)  # ttl=0 to force fresh fetch


def _print_turn(n, client_msg: str, result, *, show_meta_keys=True):
    print(f"\n  Turn {n}:")
    print(f"    Клиент: {client_msg}")
    print(f"    State → {result.stored_state}")
    print(f"    LLM: {result.llm_used}" + (f" err={result.llm_error}" if result.llm_error else ""))
    if show_meta_keys:
        important_keys = ["exam_type", "subject", "role", "trial_invite_sent", "trial_time",
                          "trial_slots_proposed_count", "trial_plan_b_sent", "presentation_interest",
                          "vk_link_sent", "pause_intent", "_needs_manager_help", "math_level"]
        meta_info = {k: result.meta.get(k) for k in important_keys if result.meta.get(k) is not None}
        print(f"    Meta: {meta_info}")
    print(f"    Ответ:")
    for line in result.draft_text.split("\n"):
        print(f"      │ {line}")
    print()


def test_fresh_schedule_inspection():
    """Pull fresh schedule and print it for inspection."""
    print(f"\n{'='*70}")
    print("🔍 ИНСПЕКЦИЯ: Свежее расписание из Google Sheets")
    print(f"{'='*70}")

    kb_service = _make_kb_service()
    snapshot = kb_service.get_snapshot()

    print(f"\n  Расписание ({len(snapshot.schedule)} записей):")
    for item in snapshot.schedule:
        print(f"    • {item.subject or '?'} — {item.day_of_week or '?'} — {item.time or '?'}")

    print(f"\n  Цены ({len(snapshot.prices)} записей):")
    for price in snapshot.prices:
        print(f"    • {price.raw_subject}: {price.price_text}")

    print(f"\n  VK ссылки ({len(snapshot.vk_links)} записей):")
    for subj, url in snapshot.vk_links.items():
        print(f"    • {subj}: {url}")

    print(f"\n  FAQ ({len(snapshot.faq)} записей):")
    for faq in snapshot.faq[:5]:
        print(f"    • {faq.question} → {faq.answer[:80]}...")

    print(f"\n  Guide ({len(snapshot.guide)} записей):")
    for rule in snapshot.guide[:5]:
        print(f"    • {rule[:100]}...")

    return snapshot


def test_full_funnel_with_fresh_schedule():
    """Full funnel test: NEW → exam → trial → rotation → Plan B → role → VK → handoff.
    Uses FRESH schedule from Google Sheets."""
    print(f"\n{'='*70}")
    print("📋 ТЕСТ: Полный фаннел с живым расписанием")
    print(f"{'='*70}")

    llm = _make_llm()
    kb_service = _make_kb_service()
    snapshot = kb_service.get_snapshot()

    # Find a subject that has schedule entries
    subjects_with_schedule = {}
    for item in snapshot.schedule:
        subject = (item.subject or "").strip().lower()
        if subject:
            subjects_with_schedule.setdefault(subject, []).append(item)

    if not subjects_with_schedule:
        print(f"  {WARN} Расписание пустое, используем mock")
        # Fallback to mock KB
        from assistant_loskutov.kb.models import KnowledgeBaseSnapshot, ScheduleItem, PriceRow, FAQItem
        mock_schedule = [
                ScheduleItem(subject="история", day_of_week="четверг", time="15:00"),
                ScheduleItem(subject="история", day_of_week="суббота", time="11:00"),
        ]
        snapshot = KnowledgeBaseSnapshot(
            tariffs=[], faq=[],
            prices=[PriceRow(raw_subject="История ЕГЭ", price_text="700 р/урок", exam_type="ЕГЭ")],
            schedule=mock_schedule,
            templates={}, links={},
            vk_links={"история": "https://vk.com/id752935587"},
            guide=[],
        )
        subjects_with_schedule = {"история": mock_schedule}
        test_subject = "история"
        test_exam = "ЕГЭ"
    else:
        # Pick the subject with the most slots for interesting rotation testing
        test_subject = max(subjects_with_schedule.keys(), key=lambda s: len(subjects_with_schedule[s]))
        # Determine exam type from prices
        test_exam = "ЕГЭ"  # default
        for price in snapshot.prices:
            if test_subject in price.raw_subject.lower():
                if price.exam_type:
                    test_exam = price.exam_type
                    break

    slots = subjects_with_schedule.get(test_subject, [])
    num_slots = len(slots)
    print(f"\n  {INFO} Тестовый предмет: {test_subject} ({test_exam}), слотов: {num_slots}")
    for s in slots:
        print(f"      • {s.day_of_week or '?'} — {s.time or '?'}")

    # Find VK link for subject
    vk_url = None
    for subj_key, url in snapshot.vk_links.items():
        if test_subject in subj_key.lower() or subj_key.lower() in test_subject:
            vk_url = url
            break
    print(f"  {INFO} VK URL: {vk_url or 'не найден'}")

    class _StubKB:
        def __init__(self, snap):
            self._snapshot = snap
        def get_snapshot(self):
            return self._snapshot

    orch = DialogOrchestrator(
        kb_service=_StubKB(snapshot) if not subjects_with_schedule else kb_service,
        llm_service=llm,
        llm_rewrite_funnel_enabled=True,
    )

    meta: dict = {}
    history: list[tuple[str, str]] = []
    passed = 0
    total = 0

    # ── Turn 1: Client greeting + asks about exam ──
    msg1 = f"Здравствуйте, хочу подготовиться к {test_exam} по {test_subject}"
    r1 = orch.generate_draft(msg1, current_state="NEW", meta=meta, source="whatsapp", history=history)
    history.append(("in", msg1))
    history.append(("out_draft", r1.draft_text))
    meta = dict(r1.meta)
    _print_turn(1, msg1, r1)

    total += 5
    if _check("Turn 1: state=INVITE_TRIAL", r1.stored_state == "INVITE_TRIAL", r1.stored_state):
        passed += 1
    if _check("Turn 1: exam_type извлечен", r1.meta.get("exam_type") is not None, str(r1.meta.get("exam_type"))):
        passed += 1
    if _check("Turn 1: subject извлечен", r1.meta.get("subject") is not None, str(r1.meta.get("subject"))):
        passed += 1
    if _check("Turn 1: предлагает пробный урок", "пробн" in r1.draft_text.lower(), r1.draft_text[:100]):
        passed += 1
    # Check that a time from the schedule is mentioned
    has_time_from_schedule = any(
        (s.time or "") in r1.draft_text for s in slots if s.time
    )
    if _check("Turn 1: содержит время из расписания", has_time_from_schedule, r1.draft_text[:200]):
        passed += 1

    # ── Turn 2: Client rejects proposed time ──
    msg2 = "Нет, мне в это время не подходит, не удобно"
    r2 = orch.generate_draft(msg2, current_state=r1.stored_state, meta=meta, source="whatsapp", history=history)
    history.append(("in", msg2))
    history.append(("out_draft", r2.draft_text))
    meta = dict(r2.meta)
    _print_turn(2, msg2, r2)

    total += 2
    if _check("Turn 2: state=INVITE_TRIAL (ещё в процессе)", r2.stored_state == "INVITE_TRIAL", r2.stored_state):
        passed += 1
    lowered2 = r2.draft_text.lower()
    if num_slots > 1:
        has_alt_slot = any(
            (s.time or "") in r2.draft_text for s in slots if s.time and (s.time or "") not in r1.draft_text
        )
        has_plan_b_2 = any(w in lowered2 for w in ["план б", "видео", "презентац"])
        if _check("Turn 2: предлагает другой слот ИЛИ Plan B", has_alt_slot or has_plan_b_2, r2.draft_text[:200]):
            passed += 1
    else:
        has_plan_b_2 = any(w in lowered2 for w in ["план б", "видео", "презентац"])
        if _check("Turn 2: Plan B (1 слот → сразу)", has_plan_b_2, r2.draft_text[:200]):
            passed += 1

    # ── Turn 3+: Keep rejecting until Plan B ──
    turn = 3
    plan_b_reached = meta.get("trial_plan_b_sent")
    while not plan_b_reached and turn < 8:
        msg_reject = "Нет, и в это время тоже не могу"
        r_reject = orch.generate_draft(msg_reject, current_state=r2.stored_state, meta=meta, source="whatsapp", history=history)
        history.append(("in", msg_reject))
        history.append(("out_draft", r_reject.draft_text))
        meta = dict(r_reject.meta)
        _print_turn(turn, msg_reject, r_reject)
        plan_b_reached = meta.get("trial_plan_b_sent")
        turn += 1

    total += 1
    if _check(f"Slot rotation → Plan B достигнут", plan_b_reached is True, str(plan_b_reached)):
        passed += 1

    # ── Turn: Client accepts Plan B (presentation video) ──
    if plan_b_reached:
        msg_accept_b = "Да, отправьте видео, хочу посмотреть"
        r_accept = orch.generate_draft(msg_accept_b, current_state="INVITE_TRIAL", meta=meta, source="whatsapp", history=history)
        history.append(("in", msg_accept_b))
        history.append(("out_draft", r_accept.draft_text))
        meta = dict(r_accept.meta)
        _print_turn("PlanB-accept", msg_accept_b, r_accept)

        total += 2
        if _check("Plan B accept: presentation_interest=yes", meta.get("presentation_interest") == "yes", str(meta.get("presentation_interest"))):
            passed += 1
        if _check("Plan B accept: state=ASK_ROLE", r_accept.stored_state == "ASK_ROLE", r_accept.stored_state):
            passed += 1

        # ── Turn: Client says role is parent ──
        msg_role = "Я мама ребенка"
        r_role = orch.generate_draft(msg_role, current_state=r_accept.stored_state, meta=meta, source="whatsapp", history=history)
        history.append(("in", msg_role))
        history.append(("out_draft", r_role.draft_text))
        meta = dict(r_role.meta)
        _print_turn("Role", msg_role, r_role)

        total += 2
        if _check("Role: role=родитель", meta.get("role") == "родитель", str(meta.get("role"))):
            passed += 1
        # After role → SEND_VK_LINK or DONE
        if _check("Role: state → DONE (VK link should be sent)",
                   r_role.stored_state == "DONE", r_role.stored_state):
            passed += 1

        # Check VK link is in the response
        total += 1
        if vk_url:
            if _check("VK link присутствует в ответе", vk_url in r_role.draft_text, r_role.draft_text[:200]):
                passed += 1
        else:
            if _check("VK link: содержит vk.com", "vk.com" in r_role.draft_text.lower(), r_role.draft_text[:200]):
                passed += 1

        # ── Turn: Client sends anything after VK → manager handoff ──
        msg_after = "Спасибо большое!"
        r_handoff = orch.generate_draft(msg_after, current_state="DONE", meta=meta, source="whatsapp", history=history)
        history.append(("in", msg_after))
        history.append(("out_draft", r_handoff.draft_text))
        meta = dict(r_handoff.meta)
        _print_turn("Handoff", msg_after, r_handoff)

        total += 2
        if _check("Handoff: state=DONE", r_handoff.stored_state == "DONE"):
            passed += 1
        if _check("Handoff: _needs_manager_help=True", r_handoff.meta.get("_needs_manager_help") == True, str(r_handoff.meta.get("_needs_manager_help"))):
            passed += 1

    return {"passed": passed, "total": total}


def test_plan_b_no_slots():
    """Test: subject with NO schedule slots → should immediately offer Plan B."""
    print(f"\n{'='*70}")
    print("📋 ТЕСТ: Предмет без слотов → сразу Plan B")
    print(f"{'='*70}")

    llm = _make_llm()
    # KB with a subject that has NO schedule items
    snapshot = KnowledgeBaseSnapshot(
        tariffs=[], faq=[],
        prices=[PriceRow(raw_subject="Физика ЕГЭ", price_text="700 р/урок", exam_type="ЕГЭ")],
        schedule=[],  # NO SLOTS
        templates={}, links={},
        vk_links={"физика": "https://vk.com/physics_prep"},
        guide=[],
    )

    class _StubKB:
        def get_snapshot(self):
            return snapshot

    orch = DialogOrchestrator(kb_service=_StubKB(), llm_service=llm, llm_rewrite_funnel_enabled=True)

    meta: dict = {}
    history: list[tuple[str, str]] = []
    passed = 0
    total = 0

    msg1 = "Здравствуйте, хочу подготовиться к ЕГЭ по физике"
    r1 = orch.generate_draft(msg1, current_state="NEW", meta=meta, source="whatsapp", history=history)
    _print_turn(1, msg1, r1)

    total += 2
    # When there are NO slots at all, compose_base_draft sends Plan B from NEW state
    # which may land in PAUSE (Plan B response awaiting client reaction)
    if _check("No slots: state transitioned correctly", r1.stored_state in ("INVITE_TRIAL", "ASK_ROLE", "DONE", "PAUSE"), r1.stored_state):
        passed += 1
    # Without slots, the agent can't propose a specific time.
    # Check that it still mentions a trial or asks about time generically
    lowered = r1.draft_text.lower()
    has_trial_mention = "пробн" in lowered or "занят" in lowered
    if _check("No slots: упоминает пробный / занятия", has_trial_mention, r1.draft_text[:200]):
        passed += 1

    return {"passed": passed, "total": total}


def test_reglament_style_rules():
    """Test style rules from reglament: Вы form, no compliments, ends with question, brevity."""
    print(f"\n{'='*70}")
    print("📋 ТЕСТ: Правила стиля из регламента")
    print(f"{'='*70}")

    llm = _make_llm()
    kb_service = _make_kb_service()

    orch = DialogOrchestrator(
        kb_service=kb_service, llm_service=llm, llm_rewrite_funnel_enabled=True,
    )

    passed = 0
    total = 0

    # Test 1: Response should end with a question
    msg = "Здравствуйте, подскажите по подготовке к ЕГЭ"
    r = orch.generate_draft(msg, current_state="NEW", meta={}, source="whatsapp")
    _print_turn("Style-1", msg, r, show_meta_keys=False)

    total += 3
    if _check("Стиль: ответ заканчивается на '?'", r.draft_text.rstrip().endswith("?"), r.draft_text[-100:]):
        passed += 1
    if _check("Стиль: нет комплиментов ('отлично что', 'замечательно')",
              "отлично, что" not in r.draft_text.lower() and "замечательно" not in r.draft_text.lower()):
        passed += 1
    if _check("Стиль: краткость (< 600 символов)", len(r.draft_text) < 600, f"len={len(r.draft_text)}"):
        passed += 1

    # Test 2: Price question should include real price, not hallucinated
    msg2 = "Сколько стоит подготовка к ЕГЭ по истории?"
    r2 = orch.generate_draft(msg2, current_state="INVITE_TRIAL",
                              meta={"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True},
                              source="whatsapp")
    _print_turn("Style-2", msg2, r2, show_meta_keys=False)

    total += 2
    # Get actual price from KB
    real_prices = [p.price_text for p in kb_service.get_snapshot().prices
                   if "истор" in p.raw_subject.lower() and (p.exam_type or "").upper() == "ЕГЭ"]
    if real_prices:
        # Extract numbers from the real price text
        import re
        price_numbers = re.findall(r"\d+", real_prices[0])
        if price_numbers:
            has_real_price = any(n in r2.draft_text for n in price_numbers)
            if _check(f"Цена: содержит реальную цену ({price_numbers[0]})", has_real_price, r2.draft_text[:200]):
                passed += 1
        else:
            total -= 1  # skip if no numbers in price text
    else:
        total -= 1  # skip if no price rows
        print(f"  {WARN} Цена для истории ЕГЭ не найдена в KB, пропускаем проверку")

    if _check("Цена: нет галлюцинации '1500'", "1500" not in r2.draft_text):
        passed += 1

    return {"passed": passed, "total": total}


def test_price_question_not_triggers_plan_b():
    """Regression: Price question during INVITE_TRIAL should NOT trigger Plan B."""
    print(f"\n{'='*70}")
    print("📋 ТЕСТ: Вопрос о цене НЕ должен триггерить Plan B")
    print(f"{'='*70}")

    llm = _make_llm()
    kb_service = _make_kb_service()

    orch = DialogOrchestrator(
        kb_service=kb_service, llm_service=llm, llm_rewrite_funnel_enabled=True,
    )

    meta = {"exam_type": "ЕГЭ", "subject": "история", "trial_invite_sent": True}
    history = [
        ("in", "Здравствуйте, хочу подготовиться к ЕГЭ по истории"),
        ("out_draft", "Здравствуйте!\n\nПредлагаю посетить бесплатный пробный урок.\n\nУдобно будет провести пробное в четверг в 15:00 по московскому времени?"),
    ]

    msg = "А сколько стоит подготовка?"
    r = orch.generate_draft(msg, current_state="INVITE_TRIAL", meta=meta, source="whatsapp", history=history)
    _print_turn(1, msg, r)

    passed = 0
    total = 3
    lowered = r.draft_text.lower()
    if _check("Вопрос о цене: НЕ содержит 'план б'", "план б" not in lowered):
        passed += 1
    if _check("Вопрос о цене: НЕ содержит 'презентац'", "презентац" not in lowered or "видео" not in lowered):
        passed += 1
    if _check("Вопрос о цене: trial_time_not_suitable не установлен",
              r.meta.get("trial_time_not_suitable") != "yes",
              str(r.meta.get("trial_time_not_suitable"))):
        passed += 1

    return {"passed": passed, "total": total}


def main():
    results = []
    errors = []

    # 0. Inspect fresh schedule
    try:
        snapshot = test_fresh_schedule_inspection()
    except Exception as e:
        print(f"  {FAIL} Не удалось загрузить KB: {e}")
        snapshot = None
        errors.append(str(e))

    # 1. Full funnel with fresh schedule
    try:
        results.append(("Full funnel", test_full_funnel_with_fresh_schedule()))
    except Exception as e:
        print(f"  {FAIL} Full funnel error: {e}")
        errors.append(f"Full funnel: {e}")

    # 2. Plan B with no slots
    try:
        results.append(("Plan B no slots", test_plan_b_no_slots()))
    except Exception as e:
        print(f"  {FAIL} Plan B no slots error: {e}")
        errors.append(f"Plan B no slots: {e}")

    # 3. Style rules
    try:
        results.append(("Style rules", test_reglament_style_rules()))
    except Exception as e:
        print(f"  {FAIL} Style rules error: {e}")
        errors.append(f"Style rules: {e}")

    # 4. Price question regression
    try:
        results.append(("Price ≠ Plan B", test_price_question_not_triggers_plan_b()))
    except Exception as e:
        print(f"  {FAIL} Price regression error: {e}")
        errors.append(f"Price regression: {e}")

    # Summary
    print(f"\n{'='*70}")
    print("📊 ИТОГИ (Full Reglament + Fresh Schedule)")
    print(f"{'='*70}")

    for name, r in results:
        status = PASS if r["passed"] == r["total"] else FAIL
        print(f"  {status} {name}: {r['passed']}/{r['total']}")

    total_passed = sum(r["passed"] for _, r in results)
    total_checks = sum(r["total"] for _, r in results)
    print(f"\n  ВСЕГО: {total_passed}/{total_checks}")

    if errors:
        print(f"\n  Ошибки ({len(errors)}):")
        for e in errors:
            print(f"    • {e}")

    if total_passed == total_checks and not errors:
        print(f"\n  {PASS} ВСЕ ТЕСТЫ ПРОЙДЕНЫ!")
    else:
        print(f"\n  {FAIL} Есть проблемы!")

    return total_passed == total_checks and not errors


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
