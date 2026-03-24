from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class BitrixEventIn(BaseModel):
    model_config = ConfigDict(extra="allow")

    openline_chat_id: str = Field(min_length=1)
    text: str = Field(min_length=1)

    external_message_id: str | None = None
    lead_id: str | None = None
    source: str | None = None


class BitrixEventOut(BaseModel):
    status: str
    conversation_id: str | None = None
    message_id: str | None = None
    queued: bool = False
    reply_job_id: str | None = None
    reply_due_at: datetime | None = None
    draft_message_id: str | None = None
    draft_text: str | None = None
    state: str | None = None
    llm_used: bool = False
    llm_error: str | None = None
    kb_tariffs_count: int | None = None
    kb_prices_count: int | None = None
    kb_vk_links_count: int | None = None
    duplicate: bool = False
    bitrix_comment_id: str | None = None
    bitrix_published: bool = False
    bitrix_message_sent: bool = False
    bitrix_error: str | None = None
    bitrix_lead_updated: bool = False
    skipped_assigned_lead: bool = False
