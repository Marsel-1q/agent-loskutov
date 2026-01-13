from __future__ import annotations

import re
from typing import Any

_RE_PRICE = re.compile(r"\b(сколько|стоимость|цена|прайс)\b", re.IGNORECASE)
_RE_READY = re.compile(
    r"\b(запишите|записать|хочу\s+записаться|готов(ы|а)?\s+начать|давайте\s+начнем)\b",
    re.IGNORECASE,
)
_RE_PHONE = re.compile(r"(?:\+?\d[\d\-\s\(\)]{8,}\d)")
_RE_PARENT_TRANSFER = re.compile(r"\b(сын|дочь|ребен(ок|ка)|контакт)\b", re.IGNORECASE)


def compute_priority(incoming_text: str, *, meta: dict[str, Any]) -> str:
    text = incoming_text.strip()
    if _RE_PRICE.search(text) or _RE_READY.search(text):
        return "P1"

    role = meta.get("role")
    if role == "родитель" and (_RE_PHONE.search(text) or _RE_PARENT_TRANSFER.search(text)):
        return "P2"

    if meta.get("trial_interest") == "thinking":
        return "P3"

    return "P4"
