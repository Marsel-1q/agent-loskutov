from __future__ import annotations


_TEACHER_BY_SUBJECT: dict[str, str] = {
    "история": "Алексей Сергеевич",
    "обществознание": "Алексей Сергеевич",
    "математика": "Александра Максимовна",
    "русский язык": "Александра Павловна",
    "русский": "Александра Павловна",
    "физика": "Иван Александрович",
    "биология": "Вера Вадимовна",
    "литература": "Дарья Ильинична",
}


def get_teacher_name(subject: str | None) -> str | None:
    if not subject:
        return None
    normalized = subject.strip().lower()
    if not normalized:
        return None
    return _TEACHER_BY_SUBJECT.get(normalized)


def format_teacher_directory() -> str:
    # Keep deterministic order for stable responses/tests.
    lines = [
        "История и обществознание — Алексей Сергеевич",
        "Русский язык — Александра Павловна",
        "Физика — Иван Александрович",
        "Математика — Александра Максимовна",
        "Биология — Вера Вадимовна",
        "Литература — Дарья Ильинична",
    ]
    return "Преподаватели по предметам:\n" + "\n".join(f"- {line}" for line in lines)
