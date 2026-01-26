from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Tariff:
    kind: str
    subject: str | None = None
    exam_type: str | None = None
    price_per_lesson: str | None = None
    price_per_month: str | None = None
    lessons_count: str | None = None
    notes: str | None = None
    discounts: str | None = None


@dataclass(frozen=True)
class PriceRow:
    raw_subject: str
    price_text: str
    subject: str | None = None
    exam_type: str | None = None
    lesson_format: str | None = None


@dataclass(frozen=True)
class ScheduleItem:
    subject: str | None = None
    day_of_week: str | None = None
    time: str | None = None
    lesson_format: str | None = None


@dataclass(frozen=True)
class FAQItem:
    question: str
    answer: str


@dataclass(frozen=True)
class KnowledgeBaseSnapshot:
    tariffs: list[Tariff]
    prices: list[PriceRow]
    schedule: list[ScheduleItem]
    faq: list[FAQItem]
    templates: dict[str, dict[str, str]]
    links: dict[str, str]
    vk_links: dict[str, str]
    guide: list[str] = None  # Conversation rules from guide sheet

    def __post_init__(self) -> None:
        if self.guide is None:
            object.__setattr__(self, "guide", [])

    @classmethod
    def empty(cls) -> "KnowledgeBaseSnapshot":
        return cls(tariffs=[], prices=[], schedule=[], faq=[], templates={}, links={}, vk_links={}, guide=[])
