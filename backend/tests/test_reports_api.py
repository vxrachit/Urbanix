from datetime import datetime, timezone
import os
from unittest.mock import MagicMock
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.db.models.report import Report
from app.db.session import get_db
from app.main import app

client = TestClient(app)


@pytest.fixture
def mock_db():
    """Provides a mocked database session with realistic ORM behaviors."""
    db = MagicMock()

    def fake_add(report: Report):
        if not hasattr(report, "id") or report.id is None:
            report.id = uuid.uuid4()
        if not hasattr(report, "created_at") or report.created_at is None:
            report.created_at = datetime.now(timezone.utc)

    db.add.side_effect = fake_add
    return db


def test_create_report_success_with_coordinates(mock_db):
    """Test creating a valid report with coordinates."""
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        payload = {
            "observed_at": "2026-10-11T12:00:00Z",
            "latitude": 28.7041,
            "longitude": 77.1025,
            "heading_degrees": 180.5,
            "detection_confidence": 0.92,
            "bounding_box": {"x": 100, "y": 150, "width": 80, "height": 60},
            "image_url": "reports/img_1.jpg",
            "crop_url": "crops/crop_1.jpg",
            "model_version": "yolo-v11x-v1",
        }

        response = client.post("/api/v1/reports", json=payload)
        assert response.status_code == 201

        data = response.json()
        assert uuid.UUID(data["id"])
        assert data["pothole_id"] is None
        assert data["latitude"] == 28.7041
        assert data["longitude"] == 77.1025
        assert data["heading_degrees"] == 180.5
        assert data["detection_confidence"] == 0.92
        assert data["bounding_box"] == {"x": 100, "y": 150, "width": 80, "height": 60}
        assert data["image_url"] == "reports/img_1.jpg"
        assert data["crop_url"] == "crops/crop_1.jpg"
        assert data["model_version"] == "yolo-v11x-v1"
        assert "created_at" in data

        # Verify DB interaction and PostGIS coordinate order (longitude first, latitude second)
        mock_db.add.assert_called_once()
        mock_db.commit.assert_called_once()
        mock_db.refresh.assert_called_once()

        saved_report: Report = mock_db.add.call_args[0][0]
        assert str(saved_report.location.data) == "POINT(77.1025 28.7041)"
    finally:
        app.dependency_overrides.clear()


def test_create_report_success_without_coordinates(mock_db):
    """Test creating a report without coordinates is allowed by the schema."""
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        payload = {
            "observed_at": "2026-10-11T12:00:00+05:30",
            "heading_degrees": 90.0,
            "detection_confidence": 0.75,
        }

        response = client.post("/api/v1/reports", json=payload)
        assert response.status_code == 201

        data = response.json()
        assert data["latitude"] is None
        assert data["longitude"] is None
        assert data["heading_degrees"] == 90.0
        assert data["detection_confidence"] == 0.75

        saved_report: Report = mock_db.add.call_args[0][0]
        assert saved_report.location is None
    finally:
        app.dependency_overrides.clear()


def test_create_report_rejects_latitude_without_longitude(mock_db):
    """Test that providing latitude without longitude returns 422."""
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        payload = {
            "observed_at": "2026-10-11T12:00:00Z",
            "latitude": 28.7041,
        }
        response = client.post("/api/v1/reports", json=payload)
        assert response.status_code == 422
        assert "latitude and longitude must both be provided together" in response.text
        mock_db.add.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_create_report_rejects_longitude_without_latitude(mock_db):
    """Test that providing longitude without latitude returns 422."""
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        payload = {
            "observed_at": "2026-10-11T12:00:00Z",
            "longitude": 77.1025,
        }
        response = client.post("/api/v1/reports", json=payload)
        assert response.status_code == 422
        assert "latitude and longitude must both be provided together" in response.text
        mock_db.add.assert_not_called()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "invalid_payload, expected_err",
    [
        ({"observed_at": "2026-10-11T12:00:00Z", "latitude": 95.0, "longitude": 77.1}, "latitude"),
        ({"observed_at": "2026-10-11T12:00:00Z", "latitude": -95.0, "longitude": 77.1}, "latitude"),
        ({"observed_at": "2026-10-11T12:00:00Z", "latitude": 28.7, "longitude": 185.0}, "longitude"),
        ({"observed_at": "2026-10-11T12:00:00Z", "latitude": 28.7, "longitude": -185.0}, "longitude"),
        ({"observed_at": "2026-10-11T12:00:00Z", "detection_confidence": 1.5}, "detection_confidence"),
        ({"observed_at": "2026-10-11T12:00:00Z", "detection_confidence": -0.2}, "detection_confidence"),
        ({"observed_at": "2026-10-11T12:00:00Z", "heading_degrees": 370.0}, "heading_degrees"),
        ({"observed_at": "2026-10-11T12:00:00Z", "heading_degrees": -10.0}, "heading_degrees"),
    ],
)
def test_create_report_rejects_out_of_range_values(mock_db, invalid_payload, expected_err):
    """Test rejection of out-of-range coordinates, confidence, and heading."""
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        response = client.post("/api/v1/reports", json=invalid_payload)
        assert response.status_code == 422
        assert expected_err in response.text
        mock_db.add.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_create_report_rejects_naive_timestamp(mock_db):
    """Test that timestamps lacking a timezone offset are rejected."""
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        payload = {
            "observed_at": "2026-10-11T12:00:00",  # No timezone offset
        }
        response = client.post("/api/v1/reports", json=payload)
        assert response.status_code == 422
        assert "observed_at must be timezone-aware" in response.text
        mock_db.add.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_create_report_rejects_extra_unauthorized_fields(mock_db):
    """Test that extra fields such as client-supplied ID or pothole_id are forbidden."""
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        payload = {
            "observed_at": "2026-10-11T12:00:00Z",
            "id": str(uuid.uuid4()),
            "pothole_id": str(uuid.uuid4()),
        }
        response = client.post("/api/v1/reports", json=payload)
        assert response.status_code == 422
        assert "extra_forbidden" in response.text
        mock_db.add.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_create_report_database_error_does_not_leak_credentials(mock_db):
    """Test that database errors are caught, rolled back, and do not expose sensitive credentials."""
    sensitive_db_error_message = (
        "FATAL: password authentication failed for user 'postgres' "
        "at host 'db.secret-supabase.co:5432' connection uri: 'postgresql+psycopg://postgres:secret123@db.secret-supabase.co'"
    )
    mock_db.commit.side_effect = SQLAlchemyError(sensitive_db_error_message)

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        payload = {
            "observed_at": "2026-10-11T12:00:00Z",
            "latitude": 28.7041,
            "longitude": 77.1025,
        }
        response = client.post("/api/v1/reports", json=payload)
        assert response.status_code == 500

        data = response.json()
        assert "secret123" not in response.text
        assert "secret-supabase" not in response.text
        assert "postgres" not in response.text
        assert "SQLAlchemy" not in response.text
        assert data["detail"] == "Failed to create report due to a database error."

        # Verify rollback was called
        mock_db.rollback.assert_called_once()
    finally:
        app.dependency_overrides.clear()


def test_create_report_unexpected_error_handling(mock_db):
    """Test rollback and 500 status on unexpected exceptions."""
    mock_db.add.side_effect = Exception("Unexpected storage connection lost")

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        payload = {
            "observed_at": "2026-10-11T12:00:00Z",
        }
        response = client.post("/api/v1/reports", json=payload)
        assert response.status_code == 500
        assert "Unexpected storage connection lost" not in response.text
        assert response.json()["detail"] == "An unexpected error occurred while processing the request."
        mock_db.rollback.assert_called_once()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.skipif(
    os.getenv("RUN_LIVE_API_TEST") != "1" or not os.getenv("DATABASE_URL"),
    reason="Live Supabase smoke test disabled by default. Set RUN_LIVE_API_TEST=1 to run.",
)
def test_live_supabase_report_creation_smoke():
    """
    Opt-in live smoke test against configured Supabase PostgreSQL instance.
    Runs only when RUN_LIVE_API_TEST=1 is explicitly set.
    Cleans up created test record afterwards.
    """
    from app.db.session import get_engine
    from sqlalchemy.orm import Session
    from sqlalchemy import text

    payload = {
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "latitude": 28.7041,
        "longitude": 77.1025,
        "model_version": "smoke-test-live",
    }
    response = client.post("/api/v1/reports", json=payload)
    assert response.status_code == 201
    created_id = response.json()["id"]

    # Clean up test row
    engine = get_engine()
    with Session(engine) as session:
        session.execute(text("DELETE FROM reports WHERE id = :id"), {"id": created_id})
        session.commit()
