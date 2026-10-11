from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings, settings
from app.db.models.report import Report
from app.db.session import get_db
from app.main import app
from app.services.storage import (
    InvalidImageError,
    StorageConfigurationError,
    StorageUploadError,
    SupabaseStorageService,
    get_storage_service,
    validate_image_file,
)

client = TestClient(app)

# Valid test fixtures for images
VALID_JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xdb"
VALID_PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00"
VALID_WEBP_BYTES = b"RIFF\x18\x00\x00\x00WEBPVP8 \x0c\x00\x00\x00/\x00\x00\x00\x00\x07\x85\x85\x88%"
INVALID_TEXT_BYTES = b"This is just plain text, not an image!"


def _make_dummy_report(report_id: uuid.UUID | None = None) -> Report:
    """Helper to instantiate a dummy Report ORM object."""
    return Report(
        id=report_id or uuid.uuid4(),
        pothole_id=None,
        observed_at=datetime.now(timezone.utc),
        location=None,
        heading_degrees=180.0,
        detection_confidence=0.92,
        bounding_box={"x": 10, "y": 20, "w": 30, "h": 40},
        image_url=None,
        crop_url=None,
        model_version="yolo-v11x",
        created_at=datetime.now(timezone.utc),
    )


# ==============================================================================
# 1. Image Validation Unit Tests
# ==============================================================================

def test_validate_image_file_valid_signatures():
    """Verify JPEG, PNG, and WebP detection from magic bytes."""
    mime, ext = validate_image_file(VALID_JPEG_BYTES, field_name="test_jpeg")
    assert mime == "image/jpeg"
    assert ext == ".jpg"

    mime, ext = validate_image_file(VALID_PNG_BYTES, field_name="test_png")
    assert mime == "image/png"
    assert ext == ".png"

    mime, ext = validate_image_file(VALID_WEBP_BYTES, field_name="test_webp")
    assert mime == "image/webp"
    assert ext == ".webp"


def test_validate_image_file_empty():
    """Reject empty image files with InvalidImageError."""
    with pytest.raises(InvalidImageError, match="is empty"):
        validate_image_file(b"", field_name="original_image")


def test_validate_image_file_oversized():
    """Reject images exceeding 5 MB limit."""
    six_mb = b"\xff\xd8\xff" + (b"\x00" * (6 * 1024 * 1024))
    with pytest.raises(InvalidImageError, match="exceeds the maximum allowed size of 5 MB"):
        validate_image_file(six_mb, field_name="original_image")


def test_validate_image_file_unsupported_formats():
    """Reject text files, PDFs, or corrupt files regardless of extension."""
    with pytest.raises(InvalidImageError, match="unsupported image format"):
        validate_image_file(INVALID_TEXT_BYTES, field_name="cropped_image")

    pdf_bytes = b"%PDF-1.4 Fake PDF file content"
    with pytest.raises(InvalidImageError, match="unsupported image format"):
        validate_image_file(pdf_bytes, field_name="cropped_image")


# ==============================================================================
# 2. Config Unit Tests
# ==============================================================================

def test_settings_supabase_config():
    """Verify Supabase Storage configuration properties and masking."""
    assert settings.SUPABASE_STORAGE_BUCKET == "pothole-images"
    # Masking test
    with patch.dict("os.environ", {"SUPABASE_SECRET_KEY": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abcdef1234"}):
        s = Settings()
        assert s.SUPABASE_SECRET_KEY is not None
        masked = s.masked_supabase_secret_key
        assert "eyJhb" in masked
        assert "1234" in masked
        assert "****" in masked
        assert s.SUPABASE_SECRET_KEY != masked


# ==============================================================================
# 3. Endpoint Tests: POST /api/v1/reports/{report_id}/images
# ==============================================================================

def test_upload_images_missing_report():
    """Return 404 when report_id does not exist."""
    mock_db = MagicMock()
    mock_db.get.return_value = None

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        rep_id = uuid.uuid4()
        files = {
            "original_image": ("orig.jpg", VALID_JPEG_BYTES, "image/jpeg"),
            "cropped_image": ("crop.png", VALID_PNG_BYTES, "image/png"),
        }
        response = client.post(f"/api/v1/reports/{rep_id}/images", files=files)
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()


def test_upload_images_invalid_uuid():
    """Return 422 when report_id is not a valid UUID."""
    files = {
        "original_image": ("orig.jpg", VALID_JPEG_BYTES, "image/jpeg"),
        "cropped_image": ("crop.png", VALID_PNG_BYTES, "image/png"),
    }
    response = client.post("/api/v1/reports/not-a-uuid/images", files=files)
    assert response.status_code == 422


def test_upload_images_empty_file():
    """Return 400 when one of the uploaded files is empty."""
    mock_db = MagicMock()
    report = _make_dummy_report()
    mock_db.get.return_value = report

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        files = {
            "original_image": ("orig.jpg", b"", "image/jpeg"),
            "cropped_image": ("crop.png", VALID_PNG_BYTES, "image/png"),
        }
        response = client.post(f"/api/v1/reports/{report.id}/images", files=files)
        assert response.status_code == 400
        assert "empty" in response.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()


def test_upload_images_invalid_magic_bytes():
    """Return 400 when file content is not a real JPEG/PNG/WebP despite MIME type."""
    mock_db = MagicMock()
    report = _make_dummy_report()
    mock_db.get.return_value = report

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        files = {
            "original_image": ("orig.jpg", INVALID_TEXT_BYTES, "image/jpeg"),
            "cropped_image": ("crop.png", VALID_PNG_BYTES, "image/png"),
        }
        response = client.post(f"/api/v1/reports/{report.id}/images", files=files)
        assert response.status_code == 400
        assert "unsupported image format" in response.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()


def test_upload_images_oversized():
    """Return 400 when an image exceeds 5 MB."""
    mock_db = MagicMock()
    report = _make_dummy_report()
    mock_db.get.return_value = report

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        six_mb_orig = b"\xff\xd8\xff" + (b"\x00" * (6 * 1024 * 1024))
        files = {
            "original_image": ("orig.jpg", six_mb_orig, "image/jpeg"),
            "cropped_image": ("crop.png", VALID_PNG_BYTES, "image/png"),
        }
        response = client.post(f"/api/v1/reports/{report.id}/images", files=files)
        assert response.status_code == 400
        assert "exceeds the maximum allowed size of 5 mb" in response.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()


def test_upload_images_success():
    """
    Successful upload:
    - Uploads both images to Supabase Storage with predictable paths
    - Saves storage paths to report.image_url and report.crop_url
    - Returns 200 OK with updated ReportResponse
    """
    mock_db = MagicMock()
    report = _make_dummy_report()
    mock_db.get.return_value = report

    mock_storage = MagicMock()
    mock_storage.upload_file.side_effect = lambda object_path, data, content_type, upsert: object_path

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_storage_service] = lambda: mock_storage
    try:
        files = {
            "original_image": ("road.jpg", VALID_JPEG_BYTES, "image/jpeg"),
            "cropped_image": ("pothole.webp", VALID_WEBP_BYTES, "image/webp"),
        }
        response = client.post(f"/api/v1/reports/{report.id}/images", files=files)
        assert response.status_code == 200
        data = response.json()

        expected_orig_path = f"reports/{report.id}/original.jpg"
        expected_crop_path = f"reports/{report.id}/cropped.webp"

        assert data["id"] == str(report.id)
        assert data["image_url"] == expected_orig_path
        assert data["crop_url"] == expected_crop_path

        # Verify DB object updated
        assert report.image_url == expected_orig_path
        assert report.crop_url == expected_crop_path
        mock_db.commit.assert_called_once()

        # Verify Storage upload calls
        assert mock_storage.upload_file.call_count == 2
        mock_storage.clean_up_files.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_upload_images_partial_storage_failure_cleans_up():
    """
    If original image uploads but cropped image upload fails:
    - Cleans up uploaded original image from storage
    - Returns 502 Bad Gateway
    - Does NOT commit DB changes
    """
    mock_db = MagicMock()
    report = _make_dummy_report()
    mock_db.get.return_value = report

    mock_storage = MagicMock()
    # First upload succeeds, second upload raises StorageUploadError
    mock_storage.upload_file.side_effect = [
        f"reports/{report.id}/original.jpg",
        StorageUploadError("Storage service timeout"),
    ]

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_storage_service] = lambda: mock_storage
    try:
        files = {
            "original_image": ("road.jpg", VALID_JPEG_BYTES, "image/jpeg"),
            "cropped_image": ("crop.png", VALID_PNG_BYTES, "image/png"),
        }
        response = client.post(f"/api/v1/reports/{report.id}/images", files=files)
        assert response.status_code == 502
        assert "storage service" in response.json()["detail"].lower()

        # Verify cleanup of the successfully uploaded original image
        mock_storage.clean_up_files.assert_called_once_with([f"reports/{report.id}/original.jpg"])

        # Verify DB commit was NOT called
        mock_db.commit.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_upload_images_database_failure_cleans_up_and_rolls_back():
    """
    If both storage uploads succeed but database commit fails:
    - Cleans up both uploaded images from storage
    - Performs database rollback
    - Returns 500 Internal Server Error
    """
    mock_db = MagicMock()
    report = _make_dummy_report()
    mock_db.get.return_value = report
    mock_db.commit.side_effect = SQLAlchemyError("Database deadlock")

    mock_storage = MagicMock()
    mock_storage.upload_file.side_effect = lambda object_path, data, content_type, upsert: object_path

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_storage_service] = lambda: mock_storage
    try:
        files = {
            "original_image": ("road.jpg", VALID_JPEG_BYTES, "image/jpeg"),
            "cropped_image": ("crop.png", VALID_PNG_BYTES, "image/png"),
        }
        response = client.post(f"/api/v1/reports/{report.id}/images", files=files)
        assert response.status_code == 500
        assert "database error" in response.json()["detail"].lower()

        # Verify cleanup of both uploaded objects
        expected_orig_path = f"reports/{report.id}/original.jpg"
        expected_crop_path = f"reports/{report.id}/cropped.png"
        mock_storage.clean_up_files.assert_called_once_with([expected_orig_path, expected_crop_path])

        # Verify DB rollback
        mock_db.rollback.assert_called_once()
    finally:
        app.dependency_overrides.clear()
