"""Parser for extracting information from Bitrix lead fields."""
from __future__ import annotations

import re

# Known subjects that can appear in lead titles (e.g., "Авито - физика")
KNOWN_SUBJECTS = [
    "физика",
    "математика", 
    "химия",
    "биология",
    "история",
    "обществознание",
    "общество",
    "русский",
    "литература",
    "английский",
    "информатика",
    "география",
]

# Build regex pattern for subjects
_SUBJECT_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(s) for s in KNOWN_SUBJECTS) + r")\b",
    re.IGNORECASE,
)


def extract_subject_from_title(title: str) -> str | None:
    """Extract subject from lead title.
    
    Examples:
        "Крестина - Авито - физика (Капранов Иван)" -> "физика"
        "Иван - Авито - биология" -> "биология"
        "Просто лид без предмета" -> None
    
    Args:
        title: Lead title from Bitrix
        
    Returns:
        Subject name (lowercase) or None if not found
    """
    if not title:
        return None
    
    match = _SUBJECT_PATTERN.search(title)
    if match:
        subject = match.group(1).lower()
        # Normalize "общество" -> "обществознание"
        if subject == "общество":
            subject = "обществознание"
        return subject
    
    return None
