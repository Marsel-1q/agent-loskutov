from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


def _uuid_str() -> str:
    return str(uuid.uuid4())


JSON_TYPE = sa.JSON().with_variant(JSONB, "postgresql")


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=_uuid_str)
    openline_chat_id: Mapped[str] = mapped_column(sa.String(128), unique=True, index=True)
    lead_id: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    source: Mapped[str | None] = mapped_column(sa.String(32), nullable=True)

    state: Mapped[str] = mapped_column(sa.String(32), default="NEW")
    priority: Mapped[str | None] = mapped_column(sa.String(8), nullable=True)
    need_human: Mapped[bool] = mapped_column(sa.Boolean, default=False)
    meta: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)

    last_client_message_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    first_draft_reply_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        onupdate=sa.func.now(),
        nullable=False,
    )

    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=_uuid_str)
    conversation_id: Mapped[str] = mapped_column(sa.String(36), sa.ForeignKey("conversations.id", ondelete="CASCADE"))

    direction: Mapped[str] = mapped_column(sa.String(16))
    external_message_id: Mapped[str | None] = mapped_column(sa.String(128), unique=True, nullable=True)
    text: Mapped[str] = mapped_column(sa.Text)

    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        nullable=False,
    )

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class MessageDedup(Base):
    """Cross-event deduplication table.
    
    Bitrix can send same message via multiple event types (OpenLines, CRM Activity).
    This table stores dedup keys to prevent processing same message twice.
    Keys auto-expire via cleanup job (or manual DELETE WHERE created_at < now() - interval '1 hour').
    """
    __tablename__ = "message_dedup"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=_uuid_str)
    entity_id: Mapped[str] = mapped_column(sa.String(128), index=True)  # lead_id or deal_id
    text_hash: Mapped[str] = mapped_column(sa.String(64))  # SHA256 hash of text
    
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        nullable=False,
    )

    __table_args__ = (
        sa.UniqueConstraint("entity_id", "text_hash", name="uq_dedup_entity_text"),
    )

