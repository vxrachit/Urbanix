from datetime import datetime
import uuid

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.models.report import Report


class Association(Base):
    """
    Pairwise report comparison record.
    Stores the candidate comparison metrics and classification decision
    between two individual reports.
    """
    __tablename__ = "associations"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )
    report_a_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("reports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    report_b_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("reports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Calculated physical distance in meters between report GPS coordinates
    gps_distance_m: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )
    # Difference in observation timestamps in seconds
    time_delta_seconds: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )
    # Angular difference in camera heading in degrees [0, 180]
    heading_delta_degrees: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )
    # Visual cosine similarity score normalized to [0, 1]
    visual_similarity: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )
    # Classification decision (e.g., 'same', 'different', 'uncertain')
    decision: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )
    # Reason code or evidence summary for the association decision
    decision_reason: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )
    # Version/tag of the association classifier
    classifier_version: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Relationships
    report_a: Mapped[Report] = relationship(
        "Report",
        foreign_keys=[report_a_id],
    )
    report_b: Mapped[Report] = relationship(
        "Report",
        foreign_keys=[report_b_id],
    )

    __table_args__ = (
        # Canonical order constraint: enforces report_a_id < report_b_id.
        # This simultaneously:
        # 1. Prevents self-pairing (report_a_id cannot equal report_b_id)
        # 2. Enforces canonical pair ordering so (A, B) and (B, A) cannot both be inserted
        CheckConstraint(
            "report_a_id < report_b_id",
            name="check_association_ordered_reports",
        ),
        UniqueConstraint(
            "report_a_id",
            "report_b_id",
            name="uq_associations_report_pair",
        ),
        CheckConstraint(
            "gps_distance_m >= 0",
            name="check_association_gps_distance_positive",
        ),
        CheckConstraint(
            "time_delta_seconds >= 0",
            name="check_association_time_delta_positive",
        ),
        CheckConstraint(
            "heading_delta_degrees >= 0 AND heading_delta_degrees <= 180",
            name="check_association_heading_delta_degrees",
        ),
        CheckConstraint(
            "visual_similarity >= 0 AND visual_similarity <= 1",
            name="check_association_visual_similarity",
        ),
    )
