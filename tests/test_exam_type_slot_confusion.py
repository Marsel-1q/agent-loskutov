"""
Test to reproduce and verify fix for exam type confusion bug.

Problem: Agent suggests ЕГЭ biology times when client asks for ОГЭ biology.
Root cause: _pick_one_trial_slot() doesn't filter by exam_type.

Run: pytest tests/test_exam_type_slot_confusion.py -v
"""
from __future__ import annotations

import pytest
from assistant_loskutov.dialog.compose import _pick_one_trial_slot, _trial_slots_for_subject
from assistant_loskutov.kb.models import KnowledgeBaseSnapshot, ScheduleItem


def test_oge_biology_should_not_get_ege_time():
    """ОГЭ биология should only get ОГЭ slots, not ЕГЭ slots."""
    snapshot = KnowledgeBaseSnapshot(
        tariffs=[], prices=[], faq=[], templates={}, links={}, vk_links={},
        schedule=[
            ScheduleItem(subject="Биология ЕГЭ", day_of_week="четверг", time="15:30"),
            ScheduleItem(subject="Биология ОГЭ", day_of_week="вторник", time="17:00"),
        ],
    )

    # Client asks for ОГЭ биология
    result = _pick_one_trial_slot(snapshot, subject="биология", exam_type="ОГЭ", skip_n=0)

    assert result is not None, "Should find ОГЭ slot"
    assert "17:00" in result, f"Should propose ОГЭ time (17:00), got: {result}"
    assert "15:30" not in result, f"Should NOT propose ЕГЭ time (15:30), got: {result}"


def test_ege_biology_should_not_get_oge_time():
    """ЕГЭ биология should only get ЕГЭ slots, not ОГЭ slots."""
    snapshot = KnowledgeBaseSnapshot(
        tariffs=[], prices=[], faq=[], templates={}, links={}, vk_links={},
        schedule=[
            ScheduleItem(subject="Биология ЕГЭ", day_of_week="четверг", time="15:30"),
            ScheduleItem(subject="Биология ОГЭ", day_of_week="вторник", time="17:00"),
        ],
    )

    # Client asks for ЕГЭ биология
    result = _pick_one_trial_slot(snapshot, subject="биология", exam_type="ЕГЭ", skip_n=0)

    assert result is not None, "Should find ЕГЭ slot"
    assert "15:30" in result, f"Should propose ЕГЭ time (15:30), got: {result}"
    assert "17:00" not in result, f"Should NOT propose ОГЭ time (17:00), got: {result}"


def test_trial_slots_for_subject_filters_by_exam_type():
    """_trial_slots_for_subject should filter by exam_type."""
    snapshot = KnowledgeBaseSnapshot(
        tariffs=[], prices=[], faq=[], templates={}, links={}, vk_links={},
        schedule=[
            ScheduleItem(subject="Биология ЕГЭ", time="15:30"),
            ScheduleItem(subject="Биология ОГЭ", time="17:00, 18:00"),
        ],
    )

    # ОГЭ should only get ОГЭ times
    oge_slots = _trial_slots_for_subject(snapshot, subject="биология", exam_type="ОГЭ")
    assert oge_slots == "17:00, 18:00", f"Expected ОГЭ slots only, got: {oge_slots}"

    # ЕГЭ should only get ЕГЭ times
    ege_slots = _trial_slots_for_subject(snapshot, subject="биология", exam_type="ЕГЭ")
    assert ege_slots == "15:30", f"Expected ЕГЭ slots only, got: {ege_slots}"


def test_no_exam_type_gets_all_slots():
    """When exam_type is not specified, should get all subject slots (backward compat)."""
    snapshot = KnowledgeBaseSnapshot(
        tariffs=[], prices=[], faq=[], templates={}, links={}, vk_links={},
        schedule=[
            ScheduleItem(subject="Биология ЕГЭ", time="15:30"),
            ScheduleItem(subject="Биология ОГЭ", time="17:00"),
        ],
    )

    # No exam_type → should get all biology slots
    result = _trial_slots_for_subject(snapshot, subject="биология", exam_type=None)
    assert "15:30" in result and "17:00" in result, f"Should get all slots, got: {result}"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
