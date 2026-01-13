from __future__ import annotations

import re

_RE_CALL_REQUEST = re.compile(
    r"\b(позвон(ите|и|ок)?|созвон|звонок|перезвоните|наберите|телефон|номер)\b",
    re.IGNORECASE,
)
_RE_AGGRESSION = re.compile(
    r"\b(вы\s+достали|достал[аи]?|хам(ы|ство)?|идиот|дурак|мошенник)\b",
    re.IGNORECASE,
)
_RE_PROFANITY = re.compile(
    r"\b(сука|бля|бляд|хер|пизд|еба|ёба|нахуй|н@хуй)\b",
    re.IGNORECASE,
)


def detect_handoff_reason(text: str) -> str | None:
    if _RE_CALL_REQUEST.search(text):
        return "клиент просит звонок/телефон"
    if _RE_PROFANITY.search(text) or _RE_AGGRESSION.search(text):
        return "агрессия/негатив"
    return None
