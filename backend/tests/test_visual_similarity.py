from datetime import datetime, timezone
import io
from unittest.mock import MagicMock, patch
import uuid

from fastapi.testclient import TestClient
from geoalchemy2.elements import WKTElement
from PIL import Image
import pytest
import requests
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models.association import Association
from app.db.models.report import Report
from app.db.session import get_db
from app.main import app
from app.services.association import (
    AssociationService,
    get_association_service,
)
from app.services.storage import (
    StorageConfigurationError,
    StorageDownloadError,
    SupabaseStorageService,
    get_storage_service,
)
from app.services.visual_similarity import (
    VisualSimilarityService,
    get_visual_similarity_service,
)

client = TestClient(app)


def _create_test_image(
    fill_color: tuple[int, int, int] = (255, 0, 0),
    pattern: str = "solid",
    size: tuple[int, int] = (64, 64),
    format: str = "JPEG",
) -> bytes:
    """Creates in-memory image bytes for testing."""
    img = Image.new("RGB", size, fill_color)
    if pattern == "checker":
        for x in range(size[0]):
            for y in range(size[1]):
                if (x // 8 + y // 8) % 2 == 0:
                    img.putpixel((x, y), (0, 255, 255))
    elif pattern == "gradient":
        for x in range(size[0]):
            for y in range(size[1]):
                img.putpixel((x, y), (int(x * 255 / size[0]), int(y * 255 / size[1]), 128))
    buf = io.BytesIO()
    img.save(buf, format=format)
    return buf.getvalue()


def _make_dummy_report(
    report_id: uuid.UUID | None = None,
    lat: float | None = 28.7041,
    lon: float | None = 77.1025,
    observed_at: datetime | None = None,
    crop_url: str | None = "crops/test.jpg",
    image_url: str | None = None,
) -> Report:
    """Helper to instantiate a dummy Report ORM object for testing.

    Each call generates a unique image_url by default so that two distinct
    reports are not treated as sibling-detections from the same parent image.
    Pass an explicit image_url to override this behaviour (e.g. to test the
    sibling-detection guard itself).
    """
    loc = None
    if lat is not None and lon is not None:
        loc = WKTElement(f"POINT({lon} {lat})", srid=4326)

    rid = report_id or uuid.uuid4()
    # Unique per-report image URL prevents false sibling-detection positives
    resolved_image_url = image_url if image_url is not None else f"reports/{rid}.jpg"

    return Report(
        id=rid,
        pothole_id=None,
        observed_at=observed_at or datetime.now(timezone.utc),
        location=loc,
        heading_degrees=180.0,
        detection_confidence=0.95,
        bounding_box={"x": 10, "y": 20, "w": 30, "h": 40},
        image_url=resolved_image_url,
        crop_url=crop_url,
        model_version="yolo-v11x",
        created_at=datetime.now(timezone.utc),
    )


# ==============================================================================
# 1. VisualSimilarityService Unit Tests
# ==============================================================================

def test_phash_empty_and_invalid_bytes():
    service = VisualSimilarityService()
    assert service.compute_phash(None) is None
    assert service.compute_phash(b"") is None
    assert service.compute_phash(b"not-an-image-payload") is None
    assert service.compute_phash(b"\x00\x01\x02\x03\x04") is None


def test_phash_identical_images():
    service = VisualSimilarityService()
    img_bytes = _create_test_image(fill_color=(128, 64, 32), pattern="gradient")

    hash1 = service.compute_phash(img_bytes)
    hash2 = service.compute_phash(img_bytes)

    assert hash1 is not None
    assert hash2 is not None
    assert hash1 == hash2

    similarity = service.compare_images(img_bytes, img_bytes)
    assert similarity == 1.0


def test_phash_different_images():
    service = VisualSimilarityService()
    img1 = _create_test_image(fill_color=(0, 0, 0), pattern="solid")
    img2 = _create_test_image(fill_color=(255, 255, 255), pattern="checker")

    hash1 = service.compute_phash(img1)
    hash2 = service.compute_phash(img2)

    assert hash1 is not None
    assert hash2 is not None
    assert hash1 != hash2

    similarity = service.compare_images(img1, img2)
    assert similarity is not None
    assert 0.0 <= similarity < 0.95


def test_hamming_distance_and_score_mapping():
    service = VisualSimilarityService()

    # Exact same hashes -> distance 0, score 1.0
    h1 = 0b10101010
    assert service.calculate_hamming_distance(h1, h1) == 0
    assert service.calculate_similarity_from_hashes(h1, h1) == 1.0

    # 32 differing bits out of 64 -> distance 32, score 0.5
    h2 = 0x0000000000000000
    h3 = 0x00000000FFFFFFFF
    assert service.calculate_hamming_distance(h2, h3) == 32
    assert service.calculate_similarity_from_hashes(h2, h3) == 0.5

    # Completely inverted 64 bits -> distance 64, score 0.0
    h4 = 0xFFFFFFFFFFFFFFFF
    assert service.calculate_hamming_distance(h2, h4) == 64
    assert service.calculate_similarity_from_hashes(h2, h4) == 0.0


def test_compare_images_with_none_or_corrupt_payloads():
    service = VisualSimilarityService()
    valid_bytes = _create_test_image()

    assert service.compare_images(None, valid_bytes) is None
    assert service.compare_images(valid_bytes, None) is None
    assert service.compare_images(None, None) is None
    assert service.compare_images(b"garbage", valid_bytes) is None
    assert service.compare_images(valid_bytes, b"garbage") is None


def test_compare_crops_from_storage_disabled():
    service = VisualSimilarityService(enabled=False)
    mock_storage = MagicMock()

    result = service.compare_crops_from_storage(
        storage_service=mock_storage,
        crop_url1="crops/a.jpg",
        crop_url2="crops/b.jpg",
    )
    assert result is None
    mock_storage.download_file.assert_not_called()


def test_compare_crops_from_storage_missing_crop_urls():
    service = VisualSimilarityService(enabled=True)
    mock_storage = MagicMock()

    assert service.compare_crops_from_storage(mock_storage, None, "crops/b.jpg") is None
    assert service.compare_crops_from_storage(mock_storage, "crops/a.jpg", None) is None
    assert service.compare_crops_from_storage(mock_storage, "", "crops/b.jpg") is None
    assert service.compare_crops_from_storage(mock_storage, None, None) is None
    mock_storage.download_file.assert_not_called()


def test_compare_crops_from_storage_handles_download_errors():
    service = VisualSimilarityService(enabled=True)
    mock_storage = MagicMock()
    mock_storage.download_file.side_effect = StorageDownloadError("Network error")

    result = service.compare_crops_from_storage(
        storage_service=mock_storage,
        crop_url1="crops/a.jpg",
        crop_url2="crops/b.jpg",
    )
    # Must fail gracefully returning None rather than raising
    assert result is None


def test_compare_crops_from_storage_success():
    service = VisualSimilarityService(enabled=True)
    img_bytes = _create_test_image(fill_color=(100, 150, 200), pattern="gradient")

    mock_storage = MagicMock()
    mock_storage.download_file.return_value = img_bytes

    result = service.compare_crops_from_storage(
        storage_service=mock_storage,
        crop_url1="crops/a.jpg",
        crop_url2="crops/b.jpg",
    )
    assert result == 1.0
    assert mock_storage.download_file.call_count == 2


# ==============================================================================
# 2. SupabaseStorageService.download_file Unit Tests
# ==============================================================================

def test_storage_download_file_empty_path():
    storage = SupabaseStorageService(
        supabase_url="https://xyz.supabase.co",
        supabase_secret_key="secret",
        bucket="potholes",
    )
    with pytest.raises(StorageDownloadError, match="Object path cannot be empty"):
        storage.download_file("")


def test_storage_download_file_missing_credentials():
    storage = SupabaseStorageService(
        supabase_url="",
        supabase_secret_key="",
        bucket="",
    )
    with pytest.raises(StorageConfigurationError):
        storage.download_file("crops/sample.jpg")


def test_storage_download_file_success():
    storage = SupabaseStorageService(
        supabase_url="https://xyz.supabase.co",
        supabase_secret_key="secret",
        bucket="potholes",
    )
    expected_bytes = b"jpeg-image-bytes"

    mock_response = MagicMock()
    mock_response.ok = True
    mock_response.content = expected_bytes

    with patch("requests.get", return_value=mock_response) as mock_get:
        data = storage.download_file("crops/pothole_crop.jpg")
        assert data == expected_bytes
        mock_get.assert_called_once()
        args, kwargs = mock_get.call_args
        assert "storage/v1/object/potholes/crops/pothole_crop.jpg" in args[0]
        assert kwargs["headers"]["Authorization"] == "Bearer secret"


def test_storage_download_file_fallback_to_authenticated_url():
    storage = SupabaseStorageService(
        supabase_url="https://xyz.supabase.co",
        supabase_secret_key="secret",
        bucket="potholes",
    )
    expected_bytes = b"authenticated-image-bytes"

    resp1 = MagicMock()
    resp1.ok = False
    resp1.status_code = 404

    resp2 = MagicMock()
    resp2.ok = True
    resp2.content = expected_bytes

    with patch("requests.get", side_effect=[resp1, resp2]) as mock_get:
        data = storage.download_file("crops/pothole_crop.jpg")
        assert data == expected_bytes
        assert mock_get.call_count == 2


def test_storage_download_file_timeout():
    storage = SupabaseStorageService(
        supabase_url="https://xyz.supabase.co",
        supabase_secret_key="secret",
        bucket="potholes",
    )
    with patch("requests.get", side_effect=requests.Timeout("timed out")):
        with pytest.raises(StorageDownloadError, match="download timed out"):
            storage.download_file("crops/sample.jpg")


def test_storage_download_file_http_failure():
    storage = SupabaseStorageService(
        supabase_url="https://xyz.supabase.co",
        supabase_secret_key="secret",
        bucket="potholes",
    )
    resp = MagicMock()
    resp.ok = False
    resp.status_code = 500

    with patch("requests.get", return_value=resp):
        with pytest.raises(StorageDownloadError, match="Failed to download object"):
            storage.download_file("crops/sample.jpg")


# ==============================================================================
# 3. Association Endpoint Integration Tests with Visual Similarity
# ==============================================================================

def test_associate_endpoint_computes_and_persists_visual_similarity():
    """
    Test that when crops are available, visual similarity is computed,
    returned in the response, and persisted to the associations table.
    """
    source_id = uuid.uuid4()
    candidate_id = uuid.uuid4()
    now = datetime.now(timezone.utc)

    source_report = _make_dummy_report(
        report_id=source_id,
        lat=28.7041,
        lon=77.1025,
        observed_at=now,
        crop_url="crops/source.jpg",
    )
    candidate_report = _make_dummy_report(
        report_id=candidate_id,
        lat=28.7041,
        lon=77.1025,
        observed_at=now,
        crop_url="crops/candidate.jpg",
    )

    sample_img = _create_test_image(fill_color=(100, 100, 100), pattern="solid")

    mock_db = MagicMock(spec=Session)
    mock_db.get.return_value = source_report

    mock_assoc_service = MagicMock(spec=AssociationService)
    # Candidate within 5 meters
    mock_assoc_service.find_candidates.return_value = [(candidate_report, 5.0)]
    mock_assoc_service.calculate_distance_score.return_value = 0.90
    mock_assoc_service.calculate_time_score.return_value = 1.0
    mock_assoc_service.calculate_association_score.return_value = 0.93
    mock_assoc_service.decision_threshold = 0.75
    mock_assoc_service.classifier_version = "v1-heuristic"

    # Real visual similarity service with mocked storage
    mock_storage = MagicMock(spec=SupabaseStorageService)
    mock_storage.download_file.return_value = sample_img
    vis_service = VisualSimilarityService(enabled=True)

    mock_assoc_service.visual_similarity_service = vis_service
    mock_assoc_service.storage_service = mock_storage

    # Real persist_association method execution
    mock_assoc_service.persist_association = lambda *args, **kwargs: AssociationService.persist_association(
        mock_assoc_service, *args, **kwargs
    )
    # Real evaluate_and_associate method execution
    mock_assoc_service.evaluate_and_associate = lambda *args, **kwargs: AssociationService.evaluate_and_associate(
        mock_assoc_service, *args, **kwargs
    )
    mock_assoc_service.manage_canonical_potholes = lambda *args, **kwargs: AssociationService.manage_canonical_potholes(
        mock_assoc_service, *args, **kwargs
    )

    mock_db.execute.return_value.scalar_one_or_none.return_value = None

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_association_service] = lambda: mock_assoc_service

    try:
        response = client.post(f"/api/v1/reports/{source_id}/associate")
        assert response.status_code == 200
        data = response.json()

        assert data["qualifying_candidates_count"] == 1
        assert len(data["candidates"]) == 1
        eval_item = data["candidates"][0]

        # Check visual similarity score populated in response
        assert eval_item["visual_similarity"] is not None
        assert eval_item["visual_similarity"] == 1.0  # Identical mock images
        assert eval_item["qualifies"] is True
        assert eval_item["decision"] == "same"
        assert eval_item["persistence_status"] == "persisted"

        # Verify Association model added to DB session with visual_similarity
        assert mock_db.add.called
        # The two-pass flow adds Pothole (pass 2) then Association (pass 3);
        # find the Association in the call list.
        add_calls = [c[0][0] for c in mock_db.add.call_args_list]
        assert any(isinstance(o, Association) for o in add_calls), (
            f"Expected an Association among db.add calls, got: {[type(o).__name__ for o in add_calls]}"
        )
        persisted_assoc = next(o for o in add_calls if isinstance(o, Association))
        assert persisted_assoc.visual_similarity == 1.0
        assert mock_db.commit.called
    finally:
        app.dependency_overrides.clear()


def test_associate_endpoint_graceful_when_crop_missing_or_storage_fails():
    """
    Test that when crops are missing or storage download fails,
    association still succeeds and qualifies based on GPS/time.
    """
    source_id = uuid.uuid4()
    candidate_id = uuid.uuid4()
    now = datetime.now(timezone.utc)

    source_report = _make_dummy_report(
        report_id=source_id,
        lat=28.7041,
        lon=77.1025,
        observed_at=now,
        crop_url="crops/source.jpg",
    )
    candidate_report = _make_dummy_report(
        report_id=candidate_id,
        lat=28.7041,
        lon=77.1025,
        observed_at=now,
        crop_url="crops/candidate.jpg",
    )

    mock_db = MagicMock(spec=Session)
    mock_db.get.return_value = source_report

    mock_assoc_service = MagicMock(spec=AssociationService)
    mock_assoc_service.find_candidates.return_value = [(candidate_report, 5.0)]
    mock_assoc_service.calculate_distance_score.return_value = 0.90
    mock_assoc_service.calculate_time_score.return_value = 1.0
    mock_assoc_service.calculate_association_score.return_value = 0.93
    mock_assoc_service.decision_threshold = 0.75
    mock_assoc_service.classifier_version = "v1-heuristic"

    # Storage fails
    mock_storage = MagicMock(spec=SupabaseStorageService)
    mock_storage.download_file.side_effect = StorageDownloadError("Download failed")
    vis_service = VisualSimilarityService(enabled=True)

    mock_assoc_service.visual_similarity_service = vis_service
    mock_assoc_service.storage_service = mock_storage
    mock_assoc_service.persist_association = lambda *args, **kwargs: AssociationService.persist_association(
        mock_assoc_service, *args, **kwargs
    )
    mock_assoc_service.evaluate_and_associate = lambda *args, **kwargs: AssociationService.evaluate_and_associate(
        mock_assoc_service, *args, **kwargs
    )
    mock_assoc_service.manage_canonical_potholes = lambda *args, **kwargs: AssociationService.manage_canonical_potholes(
        mock_assoc_service, *args, **kwargs
    )

    mock_db.execute.return_value.scalar_one_or_none.return_value = None

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_association_service] = lambda: mock_assoc_service

    try:
        response = client.post(f"/api/v1/reports/{source_id}/associate")
        assert response.status_code == 200
        data = response.json()

        assert data["qualifying_candidates_count"] == 1
        eval_item = data["candidates"][0]

        # Visual similarity is None due to download failure
        assert eval_item["visual_similarity"] is None
        # But spatial-temporal association still succeeded and qualified
        assert eval_item["qualifies"] is True
        assert eval_item["decision"] == "same"
        assert eval_item["persistence_status"] == "persisted"

        # Persisted association has visual_similarity = None
        # The two-pass flow adds Pothole (pass 2) then Association (pass 3);
        # find the Association in the call list.
        add_calls = [c[0][0] for c in mock_db.add.call_args_list]
        assert any(isinstance(o, Association) for o in add_calls), (
            f"Expected an Association among db.add calls, got: {[type(o).__name__ for o in add_calls]}"
        )
        persisted_assoc = next(o for o in add_calls if isinstance(o, Association))
        assert persisted_assoc.visual_similarity is None
    finally:
        app.dependency_overrides.clear()


def test_associate_endpoint_repeated_calls_idempotent():
    """
    Test that calling association repeatedly on existing records prevents duplicates
    and returns 'already_exists'.
    """
    source_id = uuid.uuid4()
    candidate_id = uuid.uuid4()
    now = datetime.now(timezone.utc)

    source_report = _make_dummy_report(
        report_id=source_id,
        lat=28.7041,
        lon=77.1025,
        observed_at=now,
        crop_url="crops/source.jpg",
    )
    candidate_report = _make_dummy_report(
        report_id=candidate_id,
        lat=28.7041,
        lon=77.1025,
        observed_at=now,
        crop_url="crops/candidate.jpg",
    )

    mock_db = MagicMock(spec=Session)
    mock_db.get.return_value = source_report

    mock_assoc_service = MagicMock(spec=AssociationService)
    mock_assoc_service.find_candidates.return_value = [(candidate_report, 5.0)]
    mock_assoc_service.calculate_distance_score.return_value = 0.90
    mock_assoc_service.calculate_time_score.return_value = 1.0
    mock_assoc_service.calculate_association_score.return_value = 0.93
    mock_assoc_service.decision_threshold = 0.75
    mock_assoc_service.classifier_version = "v1-heuristic"

    # Existing association already in DB
    existing_assoc = Association(
        id=uuid.uuid4(),
        report_a_id=min(source_id, candidate_id),
        report_b_id=max(source_id, candidate_id),
        gps_distance_m=5.0,
        time_delta_seconds=0.0,
        visual_similarity=0.95,
        decision="same",
        classifier_version="v1-heuristic",
    )
    mock_db.execute.return_value.scalar_one_or_none.return_value = existing_assoc

    vis_service = VisualSimilarityService(enabled=True)
    mock_storage = MagicMock(spec=SupabaseStorageService)
    mock_storage.download_file.return_value = _create_test_image()

    mock_assoc_service.visual_similarity_service = vis_service
    mock_assoc_service.storage_service = mock_storage
    mock_assoc_service.persist_association = lambda *args, **kwargs: AssociationService.persist_association(
        mock_assoc_service, *args, **kwargs
    )
    mock_assoc_service.evaluate_and_associate = lambda *args, **kwargs: AssociationService.evaluate_and_associate(
        mock_assoc_service, *args, **kwargs
    )
    mock_assoc_service.manage_canonical_potholes = lambda *args, **kwargs: AssociationService.manage_canonical_potholes(
        mock_assoc_service, *args, **kwargs
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_association_service] = lambda: mock_assoc_service

    try:
        response = client.post(f"/api/v1/reports/{source_id}/associate")
        assert response.status_code == 200
        data = response.json()

        eval_item = data["candidates"][0]
        assert eval_item["persistence_status"] == "already_exists"
        assert eval_item["association_id"] == str(existing_assoc.id)
        # Should not add another association to DB
        assert not mock_db.add.called
    finally:
        app.dependency_overrides.clear()


def test_associate_endpoint_updates_missing_visual_similarity_on_repeat():
    """
    Test that when an association already exists with visual_similarity = None,
    a repeat call where crop images are now present updates existing.visual_similarity.
    """
    source_id = uuid.uuid4()
    candidate_id = uuid.uuid4()
    now = datetime.now(timezone.utc)

    source_report = _make_dummy_report(
        report_id=source_id,
        lat=28.7041,
        lon=77.1025,
        observed_at=now,
        crop_url="crops/source.jpg",
    )
    candidate_report = _make_dummy_report(
        report_id=candidate_id,
        lat=28.7041,
        lon=77.1025,
        observed_at=now,
        crop_url="crops/candidate.jpg",
    )

    mock_db = MagicMock(spec=Session)
    mock_db.get.return_value = source_report

    mock_assoc_service = MagicMock(spec=AssociationService)
    mock_assoc_service.find_candidates.return_value = [(candidate_report, 5.0)]
    mock_assoc_service.calculate_distance_score.return_value = 0.90
    mock_assoc_service.calculate_time_score.return_value = 1.0
    mock_assoc_service.calculate_association_score.return_value = 0.93
    mock_assoc_service.decision_threshold = 0.75
    mock_assoc_service.classifier_version = "v1-heuristic"

    # Existing association in DB has visual_similarity = None
    existing_assoc = Association(
        id=uuid.uuid4(),
        report_a_id=min(source_id, candidate_id),
        report_b_id=max(source_id, candidate_id),
        gps_distance_m=5.0,
        time_delta_seconds=0.0,
        visual_similarity=None,
        decision="same",
        classifier_version="v1-heuristic",
    )
    mock_db.execute.return_value.scalar_one_or_none.return_value = existing_assoc

    vis_service = VisualSimilarityService(enabled=True)
    mock_storage = MagicMock(spec=SupabaseStorageService)
    mock_storage.download_file.return_value = _create_test_image()

    mock_assoc_service.visual_similarity_service = vis_service
    mock_assoc_service.storage_service = mock_storage
    mock_assoc_service.persist_association = lambda *args, **kwargs: AssociationService.persist_association(
        mock_assoc_service, *args, **kwargs
    )
    mock_assoc_service.evaluate_and_associate = lambda *args, **kwargs: AssociationService.evaluate_and_associate(
        mock_assoc_service, *args, **kwargs
    )
    mock_assoc_service.manage_canonical_potholes = lambda *args, **kwargs: AssociationService.manage_canonical_potholes(
        mock_assoc_service, *args, **kwargs
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_association_service] = lambda: mock_assoc_service

    try:
        response = client.post(f"/api/v1/reports/{source_id}/associate")
        assert response.status_code == 200
        data = response.json()

        eval_item = data["candidates"][0]
        assert eval_item["persistence_status"] == "already_exists"
        assert eval_item["visual_similarity"] == 1.0
        # Existing association was updated with newly computed visual similarity
        assert existing_assoc.visual_similarity == 1.0
        assert mock_db.flush.called
        assert not mock_db.add.called
    finally:
        app.dependency_overrides.clear()

