"""Tests for pause intent detection and PAUSE state handling."""

from assistant_loskutov.dialog.facts import extract_pause_intent, extract_facts
from assistant_loskutov.dialog.fsm import decide_fsm, STATE_PAUSE, STATE_INVITE_TRIAL


class TestPauseIntentExtraction:
    def test_detects_thinking_intent(self):
        assert extract_pause_intent("Подумаю") == "thinking"
        assert extract_pause_intent("я подумаю") == "thinking"
        assert extract_pause_intent("пока не знаю") == "thinking"

    def test_detects_later_intent(self):
        assert extract_pause_intent("не сейчас") == "later"
        assert extract_pause_intent("чуть позже") == "later"
        assert extract_pause_intent("потом уточню") == "later"
        assert extract_pause_intent("подождите, позже отвечу") in {"later", "confirm_later"}

    def test_detects_confirm_later_intent(self):
        assert extract_pause_intent("дам знать") == "confirm_later"
        assert extract_pause_intent("позже напишу") == "confirm_later"  # 'напишу' = confirm_later
        assert extract_pause_intent("свяжусь") == "confirm_later"

    def test_no_pause_intent_for_normal_messages(self):
        assert extract_pause_intent("Да, хочу записаться") is None
        assert extract_pause_intent("Сколько стоит?") is None
        assert extract_pause_intent("Давайте на 15:00") is None

    def test_pause_intent_in_extract_facts(self):
        facts = extract_facts("Я подумаю, уточню у родителей")
        assert facts.get("pause_intent") == "thinking"


class TestFSMPauseState:
    def test_fsm_returns_pause_state_when_pause_intent(self):
        meta = {"exam_type": "ЕГЭ", "subject": "история", "pause_intent": "thinking"}
        decision = decide_fsm("INVITE_TRIAL", meta, has_question=False)
        
        assert decision.response_state == STATE_PAUSE
        assert decision.requirement_state == STATE_PAUSE
        assert decision.skip_funnel is True
        # Should preserve current state for later
        assert decision.stored_state_after == "INVITE_TRIAL"

    def test_fsm_continues_normally_without_pause_intent(self):
        meta = {"exam_type": "ЕГЭ", "subject": "история"}
        decision = decide_fsm("INVITE_TRIAL", meta, has_question=False)
        
        assert decision.response_state == STATE_INVITE_TRIAL
        assert decision.skip_funnel is False
