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
        description="Whether the association score meets or exceeds the decision threshold."
    )
    decision: str = Field(
        description="Association decision (e.g. 'same' if qualifying, 'different' otherwise)."
    )
    persistence_status: str = Field(
        description="Status of persistence: 'persisted', 'already_exists', or 'not_persisted'."
    )
    association_id: uuid.UUID | None = Field(
        default=None,
        description="UUID of the persisted Association database record, if saved or already existing.",
    )

    model_config = ConfigDict(from_attributes=True)


class ReportAssociationResponse(BaseModel):
    """Response payload for evaluating and associating a report with candidate matches."""

    source_report_id: uuid.UUID = Field(
        description="UUID of the source report evaluated for duplicate association."
    )
    evaluated_candidates_count: int = Field(
        description="Number of nearby candidates evaluated within time and distance boundaries."
    )
    qualifying_candidates_count: int = Field(
        description="Number of candidates that met or exceeded the decision threshold."
    )
    candidates: list[CandidateEvaluation] = Field(
        default_factory=list,
        description="List of candidate evaluations with scores, decisions, and persistence status.",
    )

    model_config = ConfigDict(from_attributes=True)
