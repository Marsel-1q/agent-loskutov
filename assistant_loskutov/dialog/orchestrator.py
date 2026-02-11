from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from assistant_loskutov.dialog.compose import (
    PLAN_B_PRESENTATION_TEXT,
    compose_base_draft,
    select_price_text,
    select_trial_slots,
    select_vk_url,
)
from assistant_loskutov.dialog.facts import (
    extract_facts,
    message_asks_price,
    message_has_greeting,
    message_has_question,
)
from assistant_loskutov.dialog.fsm import decide_fsm
from assistant_loskutov.dialog.style import ensure_ends_with_question, question_for_state
from assistant_loskutov.kb.models import KnowledgeBaseSnapshot
from assistant_loskutov.kb.service import KnowledgeBaseService
from assistant_loskutov.llm.openai_service import LLMError, OpenAIService

_RE_SHORT_YES = re.compile(r"^\s*(да|ага|угу|ок|okay|хорошо|конечно|давайте)\s*[!?.…]*\s*$", re.IGNORECASE)
_RE_SHORT_NO = re.compile(r"^\s*(нет|неа)\s*[!?.…]*\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class DraftResult:
    draft_text: str
    stored_state: str
    meta: dict[str, Any]
    llm_used: bool
    llm_error: str | None


class DialogOrchestrator:
    def __init__(
        self,
        *,
        kb_service: KnowledgeBaseService | None = None,
        llm_service: OpenAIService | None = None,
    ) -> None:
        self._kb_service = kb_service
        self._llm_service = llm_service

    def generate_draft(
        self,
        incoming_text: str,
        *,
        current_state: str,
        meta: dict[str, Any] | None,
        source: str | None,
        history: Sequence[tuple[str, str]] | None = None,
    ) -> DraftResult:
        updated_meta: dict[str, Any] = dict(meta or {})
        volatile_fact_keys = {"trial_time_not_suitable"}

        # Use client history to recover facts that may have been provided before
        # the current message (for example, when manager replied manually in Bitrix).
        if history:
            for direction, text in history:
                if direction != "in" or not isinstance(text, str) or not text.strip():
                    continue
                for key, value in extract_facts(text).items():
                    if key in volatile_fact_keys:
                        continue
                    if key not in updated_meta:
                        updated_meta[key] = value

        # Facts from the current client message have the highest priority.
        current_facts = extract_facts(incoming_text)
        updated_meta.update(current_facts)
        if "trial_time_not_suitable" not in current_facts:
            updated_meta.pop("trial_time_not_suitable", None)

        def parse_grade(value: Any) -> int | None:
            if isinstance(value, int):
                return value
            if isinstance(value, str) and value.strip().isdigit():
                parsed = int(value.strip())
                return parsed if 1 <= parsed <= 11 else None
            return None

        def subject_from_meta(meta: dict[str, Any]) -> str | None:
            subject_value = meta.get("subject")
            if isinstance(subject_value, str) and subject_value.strip():
                return subject_value.strip().lower()
            return None

        def starts_with_greeting(text: str) -> bool:
            first = text.lstrip()
            if not first:
                return False
            first_line = first.splitlines()[0].strip().lower()
            first_line = re.sub(r"[!?.…,;:]+", "", first_line).strip()
            return bool(
                re.match(
                    r"^(здравствуйте|здрасьте|привет(ствую)?|добрый\s+(день|вечер)|доброе\s+утро|доброго\s+(дня|вечера|утра))\b",
                    first_line,
                )
            )

        def strip_leading_greeting(text: str) -> str:
            stripped = text.lstrip()
            if not stripped:
                return text
            lines = stripped.splitlines()
            first_line = lines[0].strip()
            without = re.sub(
                r"^(здравствуйте|здрасьте|привет(ствую)?|добрый\s+(день|вечер)|доброе\s+утро|доброго\s+(дня|вечера|утра))"
                r"[!?.…,;:\s]*(?:[🙂😊😄😁😉]+)?\s*",
                "",
                first_line,
                flags=re.IGNORECASE,
            ).strip()
            if without and without != first_line:
                lines[0] = without
                return "\n".join(lines).strip()
            if starts_with_greeting(first_line):
                return "\n".join(lines[1:]).strip()
            return text.strip()

        # Greeting policy: greet once and only when client greets.
        client_greeted = message_has_greeting(incoming_text)
        assistant_greeted = bool(updated_meta.get("assistant_greeted"))
        if not assistant_greeted and history:
            for direction, text in history:
                if direction == "out_draft" and isinstance(text, str) and starts_with_greeting(text):
                    assistant_greeted = True
                    break
        allow_greeting = client_greeted and not assistant_greeted

        kb_snapshot = self._kb_service.get_snapshot() if self._kb_service else KnowledgeBaseSnapshot.empty()
        offer_presentation_plan_b = False

        if current_state == "INVITE_TRIAL":
            if (
                bool(updated_meta.get("trial_plan_b_sent"))
                and "presentation_interest" not in current_facts
                and not current_facts.get("trial_time")
            ):
                if _RE_SHORT_YES.match(incoming_text):
                    updated_meta["presentation_interest"] = "yes"
                elif _RE_SHORT_NO.match(incoming_text):
                    updated_meta["presentation_interest"] = "no"

            if (
                current_facts.get("trial_time_not_suitable") == "yes"
                and updated_meta.get("presentation_interest") != "yes"
            ):
                offer_presentation_plan_b = True
                updated_meta["trial_plan_b_sent"] = True

            trial_time = updated_meta.get("trial_time")
            if (
                isinstance(trial_time, str)
                and trial_time.strip()
                and current_facts.get("trial_time_not_suitable") != "yes"
                and updated_meta.get("trial_interest") not in {"no", "thinking"}
            ):
                updated_meta["trial_interest"] = "yes"
                updated_meta.pop("trial_time_not_suitable", None)
        if updated_meta.get("presentation_interest") == "yes":
            updated_meta["trial_interest"] = "yes"

        grade = parse_grade(updated_meta.get("grade"))
        if grade is not None and grade < 9:
            subject = subject_from_meta(updated_meta)
            if subject == "математика":
                forced = (
                    "Здравствуйте! Извините, я сейчас занимаюсь только подготовкой к экзаменам.\n\n"
                )
            else:
                forced = (
                    "Здравствуйте! Извините, пока не беру заказы до 9 класса. "
                    "Но я зафиксирую ваши контакты на будущее, когда появятся свободные места"
                )

            final_forced = forced if allow_greeting else strip_leading_greeting(forced)
            updated_meta["assistant_greeted"] = bool(updated_meta.get("assistant_greeted")) or starts_with_greeting(
                final_forced
            )
            return DraftResult(
                draft_text=final_forced,
                stored_state="DONE",
                meta=updated_meta,
                llm_used=False,
                llm_error=None,
            )

        # Explicitly non-exam requests (not OGE/EGE): refuse and ask to align to exam prep.
        if not updated_meta.get("exam_type") and re.search(
            r"\b(впр|олимпиад|вуз|университет|колледж|сессия|курсов(ая|ой)|диплом)\b",
            incoming_text.lower(),
        ):
            forced = "Здравствуйте! Извините, такие заказы не беру, занимаюсь только подготовкой к ОГЭ и ЕГЭ"
            final_forced = forced if allow_greeting else strip_leading_greeting(forced)
            updated_meta["assistant_greeted"] = bool(updated_meta.get("assistant_greeted")) or starts_with_greeting(
                final_forced
            )
            return DraftResult(
                draft_text=final_forced,
                stored_state="DONE",
                meta=updated_meta,
                llm_used=False,
                llm_error=None,
            )

        decision = decide_fsm(current_state, updated_meta, has_question=message_has_question(incoming_text))
        trial_invite_sent_before = bool(updated_meta.get("trial_invite_sent"))

        locked_fragments: list[str] = []
        asked_price = message_asks_price(incoming_text)
        if asked_price:
            price_text = select_price_text(kb_snapshot, meta=updated_meta)
            if price_text:
                locked_fragments.append(price_text)
        if decision.requirement_state == "INVITE_TRIAL" and decision.response_state != "FAQ_ANSWERING":
            if offer_presentation_plan_b:
                locked_fragments.append(PLAN_B_PRESENTATION_TEXT)
            else:
                trial_slots = select_trial_slots(kb_snapshot, meta=updated_meta)
                if trial_slots:
                    locked_fragments.append(trial_slots)
        if decision.requirement_state == "SEND_VK_LINK":
            locked_fragments.append(select_vk_url(kb_snapshot, meta=updated_meta))

        base_draft = compose_base_draft(
            incoming_text,
            source=source,
            current_state=current_state,
            response_state=decision.response_state,
            requirement_state=decision.requirement_state,
            meta=updated_meta,
            kb=kb_snapshot,
            use_templates=False,
            offer_presentation_plan_b=offer_presentation_plan_b,
        )
        # Mark uncertain answers before LLM rewrite so manager handoff does not depend
        # on model phrasing.
        base_lowered = base_draft.lower()
        needs_manager_help = any(
            phrase in base_lowered
            for phrase in [
                "уточню и напишу",
                "уточню и вернусь",
                "не вижу точную стоимость",
                "не подскажу",
            ]
        )

        if decision.requirement_state == "SEND_VK_LINK":
            updated_meta["vk_link_sent"] = True

        final_text = base_draft
        llm_used = False
        llm_error: str | None = None
        if self._llm_service is not None and not needs_manager_help:
            required_question = question_for_state(decision.requirement_state, meta=updated_meta)
            history_lines: list[str] = []
            for direction, text in list(history or [])[-15:]:
                if direction == "in":
                    label = "Клиент"
                elif direction == "out_draft":
                    label = "Ассистент (draft)"
                else:
                    label = "Менеджер"
                history_lines.append(f"{label}: {text}")
            history_block = "\n".join(history_lines) if history_lines else "<нет>"

            # Build FAQ reference block
            faq_lines: list[str] = []
            for faq_item in kb_snapshot.faq[:10]:  # Limit to 10 FAQ items
                faq_lines.append(f"В: {faq_item.question}\nО: {faq_item.answer}")
            faq_block = "\n\n".join(faq_lines) if faq_lines else "<нет>"

            # NOTE: Правила регламента (guide) теперь в system prompt LLM, 
            # не читаем из Google Sheets — они статичны и версионируемы в коде

            context = (
                "ВАЖНО: Прочитай историю диалога внимательно — клиент мог уже сообщить предмет/экзамен ранее!\n\n"
                "Состояния FSM:\n"
                f"- current_state={current_state}\n"
                f"- response_state={decision.response_state}\n"
                f"- requirement_state={decision.requirement_state}\n\n"
                "Факты (meta) — уже известные данные о клиенте:\n"
                f"{updated_meta}\n\n"
                "Источник:\n"
                f"{source or '-'}\n\n"
                "ИСТОРИЯ ДИАЛОГА (ОБЯЗАТЕЛЬНО учитывать при ответе!):\n"
                f"{history_block}\n\n"
                "FAQ (используй эти ответы если вопрос клиента подходит):\n"
                f"{faq_block}\n\n"
            )

            if required_question.strip():
                context += (
                    "Обязательный вопрос (последняя строка, дословно):\n"
                    f"{required_question}\n\n"
                )
            else:
                context += "В конце вопрос задавать не нужно.\n\n"

            context += (
                "Текущее входящее сообщение:\n"
                f"{incoming_text!r}"
            )
            try:
                candidate_text = self._llm_service.rewrite_draft(base_draft, context=context)

                def normalize_for_match(value: str) -> str:
                    return re.sub(r"\s+", " ", value).strip().lower()

                def extract_urls(value: str) -> set[str]:
                    urls = set()
                    for match in re.findall(r"https?://\\S+", value):
                        cleaned = match.rstrip(").,;!?\\]\\}>\\\"'")
                        if cleaned:
                            urls.add(cleaned)
                    return urls

                candidate_norm = normalize_for_match(candidate_text)
                missing_fragments = [
                    fragment for fragment in locked_fragments if normalize_for_match(fragment) not in candidate_norm
                ]
                allowed_urls = extract_urls(base_draft)
                for fragment in locked_fragments:
                    allowed_urls |= extract_urls(fragment)
                candidate_urls = extract_urls(candidate_text)
                extra_urls = candidate_urls - allowed_urls

                if missing_fragments:
                    final_text = base_draft
                    llm_used = False
                    llm_error = "LLM dropped protected KB fragment; used base draft"
                elif extra_urls:
                    final_text = base_draft
                    llm_used = False
                    llm_error = "LLM added unknown URL; used base draft"
                else:
                    final_text = candidate_text
                    llm_used = True
            except LLMError as exc:
                final_text = base_draft
                llm_error = str(exc)

        if needs_manager_help:
            final_text = final_text.strip() or "Уточню информацию и вернусь к Вам)"
        else:
            final_text = ensure_ends_with_question(final_text, state=decision.requirement_state, meta=updated_meta)
        if decision.requirement_state == "INVITE_TRIAL" and not trial_invite_sent_before:
            updated_meta["trial_invite_sent"] = True
        if needs_manager_help:
            updated_meta["_needs_manager_help"] = True
        else:
            updated_meta.pop("_needs_manager_help", None)
        if not allow_greeting:
            final_text = strip_leading_greeting(final_text)
        if allow_greeting and starts_with_greeting(final_text):
            updated_meta["assistant_greeted"] = True
        elif assistant_greeted:
            updated_meta["assistant_greeted"] = True
        return DraftResult(
            draft_text=final_text,
            stored_state=decision.stored_state_after,
            meta=updated_meta,
            llm_used=llm_used,
            llm_error=llm_error,
        )
