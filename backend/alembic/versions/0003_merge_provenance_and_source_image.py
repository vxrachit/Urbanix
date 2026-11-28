"""add merge provenance to potholes and source image id to reports

Revision ID: 0003_merge_provenance_and_source_image
Revises: 0002_association_decision_reason
Create Date: 2026-11-01 18:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0003_merge_provenance_and_source_image"
down_revision: Union[str, Sequence[str], None] = "0002_association_decision_reason"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Pothole merge provenance
    op.add_column(
        "potholes",
        sa.Column("merged_into_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_potholes_merged_into_id_potholes",
        "potholes",
        "potholes",
        ["merged_into_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_potholes_merged_into_id",
        "potholes",
        ["merged_into_id"],
    )

    # 2. Report source image and detection index
    op.add_column(
        "reports",
        sa.Column("source_image_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "reports",
        sa.Column("detection_index", sa.Integer(), nullable=True),
    )
    op.create_index(
        "ix_reports_source_image_id",
        "reports",
        ["source_image_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_reports_source_image_id", table_name="reports")
    op.drop_column("reports", "detection_index")
    op.drop_column("reports", "source_image_id")
    op.drop_index("ix_potholes_merged_into_id", table_name="potholes")
    op.drop_constraint("fk_potholes_merged_into_id_potholes", "potholes", type_="foreignkey")
    op.drop_column("potholes", "merged_into_id")

