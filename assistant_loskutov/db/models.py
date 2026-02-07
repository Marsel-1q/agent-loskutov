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
    reply_jobs: Mapped[list["ReplyJob"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class ReplyJob(Base):
    __tablename__ = "reply_jobs"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=_uuid_str)
    conversation_id: Mapped[str] = mapped_column(
        sa.String(36),
        sa.ForeignKey("conversations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    status: Mapped[str] = mapped_column(sa.String(16), default="PENDING", index=True, nullable=False)

    window_started_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    last_message_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    due_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), index=True, nullable=False)
    max_due_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)

    message_count: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False)
    facts_json: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict, nullable=False)

    attempts: Mapped[int] = mapped_column(sa.Integer, default=0, nullable=False)
    locked_by: Mapped[str | None] = mapped_column(sa.String(128), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(sa.Text, nullable=True)

    draft_message_id: Mapped[str | None] = mapped_column(
        sa.String(36),
        sa.ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
    )
    bitrix_comment_id: Mapped[str | None] = mapped_column(sa.String(128), nullable=True)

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

    conversation: Mapped[Conversation] = relationship(back_populates="reply_jobs")
    messages: Mapped[list["Message"]] = relationship(
        back_populates="reply_job",
        foreign_keys="Message.reply_job_id",
    )
    draft_message: Mapped["Message | None"] = relationship(
        foreign_keys=[draft_message_id],
        uselist=False,
    )

    __table_args__ = (
        sa.Index("ix_reply_jobs_status_due_at", "status", "due_at"),
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(sa.String(36), primary_key=True, default=_uuid_str)
    conversation_id: Mapped[str] = mapped_column(sa.String(36), sa.ForeignKey("conversations.id", ondelete="CASCADE"))
    reply_job_id: Mapped[str | None] = mapped_column(
        sa.String(36),
        sa.ForeignKey("reply_jobs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    direction: Mapped[str] = mapped_column(sa.String(16))
    external_message_id: Mapped[str | None] = mapped_column(sa.String(128), unique=True, nullable=True)
    text: Mapped[str] = mapped_column(sa.Text)

    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        nullable=False,
    )

    conversation: Mapped[Conversation] = relationship(back_populates="messages")
    reply_job: Mapped[ReplyJob | None] = relationship(
        back_populates="messages",
        foreign_keys=[reply_job_id],
    )

    __table_args__ = (
        sa.Index("ix_messages_reply_job_id_direction_created_at", "reply_job_id", "direction", "created_at"),
    )


class MessageDedup(Base):
    """Cross-event deduplication table.
    
    Bitrix can send same message via multiple event types (OpenLines, CRM Activity).
    This table stores dedup keys to prevent processing same message twice.
    Keys auto-expire via cleanup in webhook flow (current TTL: 2 hours).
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
