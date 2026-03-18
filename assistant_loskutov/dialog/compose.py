from __future__ import annotations

import re
from typing import Any

from assistant_loskutov.dialog.facts import (
    message_asks_exam_prep,
    message_asks_lesson_format,
    message_asks_online_format,
    message_asks_payment,
    message_asks_price,
    message_asks_schedule,
    message_asks_signup,
    message_asks_teacher,
)
from assistant_loskutov.dialog.teachers import format_teacher_directory, get_teacher_name
from assistant_loskutov.kb.models import KnowledgeBaseSnapshot, Tariff

PLAN_B_PRESENTATION_TEXT = (
    "Хорошо, тогда у меня есть план Б. Я могу вам отправить видео с презентацией курса. "
    "Это то, что я рассказываю в конце пробного урока. "
    "Так вы сэкономите время и поймете, как проходят занятия. Что думаете?"
)

PLAN_B_NO_SLOTS_TEXT = (
    "Сейчас пробные занятия не провожу. Но у меня есть план Б. "
    "Могу отправить видео с презентацией курса — это то, что я рассказываю "
    "в конце пробного урока. Так Вы сэкономите время и поймете, как проходят занятия. Что думаете?"
)


def _normalize_value(value: str) -> str:
    return value.strip().lower()


def _tariff_matches(tariff: Tariff, *, subject: str | None, exam_type: str | None) -> bool:
    if subject:
        subject_norm = _normalize_value(subject)
        if tariff.subject and _normalize_value(tariff.subject) != subject_norm:
            return False
        if not tariff.subject and subject_norm not in _normalize_value(tariff.kind):
            return False

    if exam_type:
        exam_norm = _normalize_value(exam_type)
        if tariff.exam_type and _normalize_value(tariff.exam_type) != exam_norm:
            return False

    return True


def _format_tariffs(
    kb: KnowledgeBaseSnapshot,
    *,
    subject: str | None = None,
    exam_type: str | None = None,
    limit: int = 3,
) -> str | None:
    if not kb.tariffs:
        return None

    relevant = [t for t in kb.tariffs if _tariff_matches(t, subject=subject, exam_type=exam_type)]
    if relevant:
        selected = relevant[:limit]
    else:
        if subject or exam_type:
            return None
        selected = kb.tariffs[:limit]

    lines: list[str] = []
    for tariff in selected:
        title = tariff.kind
        if tariff.exam_type and tariff.subject:
            title = f"{tariff.exam_type} — {tariff.subject}"
        elif tariff.subject:
            title = tariff.subject

        parts: list[str] = [title]
        if tariff.price_per_lesson:
            price = tariff.price_per_lesson.strip()
            lowered = price.lower()
            suffix = "" if any(token in lowered for token in ["урок", "час", "/"]) else " за урок"
            parts.append(f"{price}{suffix}".strip())
        if tariff.price_per_month:
            price = tariff.price_per_month.strip()
            lowered = price.lower()
            suffix = "" if any(token in lowered for token in ["мес", "месяц", "/"]) else " за месяц"
            parts.append(f"{price}{suffix}".strip())
        line = " — ".join([parts[0], ", ".join(parts[1:])]) if len(parts) > 1 else parts[0]
        lines.append(line)
    return "Стоимость:\n" + "\n".join(f"- {line}" for line in lines)


def _format_schedule(kb: KnowledgeBaseSnapshot, *, subject: str | None = None, limit: int = 5) -> str | None:
    if not kb.schedule:
        return None

    items = kb.schedule
    if subject:
        subject_norm = _normalize_value(subject)
        filtered = [
            item
            for item in items
            if item.subject and _normalize_value(item.subject) == subject_norm
        ]
        if filtered:
            items = filtered
        else:
            return None

    lines: list[str] = []
    for item in items[:limit]:
        chunks = [chunk for chunk in [item.subject, item.day_of_week, item.time, item.lesson_format] if chunk]
        if chunks:
            lines.append(" — ".join(chunks))
    if not lines:
        return None
    return "Расписание:\n" + "\n".join(f"- {line}" for line in lines)


def _extract_exam_type_from_subject(subject_text: str) -> str | None:
    """Extract exam type (ОГЭ/ЕГЭ) from subject string like 'Биология ЕГЭ'."""
    if not subject_text:
        return None
    normalized = subject_text.upper()
    if "ЕГЭ" in normalized:
        return "ЕГЭ"
    if "ОГЭ" in normalized:
        return "ОГЭ"
    return None


def _trial_slots_for_subject(kb: KnowledgeBaseSnapshot, *, subject: str | None, exam_type: str | None = None) -> str | None:
    if not kb.schedule:
        return None

    subject_norm = _normalize_value(subject) if subject else None
    exam_type_norm = _normalize_value(exam_type) if exam_type else None
    seen: set[str] = set()
    slots: list[str] = []
    for item in kb.schedule:
        if not item.time:
            continue
        if subject_norm and item.subject:
            item_subject = _normalize_value(item.subject)
            if item_subject != subject_norm and subject_norm not in item_subject and item_subject not in subject_norm:
                continue
        elif subject_norm and not item.subject:
            continue

        # Filter by exam_type if specified
        if exam_type_norm and item.subject:
            item_exam_type = _extract_exam_type_from_subject(item.subject)
            if item_exam_type and _normalize_value(item_exam_type) != exam_type_norm:
                continue

        value = item.time.strip()
        if not value or value in seen:
            continue
        seen.add(value)
        slots.append(value)

    # Fallback: return generic trial slots when subject-specific rows are absent.
    # BUT: only if exam_type wasn't specified (to avoid cross-pollinating ОГЭ/ЕГЭ)
    if subject_norm and not slots and not exam_type_norm:
        for item in kb.schedule:
            value = (item.time or "").strip()
            if not value or value in seen:
                continue
            seen.add(value)
            slots.append(value)

    if not slots:
        return None
    return " / ".join(slots)


def _pick_one_trial_slot(kb: KnowledgeBaseSnapshot, *, subject: str | None, exam_type: str | None = None, skip_n: int = 0) -> str | None:
    """Pick ONE trial slot for the subject and format as a concrete proposal.

    Args:
        subject: subject name to filter by
        exam_type: exam type (ОГЭ/ЕГЭ) to filter by
        skip_n: number of matching slots to skip (0 = first, 1 = second, etc.)
    """
    if not kb.schedule:
        return None

    subject_norm = _normalize_value(subject) if subject else None
    exam_type_norm = _normalize_value(exam_type) if exam_type else None
    matches: list[ScheduleItem] = []

    # Collect all subject-specific matches
    if subject_norm:
        for item in kb.schedule:
            if not item.time:
                continue
            if item.subject:
                item_subject = _normalize_value(item.subject)
                if item_subject == subject_norm or subject_norm in item_subject or item_subject in subject_norm:
                    # Filter by exam_type if specified
                    if exam_type_norm:
                        item_exam_type = _extract_exam_type_from_subject(item.subject)
                        if item_exam_type and _normalize_value(item_exam_type) != exam_type_norm:
                            continue
                    matches.append(item)

    # Fallback to all available slots ONLY when the subject is completely
    # unknown in the schedule AND exam_type is not specified.
    # If the subject IS present but has no time (e.g. "История" row exists with empty time column),
    # that means there are intentionally no slots → return None, don't cross-pollinate.
    if not matches and skip_n == 0 and not exam_type_norm:
        subject_exists_without_time = subject_norm and any(
            item.subject
            and (
                _normalize_value(item.subject) == subject_norm
                or subject_norm in _normalize_value(item.subject)
                or _normalize_value(item.subject) in subject_norm
            )
            for item in kb.schedule
        )
        if not subject_exists_without_time:
            matches = [item for item in kb.schedule if item.time]

    if not matches or skip_n >= len(matches):
        return None

    best_item = matches[skip_n]
    if not best_item.time:
        return None

    time_val = best_item.time.strip().split(",")[0].strip().split("/")[0].strip()
    day_part = f" в {best_item.day_of_week.strip()}" if best_item.day_of_week else ""
    return f"Удобно будет провести пробное{day_part} в {time_val} по московскому времени?"


def _subject_aliases(subject: str) -> set[str]:
    normalized = _normalize_key(subject)
    if normalized in {"история", "обществознание"}:
        return {"история", "обществознание", "общага", "общество"}
    return {normalized}


def _subject_for_preposition(subject: str) -> str:
    normalized = _normalize_key(subject)
    forms = {
        "история": "истории",
        "обществознание": "обществознанию",
        "математика": "математике",
        "физика": "физике",
        "биология": "биологии",
        "химия": "химии",
        "литература": "литературе",
        "русский язык": "русскому языку",
        "русский": "русскому языку",
    }
    return forms.get(normalized, subject)


def _find_price_text(
    kb: KnowledgeBaseSnapshot,
    *,
    subject: str | None,
    exam_type: str | None,
    lesson_format: str | None,
) -> str | None:
    if not kb.prices:
        return None

    def is_individual(raw: str) -> bool:
        return "инд" in _normalize_key(raw)

    candidates = kb.prices

    if exam_type:
        exam_norm = _normalize_key(exam_type)
        candidates = [
            row
            for row in candidates
            if (row.exam_type and _normalize_key(row.exam_type) == exam_norm)
            or exam_norm in _normalize_key(row.raw_subject)
        ]

    if subject:
        aliases = _subject_aliases(subject)
        candidates = [
            row
            for row in candidates
            if any(alias in _normalize_key(row.raw_subject) for alias in aliases)
        ]

    if not candidates:
        return None

    format_norm = _normalize_key(lesson_format) if lesson_format else ""
    wants_individual = format_norm.startswith("инд")
    wants_group = format_norm.startswith("групп")
    if wants_individual:
        individual = [
            row
            for row in candidates
            if is_individual(row.raw_subject)
            or (row.lesson_format and _normalize_key(row.lesson_format).startswith("инд"))
        ]
        if individual:
            candidates = individual
    elif wants_group:
        group = [
            row
            for row in candidates
            if not is_individual(row.raw_subject)
            and not (row.lesson_format and _normalize_key(row.lesson_format).startswith("инд"))
        ]
        if group:
            candidates = group
    else:
        non_individual = [row for row in candidates if not is_individual(row.raw_subject)]
        if non_individual:
            candidates = non_individual

    selected = candidates[0].price_text.strip()
    return selected or None


def _pick_vk_url(kb: KnowledgeBaseSnapshot, subject: str | None) -> str:
    if subject:
        subject_key = _normalize_key(subject)
        if subject_key in kb.vk_links:
            return kb.vk_links[subject_key]
        for key, url in kb.vk_links.items():
            if subject_key in key or key in subject_key:
                return url
    generic = kb.links.get("вк") or kb.links.get("vk")
    if generic:
        return generic
    if kb.vk_links:
        return next(iter(kb.vk_links.values()))
    return "https://vk.com/"


def select_price_text(kb: KnowledgeBaseSnapshot, *, meta: dict[str, Any]) -> str | None:
    subject_value = meta.get("subject")
    exam_type_value = meta.get("exam_type")
    lesson_format_value = meta.get("lesson_format")

    subject = subject_value if isinstance(subject_value, str) and subject_value.strip() else None
    exam_type = exam_type_value if isinstance(exam_type_value, str) and exam_type_value.strip() else None
    lesson_format = lesson_format_value if isinstance(lesson_format_value, str) and lesson_format_value.strip() else None

    return _find_price_text(kb, subject=subject, exam_type=exam_type, lesson_format=lesson_format)


def select_trial_slots(kb: KnowledgeBaseSnapshot, *, meta: dict[str, Any]) -> str | None:
    subject_value = meta.get("subject")
    subject = subject_value if isinstance(subject_value, str) and subject_value.strip() else None
    exam_type_value = meta.get("exam_type")
    exam_type = exam_type_value if isinstance(exam_type_value, str) and exam_type_value.strip() else None
    return _trial_slots_for_subject(kb, subject=subject, exam_type=exam_type)


def select_vk_url(kb: KnowledgeBaseSnapshot, *, meta: dict[str, Any]) -> str:
    subject_value = meta.get("subject")
    subject = subject_value if isinstance(subject_value, str) and subject_value.strip() else None
    return _pick_vk_url(kb, subject)


def select_trial_slot_proposal(kb: KnowledgeBaseSnapshot, *, meta: dict[str, Any]) -> str | None:
    """Pick ONE concrete trial slot and format as a proposal question."""
    subject_value = meta.get("subject")
    subject = subject_value if isinstance(subject_value, str) and subject_value.strip() else None
    exam_type_value = meta.get("exam_type")
    exam_type = exam_type_value if isinstance(exam_type_value, str) and exam_type_value.strip() else None
    skip_n = int(meta.get("trial_slots_proposed_count", 0))
    return _pick_one_trial_slot(kb, subject=subject, exam_type=exam_type, skip_n=skip_n)


_RE_PLACEHOLDER = re.compile(r"{([a-zA-Z0-9_]+)}")


def _render_template(template: str, context: dict[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        return context.get(key, "")

    return _RE_PLACEHOLDER.sub(replace, template).strip()


def _normalize_key(value: str) -> str:
    return value.strip().lower()


def _pick_template(
    kb: KnowledgeBaseSnapshot,
    *,
    source: str | None,
    scenario_candidates: list[str],
) -> str | None:
    if not source:
        return None
    source_key = _normalize_key(source)
    source_templates = kb.templates.get(source_key, {})
    for scenario in scenario_candidates:
        template = source_templates.get(_normalize_key(scenario))
        if template and template.strip():
            return template.strip()
    return None


def _tokenize(text: str) -> list[str]:
    return [token for token in re.findall(r"[a-zа-яё0-9]+", text.lower()) if token]


def _fuzzy_token_match(a: str, b: str) -> bool:
    if len(a) < 4 or len(b) < 4:
        return False
    if a.startswith(b) or b.startswith(a):
        return True
    return a[:4] == b[:4]


def _find_faq_answer(kb: KnowledgeBaseSnapshot, incoming_text: str) -> str | None:
    if not kb.faq:
        return None

    incoming_tokens = [token for token in _tokenize(incoming_text) if len(token) >= 4]
    if not incoming_tokens:
        return None

    best_score = 0
    best_answer: str | None = None
    lowered = incoming_text.lower()
    asks_oge = "огэ" in lowered
    asks_ege = "егэ" in lowered
    for item in kb.faq:
        question_tokens = [token for token in _tokenize(item.question) if len(token) >= 4]
        if not question_tokens:
            continue

        question_lowered = item.question.lower()
        if asks_oge and "10 класс" in question_lowered:
            continue
        if asks_ege and "9 класс" in question_lowered:
            continue

        score = 0
        for q_token in question_tokens:
            if any(_fuzzy_token_match(q_token, i_token) for i_token in incoming_tokens):
                score += 1

        # Avoid accidental FAQ picks on single weak token overlap.
        min_match = 1 if len(question_tokens) <= 2 else 2
        if score < min_match:
            continue

        if score > best_score:
            best_score = score
            best_answer = item.answer

    if best_score <= 0 or best_answer is None:
        return None
    return best_answer.strip() or None


def _find_online_answer(kb: KnowledgeBaseSnapshot) -> str:
    online_keywords = ("онлайн", "платформ", "дистанц")
    weak_patterns = ("индивидуальный подход", "о форматах расскажу")
    for item in kb.faq:
        question_lowered = item.question.lower()
        if any(keyword in question_lowered for keyword in online_keywords):
            answer = item.answer.strip()
            if answer and not any(pattern in answer.lower() for pattern in weak_patterns):
                if "онлайн" not in answer.lower():
                    return f"Да, занятия проходят онлайн. {answer}"
                return answer
    return "Да, занятия проходят онлайн. Подключение обычно по ссылке, это удобно и без лишних сложностей."


def _format_lesson_format_answer(kb: KnowledgeBaseSnapshot) -> str:
    faq_answer = _find_faq_answer(kb, "Это индивидуальные уроки или групповые?")
    if faq_answer:
        return faq_answer
    return (
        "Можно заниматься и индивидуально, и в группе. "
        "После пробного урока подберем формат, который Вам удобнее."
    )


def _format_exam_prep_answer(*, subject: str | None, exam_type: str | None) -> str:
    if subject and exam_type:
        return f"Да, по {subject} готовлю к {exam_type}."
    if subject:
        return f"Да, по {subject} готовлю к ОГЭ и ЕГЭ."
    if exam_type:
        return f"Да, готовлю к {exam_type} по профильным предметам."
    return "Да, готовлю к ОГЭ и ЕГЭ."


def _format_teacher_answer(*, subject: str | None) -> str:
    if subject:
        teacher = get_teacher_name(subject)
        if teacher:
            return f"По предмету «{subject}» занятия ведет {teacher}."
    return format_teacher_directory()


_STATE_SCENARIOS: dict[str, list[str]] = {
    "ASK_EXAM_TYPE": ["уточнение экзамена", "экзамен", "ask_exam"],
    "INVITE_TRIAL": ["приглашение на пробный", "приглашение на пробник", "invite_trial"],
    "ASK_ROLE": ["уточнение роли", "ask_role"],
    "SEND_VK_LINK": ["отправка вк", "ссылка вк", "vk_link"],
    "DONE": ["done"],
}


def compose_base_draft(
    incoming_text: str,
    *,
    source: str | None,
    current_state: str,
    response_state: str,
    requirement_state: str,
    meta: dict[str, Any],
    kb: KnowledgeBaseSnapshot,
    use_templates: bool = False,
    offer_presentation_plan_b: bool = False,
) -> str:
    subject_value = meta.get("subject")
    exam_type_value = meta.get("exam_type")
    subject = subject_value if isinstance(subject_value, str) and subject_value.strip() else None
    exam_type = exam_type_value if isinstance(exam_type_value, str) and exam_type_value.strip() else None
    tariffs = _format_tariffs(kb, subject=subject, exam_type=exam_type) or ""
    lesson_format_value = meta.get("lesson_format")
    lesson_format = (
        lesson_format_value if isinstance(lesson_format_value, str) and lesson_format_value.strip() else None
    )
    trial_invite_sent = bool(meta.get("trial_invite_sent"))
    price_text = _find_price_text(kb, subject=subject, exam_type=exam_type, lesson_format=lesson_format) or ""
    schedule = _format_schedule(kb, subject=subject) or ""
    trial_slots = _trial_slots_for_subject(kb, subject=subject, exam_type=exam_type) or ""
    skip_n = int(meta.get("trial_slots_proposed_count", 0))
    trial_slot_proposal = _pick_one_trial_slot(kb, subject=subject, exam_type=exam_type, skip_n=skip_n) or ""
    vk_url = _pick_vk_url(kb, subject)

    context = {
        "exam_type": str(meta.get("exam_type") or "ЕГЭ/ОГЭ"),
        "subject": str(meta.get("subject") or "история/обществознание"),
        "role": str(meta.get("role") or ""),
        "prices": price_text or tariffs,
        "schedule": schedule,
        "trial_slots": trial_slots,
        "vk_url": vk_url,
    }

    template: str | None = None
    if use_templates:
        scenario_candidates: list[str] = []
        if current_state == "NEW":
            scenario_candidates += ["первый контакт", "first_contact"]
        if response_state == "FAQ_ANSWERING":
            scenario_candidates += ["ответ на вопрос", "faq", "faq_answer"]
        scenario_candidates += _STATE_SCENARIOS.get(requirement_state, [])
        scenario_candidates.append(requirement_state)
        template = _pick_template(kb, source=source, scenario_candidates=scenario_candidates)

    parts: list[str] = []
    if template:
        parts.append(_render_template(template, context))

    asked_price = message_asks_price(incoming_text)
    asked_schedule = message_asks_schedule(incoming_text)
    asked_online = message_asks_online_format(incoming_text)
    asked_payment = message_asks_payment(incoming_text)
    asked_lesson_format = message_asks_lesson_format(incoming_text)
    asked_exam_prep = message_asks_exam_prep(incoming_text)
    asked_teacher = message_asks_teacher(incoming_text)
    asked_signup = message_asks_signup(incoming_text)

    if response_state == "FAQ_ANSWERING":
        # НЕ добавляем захардкоженные вступительные фразы — LLM сам естественно ответит
        # Добавляем только конкретную информацию (цены, расписание)

        if asked_price:
            if price_text:
                parts.append(price_text)
            elif tariffs:
                parts.append(tariffs)
            elif subject and exam_type and (kb.prices or kb.tariffs):
                # KB has price data but nothing matched — needs manager help
                parts.append("Пока не вижу точную стоимость по вашему запросу, уточню и вернусь.")
            # Else: missing exam/subject — don't generate phrasing;
            # LLM + ensure_ends_with_question will ask the funnel question

        if asked_payment and not asked_price and not asked_schedule and not asked_signup:
            faq_answer = _find_faq_answer(kb, incoming_text)
            if faq_answer:
                parts.append(faq_answer)
            else:
                parts.append("Оплата обычно по ссылке или QR-коду за месяц вперед. Можно выбрать удобную дату платежа.")

        if asked_schedule:
            if not trial_invite_sent and requirement_state in {"ASK_EXAM_TYPE", "INVITE_TRIAL"}:
                parts.append("После пробного занятия сможем подобрать удобное для вас время.")
            elif schedule:
                parts.append(schedule)
            else:
                parts.append("После пробного урока подберем удобное расписание под Ваше время.")

        if asked_online and not asked_price and not asked_schedule and not asked_payment:
            parts.append(_find_online_answer(kb))

        if asked_lesson_format and not asked_price and not asked_schedule and not asked_online and not asked_payment:
            parts.append(_format_lesson_format_answer(kb))

        if asked_exam_prep and not asked_price and not asked_schedule and not asked_online and not asked_payment:
            parts.append(_format_exam_prep_answer(subject=subject, exam_type=exam_type))

        if asked_teacher and not asked_price and not asked_schedule and not asked_online and not asked_payment:
            parts.append(_format_teacher_answer(subject=subject))

        if (
            asked_signup
            and not asked_price
            and not asked_schedule
            and not asked_online
            and not asked_payment
            and not asked_lesson_format
            and not asked_exam_prep
            and not asked_teacher
        ):
            if requirement_state == "INVITE_TRIAL":
                parts.append("Записаться можно через бесплатный пробный урок.")
                if not trial_invite_sent:
                    parts.append(
                        "Предлагаю посетить бесплатный пробный урок, на котором расскажу, как проходят занятия."
                    )
                if trial_slot_proposal:
                    parts.append(trial_slot_proposal)
            elif requirement_state == "ASK_ROLE":
                trial_time_value = meta.get("trial_time")
                trial_time = trial_time_value.strip() if isinstance(trial_time_value, str) else ""
                if trial_time:
                    parts.append(f"Записываю на {trial_time})")
                else:
                    parts.append("Остался один шаг для завершения записи.")
            elif requirement_state == "SEND_VK_LINK":
                parts.append("Для завершения записи напишите, пожалуйста, в ВК по ссылке ниже.")
                if vk_url:
                    parts.append(vk_url)
            elif requirement_state == "PAUSE":
                parts.append("Хорошо, напишите, когда будете готовы продолжить запись.")
            elif requirement_state == "DONE":
                parts.append("Запись уже оформлена. Продолжим в ВК.")
            else:
                parts.append("Запись начинается с бесплатного пробного урока.")

        if (
            not asked_price
            and not asked_schedule
            and not asked_online
            and not asked_payment
            and not asked_lesson_format
            and not asked_exam_prep
            and not asked_teacher
            and not asked_signup
        ):
            faq_answer = _find_faq_answer(kb, incoming_text)
            if faq_answer:
                parts.append(faq_answer)

        if not parts:
            if requirement_state == "ASK_ROLE":
                trial_time_value = meta.get("trial_time")
                trial_time = trial_time_value.strip() if isinstance(trial_time_value, str) else ""
                if trial_time:
                    parts.append(f"Записываю на {trial_time})")
                else:
                    parts.append("Уточню информацию и вернусь к Вам)")
            elif requirement_state not in {"ASK_EXAM_TYPE", "INVITE_TRIAL", "SEND_VK_LINK"}:
                parts.append("Уточню информацию и вернусь к Вам)")
            # For ASK_EXAM_TYPE, INVITE_TRIAL, SEND_VK_LINK:
            # leave empty — LLM generates from context,
            # ensure_ends_with_question is safety net

    should_append_funnel_step = response_state != "FAQ_ANSWERING" or requirement_state == "INVITE_TRIAL"
    if requirement_state == "INVITE_TRIAL" and should_append_funnel_step:
        if offer_presentation_plan_b:
            parts.append(PLAN_B_PRESENTATION_TEXT)
        elif not trial_invite_sent:
            if trial_slot_proposal:
                parts.append(
                    "Предлагаю посетить бесплатный пробный урок, на котором расскажу, как проходят занятия."
                )
                parts.append(trial_slot_proposal)
            else:
                # No slots at all for this subject → immediate Plan B
                parts.append(PLAN_B_NO_SLOTS_TEXT)
                meta["trial_plan_b_sent"] = True
        elif trial_slot_proposal and int(meta.get("trial_slots_proposed_count", 0)) > 0:
            # Slot rotation: trial already sent but we have a new slot to propose
            parts.append(trial_slot_proposal)
    elif requirement_state == "ASK_ROLE" and should_append_funnel_step:
        trial_time_value = meta.get("trial_time")
        trial_time = trial_time_value.strip() if isinstance(trial_time_value, str) else ""
        if trial_time:
            parts.append(f"Записываю на {trial_time})")
    elif requirement_state == "SEND_VK_LINK" and should_append_funnel_step:
        if not trial_invite_sent:
            # Guard: don't send VK link without first inviting to trial
            parts.append(
                "Предлагаю посетить бесплатный пробный урок, на котором расскажу, как проходят занятия."
            )
            if trial_slot_proposal:
                parts.append(trial_slot_proposal)
        else:
            role_value = meta.get("role")
            role = role_value.strip().lower() if isinstance(role_value, str) else ""
            if "род" in role:
                parts.append(
                    f"{vk_url} перешлите, пожалуйста, эту ссылку ребенку. Пусть добавляется в друзья — "
                    "там расскажу, как подключиться.\n\n"
                    "Обязательно напишите фамилию и имя ребенка и Ваш номер телефона, привязанный к WhatsApp. "
                    "Это нужно, чтобы я смог(ла) найти его заявку в ВК и отправить информацию насчет пробного занятия."
                )
            elif "уч" in role:
                parts.append(
                    f"{vk_url} добавляйтесь в друзья — там расскажу, как подключиться.\n\n"
                    "Обязательно напишите, как Вы подписаны в ВК, и Ваш номер телефона, привязанный к WhatsApp. "
                    "Это нужно, чтобы я смог(ла) найти вашу заявку и отправить информацию насчет пробного занятия."
                )
            else:
                parts.append(f"{vk_url}\n\nНапишите, пожалуйста, туда, и я продолжу.")
    elif requirement_state == "PAUSE":
        # Клиент хочет паузу — мягкий ответ без давления
        pause_intent = meta.get("pause_intent", "thinking")
        if pause_intent == "confirm_later":
            parts.append("Хорошо, буду ждать)")
        elif pause_intent == "later":
            parts.append("Хорошо, напишите, когда определитесь)")
        else:  # thinking
            parts.append("Хорошо, подумайте) Напишите, когда определитесь — буду рад(а) помочь!")

    result = "\n\n".join(part for part in parts if part.strip())
    # Safety net: NEVER return empty draft — ensures LLM is always invoked
    # and can generate a contextually appropriate response.
    if not result.strip():
        result = "Ответ клиенту."
    return result
