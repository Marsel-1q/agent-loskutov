from __future__ import annotations

import logging
from functools import lru_cache

from assistant_loskutov.core.settings import get_settings
from assistant_loskutov.core.http_client import get_http_client
from assistant_loskutov.bitrix.service import BitrixService
from assistant_loskutov.kb.service import KnowledgeBaseService
from assistant_loskutov.llm.openai_service import OpenAIConfig, OpenAIService

_logger = logging.getLogger(__name__)


def init_langfuse() -> None:
    """Eagerly initialise Langfuse SDK if enabled via settings.

    Langfuse v4 auto-configures from env vars:
      LANGFUSE_SECRET_KEY, LANGFUSE_PUBLIC_KEY, LANGFUSE_HOST
    We set LANGFUSE_HOST from our settings if not already present,
    then trigger get_client() to validate connectivity.
    """
    settings = get_settings()
    if not settings.langfuse_enabled:
        return
    if not settings.langfuse_secret_key or not settings.langfuse_public_key:
        _logger.warning("LANGFUSE_ENABLED=true but keys are missing — skipping")
        return
    try:
        import os
        # Langfuse v4 reads these env vars automatically
        os.environ.setdefault("LANGFUSE_SECRET_KEY", settings.langfuse_secret_key)
        os.environ.setdefault("LANGFUSE_PUBLIC_KEY", settings.langfuse_public_key)
        os.environ.setdefault("LANGFUSE_HOST", settings.langfuse_base_url)

        from langfuse import get_client
        get_client()  # force early init to catch config errors
        _logger.info("Langfuse initialised (host=%s)", settings.langfuse_base_url)
    except Exception:
        _logger.exception("Failed to initialise Langfuse — continuing without it")


def shutdown_langfuse() -> None:
    """Flush pending Langfuse events on shutdown."""
    try:
        from langfuse import get_client
        get_client().flush()
    except Exception:
        pass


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
