from __future__ import annotations

import re


_RE_EXAM_EGE = re.compile(r"\bегэ\b", re.IGNORECASE)
_RE_EXAM_OGE = re.compile(r"\bогэ\b", re.IGNORECASE)

_SUBJECT_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bистор(ия|ию|ией|ии)?\b", re.IGNORECASE), "история"),
    (re.compile(r"\bобщаг(а|у|ой|е)?\b", re.IGNORECASE), "обществознание"),
    (re.compile(r"\bобществознани(е|я|ю|ем|и)?\b", re.IGNORECASE), "обществознание"),
    (re.compile(r"\bобщество\b", re.IGNORECASE), "обществознание"),
    (re.compile(r"\bматематик(а|у|ой|е|и)?\b", re.IGNORECASE), "математика"),
    (re.compile(r"\bалгебр(а|у|ой|е)\b", re.IGNORECASE), "математика"),
    (re.compile(r"\bгеометр(ия|ию|ией|ии)?\b", re.IGNORECASE), "математика"),
    (re.compile(r"\bрусск(ий|ого|ому|им|ом|ая|ой)\b", re.IGNORECASE), "русский"),
    (re.compile(r"\bфизик(а|у|ой|е|и)?\b", re.IGNORECASE), "физика"),
    (re.compile(r"\bбиологи(я|ю|ей|и)?\b", re.IGNORECASE), "биология"),
    (re.compile(r"\bхими(я|ю|ей|и)?\b", re.IGNORECASE), "химия"),
    (re.compile(r"\bинформатик(а|у|ой|е|и)?\b", re.IGNORECASE), "информатика"),
    (re.compile(r"\bгеографи(я|ю|ей|и)?\b", re.IGNORECASE), "география"),
    (re.compile(r"\bлитератур(а|у|ой|е|ы)?\b", re.IGNORECASE), "литература"),
    (re.compile(r"\bанглийск(ий|ого|ому|им|ом|ая|ой)\b", re.IGNORECASE), "английский"),
]

_ROLE_PARENT = re.compile(
    r"\b("
    r"мам(а|ой|е|у)?|пап(а|ой|е|у)?|родител(ь|ем|я|ю|е|и|ей)?|отец|отцом|мать|"
    r"сын(ок|а|у|ом|е)?|"
    r"доч(ь|ка|ке|кой|ку|ки|ери)?|"
    r"реб[её]н(ок|ка|ку|ком|ке)|"
    r"дет(и|ей)"
    r")\b",
    re.IGNORECASE,
)
_ROLE_STUDENT = re.compile(
    r"\b("
    r"ученик(а|у|ом|е)?|учениц(а|е|у|ей)?|школьник(а|у|ом|е)?|школьниц(а|е|у|ей)?|"
    r"я\s*(ученик|ученица|школьник|школьница|учащийся)|"
    r"я\s*(в|из)\s*(9|10|11)\s*класс(е|а)?|"
    r"я\s*сдаю|"
    r"сдаю\s*(егэ|огэ)|"
    r"я\s*готовлюсь|"
    r"готовлюсь\s*(к)?\s*(егэ|огэ)|"
    r"я\s*хочу\s*сдать"
    r")\b",
    re.IGNORECASE,
)

_TRIAL_CONTEXT = re.compile(r"\b(пробн(ый|ого|ом)?|пробник|бесплатн(ый|ого|ом)? урок|пробное занятие)\b", re.IGNORECASE)
_YES = re.compile(r"\b(да|давайте|хочу|хотим|можно|соглас(ен|на)|запишите)\b", re.IGNORECASE)
_NO = re.compile(r"\b(нет|не надо|не нужно|не хочу|не интересно|неинтересно)\b", re.IGNORECASE)
_THINKING = re.compile(r"\b(подума(ю|ем)|позже|потом|пока не знаю)\b", re.IGNORECASE)
# ── Definite pause: these words almost always mean a real pause ──
_PAUSE_DEFINITE = re.compile(
    r"\b("
    r"подума(ю|ем)|пока не знаю|"
    r"не\s*сейчас|"
    r"посоветуюсь|посовещаюсь|"
    r"подожд(ите|и|у|ем)|"
    r"дам\s*знать|свяжусь|"
    r"напишу\s*позже|отвечу\s*позже"
    r")\b",
    re.IGNORECASE,
)
# ── Ambiguous: may mean pause or just regular speech ──
_PAUSE_AMBIGUOUS = re.compile(
    r"\b("
    r"позже|потом|чуть\s*позже|напишу|"
    r"уточню?|уточним|спрошу?|"
    r"перезвон|на\s*связи|"
    r"верн(усь|емся)|отпишусь"
    r")\b",
    re.IGNORECASE,
)
# Combined for backward compat (used in extract_pause_intent)
_PAUSE_INTENT = re.compile(
    _PAUSE_DEFINITE.pattern + "|" + _PAUSE_AMBIGUOUS.pattern,
    re.IGNORECASE,
)
_CONFIRM_LATER = re.compile(
    r"\b(дам знать|свяжусь|напишу|позвоню|отпишусь|вернусь|отвечу\s*позже)\b",
    re.IGNORECASE,
)


def is_ambiguous_pause(text: str) -> bool:
    """Return True if pause_intent was triggered by an ambiguous word only.

    If _PAUSE_DEFINITE matches, pause is certain and no LLM check needed.
    If only _PAUSE_AMBIGUOUS matches, LLM verification is recommended.
    """
    if _PAUSE_DEFINITE.search(text):
        return False
    return bool(_PAUSE_AMBIGUOUS.search(text))
_RE_TIME_HHMM = re.compile(r"\b([01]?\d|2[0-3])\s*[:.\-]\s*([0-5]\d)\b")
_RE_TIME_COMPACT = re.compile(r"\b([01]\d|2[0-3])([0-5]\d)\b")
_RE_TIME_HOUR_ONLY = re.compile(
    r"\b(?:в|на)\s*([01]?\d|2[0-3])\b"
    r"(?!\s*[:.]\s*\d)"                                     # not HH:MM / HH.MM
    r"(?!\s*[-–]?\s*(?:ом|ый|ой|й|го|му|м)\b)"              # not ordinal (10-ом, 10-й, 10го)
    r"(?!\s*(?:класс|кл\b|лет|год|раз|человек|мест|урок|занят|минут|балл|месяц|недел|дн|час))",
    re.IGNORECASE,
)
_RE_TRIAL_TIME_NOT_SUITABLE = re.compile(
    r"(не\s*подход(ит|ят)\s*(ни\s*одно|ни\s*один)\s*(из\s*предложенн(ых|ого))?\s*(время|слот|окно)?"
    r"|не\s*подход(ит|ят)\s*(время|слот|окно|времена|слоты|окна)"
    r"|это\s*время\s*не\s*подход(ит|ят)"
    r"|мне\s*это\s*время\s*не\s*подход(ит|ят)"
    r"|неудобно\s*в\s*это\s*время"
    r"|ни\s*одно\s*(из\s*предложенн(ых|ого)\s*)?(время|слот|окно)"
    r"|нет\s*подходящ(его|их)\s*(времени|слотов|окон)"
    r"|все\s*(времена|слоты|окна)\s*неудобн(ы|ые|о)"
    r"|неудобн(о|ы|ые)\s*(времена|слоты|окна)"
    r"|не\s*получится\s*(в\s*это\s*время|в\s*это\s*день|в\s*\d)"
    r"|не\s*смог(у|ем)\s*(в\s*это\s*время|в\s*\d)"
    r"|в\s*это\s*время\s*не\s*(получится|смог(у|ем)|удобно|подходит)"
    r"|в\s*друг(ое|ой)\s*(время|день)"
    r"|можно\s*(по)?ранее|можно\s*(по)?раньше|можно\s*(по)?позже|можно\s*(по)?позднее"
    r"|а\s*(по)?раньше\s*(можно|есть|нет)|а\s*(по)?позже\s*(можно|есть|нет)"
    r"|не,?\s*не\s*(подходит|получится|удобно|могу|смогу))",
    re.IGNORECASE,
)
_RE_PRESENTATION_CONTEXT = re.compile(r"\b(презентац(ия|ию|ии|ией)?|видео|ролик)\b", re.IGNORECASE)
_RE_CLEAN = re.compile(r"[^a-zа-яё0-9\s]", re.IGNORECASE)
_RE_INDIVIDUAL = re.compile(
    r"\b(инд\b|инд\.\b|индивидуал(ьн(ые|ый|ого|ом|ой|ую|ое|о|ая))?)\b",
    re.IGNORECASE,
)
_RE_GROUP = re.compile(
    r"\b(групп(а|е|у|ой)|группов(ые|ый|ого|ом|ой|ую|ое)|вебинар(ы|ов|е|ом)?)\b",
    re.IGNORECASE,
)
_RE_ONLINE = re.compile(r"\b(онлайн|online|дистанцион|удаленн|удаленно)\b", re.IGNORECASE)
_RE_GRADE = re.compile(
    r"\b(5|6|7|8|9|10|11)\s*(?:класс(?:а|е|у|ом|ы|ах|ам)?|кл\.?)\b",
    re.IGNORECASE,
)
_RE_GRADE_CASED = re.compile(
    r"\b(5|6|7|8|9|10|11)\s*[- ]?(?:м|ом|ым|й|ый|ой)\s*класс(?:а|е|у|ом|ы|ах|ам)?\b",
    re.IGNORECASE,
)
_RE_PRICE_QUESTION = re.compile(r"\b(цен\w*|стоимост\w*|сколько\s+стоит|прайс)\b", re.IGNORECASE)
_RE_SCHEDULE_QUESTION = re.compile(
    r"\b(расписани\w*|когда\s+занят\w*|когда\s+урок\w*|время\s+занят\w*|время\s+урок\w*|дни\s+занят\w*|какое\s+время|какие\s+слот\w*)\b",
    re.IGNORECASE,
)
_RE_PAYMENT_QUESTION = re.compile(r"\b(оплат(а|ить|ы)|плат(еж|ить|а)|рассрочк|предоплат)\b", re.IGNORECASE)
_RE_MATH_BASE = re.compile(r"\b(база|баз(а|у|ой)|базовый)\b", re.IGNORECASE)
_RE_MATH_PROFILE = re.compile(r"\b(профиль|профил(ь|я|ю|ем)|профильный)\b", re.IGNORECASE)
_RE_LESSON_FORMAT_QUESTION = re.compile(
    r"\b(индивидуальн\w*|групп\w*|вебинар\w*|формат\w*\s+занят\w*|какой\s+формат)\b",
    re.IGNORECASE,
)
_RE_EXAM_PREP_QUESTION = re.compile(
    r"\b(готов(ите|ишь|ите\s*ли)?|подготовк\w*|к\s+экзамен\w*|к\s+огэ|к\s+егэ)\b",
    re.IGNORECASE,
)
_RE_TEACHER_QUESTION = re.compile(
    r"\b(кто\s+вед(ет|ёт)|кто\s+препода(ет|ёт)|кто\s+репетитор|как\s+зовут\s+преподавател\w*|имя\s+преподавател\w*)\b",
    re.IGNORECASE,
)
_RE_SIGNUP_QUESTION = re.compile(
    r"\b(запис(аться|ать|ываться|ываться)|как\s+записать(ся)?|как\s+начать|"
    r"как\s+это\s+можно\s+сделать|что\s+нужно\s+для\s+записи)\b",
    re.IGNORECASE,
)

_GREETING_PHRASES = [
    "привет",
    "приветик",
    "здравствуйте",
    "здрасьте",
    "добрый день",
    "добрый вечер",
    "доброе утро",
    "доброго дня",
    "доброго вечера",
    "доброго утра",
    "хай",
    "алло",
]


def extract_exam_type(text: str) -> str | None:
    if _RE_EXAM_EGE.search(text):
        return "ЕГЭ"
    if _RE_EXAM_OGE.search(text):
        return "ОГЭ"
    return None


def extract_subject(text: str) -> str | None:
    for pattern, subject in _SUBJECT_PATTERNS:
        if pattern.search(text):
            return subject
    return None


def extract_role(text: str) -> str | None:
    if _ROLE_PARENT.search(text):
        return "родитель"
    if _ROLE_STUDENT.search(text):
        return "ученик"
    return None


def extract_trial_interest(text: str) -> str | None:
    if _NO.search(text):
        return "no"
    if _THINKING.search(text):
        return "thinking"

    has_trial_context = bool(_TRIAL_CONTEXT.search(text))
    has_time = extract_trial_time(text) is not None
    if has_trial_context or has_time:
        if _YES.search(text):
            return "yes"
    return None


_RE_GROUP_NEGATED = re.compile(
    r"(не\s+(подходит|устраивает|нравится|хотим|хочу).*групп"
    r"|групп\w*(?:\s+\w+){0,3}\s+не\s+(подходит|устраивает|нравится)"
    r"|групп\w*\s+нам\s+не\s+подходит)",
    re.IGNORECASE,
)


def extract_lesson_format(text: str) -> str | None:
    has_individual = bool(_RE_INDIVIDUAL.search(text))
    has_group = bool(_RE_GROUP.search(text))
    negated_group = bool(_RE_GROUP_NEGATED.search(text))

    if has_individual:
        return "индивидуальные"
    if negated_group:
        return "индивидуальные"  # "групповой не подходит" → хочет индивидуальные
    if has_group:
        return "групповые"
    return None


def extract_math_level(text: str) -> str | None:
    if _RE_MATH_PROFILE.search(text):
        return "профиль"
    if _RE_MATH_BASE.search(text):
        return "база"
    return None


def _normalize_time(hour: int, minute: int) -> str:
    return f"{hour:02d}:{minute:02d}"


def extract_trial_time_hour_only(text: str) -> str | None:
    match = _RE_TIME_HOUR_ONLY.search(text)
    if not match:
        return None
    hour = int(match.group(1))
    return f"{hour:02d}"


def extract_trial_time(text: str) -> str | None:
    match_hhmm = _RE_TIME_HHMM.search(text)
    if match_hhmm:
        hour = int(match_hhmm.group(1))
        minute = int(match_hhmm.group(2))
        return _normalize_time(hour, minute)

    match_compact = _RE_TIME_COMPACT.search(text)
    if match_compact:
        hour = int(match_compact.group(1))
        minute = int(match_compact.group(2))
        return _normalize_time(hour, minute)

    hour_only = extract_trial_time_hour_only(text)
    if hour_only:
        return f"{hour_only}:00"
    return None


def extract_trial_time_not_suitable(text: str) -> str | None:
    if _RE_TRIAL_TIME_NOT_SUITABLE.search(text):
        return "yes"
    return None


def extract_presentation_interest(text: str) -> str | None:
    if not _RE_PRESENTATION_CONTEXT.search(text):
        return None
    if _NO.search(text):
        return "no"
    if _YES.search(text):
        return "yes"
    return None


def extract_grade(text: str) -> int | None:
    # Remove historical grade references:
    # "с 7 класса", "начиная с 7 класса" (but NOT "до 7 класса")
    cleaned = re.sub(
        r"(?:начиная\s+)?с\s+\d+\s*(?:класс(?:а|е|у|ом|ы|ах|ам)?|кл\.?)\b",
        "",
        text,
        flags=re.IGNORECASE,
    )
    matches = _RE_GRADE.findall(cleaned) + _RE_GRADE_CASED.findall(cleaned)
    if not matches:
        return None
    try:
        grade = int(matches[0])
    except ValueError:
        return None
    if 5 <= grade <= 11:
        return grade
    return None


def extract_pause_intent(text: str) -> str | None:
    """Определяет, хочет ли клиент взять паузу.
    
    Returns:
        'thinking' — клиент думает ('подумаю', 'пока не знаю')
        'later' — отложит на потом ('позже', 'не сейчас')
        'confirm_later' — обещает связаться ('напишу', 'дам знать')
        None — нет сигнала паузы
    """
    if not _PAUSE_INTENT.search(text):
        return None
    
    if _CONFIRM_LATER.search(text):
        return "confirm_later"
    if re.search(r"\b(позже|потом|не\s*сейчас|чуть\s*позже)\b", text, re.IGNORECASE):
        return "later"
    return "thinking"


def message_has_greeting(text: str) -> bool:
    lowered = text.strip().lower()
    if not lowered:
        return False
    normalized = _RE_CLEAN.sub(" ", lowered)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return any(phrase in normalized for phrase in _GREETING_PHRASES)


def message_has_question(text: str) -> bool:
    if _is_smalltalk(text):
        return False
    if "?" in text:
        return True
    lowered = text.lower()
    keywords = [
        "сколько",
        "стоимость",
        "цена",
        "когда",
        "как",
        "какой",
        "какая",
        "какие",
        "можно",
        "подскажите",
        "онлайн",
        "дистанционно",
        "формат",
        "оплата",
        "платить",
    ]
    return any(keyword in lowered for keyword in keywords)


def message_asks_price(text: str) -> bool:
    return bool(_RE_PRICE_QUESTION.search(text))


def message_asks_schedule(text: str) -> bool:
    return bool(_RE_SCHEDULE_QUESTION.search(text))


def message_asks_payment(text: str) -> bool:
    return bool(_RE_PAYMENT_QUESTION.search(text))


def message_asks_online_format(text: str) -> bool:
    return bool(_RE_ONLINE.search(text))


def message_asks_lesson_format(text: str) -> bool:
    return bool(_RE_LESSON_FORMAT_QUESTION.search(text))


def message_asks_exam_prep(text: str) -> bool:
    return bool(_RE_EXAM_PREP_QUESTION.search(text))


def message_asks_teacher(text: str) -> bool:
    return bool(_RE_TEACHER_QUESTION.search(text))


def message_asks_signup(text: str) -> bool:
    return bool(_RE_SIGNUP_QUESTION.search(text))


def _is_smalltalk(text: str) -> bool:
    lowered = text.strip().lower()
    if not lowered:
        return False
    if len(lowered) > 60:
        return False

    business_markers = [
        "урок",
        "занят",
        "подготов",
        "егэ",
        "огэ",
        "стоим",
        "цена",
        "распис",
        "когда",
        "время",
        "пробн",
        "вк",
        "ссылк",
        "тариф",
    ]
    if any(marker in lowered for marker in business_markers):
        return False

    normalized = _RE_CLEAN.sub(" ", lowered)
    normalized = re.sub(r"\s+", " ", normalized).strip()

    short_greetings = {
        "привет",
        "приветик",
        "здравствуйте",
        "здрасьте",
        "добрый день",
        "добрый вечер",
        "доброе утро",
        "хай",
        "алло",
    }
    if normalized in short_greetings:
        return True

    if any(phrase in normalized for phrase in ["как дела", "как вы", "что нового", "как жизнь"]):
        return True

    return False


def extract_facts(text: str) -> dict[str, str]:
    facts: dict[str, str] = {}

    exam_type = extract_exam_type(text)
    if exam_type:
        facts["exam_type"] = exam_type

    subject = extract_subject(text)
    if subject:
        facts["subject"] = subject

    role = extract_role(text)
    if role:
        facts["role"] = role

    trial_interest = extract_trial_interest(text)
    if trial_interest:
        facts["trial_interest"] = trial_interest

    lesson_format = extract_lesson_format(text)
    if lesson_format:
        facts["lesson_format"] = lesson_format

    math_level = extract_math_level(text)
    if math_level:
        facts["math_level"] = math_level

    trial_time = extract_trial_time(text)
    if trial_time:
        facts["trial_time"] = trial_time
    trial_time_hour_only = extract_trial_time_hour_only(text)
    if trial_time_hour_only:
        facts["trial_time_hour_only"] = trial_time_hour_only

    trial_time_not_suitable = extract_trial_time_not_suitable(text)
    if trial_time_not_suitable:
        facts["trial_time_not_suitable"] = trial_time_not_suitable

    presentation_interest = extract_presentation_interest(text)
    if presentation_interest:
        facts["presentation_interest"] = presentation_interest

    grade = extract_grade(text)
    if grade is not None:
        facts["grade"] = str(grade)
        if "exam_type" not in facts:
            if grade == 9:
                facts["exam_type"] = "ОГЭ"
            elif grade in {10, 11}:
                facts["exam_type"] = "ЕГЭ"

    pause_intent = extract_pause_intent(text)
    if pause_intent:
        facts["pause_intent"] = pause_intent

    return facts
