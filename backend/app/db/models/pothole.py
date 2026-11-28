from datetime import datetime
from typing import TYPE_CHECKING, Any
import uuid

from geoalchemy2 import Geography
from sqlalchemy import DateTime, ForeignKey, Index, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.report import Report


class Pothole(Base):
    """
    Physical pothole entity.
    Represents a real-world physical pothole that may have multiple observations over time.
    """
    __tablename__ = "potholes"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )
    # PostGIS Point in EPSG:4326 (WGS 84 longitude/latitude)
    location: Mapped[Any] = mapped_column(
        Geography(geometry_type="POINT", srid=4326, spatial_index=True),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(50),
        default="active",
        server_default="active",
        nullable=False,
    )
    # Provenance tracking: points to the surviving Pothole if merged
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("potholes.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    reports: Mapped[list["Report"]] = relationship(
        "Report",
        back_populates="pothole",
    )

    __table_args__ = (
        Index("ix_potholes_status", "status"),
        Index("ix_potholes_merged_into_id", "merged_into_id"),
    )
