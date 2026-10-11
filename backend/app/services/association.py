from datetime import datetime, timedelta
import logging
from typing import Any
import uuid

from fastapi import Depends
from geoalchemy2 import Geography
from sqlalchemy import cast, func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.association import Association
from app.db.models.report import Report
from app.schemas.association import CandidateEvaluation, ReportAssociationResponse
from app.schemas.report import extract_lon_lat
from app.services.storage import SupabaseStorageService, get_storage_service
from app.services.visual_similarity import (
    VisualSimilarityService,
    get_visual_similarity_service,
)

logger = logging.getLogger(__name__)


class AssociationServiceError(Exception):
    """Base exception for association service errors."""
    pass


class ReportNotFoundError(AssociationServiceError):
    """Raised when the specified report is not found."""
    pass


class ReportMissingLocationError(AssociationServiceError):
    """Raised when the report lacks GPS coordinates."""
    pass


class InvalidAssociationConfigError(AssociationServiceError):
    """Raised when configuration parameters are invalid."""
    pass


def get_canonical_pair(id_1: uuid.UUID, id_2: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID]:
    """
    Enforces canonical UUID ordering (report_a_id < report_b_id).
    Prevents self-pairing and guarantees unique unordered pairs.
    """
    if id_1 == id_2:
        raise ValueError("Cannot pair a report with itself.")
    return (id_1, id_2) if id_1 < id_2 else (id_2, id_1)


class AssociationService:
    """
    Evaluates nearby candidate reports for duplicate pothole association.
    Combines normalized geographic distance and observation time difference into
    a weighted association score.
    Optionally computes perceptual visual similarity between candidate crop images.
    """

    def __init__(
        self,
        max_distance_meters: float | None = None,
        max_time_delta_seconds: float | None = None,
        max_candidates: int | None = None,
        distance_weight: float | None = None,
        time_weight: float | None = None,
        decision_threshold: float | None = None,
        classifier_version: str | None = None,
        storage_service: SupabaseStorageService | None = None,
        visual_similarity_service: VisualSimilarityService | None = None,
    ):
        self.max_distance_meters = (
            max_distance_meters
            if max_distance_meters is not None
            else settings.ASSOCIATION_MAX_DISTANCE_METERS
        )
        self.max_time_delta_seconds = (
            max_time_delta_seconds
            if max_time_delta_seconds is not None
            else settings.ASSOCIATION_MAX_TIME_DELTA_SECONDS
        )
        self.max_candidates = (
            max_candidates
            if max_candidates is not None
            else settings.ASSOCIATION_MAX_CANDIDATES
        )
        self.distance_weight = (
            distance_weight
            if distance_weight is not None
            else settings.ASSOCIATION_DISTANCE_WEIGHT
        )
        self.time_weight = (
            time_weight
            if time_weight is not None
            else settings.ASSOCIATION_TIME_WEIGHT
        )
        self.decision_threshold = (
            decision_threshold
            if decision_threshold is not None
            else settings.ASSOCIATION_DECISION_THRESHOLD
        )
        self.classifier_version = (
            classifier_version
            if classifier_version is not None
            else settings.ASSOCIATION_CLASSIFIER_VERSION
        )

        self.storage_service = storage_service or get_storage_service()
        self.visual_similarity_service = (
            visual_similarity_service or get_visual_similarity_service()
        )

        self._validate_config()

    def _validate_config(self) -> None:
        """Validate pipeline parameters."""
        if self.max_distance_meters <= 0:
            raise InvalidAssociationConfigError("max_distance_meters must be strictly positive.")
        if self.max_time_delta_seconds <= 0:
            raise InvalidAssociationConfigError("max_time_delta_seconds must be strictly positive.")
        if self.max_candidates <= 0:
            raise InvalidAssociationConfigError("max_candidates must be strictly positive.")
        if self.distance_weight < 0 or self.time_weight < 0:
            raise InvalidAssociationConfigError("Weights must be non-negative.")
        total_weight = round(self.distance_weight + self.time_weight, 6)
        if total_weight != 1.0:
            raise InvalidAssociationConfigError(
                f"Weights must sum to 1.0 (got {total_weight})."
            )
        if not (0.0 <= self.decision_threshold <= 1.0):
            raise InvalidAssociationConfigError(
                "decision_threshold must be between 0.0 and 1.0."
            )

    def calculate_distance_score(self, distance_meters: float) -> float:
        """
        Calculates normalized distance score [0.0, 1.0].
        Decreases linearly from 1.0 at distance 0 to 0.0 at max_distance_meters.
        """
        if self.max_distance_meters <= 0:
            return 0.0
        dist = max(0.0, distance_meters)
        raw_score = 1.0 - (dist / self.max_distance_meters)
        return max(0.0, min(1.0, raw_score))

    def calculate_time_score(self, time_delta_seconds: float) -> float:
        """
        Calculates normalized time score [0.0, 1.0].
        Decreases linearly from 1.0 at delta 0 to 0.0 at max_time_delta_seconds.
        """
        if self.max_time_delta_seconds <= 0:
            return 0.0
        delta = abs(time_delta_seconds)
        raw_score = 1.0 - (delta / self.max_time_delta_seconds)
        return max(0.0, min(1.0, raw_score))

    def calculate_association_score(
        self,
        distance_score: float,
        time_score: float,
    ) -> float:
        """
        Calculates combined association score:
        score = distance_weight * distance_score + time_weight * time_score
        Guaranteed to remain between 0.0 and 1.0.
        """
        d_score = max(0.0, min(1.0, distance_score))
        t_score = max(0.0, min(1.0, time_score))
        score = self.distance_weight * d_score + self.time_weight * t_score
        return max(0.0, min(1.0, round(score, 6)))

    def find_candidates(
        self,
        db: Session,
        source_report: Report,
    ) -> list[tuple[Report, float]]:
        """
        Queries the database for candidate reports within the maximum distance
        and time difference window. Excludes the source report and null locations.
        """
        if source_report.location is None:
            return []

        lon, lat = extract_lon_lat(source_report.location)
        if lon is None or lat is None:
            return []

        point_geog = cast(
            func.ST_SetSRID(func.ST_MakePoint(lon, lat), 4326),
            Geography,
        )
        distance_expr = func.ST_Distance(Report.location, point_geog).label("distance_meters")

        min_time = source_report.observed_at - timedelta(seconds=self.max_time_delta_seconds)
        max_time = source_report.observed_at + timedelta(seconds=self.max_time_delta_seconds)

        stmt = (
            select(Report, distance_expr)
            .where(Report.id != source_report.id)
            .where(Report.location.isnot(None))
            .where(Report.observed_at.between(min_time, max_time))
            .where(func.ST_DWithin(Report.location, point_geog, self.max_distance_meters))
            .order_by(distance_expr.asc())
            .limit(self.max_candidates)
        )

        rows = db.execute(stmt).all()
        return [(report, float(dist)) for report, dist in rows]

    def persist_association(
        self,
        db: Session,
        source_report: Report,
        candidate: Report,
        distance_meters: float,
        time_delta_seconds: float,
        decision: str,
        visual_similarity: float | None = None,
    ) -> tuple[Association | None, str]:
        """
        Persists a qualifying association record in canonical pair order.
        Handles duplicates safely without throwing uniqueness constraint violations.
        """
        if source_report.id == candidate.id:
            return None, "self_association_prevented"

        report_a_id, report_b_id = get_canonical_pair(source_report.id, candidate.id)

        # Check for existing association
        existing = db.execute(
            select(Association).where(
                Association.report_a_id == report_a_id,
                Association.report_b_id == report_b_id,
            )
        ).scalar_one_or_none()

        if existing:
            if existing.visual_similarity is None and visual_similarity is not None:
                existing.visual_similarity = round(visual_similarity, 4)
                db.flush()
            return existing, "already_exists"

        assoc = Association(
            report_a_id=report_a_id,
            report_b_id=report_b_id,
            gps_distance_m=round(distance_meters, 2),
            time_delta_seconds=round(time_delta_seconds, 2),
            visual_similarity=round(visual_similarity, 4) if visual_similarity is not None else None,
            decision=decision,
            classifier_version=self.classifier_version,
        )
        db.add(assoc)
        db.flush()
        return assoc, "persisted"

    def evaluate_and_associate(
        self,
        db: Session,
        report_id: uuid.UUID,
    ) -> ReportAssociationResponse:
        """
        Orchestrates retrieving source report, finding candidates, evaluating scores,
        persisting qualifying associations, and returning structured results.
        """
        source_report = db.get(Report, report_id)
        if source_report is None:
            raise ReportNotFoundError(f"Report with id '{report_id}' was not found.")
        if source_report.location is None:
            raise ReportMissingLocationError(
                f"Report with id '{report_id}' has no GPS location for spatial association."
            )

        lon, lat = extract_lon_lat(source_report.location)
        if lon is None or lat is None:
            raise ReportMissingLocationError(
                f"Report with id '{report_id}' has an invalid GPS location for spatial association."
            )

        evaluations: list[CandidateEvaluation] = []
        qualifying_count = 0

        try:
            candidates = self.find_candidates(db, source_report)
            for candidate, dist_m in candidates:
                time_delta_sec = abs(
                    (candidate.observed_at - source_report.observed_at).total_seconds()
                )

                dist_score = self.calculate_distance_score(dist_m)
                time_score = self.calculate_time_score(time_delta_sec)
                final_score = self.calculate_association_score(dist_score, time_score)

                # Compute visual similarity between crop images if available
                vis_similarity: float | None = None
                if self.visual_similarity_service and self.storage_service:
                    vis_similarity = self.visual_similarity_service.compare_crops_from_storage(
                        storage_service=self.storage_service,
                        crop_url1=source_report.crop_url,
                        crop_url2=candidate.crop_url,
                    )

                qualifies = final_score >= self.decision_threshold
                decision = "same" if qualifies else "different"
                persistence_status = "not_persisted"
                assoc_id = None

                if qualifies:
                    qualifying_count += 1
                    assoc, status_str = self.persist_association(
                        db=db,
                        source_report=source_report,
                        candidate=candidate,
                        distance_meters=dist_m,
                        time_delta_seconds=time_delta_sec,
                        decision=decision,
                        visual_similarity=vis_similarity,
                    )
                    persistence_status = status_str
                    assoc_id = assoc.id if assoc else None

                evaluations.append(
                    CandidateEvaluation(
                        candidate_report_id=candidate.id,
                        distance_meters=round(dist_m, 2),
                        time_delta_seconds=round(time_delta_sec, 2),
                        distance_score=round(dist_score, 4),
                        time_score=round(time_score, 4),
                        visual_similarity=round(vis_similarity, 4) if vis_similarity is not None else None,
                        association_score=round(final_score, 4),
                        qualifies=qualifies,
                        decision=decision,
                        persistence_status=persistence_status,
                        association_id=assoc_id,
                    )
                )

            # Commit all persisted records in transaction
            db.commit()
        except Exception:
            db.rollback()
            raise

        return ReportAssociationResponse(
            source_report_id=source_report.id,
            evaluated_candidates_count=len(evaluations),
            qualifying_candidates_count=qualifying_count,
            candidates=evaluations,
        )


def get_association_service(
    storage_service: SupabaseStorageService = Depends(get_storage_service),
    visual_similarity_service: VisualSimilarityService = Depends(get_visual_similarity_service),
) -> AssociationService:
    """Dependency provider for AssociationService."""
    return AssociationService(
        storage_service=storage_service,
        visual_similarity_service=visual_similarity_service,
    )
