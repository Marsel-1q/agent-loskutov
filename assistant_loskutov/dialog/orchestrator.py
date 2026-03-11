from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

try:
    from langfuse import observe
except ImportError:
    def observe(**_kw):  # type: ignore[misc]
        def _decorator(fn):  # type: ignore[no-untyped-def]
            return fn
        return _decorator

from assistant_loskutov.core.settings import get_settings
from assistant_loskutov.dialog.compose import (
    PLAN_B_NO_SLOTS_TEXT,
    PLAN_B_PRESENTATION_TEXT,
    compose_base_draft,
    select_price_text,
    select_trial_slot_proposal,
    select_trial_slots,
    select_vk_url,
)
from assistant_loskutov.dialog.facts import (
    extract_facts,
    extract_trial_time,
    is_ambiguous_pause,
    message_asks_price,
    message_has_question,
)
from assistant_loskutov.dialog.fsm import FSMDecision, decide_fsm
from assistant_loskutov.dialog.style import ensure_ends_with_question, question_for_state
from assistant_loskutov.kb.models import KnowledgeBaseSnapshot
from assistant_loskutov.kb.service import KnowledgeBaseService
from assistant_loskutov.llm.openai_service import LLMError, OpenAIService

_RE_SHORT_YES = re.compile(
    r"^\s*(да|ага|угу|ок|okay|хорошо|конечно|давайте)"
    r"(\s*[,!]?\s*(да|давайте|хорошо|конечно|ладно|пожалуйста))?"
    r"\s*[!?.…]*\s*$",
    re.IGNORECASE,
)
_RE_SHORT_NO = re.compile(r"^\s*(нет|неа)\s*[!?.…]*\s*$", re.IGNORECASE)
# Broader regex for context-aware trial acceptance: matches multi-word
# affirmatives like "Да, конечно", "Хорошо, давайте", "Конечно!" etc.
_RE_CONTEXT_YES = re.compile(
    r"^\s*"
    r"(?:да|ага|ок|okay|хорошо|конечно|давайте|подходит|подойд[её]т|годится|можно|ладно|удобно)"
    r"(?:[,;!.…\s]+(?:да|ага|ок|okay|хорошо|конечно|давайте|подходит|подойд[её]т|годится|можно|ладно|удобно))*"
    r"\s*[!?.…]*\s*$",
    re.IGNORECASE,
)
_RE_LIKE_TIME_CHOICE = re.compile(r"\b(?:[01]?\d|2[0-3])(?:[:.\-][0-5]\d)?\b|\b(?:в|на)\s*(?:[01]?\d|2[0-3])\b", re.IGNORECASE)
_RE_SLOT_TIME = re.compile(r"\b([01]?\d|2[0-3])\s*[:.\-]\s*([0-5]\d)\b")
_FUNNEL_STATES = {"ASK_EXAM_TYPE", "INVITE_TRIAL", "ASK_ROLE", "SEND_VK_LINK", "PAUSE", "DONE"}
_LLM_REWRITE_FUNNEL_STATES = {"ASK_EXAM_TYPE", "INVITE_TRIAL", "ASK_ROLE", "SEND_VK_LINK", "PAUSE"}
_RE_FORBIDDEN_BY_STATE: dict[str, list[re.Pattern[str]]] = {
    "ASK_EXAM_TYPE": [
        re.compile(r"\bпробн", re.IGNORECASE),
        re.compile(r"\bслот", re.IGNORECASE),
        re.compile(r"\bвк\b", re.IGNORECASE),
        re.compile(r"\bзаписыва", re.IGNORECASE),
        re.compile(r"\bродителем или учеником\b", re.IGNORECASE),
    ],
    "INVITE_TRIAL": [
        re.compile(r"\bродителем или учеником\b", re.IGNORECASE),
        re.compile(r"\bк какому экзамену готовитесь\b", re.IGNORECASE),
        re.compile(r"\bпо какому предмету\b", re.IGNORECASE),
        re.compile(r"\bкак вы подписаны в вк\b", re.IGNORECASE),
        re.compile(r"\bфамилию и имя ребенка\b", re.IGNORECASE),
        re.compile(r"\bплан\s*б\b", re.IGNORECASE),
        re.compile(r"\bвидео с презентац", re.IGNORECASE),
    ],
    "ASK_ROLE": [
        re.compile(r"\bк какому экзамену готовитесь\b", re.IGNORECASE),
        re.compile(r"\bпо какому предмету\b", re.IGNORECASE),
        re.compile(r"\bкакое время вам удобно\b", re.IGNORECASE),
        re.compile(r"\bсвободные слоты\b", re.IGNORECASE),
        re.compile(r"\bкак вы подписаны в вк\b", re.IGNORECASE),
        re.compile(r"\bфамилию и имя ребенка\b", re.IGNORECASE),
    ],
    "SEND_VK_LINK": [
        re.compile(r"\bк какому экзамену готовитесь\b", re.IGNORECASE),
        re.compile(r"\bпо какому предмету\b", re.IGNORECASE),
        re.compile(r"\bкакое время вам удобно\b", re.IGNORECASE),
        re.compile(r"\bродителем или учеником\b", re.IGNORECASE),
    ],
    "PAUSE": [
        re.compile(r"\bпробн", re.IGNORECASE),
        re.compile(r"\bслот", re.IGNORECASE),
        re.compile(r"\bвк\b", re.IGNORECASE),
        re.compile(r"\bк какому экзамену готовитесь\b", re.IGNORECASE),
        re.compile(r"\bпо какому предмету\b", re.IGNORECASE),
        re.compile(r"\bродителем или учеником\b", re.IGNORECASE),
    ],
    "DONE": [
        re.compile(r"\bпробн", re.IGNORECASE),
        re.compile(r"\bслот", re.IGNORECASE),
        re.compile(r"\bк какому экзамену готовитесь\b", re.IGNORECASE),
        re.compile(r"\bпо какому предмету\b", re.IGNORECASE),
        re.compile(r"\bродителем или учеником\b", re.IGNORECASE),
    ],
}

logger = logging.getLogger(__name__)


def _normalize_for_match(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().lower()


def _extract_urls(value: str) -> set[str]:
    urls = set()
    for match in re.findall(r"https?://\S+", value):
        cleaned = match.rstrip(").,;!?\\]\\}>\\\"'")
        if cleaned:
            urls.add(cleaned)
    return urls


def _candidate_forbidden_for_state(
    candidate_text: str,
    *,
    requirement_state: str,
    offer_presentation_plan_b: bool = False,
) -> bool:
    patterns = _RE_FORBIDDEN_BY_STATE.get(requirement_state, [])
    # When Plan B is being offered, skip the patterns that match Plan B text itself.
    # Otherwise the validation rejects the very text it should send.
    _PLAN_B_PATTERN_SOURCES = {r"\bплан\s*б\b", r"\bвидео с презентац"}
    for pattern in patterns:
        if offer_presentation_plan_b and pattern.pattern in _PLAN_B_PATTERN_SOURCES:
            continue
        if pattern.search(candidate_text):
            return True
    return False


def _candidate_missing_state_requirement(
    candidate_text: str,
    *,
    requirement_state: str,
    required_question: str,
    required_vk_url: str,
) -> bool:
    lowered = candidate_text.lower()
    if requirement_state == "ASK_EXAM_TYPE":
        has_exam_markers = any(marker in lowered for marker in ("егэ", "огэ", "экзамен", "предмет", "профиль", "база"))
        return not has_exam_markers
    if requirement_state == "INVITE_TRIAL":
        has_trial_markers = any(marker in lowered for marker in ("пробн", "время", "удобно", "слот"))
        return not has_trial_markers
    if requirement_state == "ASK_ROLE":
        return "родител" not in lowered or "ученик" not in lowered
    if requirement_state == "SEND_VK_LINK":
        has_vk_marker = "вк" in lowered or "vk" in lowered
        has_required_url = bool(required_vk_url) and required_vk_url in candidate_text
        return not (has_vk_marker and has_required_url)
    if requirement_state == "PAUSE":
        return bool(required_question.strip()) or "?" in candidate_text
    if requirement_state == "DONE":
        return "?" in candidate_text
    return False


def _semantic_block_key(block: str, *, requirement_state: str) -> str:
    lowered = block.lower()
    if requirement_state == "INVITE_TRIAL":
        if "какое время вам удобно" in lowered:
            return "invite_question"
        if "свободные слоты" in lowered or ("пробн" in lowered and _RE_SLOT_TIME.search(lowered)):
            return "invite_slots"
        if "записаться можно через бесплатный пробный урок" in lowered:
            return "signup_via_trial"
        if "предлагаю посетить бесплатный пробный урок" in lowered:
            return "trial_invite"
    elif requirement_state == "ASK_ROLE":
        if "родителем или учеником" in lowered:
            return "ask_role_question"
        if re.search(r"\bзаписываю\s+на\s+[01]?\d[:.\-][0-5]\d\b", lowered):
            return "trial_time_confirm"
    elif requirement_state == "ASK_EXAM_TYPE":
        if "к какому экзамену готовитесь" in lowered:
            return "ask_exam_question"
    elif requirement_state == "SEND_VK_LINK":
        if "http://" in lowered or "https://" in lowered:
            return "vk_link"
        if "как вы подписаны в вк" in lowered or "фамилию и имя ребенка" in lowered:
            return "vk_details_question"
    normalized = re.sub(r"[^\w\s]", " ", lowered, flags=re.IGNORECASE)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


def _deduplicate_semantic_blocks(text: str, *, requirement_state: str) -> str:
    cleaned = text.strip()
    if not cleaned:
        return cleaned

    # Phase 1: sentence-level dedup within each paragraph for key phrases
    _SENTENCE_DEDUP_PHRASES = [
        "удобно",
        "какое время",
        "родителем или учеником",
        "к какому экзамену",
        "предлагаю посетить",
        "пробный урок",
    ]

    def _dedup_sentences_in_block(block: str) -> str:
        sentences = re.split(r"(?<=[.?!])\s+", block)
        if len(sentences) <= 1:
            return block
        seen_phrases: set[str] = set()
        result: list[str] = []
        for sentence in sentences:
            lowered = sentence.lower()
            matched_phrase: str | None = None
            for phrase in _SENTENCE_DEDUP_PHRASES:
                if phrase in lowered:
                    matched_phrase = phrase
                    break
            if matched_phrase is not None and matched_phrase in seen_phrases:
                continue  # duplicate sentence with same semantic phrase
            if matched_phrase is not None:
                seen_phrases.add(matched_phrase)
            result.append(sentence)
        return " ".join(result)

    # Phase 2: block-level dedup (original logic)
    blocks = [block.strip() for block in re.split(r"\n\s*\n", cleaned) if block.strip()]
    blocks = [_dedup_sentences_in_block(block) for block in blocks]
    if len(blocks) <= 1:
        return "\n\n".join(blocks)
    seen: set[str] = set()
    deduped: list[str] = []
    for block in blocks:
        key = _semantic_block_key(block, requirement_state=requirement_state)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(block)
    return "\n\n".join(deduped)


def _normalize_hhmm(hour: int, minute: int) -> str:
    return f"{hour:02d}:{minute:02d}"


def _parse_slot_times(value: str | None) -> list[str]:
    if not isinstance(value, str) or not value.strip():
        return []
    seen: set[str] = set()
    result: list[str] = []
    for match in _RE_SLOT_TIME.finditer(value):
        normalized = _normalize_hhmm(int(match.group(1)), int(match.group(2)))
        if normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result


def _resolve_trial_time_candidate(
    *,
    trial_time: str | None,
    hour_only: str | None,
    slot_times: list[str],
) -> str | None:
    if not isinstance(trial_time, str) or not trial_time.strip():
        return None
    normalized_trial_time = trial_time.strip()
    if not slot_times:
        return normalized_trial_time
    if hour_only:
        hour_prefix = f"{hour_only.strip().zfill(2)}:"
        matching = [slot for slot in slot_times if slot.startswith(hour_prefix)]
        if len(matching) == 1:
            return matching[0]
        return None
    if normalized_trial_time in slot_times:
        return normalized_trial_time
    return None


def _validate_times_in_draft(
    draft_text: str,
    *,
    slot_times: list[str],
    requirement_state: str,
) -> tuple[str, bool]:
    """Validate all HH:MM times in draft against known KB slot_times.

    Returns (possibly_fixed_text, is_valid).
    - If all times in draft are in slot_times → (draft_text, True)
    - If invalid time found and we can replace → (fixed_text, True)
    - If invalid time found and no valid slots → (draft_text, False)

    Only validates in INVITE_TRIAL state (trial slot proposals).
    """
    if requirement_state != "INVITE_TRIAL" or not slot_times:
        return draft_text, True

    found_times: list[re.Match[str]] = list(_RE_SLOT_TIME.finditer(draft_text))
    if not found_times:
        return draft_text, True

    result = draft_text
    any_invalid = False
    for match in reversed(found_times):  # reverse to preserve indices
        hour, minute = int(match.group(1)), int(match.group(2))
        normalized = _normalize_hhmm(hour, minute)
        if normalized not in slot_times:
            any_invalid = True
            logger.info(
                "post_llm_time_validation_invalid time=%s valid_slots=%s",
                normalized,
                slot_times,
            )
            # Replace with the first valid slot time
            replacement = slot_times[0]
            # Reconstruct the time string in the same format
            result = result[: match.start()] + replacement + result[match.end() :]

    if any_invalid:
        logger.info("post_llm_time_validation_fixed draft_times_corrected")

    return result, True


def _extract_proposed_time_from_history(
    history: Sequence[tuple[str, str]],
) -> str | None:
    """Extract the last trial time proposed by the assistant from history.

    Scans assistant draft messages (newest first) for patterns like
    'в 15:40 по московскому' or 'провести пробное в HH:MM'.
    """
    for direction, text in reversed(list(history)):
        if direction != "out_draft" or not isinstance(text, str):
            continue
        lowered = text.lower()
        if "пробн" not in lowered and "удобно" not in lowered:
            continue
        time_match = _RE_SLOT_TIME.search(text)
        if time_match:
            return _normalize_hhmm(int(time_match.group(1)), int(time_match.group(2)))
    return None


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
        llm_rewrite_funnel_enabled: bool | None = None,
        llm_facts_assist_enabled: bool | None = None,
        llm_facts_assist_mode: str | None = None,
    ) -> None:
        self._kb_service = kb_service
        self._llm_service = llm_service
        settings = get_settings()
        self._llm_rewrite_funnel_enabled = (
            settings.llm_rewrite_funnel_enabled
            if llm_rewrite_funnel_enabled is None
            else bool(llm_rewrite_funnel_enabled)
        )
        self._llm_facts_assist_enabled = (
            settings.llm_facts_assist_enabled
            if llm_facts_assist_enabled is None
            else bool(llm_facts_assist_enabled)
        )
        configured_mode = llm_facts_assist_mode or settings.llm_facts_assist_mode
        self._llm_facts_assist_mode = configured_mode.strip().lower() if configured_mode else "shadow"

    def _should_try_llm_facts_assist(self, *, incoming_text: str, current_facts: dict[str, str]) -> bool:
        if current_facts.get("trial_time") or current_facts.get("pause_intent"):
            return False
        return bool(_RE_LIKE_TIME_CHOICE.search(incoming_text))

    @observe(name="dialog-apply-facts-assist")
    def _apply_llm_facts_assist(
        self,
        *,
        incoming_text: str,
        current_facts: dict[str, str],
        updated_meta: dict[str, Any],
        history: Sequence[tuple[str, str]] | None,
    ) -> None:
        if not self._llm_facts_assist_enabled:
            return
        if self._llm_service is None or not hasattr(self._llm_service, "propose_facts"):
            return
        if not self._should_try_llm_facts_assist(incoming_text=incoming_text, current_facts=current_facts):
            return

        history_lines: list[str] = []
        for direction, text in list(history or [])[-10:]:
            if direction == "in":
                label = "Клиент"
            elif direction == "out_draft":
                label = "Ассистент (draft)"
            else:
                label = "Менеджер"
            history_lines.append(f"{label}: {text}")

        try:
            proposal = self._llm_service.propose_facts(  # type: ignore[union-attr]
                incoming_text=incoming_text,
                meta=updated_meta,
                history=history_lines,
            )
        except LLMError as exc:
            logger.info("llm_facts_assist_failed error=%s", exc)
            return

        mode = self._llm_facts_assist_mode
        if mode not in {"shadow", "enforce"}:
            mode = "shadow"

        logger.info(
            "llm_facts_assist_result mode=%s confidence=%s trial_time=%s role=%s pause_intent=%s",
            mode,
            proposal.get("confidence"),
            proposal.get("trial_time_candidate"),
            proposal.get("role_candidate"),
            proposal.get("pause_intent_candidate"),
        )
        if mode == "shadow":
            return

        confidence_value = proposal.get("confidence")
        try:
            confidence = float(confidence_value)
        except (TypeError, ValueError):
            confidence = 0.0
        if confidence < 0.45:
            return

        trial_time_candidate = proposal.get("trial_time_candidate")
        if isinstance(trial_time_candidate, str) and trial_time_candidate.strip():
            current_facts["trial_time"] = trial_time_candidate.strip()

        role_candidate = proposal.get("role_candidate")
        if role_candidate in {"родитель", "ученик"}:
            current_facts["role"] = role_candidate

        pause_candidate = proposal.get("pause_intent_candidate")
        if pause_candidate in {"thinking", "later", "confirm_later"}:
            current_facts["pause_intent"] = pause_candidate

        updated_meta.update(current_facts)

    @observe(name="dialog-generate-draft")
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
        volatile_fact_keys = {"trial_time_not_suitable", "trial_time_hour_only", "trial_time_needs_clarification", "trial_time"}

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

        # LLM-verify ambiguous pause_intent before applying facts
        if (
            current_facts.get("pause_intent")
            and is_ambiguous_pause(incoming_text)
            and self._llm_service is not None
            and hasattr(self._llm_service, "classify_pause_intent")
        ):
            llm_pause = self._llm_service.classify_pause_intent(incoming_text)
            logger.info("llm_pause_verify answer=%s text=%r", llm_pause, incoming_text[:80])
            if llm_pause == "not_pause":
                current_facts.pop("pause_intent", None)

        updated_meta.update(current_facts)
        if "trial_time_not_suitable" not in current_facts:
            updated_meta.pop("trial_time_not_suitable", None)
        if "trial_time_hour_only" not in current_facts:
            updated_meta.pop("trial_time_hour_only", None)
        if message_asks_price(incoming_text) and "lesson_format" not in current_facts:
            # Avoid stale format (e.g. previous "индивидуальные") when client asks
            # generic price in a new message.
            updated_meta.pop("lesson_format", None)
        if "pause_intent" not in current_facts and any([
            any(key in current_facts for key in ("trial_time", "trial_interest", "presentation_interest", "exam_type")),
            message_has_question(incoming_text),
            message_asks_price(incoming_text),
        ]):
            updated_meta.pop("pause_intent", None)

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

        # Greeting policy: greet once in first assistant message, then never repeat.
        assistant_greeted = bool(updated_meta.get("assistant_greeted"))
        if not assistant_greeted and history:
            for direction, text in history:
                if direction == "out_draft" and isinstance(text, str) and starts_with_greeting(text):
                    assistant_greeted = True
                    break
        allow_greeting = not assistant_greeted

        kb_snapshot = self._kb_service.get_snapshot() if self._kb_service else KnowledgeBaseSnapshot.empty()
        self._apply_llm_facts_assist(
            incoming_text=incoming_text,
            current_facts=current_facts,
            updated_meta=updated_meta,
            history=history,
        )
        trial_slots_text = select_trial_slots(kb_snapshot, meta=updated_meta)
        slot_times = _parse_slot_times(trial_slots_text)
        if current_facts.get("trial_time"):
            resolved_trial_time = _resolve_trial_time_candidate(
                trial_time=str(current_facts.get("trial_time")),
                hour_only=current_facts.get("trial_time_hour_only"),
                slot_times=slot_times,
            )
            if resolved_trial_time is None:
                updated_meta.pop("trial_time", None)
                updated_meta["trial_time_needs_clarification"] = "yes"
            else:
                updated_meta["trial_time"] = resolved_trial_time
                updated_meta.pop("trial_time_needs_clarification", None)
                current_facts["trial_time"] = resolved_trial_time
        else:
            updated_meta.pop("trial_time_needs_clarification", None)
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
                elif self._llm_service is not None and hasattr(self._llm_service, "classify_plan_b_response"):
                    llm_answer = self._llm_service.classify_plan_b_response(incoming_text)
                    logger.info("llm_plan_b_classify answer=%s text=%r", llm_answer, incoming_text[:80])
                    if llm_answer == "yes":
                        updated_meta["presentation_interest"] = "yes"
                    elif llm_answer == "no":
                        updated_meta["presentation_interest"] = "no"

            if (
                current_facts.get("trial_time_not_suitable") == "yes"
                and updated_meta.get("presentation_interest") != "yes"
            ):
                # Try to offer the next available slot before falling back to Plan B
                slots_proposed = int(updated_meta.get("trial_slots_proposed_count", 1))
                next_slot = select_trial_slot_proposal(
                    kb_snapshot, meta={**updated_meta, "trial_slots_proposed_count": slots_proposed}
                )
                if next_slot:
                    # Another slot available — offer it instead of Plan B
                    updated_meta["trial_slots_proposed_count"] = slots_proposed + 1
                    updated_meta.pop("trial_time_not_suitable", None)
                    updated_meta.pop("trial_time", None)
                    current_facts.pop("trial_time_not_suitable", None)
                    logger.info("trial_slot_rotation proposed_count=%d next_slot=%s", slots_proposed + 1, next_slot[:40])
                else:
                    # No more slots — Plan B
                    offer_presentation_plan_b = True
                    updated_meta["trial_plan_b_sent"] = True

            # Client rejected both trial time AND Plan B → automatic pause
            if (
                bool(updated_meta.get("trial_plan_b_sent"))
                and updated_meta.get("presentation_interest") == "no"
                and not updated_meta.get("pause_intent")
            ):
                updated_meta["pause_intent"] = "confirm_later"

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
            # Client chose Plan B (video presentation), not the trial slot.
            # Clear stale trial_time so compose doesn't say "Записываю на X"
            # with the time the client explicitly rejected.
            updated_meta.pop("trial_time", None)

        grade = parse_grade(updated_meta.get("grade"))
        # Discard grade that contradicts explicitly stated exam_type
        # (e.g. client says "ЕГЭ" but mentions "с 7 класса были проблемы")
        exam_type_str = str(updated_meta.get("exam_type") or "").strip().upper()
        if grade is not None and exam_type_str:
            if exam_type_str == "ЕГЭ" and grade < 10:
                updated_meta.pop("grade", None)
                grade = None
            elif exam_type_str == "ОГЭ" and grade < 9:
                updated_meta.pop("grade", None)
                grade = None
        if grade is not None and not updated_meta.get("exam_type"):
            if grade == 9:
                updated_meta["exam_type"] = "ОГЭ"
            elif grade in {10, 11}:
                updated_meta["exam_type"] = "ЕГЭ"
        if grade is not None and grade < 9:
            subject = subject_from_meta(updated_meta)
            if subject == "математика":
                forced = (
                    "Здравствуйте! Извините, я сейчас занимаюсь только подготовкой к экзаменам.\n\n"
                    "Но я могу подобрать Вам другого специалиста среди моих коллег-репетиторов. Что думаете?"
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
            r"\b(впр|олимпиад\w*|вуз\w*|университет\w*|колледж\w*|сесси\w*|курсов(ая|ой)|диплом\w*)\b",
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

        # Manager handoff: if VK link was already sent, any further client message
        # should just flag "needs manager" instead of generating a bot response.
        if current_state == "DONE" and updated_meta.get("vk_link_sent"):
            updated_meta["_needs_manager_help"] = True
            return DraftResult(
                draft_text="",
                stored_state="DONE",
                meta=updated_meta,
                llm_used=False,
                llm_error=None,
            )

        # Context-aware trial acceptance: if we're in INVITE_TRIAL, trial was sent,
        # and client responds affirmatively (first sentence) without specific time — accept it.
        if (
            current_state == "INVITE_TRIAL"
            and bool(updated_meta.get("trial_invite_sent"))
            and not updated_meta.get("trial_time")
            and not current_facts.get("trial_time_not_suitable")
            and not current_facts.get("pause_intent")
        ):
            first_sentence = incoming_text.split(".")[0].strip()
            if _RE_CONTEXT_YES.match(first_sentence):
                proposed = _extract_proposed_time_from_history(history or [])
                if proposed:
                    updated_meta["trial_time"] = proposed
                    updated_meta["trial_interest"] = "yes"
                    current_facts["trial_time"] = proposed
                    logger.info("context_aware_trial_accepted time=%s", proposed)

        has_question = message_has_question(incoming_text)
        decision = decide_fsm(current_state, updated_meta, has_question=has_question)
        healed_decision = decide_fsm(current_state, updated_meta, has_question=has_question)
        if healed_decision != decision:
            logger.info(
                "fsm_self_heal_recomputed_decision old=%s new=%s",
                decision.requirement_state,
                healed_decision.requirement_state,
            )
            decision = healed_decision
        trial_invite_sent_before = bool(updated_meta.get("trial_invite_sent"))

        locked_fragments: list[str] = []
        asked_price = message_asks_price(incoming_text)
        if asked_price:
            price_text = select_price_text(kb_snapshot, meta=updated_meta)
            if price_text:
                locked_fragments.append(price_text)
        if decision.requirement_state == "INVITE_TRIAL":
            if offer_presentation_plan_b:
                locked_fragments.append(PLAN_B_PRESENTATION_TEXT)
            else:
                slot_proposal = select_trial_slot_proposal(kb_snapshot, meta=updated_meta)
                if slot_proposal:
                    locked_fragments.append(slot_proposal)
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
        # compose_base_draft may internally trigger Plan B (no-slots path).
        # Sync the flag so LLM rewrite + forbidden-phrase check handle it correctly.
        if updated_meta.get("trial_plan_b_sent") and not offer_presentation_plan_b:
            offer_presentation_plan_b = True
            # Update locked_fragments: replace old slot_proposal with a key phrase
            # that must be preserved. We use a short phrase so the LLM can rewrite
            # the full Plan B text naturally while keeping the core meaning.
            locked_fragments = [f for f in locked_fragments if not f.startswith("Удобно будет")]
            locked_fragments.append("видео с презентацией курса")
        # When client responds to a sent trial invite (e.g. "да, удобно"),
        # compose_base_draft may return empty because the invite text is not repeated.
        # Provide a minimal stub so LLM rewrite is not blocked by base_empty check.
        if (
            not base_draft.strip()
            and current_state == "INVITE_TRIAL"
            and bool(updated_meta.get("trial_invite_sent"))
            and decision.requirement_state == "INVITE_TRIAL"
        ):
            base_draft = "Ответ на сообщение клиента о времени пробного урока."
        if not base_draft.strip() and decision.response_state == "FAQ_ANSWERING":
            base_draft = "Ответ на вопрос клиента."
        # Mark uncertain answers before LLM rewrite so manager handoff does not depend
        # on model phrasing.
        base_lowered = base_draft.lower()
        needs_manager_help = any(
            phrase in base_lowered
            for phrase in [
                "уточню и вернусь",
                "не вижу точную стоимость",
            ]
        )

        if decision.requirement_state == "SEND_VK_LINK":
            updated_meta["vk_link_sent"] = True

        final_text = base_draft
        llm_used = False
        llm_error: str | None = None
        required_question = question_for_state(decision.requirement_state, meta=updated_meta)
        # Bug 1 fix: override generic "какое время удобно" with a concrete slot proposal
        if decision.requirement_state == "INVITE_TRIAL":
            slot_proposal = select_trial_slot_proposal(kb_snapshot, meta=updated_meta)
            if slot_proposal:
                required_question = slot_proposal
        required_vk_url = select_vk_url(kb_snapshot, meta=updated_meta) if decision.requirement_state == "SEND_VK_LINK" else ""
        rewrite_allowed_by_state = (
            decision.response_state == "FAQ_ANSWERING"
            or (self._llm_rewrite_funnel_enabled and decision.requirement_state in _LLM_REWRITE_FUNNEL_STATES)
        )
        llm_can_rewrite = (
            self._llm_service is not None
            and not needs_manager_help
            and rewrite_allowed_by_state
            and (bool(base_draft.strip()) or decision.response_state == "FAQ_ANSWERING")
        )
        if self._llm_service is not None and not llm_can_rewrite:
            logger.info(
                "llm_rewrite_blocked_by_state_policy response_state=%s requirement_state=%s base_empty=%s rewrite_funnel=%s rewrite_allowed_by_state=%s",
                decision.response_state,
                decision.requirement_state,
                not bool(base_draft.strip()),
                self._llm_rewrite_funnel_enabled,
                rewrite_allowed_by_state,
            )
        if llm_can_rewrite:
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

            guide_rules = [rule.strip() for rule in kb_snapshot.guide if isinstance(rule, str) and rule.strip()]
            guide_block = "\n".join(f"- {rule}" for rule in guide_rules[:40]) if guide_rules else "<нет>"

            # Build prices block from KB (filtered by known subject/exam)
            _subject_val = updated_meta.get("subject")
            _exam_val = updated_meta.get("exam_type")
            _lesson_fmt = updated_meta.get("lesson_format")
            _subj = _subject_val if isinstance(_subject_val, str) and _subject_val.strip() else None
            _exam = _exam_val if isinstance(_exam_val, str) and _exam_val.strip() else None
            _lfmt = _lesson_fmt if isinstance(_lesson_fmt, str) and _lesson_fmt.strip() else None

            prices_lines: list[str] = []
            for price_row in kb_snapshot.prices:
                raw_low = price_row.raw_subject.lower()
                # Filter by exam if known
                if _exam and _exam.lower() not in raw_low:
                    continue
                # Filter by subject if known
                if _subj:
                    subj_low = _subj.lower()
                    if subj_low not in raw_low and raw_low not in subj_low:
                        # Check aliases (история ↔ обществознание)
                        if subj_low in {"история", "обществознание"}:
                            if "истори" not in raw_low and "обществ" not in raw_low:
                                continue
                        else:
                            continue
                prices_lines.append(f"• {price_row.raw_subject}: {price_row.price_text}")
            prices_block = "\n".join(prices_lines[:8]) if prices_lines else "<нет данных о ценах>"

            # Build schedule/slots block
            schedule_lines: list[str] = []
            for sched_item in kb_snapshot.schedule:
                if _subj and sched_item.subject:
                    sched_subj_low = sched_item.subject.lower()
                    subj_low = _subj.lower()
                    if subj_low not in sched_subj_low and sched_subj_low not in subj_low:
                        continue
                elif _subj and not sched_item.subject:
                    continue
                parts = [p for p in [sched_item.subject, sched_item.day_of_week, sched_item.time] if p]
                if parts:
                    schedule_lines.append(f"• {' — '.join(parts)}")
            schedule_block = "\n".join(schedule_lines[:10]) if schedule_lines else "<нет>"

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
                "ЦЕНЫ ИЗ ТАБЛИЦЫ (ТОЛЬКО эти цены РЕАЛЬНЫЕ — НЕ выдумывай другие!):\n"
                f"{prices_block}\n\n"
                "РАСПИСАНИЕ / СЛОТЫ ДЛЯ ПРОБНОГО УРОКА (из таблицы):\n"
                f"{schedule_block}\n\n"
                "FAQ (используй эти ответы если вопрос клиента подходит):\n"
                f"{faq_block}\n\n"
                "РЕГЛАМЕНТ ИЗ ЛИСТА guide (строго соблюдать):\n"
                f"{guide_block}\n\n"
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
                llm_response = self._llm_service.rewrite_draft(base_draft, context=context)
                candidate_text = llm_response.get("draft_text", base_draft)
                llm_requirement_state = llm_response.get("requirement_state", decision.requirement_state)
                llm_trial_time_response = llm_response.get("trial_time_response")

                # LLM-based trial time classification
                if current_state == "INVITE_TRIAL" and llm_trial_time_response:
                    if llm_trial_time_response == "not_accepted":
                        logger.info("llm_trial_time_not_accepted — checking for next slot")
                        updated_meta["trial_time_not_suitable"] = "yes"
                        # Check if client indicates GLOBAL unavailability (e.g. "busy all week")
                        # In that case, skip slot rotation and go straight to Plan B.
                        _is_global_unavailable = False
                        if (
                            not offer_presentation_plan_b
                            and self._llm_service is not None
                            and hasattr(self._llm_service, "classify_global_unavailability")
                        ):
                            _history_lines_for_global: list[str] = []
                            for direction, text in list(history or [])[-6:]:
                                if direction == "in":
                                    _label = "Клиент"
                                elif direction == "out_draft":
                                    _label = "Ассистент"
                                else:
                                    _label = "Менеджер"
                                _history_lines_for_global.append(f"{_label}: {text}")
                            try:
                                _global_answer = self._llm_service.classify_global_unavailability(
                                    incoming_text, history=_history_lines_for_global
                                )
                                logger.info("classify_global_unavailability answer=%s text=%r", _global_answer, incoming_text[:80])
                                if _global_answer == "global_unavailable":
                                    _is_global_unavailable = True
                            except Exception:
                                logger.info("classify_global_unavailability failed, falling back to slot rotation")

                        if _is_global_unavailable:
                            # Global unavailability → immediate Plan B
                            offer_presentation_plan_b = True
                            updated_meta["trial_plan_b_sent"] = True
                            logger.info("global_unavailability_detected → immediate Plan B")
                            # Regenerate base_draft with Plan B text
                            base_draft = compose_base_draft(
                                incoming_text,
                                source=source,
                                current_state=current_state,
                                response_state=decision.response_state,
                                requirement_state=decision.requirement_state,
                                meta=updated_meta,
                                kb=kb_snapshot,
                                use_templates=False,
                                offer_presentation_plan_b=True,
                            )
                            candidate_text = base_draft
                        elif not offer_presentation_plan_b:
                            slots_proposed = int(updated_meta.get("trial_slots_proposed_count", 1))
                            next_slot = select_trial_slot_proposal(
                                kb_snapshot, meta={**updated_meta, "trial_slots_proposed_count": slots_proposed}
                            )
                            if next_slot:
                                updated_meta["trial_slots_proposed_count"] = slots_proposed + 1
                                updated_meta.pop("trial_time_not_suitable", None)
                                updated_meta.pop("trial_time", None)
                                logger.info("llm_trial_slot_rotation proposed_count=%d", slots_proposed + 1)
                            else:
                                offer_presentation_plan_b = True
                                updated_meta["trial_plan_b_sent"] = True
                                logger.info("slot_rotation_exhausted → Plan B")
                                # Regenerate base_draft with Plan B text
                                base_draft = compose_base_draft(
                                    incoming_text,
                                    source=source,
                                    current_state=current_state,
                                    response_state=decision.response_state,
                                    requirement_state=decision.requirement_state,
                                    meta=updated_meta,
                                    kb=kb_snapshot,
                                    use_templates=False,
                                    offer_presentation_plan_b=True,
                                )
                                candidate_text = base_draft
                    elif llm_trial_time_response == "accepted":
                        logger.info("llm_trial_time_accepted")
                        # Extract the actual time: first try client's message, then history
                        if not updated_meta.get("trial_time"):
                            trial_time_extracted = extract_trial_time(incoming_text)
                            if not trial_time_extracted and history:
                                # Client said "да, удобно" without time → get it from last assistant draft
                                trial_time_extracted = _extract_proposed_time_from_history(history)
                                logger.info("extracted_proposed_time_from_history=%s", trial_time_extracted)
                            if trial_time_extracted:
                                updated_meta["trial_time"] = trial_time_extracted
                                updated_meta["trial_interest"] = "yes"

                # If LLM decides to change the state (e.g., to answer a question without pushing funnel)
                if llm_requirement_state != decision.requirement_state and llm_requirement_state in {
                    "ASK_EXAM_TYPE", "INVITE_TRIAL", "ASK_ROLE", "SEND_VK_LINK", "FAQ_ANSWERING", "PAUSE", "DONE"
                }:
                    logger.info("llm_changed_requirement_state from=%s to=%s", decision.requirement_state, llm_requirement_state)
                    decision = FSMDecision(
                        response_state=decision.response_state,
                        requirement_state=llm_requirement_state,
                        stored_state_after=llm_requirement_state if llm_requirement_state != "FAQ_ANSWERING" else decision.stored_state_after,
                        need_answer_faq=decision.need_answer_faq,
                        skip_funnel=decision.skip_funnel
                    )
                    
                candidate_text = _deduplicate_semantic_blocks(
                    candidate_text, requirement_state=decision.requirement_state
                )
                # Post-LLM cleanup: if single-slot proposal is present, strip
                # any redundant "какое время удобно" paragraph the LLM re-added.
                if "удобно будет провести пробное" in candidate_text.lower():
                    _cleaned_blocks: list[str] = []
                    for _blk in re.split(r"\n\s*\n", candidate_text.strip()):
                        _blk_low = _blk.strip().lower()
                        if "какое время" in _blk_low and "удобно" in _blk_low and _blk_low.endswith("?"):
                            continue  # redundant question
                        _cleaned_blocks.append(_blk.strip())
                    candidate_text = "\n\n".join(_cleaned_blocks)
                # Post-LLM time validation: ensure all HH:MM in draft are real KB slots
                candidate_text, _times_valid = _validate_times_in_draft(
                    candidate_text,
                    slot_times=slot_times,
                    requirement_state=decision.requirement_state,
                )
                candidate_norm = _normalize_for_match(candidate_text)
                missing_fragments = [
                    fragment for fragment in locked_fragments if _normalize_for_match(fragment) not in candidate_norm
                ]
                allowed_urls = _extract_urls(base_draft)
                for fragment in locked_fragments:
                    allowed_urls |= _extract_urls(fragment)
                candidate_urls = _extract_urls(candidate_text)
                extra_urls = candidate_urls - allowed_urls

                if missing_fragments:
                    logger.info(
                        "llm_candidate_rejected_missing_required_fragment requirement_state=%s fragments=%s",
                        decision.requirement_state,
                        missing_fragments,
                    )
                    final_text = base_draft
                    llm_used = False
                    llm_error = "llm_candidate_rejected_missing_required_fragment"
                elif extra_urls:
                    final_text = base_draft
                    llm_used = False
                    llm_error = "LLM added unknown URL; used base draft"
                elif _candidate_forbidden_for_state(
                    candidate_text,
                    requirement_state=decision.requirement_state,
                    offer_presentation_plan_b=offer_presentation_plan_b,
                ):
                    logger.info(
                        "llm_candidate_rejected_forbidden_phrase requirement_state=%s",
                        decision.requirement_state,
                    )
                    final_text = base_draft
                    llm_used = False
                    llm_error = "llm_candidate_rejected_forbidden_phrase"
                elif decision.requirement_state != "FAQ_ANSWERING" and _candidate_missing_state_requirement(
                    candidate_text,
                    requirement_state=decision.requirement_state,
                    required_question=required_question,
                    required_vk_url=required_vk_url,
                ):
                    logger.info(
                        "llm_candidate_rejected_missing_required_fragment requirement_state=%s",
                        decision.requirement_state,
                    )
                    final_text = base_draft
                    llm_used = False
                    llm_error = "llm_candidate_rejected_missing_required_fragment"
                elif decision.requirement_state == "SEND_VK_LINK" and required_vk_url and required_vk_url not in candidate_text:
                    logger.info("llm_candidate_rejected_missing_required_fragment requirement_state=SEND_VK_LINK")
                    final_text = base_draft
                    llm_used = False
                    llm_error = "llm_candidate_rejected_missing_required_fragment"
                else:
                    final_text = candidate_text
                    llm_used = True
            except LLMError as exc:
                final_text = base_draft
                llm_error = str(exc)

        if decision.requirement_state == "SEND_VK_LINK":
            required_vk_url = select_vk_url(kb_snapshot, meta=updated_meta)
            if required_vk_url and required_vk_url not in final_text:
                logger.info("llm_candidate_rejected_missing_required_fragment requirement_state=SEND_VK_LINK")
                final_text = compose_base_draft(
                    incoming_text,
                    source=source,
                    current_state=current_state,
                    response_state=decision.requirement_state,
                    requirement_state=decision.requirement_state,
                    meta=updated_meta,
                    kb=kb_snapshot,
                    use_templates=False,
                    offer_presentation_plan_b=offer_presentation_plan_b,
                )
                llm_used = False
                if not llm_error:
                    llm_error = "llm_candidate_rejected_missing_required_fragment"

        final_text = _deduplicate_semantic_blocks(final_text, requirement_state=decision.requirement_state)
        # Strip internal stubs that should never reach the end user
        for _stub in ("Ответ на вопрос клиента.", "Ответ на сообщение клиента о времени пробного урока.", "Ответ клиенту."):
            final_text = final_text.replace(_stub, "").strip()
        # Post-strip safety net: if text became empty (LLM rejected + stub stripped),
        # fall back to the deterministic compose_base_draft output.
        if not final_text.strip():
            final_text = base_draft
            for _stub in ("Ответ на вопрос клиента.", "Ответ на сообщение клиента о времени пробного урока.", "Ответ клиенту."):
                final_text = final_text.replace(_stub, "").strip()
        if needs_manager_help:
            final_text = final_text.strip() or "Уточню информацию и вернусь к Вам)"
        else:
            final_text = ensure_ends_with_question(final_text, state=decision.requirement_state, meta=updated_meta)
        if allow_greeting and not starts_with_greeting(final_text):
            final_text = f"Здравствуйте!\n\n{final_text}".strip()
        if decision.requirement_state == "INVITE_TRIAL" and not trial_invite_sent_before:
            updated_meta["trial_invite_sent"] = True
            if not updated_meta.get("trial_slots_proposed_count"):
                updated_meta["trial_slots_proposed_count"] = 1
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
