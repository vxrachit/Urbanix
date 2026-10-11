"""initial database schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-10-11 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import geoalchemy2
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0001_initial_schema"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Ensure PostGIS extension exists (already enabled on Supabase)
    op.execute(sa.text("CREATE EXTENSION IF NOT EXISTS postgis"))

    # 1. Potholes table
    op.create_table(
        "potholes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "location",
            geoalchemy2.types.Geography(
                geometry_type="POINT",
                srid=4326,
                from_text="ST_GeogFromText",
                name="geography",
                nullable=False,
                spatial_index=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=50),
            server_default="active",
            nullable=False,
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
    )
    op.create_index("ix_potholes_status", "potholes", ["status"], unique=False)
    op.create_index(
        "idx_potholes_location",
        "potholes",
        ["location"],
        unique=False,
        postgresql_using="gist",
    )

    # 2. Reports table
    op.create_table(
        "reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("pothole_id", sa.Uuid(), nullable=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "location",
            geoalchemy2.types.Geography(
                geometry_type="POINT",
                srid=4326,
                from_text="ST_GeogFromText",
                name="geography",
                nullable=True,
                spatial_index=False,
            ),
            nullable=True,
        ),
        sa.Column("heading_degrees", sa.Float(), nullable=True),
        sa.Column("detection_confidence", sa.Float(), nullable=True),
        sa.Column(
            "bounding_box",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=True,
        ),
        sa.Column("image_url", sa.String(length=2048), nullable=True),
        sa.Column("crop_url", sa.String(length=2048), nullable=True),
        sa.Column("model_version", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "heading_degrees >= 0 AND heading_degrees <= 360",
            name="check_report_heading_degrees",
        ),
        sa.CheckConstraint(
            "detection_confidence >= 0 AND detection_confidence <= 1",
            name="check_report_detection_confidence",
        ),
        sa.ForeignKeyConstraint(
            ["pothole_id"],
            ["potholes.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_reports_pothole_id", "reports", ["pothole_id"], unique=False)
    op.create_index("ix_reports_observed_at", "reports", ["observed_at"], unique=False)
    op.create_index(
        "ix_reports_pothole_observed",
        "reports",
        ["pothole_id", "observed_at"],
        unique=False,
    )
    op.create_index(
        "idx_reports_location",
        "reports",
        ["location"],
        unique=False,
        postgresql_using="gist",
    )

    # 3. Associations table
    op.create_table(
        "associations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("report_a_id", sa.Uuid(), nullable=False),
        sa.Column("report_b_id", sa.Uuid(), nullable=False),
        sa.Column("gps_distance_m", sa.Float(), nullable=True),
        sa.Column("time_delta_seconds", sa.Float(), nullable=True),
        sa.Column("heading_delta_degrees", sa.Float(), nullable=True),
        sa.Column("visual_similarity", sa.Float(), nullable=True),
        sa.Column("decision", sa.String(length=50), nullable=True),
        sa.Column("classifier_version", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "report_a_id < report_b_id",
            name="check_association_ordered_reports",
        ),
        sa.CheckConstraint(
            "gps_distance_m >= 0",
            name="check_association_gps_distance_positive",
        ),
        sa.CheckConstraint(
            "time_delta_seconds >= 0",
            name="check_association_time_delta_positive",
        ),
        sa.CheckConstraint(
            "heading_delta_degrees >= 0 AND heading_delta_degrees <= 180",
            name="check_association_heading_delta_degrees",
        ),
        sa.CheckConstraint(
            "visual_similarity >= 0 AND visual_similarity <= 1",
            name="check_association_visual_similarity",
        ),
        sa.ForeignKeyConstraint(
            ["report_a_id"],
            ["reports.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["report_b_id"],
            ["reports.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "report_a_id",
            "report_b_id",
            name="uq_associations_report_pair",
        ),
    )
    op.create_index(
        "ix_associations_report_a_id",
        "associations",
        ["report_a_id"],
        unique=False,
    )
    op.create_index(
        "ix_associations_report_b_id",
        "associations",
        ["report_b_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("associations")
    op.drop_table("reports")
    op.drop_table("potholes")
