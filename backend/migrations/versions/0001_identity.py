"""Identity: users, provider profiles, sessions, audit log; enable PostGIS.

Revision ID: 0001
Revises:
"""

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

STATUSES = "'unverified', 'pending', 'verified', 'rejected', 'suspended'"


def _id() -> sa.Column[Any]:
    return sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False)


def _timestamp(name: str) -> sa.Column[Any]:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    op.create_table(
        "users",
        _id(),
        sa.Column("whatsapp_user_id", sa.String(131)),
        sa.Column("phone_e164", sa.String(16)),
        sa.Column("email", sa.String(254)),
        sa.Column("password_hash", sa.String(255)),
        sa.Column("display_name", sa.String(100), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), server_default="active", nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("whatsapp_user_id", name="uq_users_whatsapp_user_id"),
        sa.UniqueConstraint("phone_e164", name="uq_users_phone_e164"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.CheckConstraint(
            "whatsapp_user_id IS NOT NULL OR phone_e164 IS NOT NULL OR email IS NOT NULL",
            name=op.f("ck_users_has_identifier"),
        ),
        sa.CheckConstraint("email = lower(email)", name=op.f("ck_users_email_lowercase")),
        sa.CheckConstraint(
            "password_hash IS NULL OR email IS NOT NULL",
            name=op.f("ck_users_password_needs_email"),
        ),
        sa.CheckConstraint(
            r"phone_e164 ~ '^\+[1-9][0-9]{6,14}$'", name=op.f("ck_users_phone_e164_format")
        ),
        sa.CheckConstraint(
            "role IN ('seeker', 'owner', 'agent', 'admin')", name=op.f("ck_users_role_valid")
        ),
        sa.CheckConstraint("status IN ('active', 'suspended')", name=op.f("ck_users_status_valid")),
    )

    op.create_table(
        "agents",
        _id(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("business_name", sa.String(150)),
        sa.Column("identity_status", sa.String(16), server_default="unverified", nullable=False),
        sa.Column("business_status", sa.String(16), server_default="unverified", nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.PrimaryKeyConstraint("id", name="pk_agents"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_agents_user_id_users", ondelete="RESTRICT"
        ),
        sa.UniqueConstraint("user_id", name="uq_agents_user_id"),
        sa.CheckConstraint(
            f"identity_status IN ({STATUSES})", name=op.f("ck_agents_identity_status_valid")
        ),
        sa.CheckConstraint(
            f"business_status IN ({STATUSES})", name=op.f("ck_agents_business_status_valid")
        ),
    )
    op.create_index("ix_agents_identity_status", "agents", ["identity_status"])

    op.create_table(
        "user_sessions",
        _id(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        _timestamp("last_seen_at"),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_user_sessions"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_user_sessions_user_id_users", ondelete="CASCADE"
        ),
        sa.UniqueConstraint("token_hash", name="uq_user_sessions_token_hash"),
    )
    op.create_index("ix_user_sessions_user_id", "user_sessions", ["user_id"])

    op.create_table(
        "audit_logs",
        _id(),
        sa.Column("actor_id", sa.Uuid()),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("entity_type", sa.String(64), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("before", postgresql.JSONB()),
        sa.Column("after", postgresql.JSONB()),
        sa.Column("reason", sa.String(500)),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_audit_logs"),
        sa.ForeignKeyConstraint(
            ["actor_id"], ["users.id"], name="fk_audit_logs_actor_id_users", ondelete="RESTRICT"
        ),
    )
    op.create_index(
        "ix_audit_logs_entity", "audit_logs", ["entity_type", "entity_id", "created_at"]
    )
    op.execute(
        """
        CREATE FUNCTION audit_logs_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs is append-only';
        END
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER audit_logs_no_change BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_logs "
        "FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_append_only()"
    )


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.execute("DROP FUNCTION audit_logs_append_only()")
    op.drop_table("user_sessions")
    op.drop_table("agents")
    op.drop_table("users")
    # PostGIS is left installed: it may have existed before this migration.
