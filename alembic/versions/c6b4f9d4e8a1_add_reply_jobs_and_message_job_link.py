"""add_reply_jobs_and_message_job_link

Revision ID: c6b4f9d4e8a1
Revises: 7e692c374760
Create Date: 2026-02-06 23:59:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "c6b4f9d4e8a1"
down_revision = "7e692c374760"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reply_jobs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="PENDING"),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("max_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("message_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "facts_json",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("locked_by", sa.String(length=128), nullable=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("draft_message_id", sa.String(length=36), nullable=True),
        sa.Column("bitrix_comment_id", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["draft_message_id"], ["messages.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_reply_jobs_conversation_id", "reply_jobs", ["conversation_id"], unique=False)
    op.create_index("ix_reply_jobs_status", "reply_jobs", ["status"], unique=False)
    op.create_index("ix_reply_jobs_due_at", "reply_jobs", ["due_at"], unique=False)
    op.create_index("ix_reply_jobs_status_due_at", "reply_jobs", ["status", "due_at"], unique=False)

    op.add_column("messages", sa.Column("reply_job_id", sa.String(length=36), nullable=True))
    op.create_foreign_key(
        "fk_messages_reply_job_id",
        "messages",
        "reply_jobs",
        ["reply_job_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_messages_reply_job_id", "messages", ["reply_job_id"], unique=False)
    op.create_index(
        "ix_messages_reply_job_id_direction_created_at",
        "messages",
        ["reply_job_id", "direction", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_messages_reply_job_id_direction_created_at", table_name="messages")
    op.drop_index("ix_messages_reply_job_id", table_name="messages")
    op.drop_constraint("fk_messages_reply_job_id", "messages", type_="foreignkey")
    op.drop_column("messages", "reply_job_id")

    op.drop_index("ix_reply_jobs_status_due_at", table_name="reply_jobs")
    op.drop_index("ix_reply_jobs_due_at", table_name="reply_jobs")
    op.drop_index("ix_reply_jobs_status", table_name="reply_jobs")
    op.drop_index("ix_reply_jobs_conversation_id", table_name="reply_jobs")
    op.drop_table("reply_jobs")
