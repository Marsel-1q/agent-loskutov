from __future__ import annotations

from functools import lru_cache

from assistant_loskutov.core.settings import get_settings
from assistant_loskutov.core.http_client import get_http_client
from assistant_loskutov.bitrix.service import BitrixService
from assistant_loskutov.kb.service import KnowledgeBaseService
from assistant_loskutov.llm.openai_service import OpenAIConfig, OpenAIService


@lru_cache
def get_kb_service() -> KnowledgeBaseService | None:
    settings = get_settings()
    if not settings.kb_spreadsheet_id:
        return None
    return KnowledgeBaseService(
        settings.kb_spreadsheet_id,
        ttl_seconds=settings.kb_ttl_seconds,
        sheet_tariffs_name=settings.kb_sheet_tariffs_name,
        sheet_schedule_name=settings.kb_sheet_schedule_name,
        sheet_templates_name=settings.kb_sheet_templates_name,
        sheet_faq_name=settings.kb_sheet_faq_name,
        sheet_links_name=settings.kb_sheet_links_name,
        client=get_http_client(),
    )


@lru_cache
def get_llm_service() -> OpenAIService | None:
    settings = get_settings()
    if not settings.openai_api_key:
        return None
    config = OpenAIConfig(
        api_key=settings.openai_api_key,
        model=settings.openai_model,
        base_url=settings.openai_base_url,
        timeout_seconds=settings.openai_timeout_seconds,
    )
    return OpenAIService(config)


@lru_cache
def get_bitrix_service() -> BitrixService | None:
    settings = get_settings()
    if not settings.bitrix_webhook_url:
        return None
    return BitrixService(
        settings.bitrix_webhook_url,
        timeout_seconds=settings.bitrix_timeout_seconds,
        client=get_http_client(),
    )
