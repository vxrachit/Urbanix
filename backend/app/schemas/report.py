from datetime import datetime
import struct
from typing import Any, Self
import uuid

from geoalchemy2.elements import WKBElement, WKTElement
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def extract_lon_lat(elem: Any) -> tuple[float | None, float | None]:
    """
    Safely extract (longitude, latitude) from GeoAlchemy2 WKTElement or WKBElement.
    Returns (None, None) if the element is None or cannot be parsed.
    """
    if elem is None:
        return None, None
    if isinstance(elem, (WKTElement, str)):
        try:
            text = str(elem.data if isinstance(elem, WKTElement) else elem)
            # Format: POINT(longitude latitude)
            coords = text.replace("POINT", "").replace("(", "").replace(")", "").strip().split()
            if len(coords) >= 2:
                return float(coords[0]), float(coords[1])
        except Exception:
            return None, None
    elif isinstance(elem, WKBElement):
        try:
            data = elem.data
            if isinstance(data, str):
                data = bytes.fromhex(data)
            byte_order = "<" if data[0] == 1 else ">"
            geom_type = struct.unpack(f"{byte_order}I", data[1:5])[0]
            offset = 5
            if geom_type & 0x20000000:  # PostGIS EWKB has SRID embedded
                offset += 4
            lon, lat = struct.unpack(f"{byte_order}dd", data[offset : offset + 16])
            return lon, lat
        except Exception:
            return None, None
    return None, None


class ReportCreate(BaseModel):
    """Request payload for creating a new report."""

    model_config = ConfigDict(extra="forbid")

    observed_at: datetime = Field(
        ...,
        description="Timestamp when the pothole observation occurred. Must be timezone-aware.",
        examples=["2026-10-11T12:00:00Z"],
    )
    latitude: float | None = Field(
        default=None,
        ge=-90.0,
        le=90.0,
        description="WGS 84 latitude in degrees [-90, 90]. Must be provided together with longitude.",
        examples=[28.7041],
    )
    longitude: float | None = Field(
        default=None,
        ge=-180.0,
        le=180.0,
        description="WGS 84 longitude in degrees [-180, 180]. Must be provided together with latitude.",
        examples=[77.1025],
    )
    heading_degrees: float | None = Field(
        default=None,
        ge=0.0,
        le=360.0,
        description="Camera / device heading in degrees clockwise from true north [0, 360].",
        examples=[180.5],
    )
    detection_confidence: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Model confidence score constrained to [0.0, 1.0].",
        examples=[0.89],
    )
    bounding_box: dict[str, Any] | None = Field(
        default=None,
        description="Bounding box metadata from object detector.",
        examples=[{"x": 100, "y": 150, "width": 80, "height": 60}],
    )
    source_image_id: uuid.UUID | None = Field(
        default=None,
        description="Identifier of the parent source image frame containing this detection.",
    )
    detection_index: int | None = Field(
        default=None,
        ge=0,
        description="Index of detection within the parent image (e.g. 0, 1, 2...).",
    )
    image_url: str | None = Field(
        default=None,
        max_length=2048,
        description="Object storage path or URL to the original image.",
        examples=["reports/2026/10/11/img_001.jpg"],
    )
    crop_url: str | None = Field(
        default=None,
        max_length=2048,
        description="Object storage path or URL to the cropped pothole image.",
        examples=["crops/2026/10/11/crop_001.jpg"],
    )
    model_version: str | None = Field(
        default=None,
        max_length=100,
        description="Identifier of the detection model used.",
        examples=["yolo-v11x-pothole-v1"],
    )

    @field_validator("observed_at")
    @classmethod
    def validate_timezone_aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None or v.tzinfo.utcoffset(v) is None:
            raise ValueError(
                "observed_at must be timezone-aware (e.g., ISO-8601 with UTC 'Z' or timezone offset)"
            )
        return v

    @model_validator(mode="after")
    def validate_coordinates(self) -> Self:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must both be provided together or both omitted")
        return self


class ReportResponse(BaseModel):
    """Response payload for a report record."""

    id: uuid.UUID = Field(description="Unique UUID of the report.")
    user_id: uuid.UUID | None = Field(
        default=None,
        description="UUID of the authenticated user who submitted the report, if any.",
    )
    pothole_id: uuid.UUID | None = Field(
        default=None,
        description="Associated physical pothole ID, null until linked by association logic.",
    )
    source_image_id: uuid.UUID | None = Field(
        default=None,
        description="Identifier of the parent source image frame containing this detection.",
    )
    detection_index: int | None = Field(
        default=None,
        description="Index of detection within the parent image.",
    )
    observed_at: datetime = Field(description="Observation timestamp.")
    latitude: float | None = Field(default=None, description="Latitude coordinate.")
    longitude: float | None = Field(default=None, description="Longitude coordinate.")
    heading_degrees: float | None = Field(default=None, description="Heading in degrees [0, 360].")
    detection_confidence: float | None = Field(default=None, description="Detection confidence score [0, 1].")
    bounding_box: dict[str, Any] | None = Field(default=None, description="Bounding box metadata.")
    image_url: str | None = Field(default=None, description="Object storage path/URL for the full image.")
    crop_url: str | None = Field(default=None, description="Object storage path/URL for the crop.")
    model_version: str | None = Field(default=None, description="Detector model version.")
    created_at: datetime = Field(description="Record creation timestamp.")

    model_config = ConfigDict(from_attributes=True)

    @classmethod
    def from_db_model(
        cls,
        report: Any,
        latitude: float | None = None,
        longitude: float | None = None,
    ) -> "ReportResponse":
        """Build ReportResponse from an ORM Report object, preserving coordinates."""
        if (latitude is None or longitude is None) and getattr(report, "location", None) is not None:
            extracted_lon, extracted_lat = extract_lon_lat(report.location)
            if longitude is None:
                longitude = extracted_lon
            if latitude is None:
                latitude = extracted_lat

        return cls(
            id=report.id,
            user_id=getattr(report, "user_id", None),
            pothole_id=report.pothole_id,
            source_image_id=getattr(report, "source_image_id", None),
            detection_index=getattr(report, "detection_index", None),
            observed_at=report.observed_at,
            latitude=latitude,
            longitude=longitude,
            heading_degrees=report.heading_degrees,
            detection_confidence=report.detection_confidence,
            bounding_box=report.bounding_box,
            image_url=report.image_url,
            crop_url=report.crop_url,
            model_version=report.model_version,
            created_at=report.created_at,
        )


class NearbyReportItem(BaseModel):
    """Candidate report result with calculated distance in metres."""

    id: uuid.UUID = Field(description="Unique report identifier.")
    pothole_id: uuid.UUID | None = Field(default=None, description="Associated physical pothole ID, if linked.")
    source_image_id: uuid.UUID | None = Field(default=None, description="Parent source image UUID.")
    detection_index: int | None = Field(default=None, description="Detection index within parent image.")
    observed_at: datetime = Field(description="Observation timestamp.")
    latitude: float | None = Field(default=None, description="Report latitude coordinate.")
    longitude: float | None = Field(default=None, description="Report longitude coordinate.")
    distance_meters: float = Field(description="Calculated distance in metres from the search point.")
    heading_degrees: float | None = Field(default=None, description="Camera heading in degrees [0, 360].")
    detection_confidence: float | None = Field(default=None, description="Detection confidence score [0, 1].")
    bounding_box: dict[str, Any] | None = Field(default=None, description="Bounding box metadata.")
    image_url: str | None = Field(default=None, description="Storage path or URL for original image.")
    crop_url: str | None = Field(default=None, description="Storage path or URL for cropped pothole image.")
    model_version: str | None = Field(default=None, description="Detection model version.")
    created_at: datetime = Field(description="Record creation timestamp.")

    model_config = ConfigDict(from_attributes=True)


class NearbyReportsResponse(BaseModel):
    """Response payload for nearby candidate search."""

    count: int = Field(description="Total number of candidates matching search criteria.")
    results: list[NearbyReportItem] = Field(
        default_factory=list,
        description="List of candidate reports ordered by distance ascending.",
    )


class UserReportHistoryItem(BaseModel):
    """Report history item submitted by the authenticated user."""

    id: uuid.UUID = Field(description="Unique report identifier.")
    user_id: uuid.UUID | None = Field(default=None, description="Submitting user UUID.")
    pothole_id: uuid.UUID | None = Field(default=None, description="Associated physical pothole ID.")
    pothole_status: str | None = Field(
        default=None,
        description="Current lifecycle status of the associated pothole (e.g., active, verified, in_progress, repaired).",
    )
    source_image_id: uuid.UUID | None = Field(default=None, description="Parent source image UUID.")
    detection_index: int | None = Field(default=None, description="Detection index within parent image.")
    observed_at: datetime = Field(description="Observation timestamp.")
    latitude: float | None = Field(default=None, description="Report latitude coordinate.")
    longitude: float | None = Field(default=None, description="Report longitude coordinate.")
    heading_degrees: float | None = Field(default=None, description="Camera heading in degrees [0, 360].")
    detection_confidence: float | None = Field(default=None, description="Detection confidence score [0, 1].")
    bounding_box: dict[str, Any] | None = Field(default=None, description="Bounding box metadata.")
    image_url: str | None = Field(default=None, description="Storage path or URL for original image.")
    crop_url: str | None = Field(default=None, description="Storage path or URL for cropped pothole image.")
    model_version: str | None = Field(default=None, description="Detection model version.")
    created_at: datetime = Field(description="Record creation timestamp.")

    model_config = ConfigDict(from_attributes=True)


class UserReportHistoryResponse(BaseModel):
    """Paginated report history for the authenticated user."""

    total: int = Field(description="Total number of reports submitted by this user.")
    skip: int = Field(description="Pagination offset.")
    limit: int = Field(description="Maximum items per page.")
    results: list[UserReportHistoryItem] = Field(
        default_factory=list,
        description="List of user's submitted reports ordered newest first.",
    )
