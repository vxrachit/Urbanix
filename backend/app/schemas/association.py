from datetime import datetime
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field


class CandidateEvaluation(BaseModel):
    """Detailed score evaluation and persistence record for a candidate report."""

    candidate_report_id: uuid.UUID = Field(
        description="UUID of the nearby candidate report."
    )
    distance_meters: float = Field(
        description="Physical distance between reports in metres."
    )
    time_delta_seconds: float = Field(
        description="Absolute difference between observation timestamps in seconds."
    )
    heading_delta_degrees: float | None = Field(
        default=None,
        description="Angular difference between camera headings in degrees [0.0, 180.0] if available.",
    )
    distance_score: float = Field(
        description="Normalized linear distance score [0.0, 1.0]."
    )
    time_score: float = Field(
        description="Normalized linear time score [0.0, 1.0]."
    )
    visual_similarity: float | None = Field(
        default=None,
        description="Visual similarity score [0.0, 1.0] from crop comparison if available.",
    )
    association_score: float = Field(
        description="Weighted combined association score [0.0, 1.0]."
    )
    qualifies: bool = Field(
        description="Whether the association meets the criteria for 'same' physical pothole."
    )
    decision: str = Field(
        description="Association decision ('same', 'different', or 'uncertain')."
    )
    decision_reason: str | None = Field(
        default=None,
        description="Reason code or evidence summary explaining the decision.",
    )
    persistence_status: str = Field(
        description="Status of persistence: 'persisted', 'already_exists', or 'not_persisted'."
    )
    association_id: uuid.UUID | None = Field(
        default=None,
        description="UUID of the persisted Association database record, if saved or already existing.",
    )
    pothole_id: uuid.UUID | None = Field(
        default=None,
        description="UUID of the canonical physical pothole associated with this candidate, if assigned.",
    )

    model_config = ConfigDict(from_attributes=True)


class ReportAssociationResponse(BaseModel):
    """Response payload for evaluating and associating a report with candidate matches."""

    source_report_id: uuid.UUID = Field(
        description="UUID of the source report evaluated for duplicate association."
    )
    canonical_pothole_id: uuid.UUID | None = Field(
        default=None,
        description="UUID of the assigned or created canonical physical pothole entity.",
    )
    cluster_action: str | None = Field(
        default=None,
        description="Clustering action performed: 'created_new', 'assigned_existing', 'merged_clusters', 'unassigned_uncertain', or 'no_candidates'.",
    )
    evaluated_candidates_count: int = Field(
        description="Number of nearby candidates evaluated within time and distance boundaries."
    )
    qualifying_candidates_count: int = Field(
        description="Number of candidates classified as 'same' physical pothole."
    )
    candidates: list[CandidateEvaluation] = Field(
        default_factory=list,
        description="List of candidate evaluations with scores, decisions, and persistence status.",
    )

    model_config = ConfigDict(from_attributes=True)
