from __future__ import annotations

from assistant_loskutov.dialog.style import ensure_ends_with_question, question_for_state


def test_ensure_ends_with_question_appends_when_missing():
    required = question_for_state("ASK_EXAM_TYPE", meta={})
    result = ensure_ends_with_question("Здравствуйте!", state="ASK_EXAM_TYPE", meta={})
    assert result.endswith(required)
    assert result.count(required) == 1


def test_ensure_ends_with_question_replaces_last_line_when_almost_matches():
    required = question_for_state("ASK_EXAM_TYPE", meta={})
    result = ensure_ends_with_question(f"Текст\n\n{required} 🙂", state="ASK_EXAM_TYPE", meta={})
    assert result.endswith(required)
    assert result.count(required) == 1
