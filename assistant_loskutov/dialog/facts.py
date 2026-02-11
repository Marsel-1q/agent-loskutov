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
]

_ROLE_PARENT = re.compile(
    r"\b("
    r"мама|папа|родител[ьи]|отец|мать|"
    r"сын(ок|а|у|ом|е)?|"
    r"доч(ь|ка|ке|кой|ку|ери)?|"
    r"реб[её]н(ок|ка|ку|ком|ке)|"
    r"дет(и|ей)"
    r")\b",
    re.IGNORECASE,
)
_ROLE_STUDENT = re.compile(
    r"\b("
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
_THINKING = re.compile(r"\b(подума(ю|ем)|позже|потом|пока не знаю|возможно)\b", re.IGNORECASE)
_PAUSE_INTENT = re.compile(
    r"\b("
    r"подума(ю|ем)|позже|потом|пока не знаю|возможно|"
    r"уточню?|уточним|спрошу?|посоветуюсь|посовещаюсь|"
    r"не\s*сейчас|чуть\s*позже|перезвон|на\s*связи|"
    r"напишу\s*позже|дам\s*знать|свяжусь"
    r")\b",
    re.IGNORECASE,
)
_CONFIRM_LATER = re.compile(r"\b(дам знать|свяжусь|напишу|позвоню|отпишусь)\b", re.IGNORECASE)
_RE_TIME = re.compile(r"\b([01]?\d|2[0-3]):[0-5]\d\b")
_RE_TRIAL_TIME_NOT_SUITABLE = re.compile(
    r"(не\s*подход(ит|ят)\s*(ни\s*одно|ни\s*один)\s*(из\s*предложенн(ых|ого))?\s*(время|слот|окно)?"
    r"|не\s*подход(ит|ят)\s*(время|слот|окно|времена|слоты|окна)"
    r"|ни\s*одно\s*(из\s*предложенн(ых|ого)\s*)?(время|слот|окно)"
    r"|нет\s*подходящ(его|их)\s*(времени|слотов|окон)"
    r"|все\s*(времена|слоты|окна)\s*неудобн(ы|ые|о)"
    r"|неудобн(о|ы|ые)\s*(времена|слоты|окна))",
    re.IGNORECASE,
)
_RE_PRESENTATION_CONTEXT = re.compile(r"\b(презентац(ия|ию|ии|ией)?|видео|ролик)\b", re.IGNORECASE)
_RE_CLEAN = re.compile(r"[^a-zа-яё0-9\s]", re.IGNORECASE)
_RE_INDIVIDUAL = re.compile(r"\b(инд\b|инд\.\b|индивидуал(ьн(ые|ый|ого|ом|ой|ую))?)\b", re.IGNORECASE)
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
    r"\b(расписани\w*|когда\s+занят\w*|когда\s+урок\w*|время\s+занят\w*|время\s+урок\w*|дни\s+занят\w*)\b",
    re.IGNORECASE,
)
_RE_PAYMENT_QUESTION = re.compile(r"\b(оплат(а|ить|ы)|плат(еж|ить|а)|рассрочк|предоплат)\b", re.IGNORECASE)
_RE_MATH_BASE = re.compile(r"\b(база|баз(а|у|ой)|базовый)\b", re.IGNORECASE)
_RE_MATH_PROFILE = re.compile(r"\b(профиль|профил(ь|я|ю|ем)|профильный)\b", re.IGNORECASE)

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
    has_time = bool(_RE_TIME.search(text))
    if has_trial_context or has_time:
        if _YES.search(text):
            return "yes"
    return None


def extract_lesson_format(text: str) -> str | None:
    if _RE_INDIVIDUAL.search(text):
        return "индивидуальные"
    return None


def extract_math_level(text: str) -> str | None:
    if _RE_MATH_PROFILE.search(text):
        return "профиль"
    if _RE_MATH_BASE.search(text):
        return "база"
    return None


def extract_trial_time(text: str) -> str | None:
    match = _RE_TIME.search(text)
    if not match:
        return None
    value = match.group(0).strip()
    return value or None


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
    matches = _RE_GRADE.findall(text) + _RE_GRADE_CASED.findall(text)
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

    trial_time_not_suitable = extract_trial_time_not_suitable(text)
    if trial_time_not_suitable:
        facts["trial_time_not_suitable"] = trial_time_not_suitable

    presentation_interest = extract_presentation_interest(text)
    if presentation_interest:
        facts["presentation_interest"] = presentation_interest

    grade = extract_grade(text)
    if grade is not None:
        facts["grade"] = str(grade)

    pause_intent = extract_pause_intent(text)
    if pause_intent:
        facts["pause_intent"] = pause_intent

    return facts
