"""
Reproduction of Svetlana bug with real LLM.
Run: /Users/jakhongir/Documents/projects/ai-agent-loskutov_27feb/.venv/bin/python tests/test_e2e_svetlana_reproduction.py
"""
from __future__ import annotations
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

from assistant_loskutov.dialog.orchestrator import DialogOrchestrator
from assistant_loskutov.kb.models import FAQItem, KnowledgeBaseSnapshot, PriceRow, ScheduleItem
from assistant_loskutov.llm.openai_service import OpenAIConfig, OpenAIService

class _StubKB:
    def __init__(self, s): self._snapshot = s
    def get_snapshot(self): return self._snapshot

def main():
    llm = OpenAIService(OpenAIConfig(
        api_key=os.environ["OPENAI_API_KEY"],
        model=os.environ.get("OPENAI_MODEL", "gpt-4o"),
        base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        timeout_seconds=60,
    ))
    kb = KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[
            PriceRow(raw_subject="Русский язык ОГЭ инд", price_text="650 р/урок", exam_type="ОГЭ"),
            PriceRow(raw_subject="Русский язык ЕГЭ инд", price_text="750 р/урок", exam_type="ЕГЭ"),
        ],
        schedule=[ScheduleItem(subject="Русский язык", time="12:00")],
        faq=[FAQItem(question="Онлайн?", answer="Да, все занятия онлайн через МТС Линк.")],
        templates={}, links={},
        vk_links={"русский": "https://vk.com/russian_prep"},
        guide=[],
    )
    orch = DialogOrchestrator(kb_service=_StubKB(kb), llm_service=llm, llm_rewrite_funnel_enabled=True)

    PASS = "\033[92m✅\033[0m"
    FAIL = "\033[91m❌\033[0m"

    # === STEP 1: Svetlana's first message ===
    text = (
        "Здравствуйте, дочь в 9 классе , нужна подготовка к огэ по русском , "
        "до этого занимались с сентября в группе . Групповой формат нам не подходит . "
        "Занимаетесь ли вы индивидуально и какая стоимость?"
    )
    meta = {"subject": "русский"}  # from Avito lead title
    r = orch.generate_draft(text, current_state="NEW", meta=meta, source="avito", history=[])

    print("=" * 70)
    print("STEP 1: Svetlana's first message (Avito русский)")
    print("=" * 70)
    print(f"  State: NEW → {r.stored_state}")
    print(f"  LLM used: {r.llm_used} | Error: {r.llm_error}")
    print(f"  Draft:\n")
    for line in r.draft_text.split("\n"):
        print(f"    │ {line}")
    print()

    checks = [
        ("State != DONE", r.stored_state != "DONE"),
        ("State = INVITE_TRIAL", r.stored_state == "INVITE_TRIAL"),
        ("No WhatsApp question", "whatsapp" not in r.draft_text.lower()),
        ("No 'фамилию и имя'", "фамилию и имя" not in r.draft_text.lower()),
        ("Has price (650)", "650" in r.draft_text),
        ("Has trial invite", "пробн" in r.draft_text.lower()),
        ("Has greeting", "здравствуйте" in r.draft_text.lower()),
    ]
    all_ok = True
    for name, ok in checks:
        status = PASS if ok else FAIL
        print(f"  {status} {name}")
        if not ok: all_ok = False

    # === STEP 2: Manager handoff after VK link ===
    meta2 = dict(r.meta)
    meta2["vk_link_sent"] = True
    r2 = orch.generate_draft("А можно ещё раз ссылку?", current_state="DONE", meta=meta2, source="avito", history=[])

    print(f"\n{'='*70}")
    print("STEP 2: Manager handoff (DONE + vk_link_sent)")
    print(f"{'='*70}")
    print(f"  Draft: '{r2.draft_text}'")
    print(f"  needs_manager: {r2.meta.get('_needs_manager_help')}")
    ok2 = r2.draft_text == "" and r2.meta.get("_needs_manager_help") is True
    status2 = PASS if ok2 else FAIL
    print(f"  {status2} Manager handoff correct")
    if not ok2: all_ok = False

    print(f"\n{'='*70}")
    if all_ok:
        print(f"  {PASS} ALL CHECKS PASSED")
    else:
        print(f"  {FAIL} SOME CHECKS FAILED")
    print(f"{'='*70}")
    return all_ok

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
