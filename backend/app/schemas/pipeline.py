from __future__ import annotations

from typing import Any
import uuid
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.association import ReportAssociationResponse
from app.schemas.detection import DetectionBoundingBox


class PipelineDetectionItem(BaseModel):
    """Result of processing an individual pothole detection within the image."""

    detection_index: int = Field(
        description="Zero-based index of the detection within the analyzed image."
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Detection confidence score from the object detector."
    )
    bounding_box: DetectionBoundingBox = Field(
        description="Bounding box of the detected pothole in pixel coordinates."
    )
    report_id: uuid.UUID | None = Field(
        default=None,
        description="UUID of the created Report database record, if successfully created."
    )
    image_url: str | None = Field(
        default=None,
        description="Storage object path for the original image."
    )
    crop_url: str | None = Field(
        default=None,
        description="Storage object path for the cropped pothole image."
    )
    association: ReportAssociationResponse | None = Field(
        default=None,
        description="Association evaluation results with nearby candidate reports, if evaluated."
    )
    error: str | None = Field(
        default=None,
        description="Error detail message if processing this detection failed."
    )

    model_config = ConfigDict(from_attributes=True)


class PipelineProcessResponse(BaseModel):
    """Consolidated response payload for the end-to-end process-image pipeline."""

    status: str = Field(
        description="Overall pipeline outcome ('success', 'no_detections', 'partial_success', 'failed')."
    )
    detections_count: int = Field(
        description="Total number of pothole bounding boxes detected by the model."
    )
    reports_created_count: int = Field(
        description="Total number of reports successfully created in the database."
    )
    results: list[PipelineDetectionItem] = Field(
        default_factory=list,
        description="Detailed processing outcome for each detected pothole."
    )
    errors: list[str] = Field(
        default_factory=list,
        description="Any top-level or batch errors encountered during pipeline execution."
    )

    model_config = ConfigDict(from_attributes=True)
