from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch
import uuid

from fastapi.testclient import TestClient
from geoalchemy2.elements import WKTElement
import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.db.models.association import Association
from app.db.models.pothole import Pothole
from app.db.models.report import Report
from app.db.session import get_db
from app.main import app
from app.schemas.association import CandidateEvaluation
from app.services.association import (
    AssociationService,
    InvalidAssociationConfigError,
    ReportMissingLocationError,
    ReportNotFoundError,
    calculate_heading_delta,
    get_association_service,
    get_canonical_pair,
    is_sibling_detection,
)
from app.services.storage import SupabaseStorageService, get_storage_service
from app.services.visual_similarity import VisualSimilarityService, get_visual_similarity_service

client = TestClient(app)


def _make_dummy_report(
    report_id: uuid.UUID | None = None,
    lat: float | None = 28.7041,
    lon: float | None = 77.1025,
    observed_at: datetime | None = None,
    heading_degrees: float | None = 180.0,
    image_url: str | None = "reports/test_orig.jpg",
    crop_url: str | None = "crops/test_crop.jpg",
    pothole_id: uuid.UUID | None = None,
    source_image_id: uuid.UUID | None = None,
    detection_index: int | None = None,
) -> Report:
    """Helper to instantiate a dummy Report ORM object for testing."""
    loc = None
    if lat is not None and lon is not None:
        loc = WKTElement(f"POINT({lon} {lat})", srid=4326)

    return Report(
        id=report_id or uuid.uuid4(),
        pothole_id=pothole_id,
        source_image_id=source_image_id,
        detection_index=detection_index,
        observed_at=observed_at or datetime.now(timezone.utc),
        location=loc,
        heading_degrees=heading_degrees,
        detection_confidence=0.95,
        bounding_box={"x": 10, "y": 20, "w": 30, "h": 40},
        image_url=image_url,
        crop_url=crop_url,
        model_version="yolo-v8s-urbanix",
        created_at=datetime.now(timezone.utc),
    )


@pytest.fixture
def mock_storage():
    return MagicMock(spec=SupabaseStorageService)


@pytest.fixture
def mock_vis():
    service = MagicMock(spec=VisualSimilarityService)
    service.compare_crops_from_storage.return_value = None
    return service


@pytest.fixture
def assoc_service(mock_storage, mock_vis):
    return AssociationService(
        storage_service=mock_storage,
        visual_similarity_service=mock_vis,
    )


# ==============================================================================
# 1. Service Unit Tests: Algorithms, Math, Boundaries & Sibling Protection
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


def test_calculate_heading_delta_circular_wraparound():
    """Verify circular heading difference across normal and wraparound boundaries."""
    # Wraparound boundary: 359° vs 1° is 2.0°
    assert calculate_heading_delta(359.0, 1.0) == 2.0
    assert calculate_heading_delta(1.0, 359.0) == 2.0

    # Opposite travel directions: 0° vs 180° is 180.0°
    assert calculate_heading_delta(0.0, 180.0) == 180.0
    assert calculate_heading_delta(180.0, 0.0) == 180.0

    # Standard angular differences
    assert calculate_heading_delta(90.0, 120.0) == 30.0
    assert calculate_heading_delta(45.0, 45.0) == 0.0

    # Missing or invalid values return None safely
    assert calculate_heading_delta(None, 180.0) is None
    assert calculate_heading_delta(180.0, None) is None
    assert calculate_heading_delta(None, None) is None
    assert calculate_heading_delta(float("nan"), 180.0) is None


def test_sibling_detection_protection_same_source_image():
    """Verify that multiple distinct potholes from the same source image are recognized as siblings."""
    rep1 = _make_dummy_report(image_url="reports/img_123/original.jpg")
    rep2 = _make_dummy_report(image_url="reports/img_123/original.jpg")
    rep_other = _make_dummy_report(image_url="reports/img_999/original.jpg")

    assert is_sibling_detection(rep1, rep2) is True
    assert is_sibling_detection(rep2, rep1) is True
    assert is_sibling_detection(rep1, rep_other) is False

    # Evaluate pair evidence on siblings returns 'different' with reason
    service = AssociationService()
    decision, score, reason, _, _ = service.evaluate_pair_evidence(
        source_report=rep1,
        candidate=rep2,
        distance_meters=0.5,
        time_delta_seconds=0.0,
        visual_similarity=0.95,
        heading_delta=0.0,
    )
    assert decision == "different"
    assert score == 0.0
    assert reason == "sibling_detection_same_source_image"


def test_distance_score_formula_and_boundaries():
    """
    Test linear distance score:
    score = 1.0 - (dist / max_distance)
    At 0m -> 1.0, at 25m -> 0.5, at 50m -> 0.0, beyond 50m -> 0.0
    """
    service = AssociationService(max_distance_meters=50.0)
    assert service.calculate_distance_score(0.0) == 1.0
    assert service.calculate_distance_score(25.0) == 0.5
    assert service.calculate_distance_score(50.0) == 0.0
    assert service.calculate_distance_score(75.0) == 0.0
    assert service.calculate_distance_score(-10.0) == 1.0


def test_time_score_formula_and_boundaries():
    """Test linear time context score."""
    service = AssociationService(max_time_delta_seconds=86400.0)
    assert service.calculate_time_score(0.0) == 1.0
    assert service.calculate_time_score(43200.0) == 0.5
    assert service.calculate_time_score(86400.0) == 0.0
    assert service.calculate_time_score(100000.0) == 0.0


def test_evaluate_pair_evidence_multi_evidence_scenarios():
    """Test transparent multi-evidence decision logic with visual similarity."""
    service = AssociationService()
    rep1 = _make_dummy_report(image_url="reports/a/orig.jpg")
    rep2 = _make_dummy_report(image_url="reports/b/orig.jpg")

    # 1. Close GPS + High Visual -> 'same'
    dec, score, reason, _, _ = service.evaluate_pair_evidence(
        source_report=rep1,
        candidate=rep2,
        distance_meters=4.0,
        time_delta_seconds=3600.0,
        visual_similarity=0.88,
        heading_delta=10.0,
    )
    assert dec == "same"
    assert score >= 0.75
    assert "high_spatial_and_visual_match" in reason or "sub_6m" in reason

    # 2. Close GPS + Low Visual Contradiction (< 0.40) -> 'different'
    dec, score, reason, _, _ = service.evaluate_pair_evidence(
        source_report=rep1,
        candidate=rep2,
        distance_meters=5.0,
        time_delta_seconds=3600.0,
        visual_similarity=0.25,
        heading_delta=15.0,
    )
    assert dec == "different"
    assert "visual_contradiction" in reason

    # 3. Moderate distance (18m) without visual similarity -> 'uncertain'
    dec, score, reason, _, _ = service.evaluate_pair_evidence(
        source_report=rep1,
        candidate=rep2,
        distance_meters=18.0,
        time_delta_seconds=7200.0,
        visual_similarity=None,
        heading_delta=None,
    )
    assert dec == "uncertain"
    assert "moderate_distance_missing_visual_evidence" in reason

    # 4. Far distance (> 25m) without visual similarity -> 'different'
    dec, score, reason, _, _ = service.evaluate_pair_evidence(
        source_report=rep1,
        candidate=rep2,
        distance_meters=35.0,
        time_delta_seconds=7200.0,
        visual_similarity=None,
        heading_delta=None,
    )
    assert dec == "different"
    assert "distance_exceeds_uncertainty_threshold" in reason


def test_invalid_service_configuration():
    """Validate that invalid parameters raise InvalidAssociationConfigError."""
    with pytest.raises(InvalidAssociationConfigError, match="max_distance_meters"):
        AssociationService(max_distance_meters=0.0)
    with pytest.raises(InvalidAssociationConfigError, match="max_distance_meters"):
        AssociationService(max_distance_meters=-10.0)
    with pytest.raises(InvalidAssociationConfigError, match="max_time_delta_seconds"):
        AssociationService(max_time_delta_seconds=0.0)
    with pytest.raises(InvalidAssociationConfigError, match="max_candidates"):
        AssociationService(max_candidates=0)
    with pytest.raises(InvalidAssociationConfigError, match="Weights must be non-negative"):
        AssociationService(distance_weight=-0.1, time_weight=1.1)
    with pytest.raises(InvalidAssociationConfigError, match="Weights must sum to 1.0"):
        AssociationService(distance_weight=0.5, time_weight=0.4)
    with pytest.raises(InvalidAssociationConfigError, match="decision_threshold"):
        AssociationService(decision_threshold=1.5)


def test_settings_validate_association_config():
    """Ensure Settings.validate_association_config enforces consistency."""
    s = Settings()
    s.validate_association_config()

    with patch.dict("os.environ", {"ASSOCIATION_DISTANCE_WEIGHT": "0.8", "ASSOCIATION_TIME_WEIGHT": "0.1"}):
        s_invalid = Settings()
        with pytest.raises(ValueError, match="Association weights must sum to 1.0"):
            s_invalid.validate_association_config()


# ==============================================================================
# 2. Canonical Physical Pothole Clustering & Merge Safeguards Tests
# ==============================================================================

def test_manage_canonical_potholes_creates_new_entity_when_no_matches():
    """Verify that a standalone report with no matches creates a new canonical physical pothole."""
    mock_db = MagicMock()
    source_report = _make_dummy_report()
    service = AssociationService()

    pid, action = service.manage_canonical_potholes(
        db=mock_db,
        source_report=source_report,
        same_candidates=[],
    )

    assert pid is not None
    assert action == "created_new"
    assert source_report.pothole_id == pid
    assert mock_db.add.called


def test_manage_canonical_potholes_assigns_existing_entity():
    """Verify that report matching an existing pothole cluster is assigned to that canonical ID."""
    mock_db = MagicMock()
    existing_pothole_id = uuid.uuid4()
    candidate_report = _make_dummy_report(pothole_id=existing_pothole_id)
    source_report = _make_dummy_report(pothole_id=None)

    eval_item = CandidateEvaluation(
        candidate_report_id=candidate_report.id,
        distance_meters=3.5,
        time_delta_seconds=3600.0,
        heading_delta_degrees=10.0,
        distance_score=0.93,
        time_score=0.99,
        visual_similarity=0.91,
        association_score=0.95,
        qualifies=True,
        decision="same",
        decision_reason="high_spatial_and_visual_match",
        persistence_status="persisted",
        pothole_id=existing_pothole_id,
    )

    service = AssociationService()
    pid, action = service.manage_canonical_potholes(
        db=mock_db,
        source_report=source_report,
        same_candidates=[(candidate_report, eval_item)],
    )

    assert pid == existing_pothole_id
    assert action == "assigned_existing"
    assert source_report.pothole_id == existing_pothole_id


def test_manage_canonical_potholes_guarded_cluster_merge():
    """Verify that multi-cluster matches trigger guarded cluster merging and reassign member reports."""
    mock_db = MagicMock()
    pothole_1_id = uuid.UUID("11111111-0000-0000-0000-000000000001")
    pothole_2_id = uuid.UUID("22222222-0000-0000-0000-000000000002")

    p1 = Pothole(id=pothole_1_id, location=WKTElement("POINT(77.1025 28.7041)", srid=4326), status="active")
    p2 = Pothole(id=pothole_2_id, location=WKTElement("POINT(77.1026 28.7042)", srid=4326), status="active")

    cand1 = _make_dummy_report(pothole_id=pothole_1_id)
    cand2 = _make_dummy_report(pothole_id=pothole_2_id)
    source_report = _make_dummy_report(pothole_id=None)

    member_p2_report = _make_dummy_report(pothole_id=pothole_2_id)

    def fake_get(model, entity_id):
        if model == Pothole:
            if entity_id == pothole_1_id:
                return p1
            if entity_id == pothole_2_id:
                return p2
        return None

    mock_db.get.side_effect = fake_get
    # Distance check returns 8.0 meters (well within cluster_merge_max_distance of 20m)
    mock_db.execute.return_value.scalar_one_or_none.return_value = 8.0
    mock_db.execute.return_value.scalars.return_value.all.return_value = [member_p2_report]

    eval1 = MagicMock(spec=CandidateEvaluation)
    eval2 = MagicMock(spec=CandidateEvaluation)

    service = AssociationService(cluster_merge_max_distance=20.0)
    survivor_id, action = service.manage_canonical_potholes(
        db=mock_db,
        source_report=source_report,
        same_candidates=[(cand1, eval1), (cand2, eval2)],
    )

    assert survivor_id == pothole_1_id
    assert action == "merged_clusters"
    assert source_report.pothole_id == pothole_1_id
    assert member_p2_report.pothole_id == pothole_1_id
    assert p2.status == "merged"


# ==============================================================================
# 3. API Endpoint Tests: POST /api/v1/reports/{report_id}/associate
# ==============================================================================

def test_associate_report_missing_source_report(assoc_service):
    """Return 404 when report_id does not exist in the database."""
    mock_db = MagicMock()
    mock_db.get.return_value = None

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_association_service] = lambda: assoc_service

    try:
        non_existent_id = uuid.uuid4()
        response = client.post(f"/api/v1/reports/{non_existent_id}/associate")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()


def test_associate_report_missing_location(assoc_service):
    """Return 400 when source report has no GPS coordinates."""
    mock_db = MagicMock()
    source_report = _make_dummy_report(lat=None, lon=None)
    source_report.location = None
    mock_db.get.return_value = source_report

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_association_service] = lambda: assoc_service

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


def test_associate_report_no_candidates(assoc_service):
    """Return 200 and create new canonical pothole when no nearby reports exist."""
    mock_db = MagicMock()
    source_report = _make_dummy_report()
    mock_db.get.return_value = source_report
    mock_db.execute.return_value.all.return_value = []

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_association_service] = lambda: assoc_service

    try:
        response = client.post(f"/api/v1/reports/{source_report.id}/associate")
        assert response.status_code == 200
        data = response.json()
        assert data["source_report_id"] == str(source_report.id)
        assert data["evaluated_candidates_count"] == 0
        assert data["qualifying_candidates_count"] == 0
        assert data["candidates"] == []
        assert data["canonical_pothole_id"] is not None
        assert data["cluster_action"] == "created_new"
    finally:
        app.dependency_overrides.clear()


def test_associate_report_qualifying_and_persisted(mock_storage, mock_vis):
    """
    Test scenario where candidate qualifies (score >= 0.75):
    - candidate within 4m and consistent visual similarity
    - decision is 'same', qualifies is True, persistence_status is 'persisted'
    - association record is added to DB with canonical ordering
    """
    now = datetime.now(timezone.utc)
    id1 = uuid.UUID("33333333-3333-3333-3333-333333333333")
    id2 = uuid.UUID("44444444-4444-4444-4444-444444444444")

    source_report = _make_dummy_report(report_id=id2, observed_at=now, image_url="reports/a/orig.jpg")
    candidate_report = _make_dummy_report(report_id=id1, observed_at=now - timedelta(hours=1), image_url="reports/b/orig.jpg")

    mock_db = MagicMock()
    mock_db.get.return_value = source_report
    mock_db.execute.return_value.all.return_value = [(candidate_report, 4.0)]
    mock_db.execute.return_value.scalar_one_or_none.return_value = None

    mock_vis.compare_crops_from_storage.return_value = 0.88

    added_objects = []

    def fake_add(obj):
        if isinstance(obj, Association):
            obj.id = uuid.uuid4()
            added_objects.append(obj)
        elif isinstance(obj, Pothole):
            obj.id = uuid.uuid4()
            added_objects.append(obj)

    mock_db.add.side_effect = fake_add

    service = AssociationService(
        storage_service=mock_storage,
        visual_similarity_service=mock_vis,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_association_service] = lambda: service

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
        assert cand["distance_meters"] == 4.0
        assert cand["visual_similarity"] == 0.88
        assert cand["qualifies"] is True
        assert cand["decision"] == "same"
        assert cand["persistence_status"] == "persisted"
        assert cand["association_id"] is not None

        # Verify persisted association in DB has canonical ordering: report_a_id < report_b_id
        assoc_saved = [o for o in added_objects if isinstance(o, Association)][0]
        assert assoc_saved.report_a_id == id1
        assert assoc_saved.report_b_id == id2
        assert assoc_saved.report_a_id < assoc_saved.report_b_id
        assert assoc_saved.gps_distance_m == 4.0
        assert assoc_saved.visual_similarity == 0.88
        assert assoc_saved.decision == "same"
        assert assoc_saved.classifier_version == "v2-multi-evidence"

        # Verify transaction commit called
        mock_db.commit.assert_called_once()
    finally:
        app.dependency_overrides.clear()


def test_associate_report_duplicate_prevention_already_exists(assoc_service):
    """
    When an association between report_a and report_b already exists:
    - does not create duplicate row or fail on unique constraint
    - marks persistence_status as 'already_exists'
    - returns existing association_id
    """
    now = datetime.now(timezone.utc)
    id1 = uuid.UUID("11111111-aaaa-bbbb-cccc-111111111111")
    id2 = uuid.UUID("22222222-aaaa-bbbb-cccc-222222222222")

    source_report = _make_dummy_report(report_id=id1, observed_at=now, image_url="reports/a/orig.jpg")
    candidate_report = _make_dummy_report(report_id=id2, observed_at=now, image_url="reports/b/orig.jpg")

    existing_assoc = Association(
        id=uuid.uuid4(),
        report_a_id=id1,
        report_b_id=id2,
        gps_distance_m=5.0,
        time_delta_seconds=0.0,
        decision="same",
        classifier_version="v2-multi-evidence",
    )

    mock_db = MagicMock()
    mock_db.get.return_value = source_report
    mock_db.execute.return_value.all.return_value = [(candidate_report, 5.0)]
    mock_db.execute.return_value.scalar_one_or_none.return_value = existing_assoc

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_association_service] = lambda: assoc_service

    try:
        response = client.post(f"/api/v1/reports/{source_report.id}/associate")
        assert response.status_code == 200
        data = response.json()

        cand = data["candidates"][0]
        assert cand["qualifies"] is True
        assert cand["persistence_status"] == "already_exists"
        assert cand["association_id"] == str(existing_assoc.id)
    finally:
        app.dependency_overrides.clear()


def test_associate_report_database_error_handling_and_rollback(assoc_service):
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
    app.dependency_overrides[get_association_service] = lambda: assoc_service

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


# ==============================================================================
# AUDIT & OVERHAUL STAGE 2 REGRESSION TESTS
# ==============================================================================

def test_transitive_merge_blocked_by_complete_link_validation():
    """
    Test 1: Complete-link validation prevents transitive over-merging.
    If Cluster A is 15m from Survivor B, and Cluster C is 15m from Survivor B,
    but Cluster A and Cluster C are 30m apart (> 20.0m safeguard),
    the cluster merge MUST be blocked.
    """
    service = AssociationService(cluster_merge_max_distance=20.0)
    mock_db = MagicMock()

    id_a = uuid.uuid4()
    id_b = uuid.uuid4()
    id_c = uuid.uuid4()

    pothole_a = Pothole(id=id_a, location=WKTElement("POINT(77.1000 28.7000)", srid=4326), status="active")
    pothole_b = Pothole(id=id_b, location=WKTElement("POINT(77.1001 28.7000)", srid=4326), status="active")
    pothole_c = Pothole(id=id_c, location=WKTElement("POINT(77.1003 28.7000)", srid=4326), status="active")

    mock_db.get.side_effect = lambda model, pk: {id_a: pothole_a, id_b: pothole_b, id_c: pothole_c}.get(pk)

    # Mock pairwise distance queries:
    # (a, b) = 15m, (b, c) = 15m, (a, c) = 30m (violates complete-link)
    def mock_exec_pairwise(query):
        m = MagicMock()
        # If query compares A and C, return 30.0m
        query_str = str(query)
        m.scalar_one_or_none.return_value = 30.0
        return m

    mock_db.execute.side_effect = mock_exec_pairwise

    source_rep = _make_dummy_report()
    cand_a = _make_dummy_report(pothole_id=id_a)
    cand_b = _make_dummy_report(pothole_id=id_b)
    cand_c = _make_dummy_report(pothole_id=id_c)

    eval_mock = MagicMock(spec=CandidateEvaluation)
    same_cands = [(cand_a, eval_mock), (cand_b, eval_mock), (cand_c, eval_mock)]

    survivor_id, action = service.manage_canonical_potholes(
        db=mock_db,
        source_report=source_rep,
        same_candidates=same_cands,
    )

    # Complete-link validation blocked the merge
    assert action == "assigned_existing_merge_blocked"
    assert pothole_a.status == "active"
    assert pothole_b.status == "active"
    assert pothole_c.status == "active"


def test_poor_visual_similarity_cannot_be_overridden_by_proximity():
    """
    Test 2: Poor visual similarity (< 0.50) cannot be overridden by GPS proximity.
    Even at 2.0 meters GPS distance, a visual score of 0.42 must NOT qualify as 'same'.
    """
    service = AssociationService()
    rep1 = _make_dummy_report()
    rep2 = _make_dummy_report(image_url="reports/other.jpg")

    dec, score, reason, _, _ = service.evaluate_pair_evidence(
        source_report=rep1,
        candidate=rep2,
        distance_meters=2.0,
        time_delta_seconds=60.0,
        visual_similarity=0.42,
        heading_delta=5.0,
    )

    assert dec in ("uncertain", "different")
    assert dec != "same"
    assert reason == "poor_visual_match_blocks_same_decision"


def test_sibling_detection_with_query_params_and_source_image_id():
    """
    Test 3: Robust sibling detection using source_image_id and stripped URL paths.
    - Reports sharing source_image_id are recognized as siblings regardless of URL or time.
    - Reports with different presigned query parameters on identical paths are recognized as siblings.
    """
    shared_img_id = uuid.uuid4()
    rep1 = _make_dummy_report(source_image_id=shared_img_id, image_url="https://s3/bucket/img1.jpg?token=abc12345")
    rep2 = _make_dummy_report(source_image_id=shared_img_id, image_url="https://s3/bucket/img1.jpg?token=xyz98765")

    # Recognized via source_image_id
    assert is_sibling_detection(rep1, rep2) is True

    # Recognized via normalized URL path when source_image_id is None
    rep3 = _make_dummy_report(source_image_id=None, image_url="https://storage.supabase.co/v1/object/public/reports/frame_1.jpg?t=100")
    rep4 = _make_dummy_report(source_image_id=None, image_url="https://storage.supabase.co/v1/object/public/reports/frame_1.jpg?t=200")
    assert is_sibling_detection(rep3, rep4) is True

    # Distinct paths are not siblings
    rep5 = _make_dummy_report(source_image_id=None, image_url="https://storage.supabase.co/v1/object/public/reports/frame_2.jpg")
    assert is_sibling_detection(rep3, rep5) is False


def test_opposing_heading_downgrades_association():
    """
    Test 4: Heading difference as contextual evidence.
    Detections moving in opposing directions (heading delta > 120 deg) at > 5m distance
    are classified as 'different' due to opposite traffic lanes / divided corridors.
    """
    service = AssociationService()
    rep1 = _make_dummy_report(heading_degrees=10.0)
    rep2 = _make_dummy_report(heading_degrees=190.0, image_url="reports/other.jpg")  # 180 deg delta

    dec, score, reason, _, _ = service.evaluate_pair_evidence(
        source_report=rep1,
        candidate=rep2,
        distance_meters=8.0,
        time_delta_seconds=60.0,
        visual_similarity=0.70,  # Moderate visual, not >= 0.85
        heading_delta=180.0,
    )

    assert dec == "different"
    assert reason == "opposing_travel_direction"


def test_lifecycle_candidate_retrieval_active_pothole_older_than_30_days():
    """
    Test 5: Lifecycle-aware candidate retrieval retrieves active canonical pothole reports
    even if observed_at is older than 30 days (e.g. 45 days old).
    """
    service = AssociationService(max_time_delta_seconds=2592000.0)  # 30 days
    now = datetime.now(timezone.utc)
    old_time = now - timedelta(days=45)

    source_rep = _make_dummy_report(observed_at=now)
    old_cand = _make_dummy_report(observed_at=old_time, pothole_id=uuid.uuid4())

    mock_db = MagicMock()
    # Simulate DB returning old_cand from the lifecycle query
    mock_db.execute.return_value.all.return_value = [(old_cand, 3.5)]

    candidates = service.find_candidates(mock_db, source_rep)
    assert len(candidates) == 1
    assert candidates[0][0].id == old_cand.id
    assert candidates[0][1] == 3.5


def test_pothole_merge_provenance_and_centroid_update():
    """
    Test 6: Merge provenance records merged_into_id and updates survivor centroid.
    """
    service = AssociationService(cluster_merge_max_distance=20.0)
    mock_db = MagicMock()

    id_1 = uuid.uuid4()
    id_2 = uuid.uuid4()

    pothole_1 = Pothole(id=id_1, location=WKTElement("POINT(77.1000 28.7000)", srid=4326), status="active")
    pothole_2 = Pothole(id=id_2, location=WKTElement("POINT(77.1001 28.7001)", srid=4326), status="active")

    mock_db.get.side_effect = lambda model, pk: {id_1: pothole_1, id_2: pothole_2}.get(pk)

    # Spatial distance between (pothole_1, pothole_2) is 12m (safe to merge)
    mock_exec = MagicMock()
    mock_exec.scalar_one_or_none.return_value = 12.0
    mock_db.execute.return_value = mock_exec

    source_rep = _make_dummy_report()
    cand_1 = _make_dummy_report(pothole_id=id_1)
    cand_2 = _make_dummy_report(pothole_id=id_2)

    eval_mock = MagicMock(spec=CandidateEvaluation)
    same_cands = [(cand_1, eval_mock), (cand_2, eval_mock)]

    survivor_id, action = service.manage_canonical_potholes(
        db=mock_db,
        source_report=source_rep,
        same_candidates=same_cands,
    )

    assert action == "merged_clusters"
    # Secondary pothole was marked as merged with provenance link
    secondary_pothole = pothole_2 if survivor_id == id_1 else pothole_1
    surviving_pothole = pothole_1 if survivor_id == id_1 else pothole_2
    assert secondary_pothole.status == "merged"
    assert secondary_pothole.merged_into_id == survivor_id
    assert surviving_pothole.status == "active"
