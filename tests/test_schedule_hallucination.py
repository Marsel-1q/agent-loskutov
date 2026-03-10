"""
Unit tests for post-LLM time validation (_validate_times_in_draft).
Ensures hallucinated times get corrected to real KB slot times.
"""
from __future__ import annotations

import pytest

from assistant_loskutov.dialog.orchestrator import _validate_times_in_draft


class TestValidateTimesInDraft:
    """Tests for _validate_times_in_draft."""

    def test_valid_time_passes_through(self):
        """Draft with a valid time should be returned unchanged."""
        draft = "Удобно будет провести пробное в 10:30 по московскому времени?"
        slot_times = ["10:30", "12:00", "17:00"]
        result, is_valid = _validate_times_in_draft(
            draft, slot_times=slot_times, requirement_state="INVITE_TRIAL"
        )
        assert is_valid is True
        assert "10:30" in result

    def test_invalid_time_gets_replaced(self):
        """Draft with a hallucinated time should get the time replaced with first valid slot."""
        draft = "Удобно будет провести пробное в 15:00 по московскому времени?"
        slot_times = ["10:30", "12:00", "17:00"]
        result, is_valid = _validate_times_in_draft(
            draft, slot_times=slot_times, requirement_state="INVITE_TRIAL"
        )
        assert is_valid is True
        assert "15:00" not in result
        assert "10:30" in result  # replaced with first valid slot

    def test_no_time_in_draft_passes_through(self):
        """Draft without any HH:MM should pass through unchanged."""
        draft = "Предлагаю посетить бесплатный пробный урок!"
        slot_times = ["10:30", "12:00"]
        result, is_valid = _validate_times_in_draft(
            draft, slot_times=slot_times, requirement_state="INVITE_TRIAL"
        )
        assert is_valid is True
        assert result == draft

    def test_non_invite_trial_state_skips_validation(self):
        """Non-INVITE_TRIAL states should skip time validation."""
        draft = "Стоимость: 700 р. за урок в 15:00"
        slot_times = ["10:30"]
        result, is_valid = _validate_times_in_draft(
            draft, slot_times=slot_times, requirement_state="ASK_EXAM_TYPE"
        )
        assert is_valid is True
        assert "15:00" in result  # not replaced because not INVITE_TRIAL

    def test_empty_slot_times_skips_validation(self):
        """When no slot_times are available, skip validation."""
        draft = "Удобно будет провести пробное в 15:00 по московскому времени?"
        result, is_valid = _validate_times_in_draft(
            draft, slot_times=[], requirement_state="INVITE_TRIAL"
        )
        assert is_valid is True
        assert "15:00" in result  # not replaced because no slots to validate against

    def test_multiple_times_all_valid(self):
        """Draft with multiple valid times should pass through."""
        draft = "Можно в 10:30 или в 12:00 по московскому."
        slot_times = ["10:30", "12:00", "17:00"]
        result, is_valid = _validate_times_in_draft(
            draft, slot_times=slot_times, requirement_state="INVITE_TRIAL"
        )
        assert is_valid is True
        assert "10:30" in result
        assert "12:00" in result

    def test_multiple_times_one_invalid(self):
        """Draft with one valid and one invalid time — invalid gets replaced."""
        draft = "Можно в 10:30 или в 14:00 по московскому."
        slot_times = ["10:30", "12:00", "17:00"]
        result, is_valid = _validate_times_in_draft(
            draft, slot_times=slot_times, requirement_state="INVITE_TRIAL"
        )
        assert is_valid is True
        assert "10:30" in result
        assert "14:00" not in result

    def test_real_schedule_biology_valid(self):
        """Real scenario: биология slot 15:40 should be valid."""
        draft = "Удобно будет провести пробное во вторник в 15:40 по московскому времени?"
        slot_times = ["15:40"]  # биология slot
        result, is_valid = _validate_times_in_draft(
            draft, slot_times=slot_times, requirement_state="INVITE_TRIAL"
        )
        assert is_valid is True
        assert "15:40" in result

    def test_real_schedule_biology_hallucinated(self):
        """Real scenario: LLM hallucinates 16:00 for биология (actual: 15:40)."""
        draft = "Удобно будет провести пробное во вторник в 16:00 по московскому времени?"
        slot_times = ["15:40"]  # биология slot
        result, is_valid = _validate_times_in_draft(
            draft, slot_times=slot_times, requirement_state="INVITE_TRIAL"
        )
        assert is_valid is True
        assert "16:00" not in result
        assert "15:40" in result  # corrected to actual slot
