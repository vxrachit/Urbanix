from datetime import datetime
from typing import TYPE_CHECKING, Any
import uuid

from geoalchemy2 import Geography
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Uuid,
    func,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.pothole import Pothole


class Report(Base):
    """
    Individual observation or detection report.
    Each report represents a single observation; multiple reports may eventually
    be associated with the same physical pothole.
    """
    __tablename__ = "reports"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )
    pothole_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("potholes.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Parent source image UUID (groups multiple detections from the exact same image frame)
    source_image_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        nullable=True,
        index=True,
    )
    # Supabase auth.users UUID of the user who submitted this report (optional for legacy/anonymous)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        nullable=True,
        index=True,
    )
    # Detection index within the parent source image (0, 1, 2, ...)
    detection_index: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )
    # PostGIS Point in EPSG:4326. Nullable to support reports submitted without immediate GPS fix.
    location: Mapped[Any | None] = mapped_column(
        Geography(geometry_type="POINT", srid=4326, spatial_index=True),
        nullable=True,
    )
    # Camera / travel heading in degrees clockwise from true north [0, 360]
    heading_degrees: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )
    # ML model detection confidence score constrained between 0.0 and 1.0
    detection_confidence: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )
    # Bounding box coordinates/metadata from object detection (e.g., {"x": ..., "y": ..., "w": ..., "h": ...})
    bounding_box: Mapped[dict[str, Any] | None] = mapped_column(
        JSON().with_variant(postgresql.JSONB(), "postgresql"),
        nullable=True,
    )
    # Object storage URLs/paths (never store raw binary images in PostgreSQL)
    image_url: Mapped[str | None] = mapped_column(
        String(2048),
        nullable=True,
    )
    crop_url: Mapped[str | None] = mapped_column(
        String(2048),
        nullable=True,
    )
    # Version/tag of the detection model used
    model_version: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Relationships
    pothole: Mapped["Pothole | None"] = relationship(
        "Pothole",
        back_populates="reports",
    )

    __table_args__ = (
        CheckConstraint(
            "heading_degrees >= 0 AND heading_degrees <= 360",
            name="check_report_heading_degrees",
        ),
        CheckConstraint(
            "detection_confidence >= 0 AND detection_confidence <= 1",
            name="check_report_detection_confidence",
        ),
        Index("ix_reports_pothole_observed", "pothole_id", "observed_at"),
        Index("ix_reports_source_image_id", "source_image_id"),
    )
