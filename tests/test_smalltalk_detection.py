from __future__ import annotations

from assistant_loskutov.dialog.facts import message_has_question


def test_message_has_question_ignores_smalltalk():
    assert message_has_question("Привет") is False
    assert message_has_question("Привет, как дела?") is False
    assert message_has_question("Здравствуйте!!!") is False


def test_message_has_question_keeps_real_questions():
    assert message_has_question("Как проходят занятия?") is True
    assert message_has_question("Подскажите, сколько стоит урок?") is True

