from __future__ import annotations

from assistant_loskutov.dialog.style import ensure_ends_with_question, question_for_state


def test_ensure_ends_with_question_appends_when_missing():
    required = question_for_state("ASK_EXAM_TYPE", meta={})
    result = ensure_ends_with_question("Здравствуйте!", state="ASK_EXAM_TYPE", meta={})
    assert result.endswith(required)
    assert result.count(required) == 1


def test_ensure_ends_with_question_replaces_last_line_when_almost_matches():
    required = question_for_state("ASK_EXAM_TYPE", meta={})
    # Now we detect key phrases and don't duplicate, so the original text with emoji is kept
    result = ensure_ends_with_question(f"Текст\n\n{required} 🙂", state="ASK_EXAM_TYPE", meta={})
    # The key phrase should appear exactly once (not duplicated)
    assert "экзамену готовитесь" in result.lower()
    assert result.lower().count("экзамену готовитесь") == 1


def test_done_state_does_not_force_any_trailing_question():
    assert question_for_state("DONE", meta={}) == ""
    assert ensure_ends_with_question("Текст без вопроса.", state="DONE", meta={}) == "Текст без вопроса."


def test_invite_trial_question_does_not_repeat_slots():
    question = question_for_state("INVITE_TRIAL", meta={"trial_slots_text": "10:30, 11:10"})
    assert "какое время вам удобно" in question.lower()
    assert "слоты" not in question.lower()


def test_ask_exam_type_asks_math_level_for_ege():
    question = question_for_state("ASK_EXAM_TYPE", meta={"exam_type": "ЕГЭ", "subject": "математика"})
    assert "база или профиль" in question.lower()


def test_ask_exam_type_strips_foreign_stage_questions():
    text = (
        "Предлагаю пробный урок.\n\n"
        "Удобно время?\n\n"
        "Подскажите, к какому экзамену готовитесь — ЕГЭ или ОГЭ, и по какому предмету?"
    )
    result = ensure_ends_with_question(text, state="ASK_EXAM_TYPE", meta={})
    assert "пробный урок" in result.lower()
    assert "удобно время?" not in result.lower()
    assert result.lower().count("к какому экзамену готовитесь") == 1
