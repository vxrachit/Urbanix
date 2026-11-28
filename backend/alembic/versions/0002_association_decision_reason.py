"""add decision_reason to associations table

Revision ID: 0002_association_decision_reason
Revises: 0001_initial_schema
Create Date: 2026-11-01 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0002_association_decision_reason"
down_revision: Union[str, Sequence[str], None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "associations",
        sa.Column("decision_reason", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("associations", "decision_reason")

