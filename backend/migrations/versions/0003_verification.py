"""Verification documents, user reports and moderation indexes.

Revision ID: 0003
Revises: 0002
"""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _id() -> sa.Column[Any]:
    return sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False)


def _created() -> sa.Column[Any]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def _when(name: str) -> sa.Column[Any]:
    return sa.Column(name, sa.DateTime(timezone=True))


def _fk(table: str, column: str, target: str, ondelete: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [column], [f"{target}.id"], name=f"fk_{table}_{column}_{target}", ondelete=ondelete
    )


def _check(table: str, name: str, condition: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(condition, name=op.f(f"ck_{table}_{name}"))


def _open_listing_index(statuses: str) -> None:
    op.create_index(
        "uq_listings_one_open_per_property",
        "listings",
        ["property_id", "transaction_type"],
        unique=True,
        postgresql_where=sa.text(f"status IN ({statuses})"),
    )


def upgrade() -> None:
    op.create_table(
        "agent_documents",
        _id(),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("listing_id", sa.Uuid()),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("storage_key", sa.String(200), nullable=False),
        sa.Column("mime", sa.String(40), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(12), server_default="submitted", nullable=False),
        sa.Column("review_note", sa.String(500)),
        sa.Column("reviewed_by", sa.Uuid()),
        _when("reviewed_at"),
        sa.Column("ready", sa.Boolean(), server_default=sa.false(), nullable=False),
        _when("deleted_at"),
        _when("purged_at"),
        _created(),
        sa.PrimaryKeyConstraint("id", name="pk_agent_documents"),
        _fk("agent_documents", "agent_id", "agents", "RESTRICT"),
        _fk("agent_documents", "listing_id", "listings", "SET NULL"),
        _fk("agent_documents", "reviewed_by", "users", "RESTRICT"),
        sa.UniqueConstraint("storage_key", name="uq_agent_documents_storage_key"),
        _check(
            "agent_documents",
            "kind_valid",
            "kind IN ('identity', 'business', 'listing_authority')",
        ),
        _check(
            "agent_documents", "status_valid", "status IN ('submitted', 'accepted', 'rejected')"
        ),
        _check(
            "agent_documents",
            "listing_scope",
            "kind = 'listing_authority' OR listing_id IS NULL",
        ),
    )
    op.create_index("ix_agent_documents_agent_kind", "agent_documents", ["agent_id", "kind"])
    op.create_index("ix_agent_documents_listing_id", "agent_documents", ["listing_id"])

    op.create_table(
        "reports",
        _id(),
        sa.Column("listing_id", sa.Uuid(), nullable=False),
        sa.Column("reporter_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.String(20), nullable=False),
        sa.Column("details", sa.String(1000)),
        sa.Column("status", sa.String(10), server_default="open", nullable=False),
        sa.Column("resolution_note", sa.String(500)),
        sa.Column("resolved_by", sa.Uuid()),
        _when("resolved_at"),
        _created(),
        sa.PrimaryKeyConstraint("id", name="pk_reports"),
        _fk("reports", "listing_id", "listings", "CASCADE"),
        _fk("reports", "reporter_id", "users", "RESTRICT"),
        _fk("reports", "resolved_by", "users", "RESTRICT"),
        _check(
            "reports",
            "reason_valid",
            "reason IN ('fraud', 'already_taken', 'wrong_information', 'offensive', "
            "'duplicate', 'other')",
        ),
        _check("reports", "status_valid", "status IN ('open', 'resolved', 'dismissed')"),
    )
    op.create_index(
        "uq_reports_one_open_per_reporter",
        "reports",
        ["listing_id", "reporter_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )
    op.create_index("ix_reports_status_created", "reports", ["status", "created_at"])

    op.create_check_constraint(
        op.f("ck_listings_authority_valid"),
        "listings",
        "authority_status IN ('unverified', 'pending', 'verified', 'rejected', 'suspended')",
    )
    op.create_index("ix_listings_status_updated", "listings", ["status", "updated_at"])
    # A suspended listing no longer takes the "open" slot: the service now refuses any submission
    # for a property with a suspended listing, and suspending a draft must always be possible.
    op.drop_index("uq_listings_one_open_per_property", "listings")
    _open_listing_index("'pending_review', 'approved'")


def downgrade() -> None:
    # Fails, deliberately, if the data would break the stricter old rule.
    op.drop_index("uq_listings_one_open_per_property", "listings")
    _open_listing_index("'pending_review', 'approved', 'suspended'")
    op.drop_index("ix_listings_status_updated", "listings")
    op.drop_constraint(op.f("ck_listings_authority_valid"), "listings")
    op.drop_table("reports")
    # Stored document files are not touched by a schema downgrade.
    op.drop_table("agent_documents")
