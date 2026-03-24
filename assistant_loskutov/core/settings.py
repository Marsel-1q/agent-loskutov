from __future__ import annotations

import re
from functools import lru_cache
from typing import ClassVar

from pydantic import Field
from pydantic.functional_validators import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    _SPREADSHEET_ID_RE: ClassVar[re.Pattern[str]] = re.compile(r"/spreadsheets/d/([a-zA-Z0-9-_]+)")

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    app_env: str = Field(default="local")
    database_url: str = Field(
        default="postgresql+psycopg://postgres:postgres@localhost:5432/assistant_loskutov"
    )

    agent_prod_mode: bool = Field(default=False)

    bitrix_webhook_url: str | None = Field(default=None)
    bitrix_timeout_seconds: float = Field(default=10.0)
    bitrix_draft_comment_hidden: bool = Field(default=True)
    bitrix_lead_stage_updates_enabled: bool = Field(default=True)
    bitrix_bot_user_id: str | None = Field(default=None)
    alerts_webhook_url: str | None = Field(default=None)

    bitrix_lead_field_state: str | None = Field(default=None)
    bitrix_lead_field_exam_type: str | None = Field(default=None)
    bitrix_lead_field_subject: str | None = Field(default=None)
    bitrix_lead_field_role: str | None = Field(default=None)
    bitrix_lead_field_need_human: str | None = Field(default=None)
    bitrix_lead_field_priority: str | None = Field(default=None)

    reply_debounce_enabled: bool = Field(default=False)
    reply_debounce_seconds: int = Field(default=15)
    reply_early_flush_seconds: int = Field(default=15)
    reply_max_wait_seconds: int = Field(default=15)
    reply_worker_poll_seconds: float = Field(default=1.0)
    reply_worker_max_attempts: int = Field(default=5)
    reply_worker_lock_timeout_seconds: int = Field(default=90)
    reply_retry_schedule_seconds: str = Field(default="10,30,120,300,600")

    kb_spreadsheet_id: str | None = Field(default=None)
    kb_ttl_seconds: int = Field(default=600, ge=30, le=60 * 60)
    kb_sheet_tariffs_name: str = Field(default="Цены")
    kb_sheet_schedule_name: str = Field(default="Расписание")
    kb_sheet_templates_name: str = Field(default="Шаблоны сообщений")
    kb_sheet_faq_name: str = Field(default="faq")
    kb_sheet_links_name: str = Field(default="Ссылки на ВК")

    openai_api_key: str | None = Field(default=None)
    openai_model: str = Field(default="gpt-4o")
    openai_base_url: str = Field(default="https://api.openai.com/v1")
    openai_timeout_seconds: float = Field(default=10.0)
    llm_rewrite_funnel_enabled: bool = Field(default=False)
    llm_facts_assist_enabled: bool = Field(default=False)
    llm_facts_assist_mode: str = Field(default="shadow")

    # Langfuse observability
    langfuse_enabled: bool = Field(default=False)
    langfuse_secret_key: str | None = Field(default=None)
    langfuse_public_key: str | None = Field(default=None)
    langfuse_base_url: str = Field(default="https://cloud.langfuse.com")

    @field_validator("kb_spreadsheet_id")
    @classmethod
    def _normalize_kb_spreadsheet_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        match = cls._SPREADSHEET_ID_RE.search(trimmed)
        return match.group(1) if match else trimmed


@lru_cache
def get_settings() -> Settings:
    return Settings()
