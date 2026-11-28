"""create admin_users table and add user_id to reports

Revision ID: 0004_admin_users_table
Revises: 0003_merge_provenance_and_source_image
Create Date: 2026-11-28 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0004_admin_users_table"
down_revision: Union[str, Sequence[str], None] = "0003_merge_provenance_and_source_image"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create admin_users table
    op.create_table(
        "admin_users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=50), server_default="admin", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column(
            "permissions",
            postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
        sa.UniqueConstraint("email"),
    )
    op.create_index("ix_admin_users_user_id", "admin_users", ["user_id"])
    op.create_index("ix_admin_users_email", "admin_users", ["email"])
    op.create_index("ix_admin_users_role", "admin_users", ["role"])
    op.create_index("ix_admin_users_role_active", "admin_users", ["role", "is_active"])

    # 2. Add user_id column to reports
    op.add_column(
        "reports",
        sa.Column("user_id", sa.Uuid(), nullable=True),
    )
    op.create_index(
        "ix_reports_user_id",
        "reports",
        ["user_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_reports_user_id", table_name="reports")
    op.drop_column("reports", "user_id")

    op.drop_index("ix_admin_users_role_active", table_name="admin_users")
    op.drop_index("ix_admin_users_role", table_name="admin_users")
    op.drop_index("ix_admin_users_email", table_name="admin_users")
    op.drop_index("ix_admin_users_user_id", table_name="admin_users")
    op.drop_table("admin_users")
