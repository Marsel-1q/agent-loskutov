from __future__ import annotations

from dataclasses import dataclass

from assistant_loskutov.core.settings import Settings
from assistant_loskutov.db.models import Conversation
from assistant_loskutov.kb.models import KnowledgeBaseSnapshot
from assistant_loskutov.services.bitrix_publish_service import publish_draft_to_bitrix
from assistant_loskutov.services.reply_generation_service import generate_reply_draft


@dataclass
class _StubKB:
    snapshot: KnowledgeBaseSnapshot

    def get_snapshot(self) -> KnowledgeBaseSnapshot:
        return self.snapshot


def _empty_snapshot() -> KnowledgeBaseSnapshot:
    return KnowledgeBaseSnapshot(
        tariffs=[],
        prices=[],
        schedule=[],
        faq=[],
        templates={},
        links={},
        vk_links={},
    )


class _BitrixSpy:
    def __init__(self) -> None:
        self.comment: str | None = None

    def add_timeline_comment(self, *, entity_type: str, entity_id: str, comment: str, hidden: bool = True):  # type: ignore[override]
        del entity_type, entity_id, hidden
        self.comment = comment
        return 777

    def update_lead_fields(self, *, lead_id: str, fields: dict):  # type: ignore[override]
        del lead_id, fields


class _BadLLM:
    def rewrite_draft(self, draft: str, *, context: str) -> str:  # noqa: ARG002
        return "Подскажите, к какому экзамену готовитесь — ЕГЭ или ОГЭ, и по какому предмету?"


def test_generate_reply_sets_handoff_when_answer_is_uncertain(db_sessionmaker):
    with db_sessionmaker() as db:
        conversation = Conversation(openline_chat_id="chat-fallback")
        db.add(conversation)
        db.flush()

        result = generate_reply_draft(
            db,
            conversation=conversation,
            incoming_text="Какое расписание занятий?",
            history=[],
            source="whatsapp",
            meta={},
            kb_service=_StubKB(_empty_snapshot()),
            llm_service=None,
            reply_job=None,
        )

        assert result.handoff_reason == "Нужна помощь менеджера"
        assert conversation.need_human is True
        assert "к какому экзамену готовитесь" not in result.draft.draft_text.lower()


def test_generate_reply_skips_llm_rewrite_for_uncertain_fallback(db_sessionmaker):
    with db_sessionmaker() as db:
        conversation = Conversation(openline_chat_id="chat-fallback-llm")
        db.add(conversation)
        db.flush()

        result = generate_reply_draft(
            db,
            conversation=conversation,
            incoming_text="Какое расписание по биологии?",
            history=[],
            source="whatsapp",
            meta={},
            kb_service=_StubKB(_empty_snapshot()),
            llm_service=_BadLLM(),  # type: ignore[arg-type]
            reply_job=None,
        )

        assert result.handoff_reason == "Нужна помощь менеджера"
        assert result.draft.llm_used is False
        assert "к какому экзамену готовитесь" not in result.draft.draft_text.lower()


def test_bitrix_comment_contains_manager_help_marker():
    conversation = Conversation(
        openline_chat_id="chat-fallback-2",
        lead_id="123",
        state="ASK_EXAM_TYPE",
        meta={},
    )
    bitrix = _BitrixSpy()
    settings = Settings(_env_file=None, bitrix_lead_stage_updates_enabled=False)

    result = publish_draft_to_bitrix(
        bitrix_service=bitrix,  # type: ignore[arg-type]
        settings=settings,
        conversation=conversation,
        draft_text="Уточню информацию и вернусь к Вам)",
        incoming_text="Подскажите детали",
        handoff_reason="Нужна помощь менеджера",
        previous_state="NEW",
        crm_entity_type="lead",
        crm_entity_id="123",
    )

    assert result.bitrix_published is True
    assert bitrix.comment is not None
    assert "⚠️ Нужна помощь менеджера" in bitrix.comment
    assert "Нужен менеджер:" not in bitrix.comment
