from __future__ import annotations

import csv
import io
import threading
import time
import re
from urllib.parse import quote

import httpx

from assistant_loskutov.kb.models import FAQItem, KnowledgeBaseSnapshot, PriceRow, ScheduleItem, Tariff


def _normalize_key(value: str) -> str:
    return value.strip().lower()


def _is_row_empty(row: dict[str, str]) -> bool:
    for item in row.values():
        if item.strip():
            return False
    return True


def _pick(row: dict[str, str], keys: list[str]) -> str | None:
    for key in keys:
        if key in row and row[key].strip():
            return row[key].strip()
    # Fallback: prefix match for messy Google Sheets headers
    # e.g. "предмет математика физика..." should match "предмет"
    for key in keys:
        for row_key in row:
            if row_key.startswith(key) and row[row_key].strip():
                return row[row_key].strip()
    return None


class KnowledgeBaseService:
    def __init__(
        self,
        spreadsheet_id: str,
        *,
        ttl_seconds: int = 600,
        sheet_tariffs_name: str = "Цены",
        sheet_schedule_name: str = "Расписание",
        sheet_templates_name: str = "Шаблоны сообщений",
        sheet_faq_name: str = "faq",
        sheet_links_name: str = "Ссылки на ВК",
        sheet_guide_name: str = "guide",
        client: httpx.Client | None = None,
    ) -> None:
        self._spreadsheet_id = spreadsheet_id
        self._ttl_seconds = ttl_seconds
        self._sheet_tariffs_name = sheet_tariffs_name
        self._sheet_schedule_name = sheet_schedule_name
        self._sheet_templates_name = sheet_templates_name
        self._sheet_faq_name = sheet_faq_name
        self._sheet_links_name = sheet_links_name
        self._sheet_guide_name = sheet_guide_name
        self._client = client

        self._lock = threading.Lock()
        self._cached_snapshot: KnowledgeBaseSnapshot | None = None
        self._cached_at_monotonic: float | None = None

    def get_snapshot(self) -> KnowledgeBaseSnapshot:
        with self._lock:
            if self._cached_snapshot is not None and self._cached_at_monotonic is not None:
                if (time.monotonic() - self._cached_at_monotonic) < self._ttl_seconds:
                    return self._cached_snapshot

            try:
                snapshot = self._load_snapshot()
            except Exception:
                if self._cached_snapshot is not None:
                    return self._cached_snapshot
                return KnowledgeBaseSnapshot.empty()

            self._cached_snapshot = snapshot
            self._cached_at_monotonic = time.monotonic()
            return snapshot

    def get_prices(self) -> list[Tariff]:
        return self.get_snapshot().tariffs

    def get_price_rows(self) -> list[PriceRow]:
        return self.get_snapshot().prices

    def get_schedule(self) -> list[ScheduleItem]:
        return self.get_snapshot().schedule

    def get_faq(self) -> list[FAQItem]:
        return self.get_snapshot().faq

    def get_templates(self, source: str, scenario: str) -> str | None:
        snapshot = self.get_snapshot()
        source_key = _normalize_key(source)
        scenario_key = _normalize_key(scenario)
        return snapshot.templates.get(source_key, {}).get(scenario_key)

    def get_links(self) -> dict[str, str]:
        return self.get_snapshot().links

    def _sheet_csv_url(self, sheet_name: str) -> str:
        encoded_sheet_name = quote(sheet_name, safe="")
        return (
            f"https://docs.google.com/spreadsheets/d/{self._spreadsheet_id}"
            f"/gviz/tq?tqx=out:csv&sheet={encoded_sheet_name}"
        )

    def _fetch_sheet_csv(self, sheet_name: str) -> str:
        url = self._sheet_csv_url(sheet_name)
        if self._client is None:
            with httpx.Client(timeout=10.0) as client:
                response = client.get(url)
        else:
            response = self._client.get(url, timeout=10.0)

        response.raise_for_status()
        return response.text

    def _fetch_sheet_csv_safe(self, sheet_name: str) -> str:
        try:
            return self._fetch_sheet_csv(sheet_name)
        except Exception:
            return ""

    def _parse_csv_dict_rows(self, content: str) -> list[dict[str, str]]:
        reader = csv.DictReader(io.StringIO(content))
        if not reader.fieldnames:
            return []

        fieldnames = [name or "" for name in reader.fieldnames]
        normalized_fieldnames = [_normalize_key(name) if name else "" for name in fieldnames]

        rows: list[dict[str, str]] = []
        for row in reader:
            normalized_row: dict[str, str] = {}
            for fieldname, normalized in zip(fieldnames, normalized_fieldnames, strict=False):
                if not normalized:
                    continue
                value = row.get(fieldname) or ""
                normalized_row[normalized] = value.strip()

            if _is_row_empty(normalized_row):
                continue
            rows.append(normalized_row)

        return rows

    def _fetch_sheet_rows(self, sheet_name: str) -> list[dict[str, str]]:
        return self._parse_csv_dict_rows(self._fetch_sheet_csv(sheet_name))

    def _load_snapshot(self) -> KnowledgeBaseSnapshot:
        tariffs_csv = self._fetch_sheet_csv_safe(self._sheet_tariffs_name)
        tariffs_rows = self._parse_csv_dict_rows(tariffs_csv)
        price_rows = self._parse_price_rows(tariffs_rows)
        tariffs = self._parse_tariffs(tariffs_rows)
        if tariffs and not any(
            tariff.price_per_lesson or tariff.price_per_month for tariff in tariffs
        ):
            tariffs = []
        if not tariffs:
            tariffs = self._parse_tariffs_matrix(tariffs_csv)
        if not tariffs and price_rows:
            tariffs = self._tariffs_from_prices(price_rows)

        schedule_rows = self._fetch_sheet_rows_safe(self._sheet_schedule_name)
        templates_rows = self._fetch_sheet_rows_safe(self._sheet_templates_name)
        faq_rows = self._fetch_sheet_rows_safe(self._sheet_faq_name)
        links_rows = self._fetch_sheet_rows_safe(self._sheet_links_name)
        guide_rows = self._fetch_sheet_rows_safe(self._sheet_guide_name)

        links, vk_links = self._parse_links(links_rows)
        guide = self._parse_guide(guide_rows)

        return KnowledgeBaseSnapshot(
            tariffs=tariffs,
            prices=price_rows,
            schedule=self._parse_schedule(schedule_rows),
            faq=self._parse_faq(faq_rows),
            templates=self._parse_templates(templates_rows),
            links=links,
            vk_links=vk_links,
            guide=guide,
        )

    def _fetch_sheet_rows_safe(self, sheet_name: str) -> list[dict[str, str]]:
        try:
            return self._fetch_sheet_rows(sheet_name)
        except Exception:
            return []

    def _parse_tariffs(self, rows: list[dict[str, str]]) -> list[Tariff]:
        tariffs: list[Tariff] = []
        for row in rows:
            subject = _pick(row, ["предмет", "subject"])
            kind = _pick(row, ["тип", "type", "kind"]) or subject
            if not kind:
                continue
            tariffs.append(
                Tariff(
                    kind=kind,
                    subject=subject,
                    exam_type=_pick(row, ["экзамен", "тип экзамена", "exam_type"]),
                    price_per_lesson=_pick(
                        row,
                        [
                            "цена за урок",
                            "стоимость за урок",
                            "стоимость урока",
                            "цена",
                            "стоимость",
                            "price_per_lesson",
                            "lesson_price",
                            "price",
                        ],
                    ),
                    price_per_month=_pick(row, ["цена за месяц", "price_per_month", "month_price"]),
                    lessons_count=_pick(row, ["кол-во уроков", "количество уроков", "lessons_count"]),
                    notes=_pick(row, ["примечания", "notes", "note"]),
                    discounts=_pick(row, ["скидки", "discounts", "discount"]),
                )
            )
        return tariffs

    _RE_EXAM = re.compile(r"\b(егэ|огэ)\b", re.IGNORECASE)

    def _parse_price_rows(self, rows: list[dict[str, str]]) -> list[PriceRow]:
        price_rows: list[PriceRow] = []
        for row in rows:
            raw_subject = _pick(row, ["предмет", "subject"])
            price_text = _pick(row, ["текст цены", "price_text", "цена"])
            if not raw_subject or not price_text:
                continue
            exam_match = self._RE_EXAM.search(raw_subject)
            exam_type = exam_match.group(1).upper() if exam_match else None
            lowered_subject = raw_subject.lower()
            if "инд" in lowered_subject:
                lesson_format = "индивидуальные"
            elif "групп" in lowered_subject or "вебинар" in lowered_subject:
                lesson_format = "групповые"
            else:
                lesson_format = None
            price_rows.append(
                PriceRow(
                    raw_subject=raw_subject,
                    subject=raw_subject,
                    exam_type=exam_type,
                    lesson_format=lesson_format,
                    price_text=price_text,
                )
            )
        return price_rows

    def _tariffs_from_prices(self, prices: list[PriceRow]) -> list[Tariff]:
        tariffs: list[Tariff] = []
        for price in prices:
            tariffs.append(
                Tariff(
                    kind=price.raw_subject,
                    subject=price.subject,
                    exam_type=price.exam_type,
                    price_per_lesson=price.price_text,
                )
            )
        return tariffs

    def _parse_tariffs_matrix(self, content: str) -> list[Tariff]:
        if not content.strip():
            return []

        def extract_exam_type(row: list[str]) -> str | None:
            joined = " ".join(cell.strip() for cell in row).lower()
            if "огэ" in joined:
                return "ОГЭ"
            if "егэ" in joined:
                return "ЕГЭ"
            return None

        rows = [[cell.strip() for cell in raw_row] for raw_row in csv.reader(io.StringIO(content))]
        rows = [row for row in rows if any(cell.strip() for cell in row)]
        if len(rows) < 2:
            return []

        tariffs: list[Tariff] = []
        i = 0
        while i < len(rows):
            exam_type = extract_exam_type(rows[i])
            if not exam_type:
                i += 1
                continue

            j = i + 1
            while j < len(rows) and not any(cell.strip() for cell in rows[j]):
                j += 1
            k = j + 1
            while k < len(rows) and not any(cell.strip() for cell in rows[k]):
                k += 1
            if j >= len(rows) or k >= len(rows):
                break

            subjects_row = rows[j]
            prices_row = rows[k]
            max_len = max(len(subjects_row), len(prices_row))
            for idx in range(max_len):
                subject = subjects_row[idx].strip() if idx < len(subjects_row) else ""
                price = prices_row[idx].strip() if idx < len(prices_row) else ""
                if not subject or not price:
                    continue
                tariffs.append(
                    Tariff(
                        kind=f"{exam_type} {subject}".strip(),
                        subject=subject.strip(),
                        exam_type=exam_type,
                        price_per_lesson=price.strip(),
                    )
                )

            i = k + 1

        return tariffs

    def _parse_schedule(self, rows: list[dict[str, str]]) -> list[ScheduleItem]:
        schedule: list[ScheduleItem] = []
        # Extract subjects embedded in the header column name.
        # Some sheets use a header like "Предмет Математика Физика История Обществознание"
        # to list subjects that have NO available trial slots.
        # We create ScheduleItem entries with no time for these so the slot
        # selection knows they exist but have no slots → triggers Plan B.
        _header_subjects_added: set[str] = set()
        if rows:
            for col_key in rows[0]:
                if col_key.startswith("предмет ") and len(col_key) > len("предмет "):
                    header_tail = col_key[len("предмет "):].strip()
                    # Split by known subject-like tokens (capitalized words)
                    import re as _re
                    tokens = _re.split(r"\s+", header_tail)
                    current_subject: list[str] = []
                    for token in tokens:
                        if token and token[0].isupper() and current_subject:
                            # Previous accumulated tokens form a subject
                            subj = " ".join(current_subject)
                            if subj not in _header_subjects_added:
                                schedule.append(ScheduleItem(subject=subj))
                                _header_subjects_added.add(subj)
                            current_subject = [token]
                        else:
                            current_subject.append(token)
                    if current_subject:
                        subj = " ".join(current_subject)
                        if subj not in _header_subjects_added:
                            schedule.append(ScheduleItem(subject=subj))
                            _header_subjects_added.add(subj)
        for row in rows:
            schedule.append(
                ScheduleItem(
                    subject=_pick(row, ["предмет", "subject"]),
                    day_of_week=_pick(row, ["день недели", "день", "day_of_week"]),
                    time=_pick(
                        row,
                        [
                            "время",
                            "time",
                            "расписание уроков",
                            "расписание",
                            "слоты",
                            "время пробного",
                            "время пробного урока",
                        ],
                    ),
                    lesson_format=_pick(row, ["формат", "format", "lesson_format"]),
                )
            )
        return schedule

    def _parse_templates(self, rows: list[dict[str, str]]) -> dict[str, dict[str, str]]:
        templates: dict[str, dict[str, str]] = {}
        for row in rows:
            source = _pick(row, ["источник", "source"])
            scenario = _pick(row, ["тип", "scenario", "type"])
            text = _pick(row, ["текст", "text", "message"])
            if not source or not scenario or not text:
                continue
            source_key = _normalize_key(source)
            scenario_key = _normalize_key(scenario)
            templates.setdefault(source_key, {})[scenario_key] = text
        return templates

    def _parse_faq(self, rows: list[dict[str, str]]) -> list[FAQItem]:
        faq: list[FAQItem] = []
        for row in rows:
            question = _pick(row, ["вопрос", "question"])
            answer = _pick(row, ["ответ", "answer"])
            if not question or not answer:
                continue
            faq.append(FAQItem(question=question, answer=answer))
        return faq

    def _parse_links(self, rows: list[dict[str, str]]) -> tuple[dict[str, str], dict[str, str]]:
        links: dict[str, str] = {}
        vk_links: dict[str, str] = {}
        for row in rows:
            name = _pick(row, ["название", "name", "title", "предмет", "subject"])
            url = _pick(row, ["url", "ссылка", "link", "ссылка на вк"])
            if not name or not url:
                continue
            norm_name = _normalize_key(name)
            links[norm_name] = url
            vk_links[norm_name] = url
        return links, vk_links

    def _parse_guide(self, rows: list[dict[str, str]]) -> list[str]:
        """Parse guide sheet with conversation rules and regulations.
        
        The guide sheet may have any column structure - we just take
        the first non-empty cell from each row.
        """
        rules: list[str] = []
        for row in rows:
            # Try multiple possible column names first
            rule = _pick(row, [
                "правило", "rule", "текст", "text", "сценарий", "scenario",
                "описание", "description", "content", "инструкция", "instruction"
            ])
            # If no known column found, take any non-empty value
            if not rule:
                for value in row.values():
                    if value and value.strip():
                        rule = value.strip()
                        break
            if rule:
                rules.append(rule)
        return rules
