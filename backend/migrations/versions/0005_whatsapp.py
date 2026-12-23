"""WhatsApp: saved webhook events, conversations and messages.

Revision ID: 0005
Revises: 0004
"""

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

STATUSES = "'received', 'queued', 'sending', 'sent', 'delivered', 'read', 'failed', 'unknown'"


def _id() -> sa.Column[Any]:
    return sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False)


def _seq() -> sa.Column[Any]:
    return sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False)


def _timestamp(name: str) -> sa.Column[Any]:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def _attempts() -> sa.Column[Any]:
    return sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "webhook_events",
        _id(),
        _seq(),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("event_key", sa.String(255), nullable=False),
        sa.Column("sender", sa.String(131), nullable=False),
        sa.Column("payload", postgresql.JSONB()),
        sa.Column("status", sa.String(16), server_default="pending", nullable=False),
        _attempts(),
        _timestamp("next_attempt_at"),
        sa.Column("processed_at", sa.DateTime(timezone=True)),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_webhook_events"),
        sa.CheckConstraint(
            "status IN ('pending', 'processed', 'failed')",
            name=op.f("ck_webhook_events_status_valid"),
        ),
    )
    op.create_index(
        "uq_webhook_events_key", "webhook_events", ["provider", "event_key"], unique=True
    )
    op.create_index(
        "ix_webhook_events_pending",
        "webhook_events",
        ["sender", "seq"],
        postgresql_where=sa.text("status = 'pending'"),
    )

    op.create_table(
        "conversations",
        _id(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.String(32), server_default="menu", nullable=False),
        sa.Column(
            "context", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column("last_inbound_at", sa.DateTime(timezone=True)),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.PrimaryKeyConstraint("id", name="pk_conversations"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_conversations_user_id_users", ondelete="CASCADE"
        ),
        sa.UniqueConstraint("user_id", name="uq_conversations_user_id"),
    )

    op.create_table(
        "conversation_messages",
        _id(),
        _seq(),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("direction", sa.String(8), nullable=False),
        sa.Column("wa_message_id", sa.String(255)),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        _attempts(),
        _timestamp("next_attempt_at"),
        sa.Column("error_code", sa.String(32)),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_conversation_messages"),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name="fk_conversation_messages_conversation_id_conversations",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("wa_message_id", name="uq_conversation_messages_wa_message_id"),
        sa.CheckConstraint(
            "direction IN ('inbound', 'outbound')",
            name=op.f("ck_conversation_messages_direction_valid"),
        ),
        sa.CheckConstraint(
            f"status IN ({STATUSES})", name=op.f("ck_conversation_messages_status_valid")
        ),
    )
    op.create_index(
        "ix_conversation_messages_conversation_seq",
        "conversation_messages",
        ["conversation_id", "seq"],
    )
    op.create_index(
        "ix_conversation_messages_unsent",
        "conversation_messages",
        ["seq"],
        postgresql_where=sa.text("status IN ('queued', 'sending')"),
    )


def downgrade() -> None:
    op.drop_table("conversation_messages")
    op.drop_table("conversations")
    op.drop_table("webhook_events")
