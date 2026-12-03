from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field


class FrameDetectionBox(BaseModel):
    pothole_id: str = Field(description="Assigned canonical pothole ID.")
    confidence: float = Field(description="Detection confidence [0, 1].")
    severity: str = Field(description="Severity tier: LOW, MEDIUM, or HIGH.")
    bounding_box: dict[str, int] = Field(description="Bounding box in pixels: {x, y, width, height}.")
    crop_url: str | None = Field(default=None, description="URL to fetch the cropped pothole image.")


class DetectedFrameItem(BaseModel):
    frame_index: int = Field(description="Original video frame index.")
    elapsed_ms: int = Field(description="Elapsed timestamp in the video (ms).")
    latitude: float = Field(description="Interpolated WGS 84 latitude.")
    longitude: float = Field(description="Interpolated WGS 84 longitude.")
    detections_count: int = Field(description="Number of potholes detected in this frame.")
    frame_url: str = Field(description="URL to raw sampled frame image.")
    annotated_frame_url: str = Field(description="URL to sampled frame image with bounding boxes drawn.")
    detections: list[FrameDetectionBox] = Field(default_factory=list)


class CanonicalIncidentItem(BaseModel):
    pothole_id: str = Field(description="Canonical pothole identifier (e.g. UUID or pth_xxx).")
    latitude: float = Field(description="Representative WGS 84 latitude.")
    longitude: float = Field(description="Representative WGS 84 longitude.")
    confidence: float = Field(description="Highest detection confidence observed for this incident.")
    severity: str = Field(description="Computed severity tier: LOW, MEDIUM, or HIGH.")
    observation_count: int = Field(description="Number of sampled frame detections consolidated into this pothole.")
    first_seen_ms: int = Field(description="Video elapsed timestamp (ms) when first observed in this survey.")
    last_seen_ms: int = Field(description="Video elapsed timestamp (ms) when last observed in this survey.")
    is_new_incident: bool = Field(description="True if this survey created a new canonical pothole entity.")
    bounding_box: dict[str, int] | None = Field(default=None, description="Bounding box on representative frame.")
    representative_frame_url: str | None = Field(
        default=None,
        description="URL to the highest-confidence annotated frame showing this pothole with its bounding box.",
    )
    representative_raw_frame_url: str | None = Field(
        default=None,
        description="URL to the highest-confidence raw frame without box overlay.",
    )
    representative_crop_url: str | None = Field(
        default=None,
        description="URL to the highest-confidence cropped pothole image.",
    )


class LatencyBreakdownMs(BaseModel):
    avg_remote_yolo_ms_per_frame: float = Field(description="Average remote YOLO inference time per sampled frame (ms).")
    avg_association_ms: float = Field(description="Average spatial-temporal-visual association latency per detection (ms).")
    total_pipeline_sec: float = Field(description="Total end-to-end survey processing wall time (seconds).")


class VideoSurveyResponse(BaseModel):
    survey_id: str = Field(description="Unique survey identifier (e.g. srv_98a12f).")
    inference_node: str = Field(default="local_gpu_tunnel", description="Inference node used for detection.")
    video_duration_sec: float = Field(description="Total video duration in seconds.")
    total_frames_sampled: int = Field(description="Total video frames sampled at sample_fps.")
    raw_detections: int = Field(description="Total raw bounding-box detections across all sampled frames.")
    unique_canonical_potholes: int = Field(description="Number of unique canonical potholes after deduplication.")
    duplicate_suppression_rate: float = Field(
        description="Fraction of raw detections suppressed by deduplication: 1 - (unique / max(1, raw))."
    )
    annotated_video_url: str | None = Field(
        default=None,
        description="URL to stream/download the full annotated .mp4 video.",
    )
    latency_breakdown_ms: LatencyBreakdownMs
    canonical_incidents: list[CanonicalIncidentItem] = Field(default_factory=list)
    detected_frames: list[DetectedFrameItem] = Field(
        default_factory=list,
        description="Only frames where potholes were detected, with bounding boxes and image URLs.",
    )
