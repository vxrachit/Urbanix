from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch
import uuid

from fastapi.testclient import TestClient
from geoalchemy2.elements import WKTElement
import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.db.models.association import Association
from app.db.models.report import Report
from app.db.session import get_db
from app.main import app
from app.services.association import (
    AssociationService,
    InvalidAssociationConfigError,
    ReportMissingLocationError,
    ReportNotFoundError,
    get_association_service,
    get_canonical_pair,
)

client = TestClient(app)


def _make_dummy_report(
    report_id: uuid.UUID | None = None,
    lat: float | None = 28.7041,
    lon: float | None = 77.1025,
    observed_at: datetime | None = None,
) -> Report:
    """Helper to instantiate a dummy Report ORM object for testing."""
    loc = None
    if lat is not None and lon is not None:
        loc = WKTElement(f"POINT({lon} {lat})", srid=4326)

    return Report(
        id=report_id or uuid.uuid4(),
        pothole_id=None,
        observed_at=observed_at or datetime.now(timezone.utc),
        location=loc,
        heading_degrees=180.0,
        detection_confidence=0.95,
        bounding_box={"x": 10, "y": 20, "w": 30, "h": 40},
        image_url="reports/test.jpg",
        crop_url="crops/test.jpg",
        model_version="yolo-v11x",
        created_at=datetime.now(timezone.utc),
    )


# ==============================================================================
# 1. Service Unit Tests: Algorithms, Math, Boundaries & Constraints
# ==============================================================================

def test_canonical_pair_ordering():
    """Ensure get_canonical_pair enforces report_a_id < report_b_id."""
    id1 = uuid.UUID("11111111-1111-1111-1111-111111111111")
    id2 = uuid.UUID("22222222-2222-2222-2222-222222222222")

    # Order 1: id1 < id2
    a, b = get_canonical_pair(id1, id2)
    assert a == id1
    assert b == id2
    assert a < b

    # Reverse order: id2 > id1 -> still outputs (id1, id2)
    a, b = get_canonical_pair(id2, id1)
    assert a == id1
    assert b == id2
    assert a < b


def test_canonical_pair_rejects_self_association():
    """Ensure get_canonical_pair prevents self-association."""
    same_id = uuid.uuid4()
    with pytest.raises(ValueError, match="Cannot pair a report with itself"):
        get_canonical_pair(same_id, same_id)


def test_distance_score_formula_and_boundaries():
    """
    Test linear distance score:
    score = 1.0 - (dist / max_distance)
    At 0m -> 1.0, at 25m -> 0.5, at 50m -> 0.0, beyond 50m -> 0.0, negative -> 1.0
    """
    service = AssociationService(max_distance_meters=50.0)

    # Boundary 0m
    assert service.calculate_distance_score(0.0) == 1.0
    # Halfway 25m
    assert service.calculate_distance_score(25.0) == 0.5
    # Max boundary 50m
    assert service.calculate_distance_score(50.0) == 0.0
    # Beyond max distance
    assert service.calculate_distance_score(75.0) == 0.0
    assert service.calculate_distance_score(500.0) == 0.0
    # Negative distance clamped to 0m -> 1.0
    assert service.calculate_distance_score(-10.0) == 1.0


def test_time_score_formula_and_boundaries():
    """
    Test linear time score:
    score = 1.0 - (delta / max_time)
    At 0s -> 1.0, at 43200s (12h) -> 0.5, at 86400s (24h) -> 0.0, beyond 86400s -> 0.0
    """
    service = AssociationService(max_time_delta_seconds=86400.0)

    # Zero time delta
    assert service.calculate_time_score(0.0) == 1.0
    # Halfway (12 hours)
    assert service.calculate_time_score(43200.0) == 0.5
    # Max boundary (24 hours)
    assert service.calculate_time_score(86400.0) == 0.0
    # Beyond boundary
    assert service.calculate_time_score(100000.0) == 0.0
    # Negative time delta uses absolute value
    assert service.calculate_time_score(-43200.0) == 0.5


def test_combined_association_score_weights():
    """
    association_score = 0.7 * distance_score + 0.3 * time_score
    Bounded strictly in [0.0, 1.0].
    """
    service = AssociationService(distance_weight=0.7, time_weight=0.3)

    # Perfect match (0m, 0s delta)
    perfect_score = service.calculate_association_score(1.0, 1.0)
    assert perfect_score == 1.0

    # Zero match (50m, 24h delta)
    zero_score = service.calculate_association_score(0.0, 0.0)
    assert zero_score == 0.0

    # 10m dist (dist_score = 0.8), 2h time (time_score = 1 - 7200/86400 = 0.9167)
    # expected = 0.7 * 0.8 + 0.3 * 0.9167 = 0.56 + 0.275 = 0.835
    score = service.calculate_association_score(0.8, 0.916667)
    assert 0.83 <= score <= 0.84

    # Boundary clamping with out-of-range component scores
    assert service.calculate_association_score(1.5, 2.0) == 1.0
    assert service.calculate_association_score(-0.5, -1.0) == 0.0


def test_invalid_service_configuration():
    """Validate that invalid parameters raise InvalidAssociationConfigError."""
    # Zero or negative max distance
    with pytest.raises(InvalidAssociationConfigError, match="max_distance_meters"):
        AssociationService(max_distance_meters=0.0)
    with pytest.raises(InvalidAssociationConfigError, match="max_distance_meters"):
        AssociationService(max_distance_meters=-10.0)

    # Zero or negative max time delta
    with pytest.raises(InvalidAssociationConfigError, match="max_time_delta_seconds"):
        AssociationService(max_time_delta_seconds=0.0)

    # Zero or negative candidates
    with pytest.raises(InvalidAssociationConfigError, match="max_candidates"):
        AssociationService(max_candidates=0)

    # Negative weights
    with pytest.raises(InvalidAssociationConfigError, match="Weights must be non-negative"):
        AssociationService(distance_weight=-0.1, time_weight=1.1)

    # Weights not summing to 1.0
    with pytest.raises(InvalidAssociationConfigError, match="Weights must sum to 1.0"):
        AssociationService(distance_weight=0.5, time_weight=0.4)

    # Threshold out of range
    with pytest.raises(InvalidAssociationConfigError, match="decision_threshold"):
        AssociationService(decision_threshold=1.5)
    with pytest.raises(InvalidAssociationConfigError, match="decision_threshold"):
        AssociationService(decision_threshold=-0.1)


def test_settings_validate_association_config():
    """Ensure Settings.validate_association_config enforces consistency."""
    s = Settings()
    # Default settings should be valid
    s.validate_association_config()

    with patch.dict("os.environ", {"ASSOCIATION_DISTANCE_WEIGHT": "0.8", "ASSOCIATION_TIME_WEIGHT": "0.1"}):
        s_invalid = Settings()
        with pytest.raises(ValueError, match="Association weights must sum to 1.0"):
            s_invalid.validate_association_config()


# ==============================================================================
# 2. API Endpoint Tests: POST /api/v1/reports/{report_id}/associate
# ==============================================================================

def test_associate_report_missing_source_report():
    """Return 404 when report_id does not exist in the database."""
    mock_db = MagicMock()
    mock_db.get.return_value = None

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        non_existent_id = uuid.uuid4()
        response = client.post(f"/api/v1/reports/{non_existent_id}/associate")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()


def test_associate_report_missing_location():
    """Return 400 when source report has no GPS coordinates."""
    mock_db = MagicMock()
    source_report = _make_dummy_report(lat=None, lon=None)
    source_report.location = None
    mock_db.get.return_value = source_report

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        response = client.post(f"/api/v1/reports/{source_report.id}/associate")
        assert response.status_code == 400
        assert "no gps location" in response.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()


def test_associate_report_invalid_uuid():
    """Return 422 when report_id is not a valid UUID."""
    response = client.post("/api/v1/reports/not-a-valid-uuid/associate")
    assert response.status_code == 422


def test_associate_report_no_candidates():
    """Return 200 with 0 candidates when no nearby reports exist."""
    mock_db = MagicMock()
    source_report = _make_dummy_report()
    mock_db.get.return_value = source_report
    mock_db.execute.return_value.all.return_value = []

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        response = client.post(f"/api/v1/reports/{source_report.id}/associate")
        assert response.status_code == 200
        data = response.json()
        assert data["source_report_id"] == str(source_report.id)
        assert data["evaluated_candidates_count"] == 0
        assert data["qualifying_candidates_count"] == 0
        assert data["candidates"] == []
    finally:
        app.dependency_overrides.clear()


def test_associate_report_qualifying_and_persisted():
    """
    Test scenario where candidate qualifies (score >= 0.75):
    - candidate within 10m and 1h delta
    - score ~ 0.8 * 0.7 + 0.958 * 0.3 = 0.56 + 0.287 = 0.847 >= 0.75
    - decision is 'same', qualifies is True, persistence_status is 'persisted'
    - association record is added to DB with canonical ordering
    """
    now = datetime.now(timezone.utc)
    id1 = uuid.UUID("33333333-3333-3333-3333-333333333333")
    id2 = uuid.UUID("44444444-4444-4444-4444-444444444444")

    source_report = _make_dummy_report(report_id=id2, observed_at=now)
    candidate_report = _make_dummy_report(report_id=id1, observed_at=now - timedelta(hours=1))

    mock_db = MagicMock()
    mock_db.get.return_value = source_report
    # Candidate returned with distance = 10.0 meters
    mock_db.execute.return_value.all.return_value = [(candidate_report, 10.0)]
    # No existing association in DB
    mock_db.execute.return_value.scalar_one_or_none.return_value = None

    added_objects = []

    def fake_add(obj):
        if isinstance(obj, Association):
            obj.id = uuid.uuid4()
            added_objects.append(obj)

    mock_db.add.side_effect = fake_add

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        response = client.post(f"/api/v1/reports/{source_report.id}/associate")
        assert response.status_code == 200
        data = response.json()

        assert data["source_report_id"] == str(source_report.id)
        assert data["evaluated_candidates_count"] == 1
        assert data["qualifying_candidates_count"] == 1
        assert len(data["candidates"]) == 1

        cand = data["candidates"][0]
        assert cand["candidate_report_id"] == str(candidate_report.id)
        assert cand["distance_meters"] == 10.0
        assert cand["time_delta_seconds"] == 3600.0
        assert cand["distance_score"] == 0.8  # 1 - 10/50
        assert cand["time_score"] == round(1.0 - 3600.0 / 86400.0, 4)
        assert cand["qualifies"] is True
        assert cand["decision"] == "same"
        assert cand["persistence_status"] == "persisted"
        assert cand["association_id"] is not None

        # Verify persisted association in DB:
        assert len(added_objects) == 1
        saved = added_objects[0]
        # Check canonical ordering: report_a_id < report_b_id
        assert saved.report_a_id == id1
        assert saved.report_b_id == id2
        assert saved.report_a_id < saved.report_b_id
        assert saved.gps_distance_m == 10.0
        assert saved.time_delta_seconds == 3600.0
        assert saved.decision == "same"
        assert saved.classifier_version == "v1-heuristic"

        # Verify transaction commit called
        mock_db.commit.assert_called_once()
    finally:
        app.dependency_overrides.clear()


def test_associate_report_below_threshold_not_persisted():
    """
    Test candidate below threshold (score < 0.75):
    - candidate at 40m and 18h delta
    - dist_score = 0.2, time_score = 0.25 -> association_score = 0.7*0.2 + 0.3*0.25 = 0.215
    - qualifies is False, decision is 'different', persistence_status is 'not_persisted'
    - NO association record is persisted to DB
    """
    now = datetime.now(timezone.utc)
    source_report = _make_dummy_report(observed_at=now)
    candidate_report = _make_dummy_report(observed_at=now - timedelta(hours=18))

    mock_db = MagicMock()
    mock_db.get.return_value = source_report
    mock_db.execute.return_value.all.return_value = [(candidate_report, 40.0)]

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        response = client.post(f"/api/v1/reports/{source_report.id}/associate")
        assert response.status_code == 200
        data = response.json()

        assert data["evaluated_candidates_count"] == 1
        assert data["qualifying_candidates_count"] == 0
        assert len(data["candidates"]) == 1

        cand = data["candidates"][0]
        assert cand["qualifies"] is False
        assert cand["decision"] == "different"
        assert cand["persistence_status"] == "not_persisted"
        assert cand["association_id"] is None

        # Verify nothing added to DB
        mock_db.add.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_associate_report_duplicate_prevention_already_exists():
    """
    When an association between report_a and report_b already exists:
    - does not create duplicate row or fail on unique constraint
    - marks persistence_status as 'already_exists'
    - returns existing association_id
    """
    now = datetime.now(timezone.utc)
    id1 = uuid.UUID("11111111-aaaa-bbbb-cccc-111111111111")
    id2 = uuid.UUID("22222222-aaaa-bbbb-cccc-222222222222")

    source_report = _make_dummy_report(report_id=id1, observed_at=now)
    candidate_report = _make_dummy_report(report_id=id2, observed_at=now)

    existing_assoc = Association(
        id=uuid.uuid4(),
        report_a_id=id1,
        report_b_id=id2,
        gps_distance_m=5.0,
        time_delta_seconds=0.0,
        decision="same",
        classifier_version="v1-heuristic",
    )

    mock_db = MagicMock()
    mock_db.get.return_value = source_report
    mock_db.execute.return_value.all.return_value = [(candidate_report, 5.0)]
    # Existing record found on query
    mock_db.execute.return_value.scalar_one_or_none.return_value = existing_assoc

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        response = client.post(f"/api/v1/reports/{source_report.id}/associate")
        assert response.status_code == 200
        data = response.json()

        cand = data["candidates"][0]
        assert cand["qualifies"] is True
        assert cand["persistence_status"] == "already_exists"
        assert cand["association_id"] == str(existing_assoc.id)

        # No new object added
        mock_db.add.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_associate_report_database_error_handling_and_rollback():
    """
    Ensure database error during association triggers transaction rollback,
    returns HTTP 500, and does not leak credentials or sensitive database details.
    """
    mock_db = MagicMock()
    source_report = _make_dummy_report()
    candidate_report = _make_dummy_report()

    mock_db.get.return_value = source_report
    mock_db.execute.return_value.all.return_value = [(candidate_report, 10.0)]
    mock_db.execute.return_value.scalar_one_or_none.return_value = None

    # Simulate database error on commit
    mock_db.commit.side_effect = SQLAlchemyError("FATAL: connection terminated to postgresql://user:secret@db:5432/db")

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        response = client.post(f"/api/v1/reports/{source_report.id}/associate")
        assert response.status_code == 500
        detail = response.json()["detail"]
        assert "database error" in detail.lower()
        # Verify secrets are NOT leaked in response
        assert "secret" not in detail
        assert "postgresql://" not in detail
        # Verify rollback occurred
        mock_db.rollback.assert_called()
    finally:
        app.dependency_overrides.clear()


def test_associate_report_invalid_service_configuration_returns_500():
    """Ensure invalid service configuration in endpoint dependency returns 500 cleanly."""
    mock_db = MagicMock()
    source_report = _make_dummy_report()
    mock_db.get.return_value = source_report

    invalid_service = AssociationService()
    # Artificially alter service weights to invalid state
    invalid_service.distance_weight = 0.9
    invalid_service.time_weight = 0.5  # sum = 1.4

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_association_service] = lambda: invalid_service

    # Patch calculate_association_score to raise InvalidAssociationConfigError
    with patch.object(
        invalid_service,
        "calculate_association_score",
        side_effect=InvalidAssociationConfigError("Configuration invalid"),
    ):
        try:
            # Candidate present to trigger calculate_association_score
            candidate = _make_dummy_report()
            mock_db.execute.return_value.all.return_value = [(candidate, 10.0)]

            response = client.post(f"/api/v1/reports/{source_report.id}/associate")
            assert response.status_code == 500
            assert "configuration error" in response.json()["detail"].lower()
        finally:
            app.dependency_overrides.clear()
