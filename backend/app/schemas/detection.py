from __future__ import annotations

from typing import Any
from pydantic import BaseModel, ConfigDict, Field


class DetectionBoundingBox(BaseModel):
    """Urbanix-compliant bounding box representation (top-left x, y with width, height)."""

    x: float = Field(description="Top-left X coordinate in pixels.")
    y: float = Field(description="Top-left Y coordinate in pixels.")
    width: float = Field(description="Box width in pixels.")
    height: float = Field(description="Box height in pixels.")


class BoxXYXY(BaseModel):
    """Raw bounding box coordinates in [x1, y1, x2, y2] format."""

    x1: float = Field(description="Minimum X coordinate.")
    y1: float = Field(description="Minimum Y coordinate.")
    x2: float = Field(description="Maximum X coordinate.")
    y2: float = Field(description="Maximum Y coordinate.")


class DetectedPothole(BaseModel):
    """Individual pothole detection item."""

    class_name: str = Field(default="pothole", description="Predicted class name.")
    class_id: int = Field(default=0, description="Predicted class index.")
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Confidence score in [0.0, 1.0].",
    )
    bounding_box: DetectionBoundingBox = Field(
        description="Urbanix Report schema bounding box (x, y, width, height).",
    )
    box_xyxy: BoxXYXY = Field(
        description="Standard corner coordinates (x1, y1, x2, y2).",
    )


class DetectionSpeed(BaseModel):
    """Inference timing breakdown in milliseconds."""

    preprocess_ms: float | None = Field(default=None, description="Image preprocessing duration in ms.")
    inference_ms: float | None = Field(default=None, description="Model neural network inference duration in ms.")
    postprocess_ms: float | None = Field(default=None, description="Non-maximum suppression postprocessing duration in ms.")
    total_ms: float | None = Field(default=None, description="Total server processing duration in ms.")


class DetectionResponse(BaseModel):
    """Response payload returned by the Pothole Detection API."""

    potholes_count: int = Field(
        description="Total number of pothole bounding boxes detected above the threshold.",
    )
    detections: list[DetectedPothole] = Field(
        default_factory=list,
        description="List of detected potholes with bounding boxes and confidence scores.",
    )
    model_version: str = Field(
        description="Model identifier/version used for detection.",
    )
    image_shape: list[int] | None = Field(
        default=None,
        description="Input image dimensions [height, width] in pixels.",
    )
    speed: DetectionSpeed | None = Field(
        default=None,
        description="Inference speed metrics in milliseconds.",
    )
    top_detection: DetectedPothole | None = Field(
        default=None,
        description="The detection with the highest confidence score, if any.",
    )

    model_config = ConfigDict(from_attributes=True)


class DetectUrlRequest(BaseModel):
    """Request payload for running detection on an image via URL."""

    image_url: str = Field(
        ...,
        description="Publicly accessible HTTP/HTTPS URL of the image to analyze.",
        examples=["https://ultralytics.com/images/bus.jpg"],
    )
    confidence_threshold: float | None = Field(
        default=None,
        ge=0.01,
        le=1.0,
        description="Optional override for confidence threshold [0.01, 1.0].",
    )
    iou_threshold: float | None = Field(
        default=None,
        ge=0.0,
        le=0.95,
        description="Optional override for IoU NMS threshold [0.0, 0.95].",
    )
    image_size: int | None = Field(
        default=None,
        ge=32,
        le=1280,
        description="Optional override for inference image size in pixels.",
    )


class DetectorHealthResponse(BaseModel):
    """Health and status of the Ultralytics hosted inference deployment."""

    status: str = Field(description="Health status of the model endpoint (e.g. 'healthy').")
    deployment: str | None = Field(default=None, description="Deployment name on Ultralytics Platform.")
    model_id: str | None = Field(default=None, description="Model ID on Ultralytics Platform.")
    location: str | None = Field(default=None, description="Cloud serving region (e.g. 'Delhi, India').")
    endpoint_url: str = Field(description="Configured predict endpoint URL.")
