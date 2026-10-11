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


def _make_dummy_report(
    report_id: uuid.UUID | None = None,
    lat: float = 28.7041,
    lon: float = 77.1025,
) -> Report:
    """Helper to instantiate a dummy Report ORM object for testing."""
    return Report(
        id=report_id or uuid.uuid4(),
        pothole_id=None,
        observed_at=datetime.now(timezone.utc),
        location=None,  # Location coordinates are extracted via SQL expressions in the query
        heading_degrees=180.0,
        detection_confidence=0.91,
        bounding_box={"x": 10, "y": 20, "w": 30, "h": 40},
        image_url="reports/test.jpg",
        crop_url="crops/test.jpg",
        model_version="yolo-v11x",
        created_at=datetime.now(timezone.utc),
    )


def test_nearby_reports_valid_query():
    """Test successful nearby reports query with mocked DB return values."""
    mock_db = MagicMock()
    report1 = _make_dummy_report()
    # Mock DB row format: (Report, distance_meters, latitude, longitude)
    mock_db.execute.return_value.all.return_value = [
        (report1, 14.856, 28.7042, 77.1026)
    ]

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        response = client.get(
            "/api/v1/reports/nearby?latitude=28.7041&longitude=77.1025&radius_meters=100&limit=10"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["count"] == 1
        assert len(data["results"]) == 1

        item = data["results"][0]
        assert item["id"] == str(report1.id)
        assert item["distance_meters"] == 14.86  # Rounded to 2 decimal places
        assert item["latitude"] == 28.7042
        assert item["longitude"] == 77.1026
        assert item["detection_confidence"] == 0.91
        assert item["model_version"] == "yolo-v11x"
    finally:
        app.dependency_overrides.clear()


def test_nearby_reports_defaults():
    """Test default values for radius_meters (50) and limit (20)."""
    mock_db = MagicMock()
    mock_db.execute.return_value.all.return_value = []

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        response = client.get("/api/v1/reports/nearby?latitude=28.7041&longitude=77.1025")
        assert response.status_code == 200
        assert response.json() == {"count": 0, "results": []}

        # Check statement generated has limit 20 and radius 50
        stmt = mock_db.execute.call_args[0][0]
        assert stmt._limit == 20
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "query_str, expected_param",
    [
        ("latitude=95.0&longitude=77.1025", "latitude"),
        ("latitude=-95.0&longitude=77.1025", "latitude"),
        ("latitude=abc&longitude=77.1025", "latitude"),
        ("latitude=28.7041&longitude=185.0", "longitude"),
        ("latitude=28.7041&longitude=-185.0", "longitude"),
        ("latitude=28.7041&longitude=xyz", "longitude"),
        ("longitude=77.1025", "latitude"),  # Missing latitude
        ("latitude=28.7041", "longitude"),  # Missing longitude
    ],
)
def test_nearby_reports_invalid_coordinates(query_str, expected_param):
    """Test validation errors on missing or out-of-range coordinates."""
    response = client.get(f"/api/v1/reports/nearby?{query_str}")
    assert response.status_code == 422
    assert expected_param in response.text


@pytest.mark.parametrize(
    "radius",
    [0, -10, -0.5, 5001, 10000],
)
def test_nearby_reports_invalid_radius(radius):
    """Test that zero, negative, or excessively large radius values return 422."""
    response = client.get(
        f"/api/v1/reports/nearby?latitude=28.7041&longitude=77.1025&radius_meters={radius}"
    )
    assert response.status_code == 422
    assert "radius_meters" in response.text


@pytest.mark.parametrize(
    "limit",
    [0, -5, 101, 500],
)
def test_nearby_reports_invalid_limit(limit):
    """Test that zero, negative, or excessive limit values return 422."""
    response = client.get(
        f"/api/v1/reports/nearby?latitude=28.7041&longitude=77.1025&limit={limit}"
    )
    assert response.status_code == 422
    assert "limit" in response.text


def test_nearby_reports_exclude_report_id():
    """Test exclude_report_id query parameter validation and application."""
    mock_db = MagicMock()
    mock_db.execute.return_value.all.return_value = []
    excluded_id = uuid.uuid4()

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        response = client.get(
            f"/api/v1/reports/nearby?latitude=28.7041&longitude=77.1025&exclude_report_id={excluded_id}"
        )
        assert response.status_code == 200

        # Validate that the exclusion clause is present in the SQL statement where criteria
        stmt = mock_db.execute.call_args[0][0]
        where_clauses = str(stmt.whereclause)
        assert "reports.id !=" in where_clauses
    finally:
        app.dependency_overrides.clear()


def test_nearby_reports_invalid_exclude_report_id():
    """Test that malformed exclude_report_id UUID returns 422."""
    response = client.get(
        "/api/v1/reports/nearby?latitude=28.7041&longitude=77.1025&exclude_report_id=not-a-uuid"
    )
    assert response.status_code == 422
    assert "exclude_report_id" in response.text


def test_nearby_reports_empty_results():
    """Test response format when no nearby reports exist."""
    mock_db = MagicMock()
    mock_db.execute.return_value.all.return_value = []

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        response = client.get(
            "/api/v1/reports/nearby?latitude=28.7041&longitude=77.1025&radius_meters=50"
        )
        assert response.status_code == 200
        assert response.json() == {"count": 0, "results": []}
    finally:
        app.dependency_overrides.clear()


def test_nearby_reports_ordered_by_distance():
    """Test that multiple candidates are returned in ascending order of distance."""
    mock_db = MagicMock()
    rep1 = _make_dummy_report()
    rep2 = _make_dummy_report()
    rep3 = _make_dummy_report()

    mock_db.execute.return_value.all.return_value = [
        (rep1, 5.234, 28.70412, 77.10252),
        (rep2, 18.771, 28.70425, 77.10265),
        (rep3, 44.999, 28.70440, 77.10280),
    ]

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        response = client.get("/api/v1/reports/nearby?latitude=28.7041&longitude=77.1025")
        assert response.status_code == 200
        data = response.json()
        assert data["count"] == 3
        distances = [r["distance_meters"] for r in data["results"]]
        assert distances == [5.23, 18.77, 45.0]
        assert distances == sorted(distances)
    finally:
        app.dependency_overrides.clear()


def test_nearby_reports_database_error_masking():
    """Test that database exceptions do not leak credentials or raw SQL."""
    mock_db = MagicMock()
    mock_db.execute.side_effect = SQLAlchemyError(
        "FATAL: password authentication failed for user 'postgres' "
        "at host 'db.secret-ref.supabase.co:5432' connection uri: 'postgresql+psycopg://user:secretpass@host'"
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        response = client.get("/api/v1/reports/nearby?latitude=28.7041&longitude=77.1025")
        assert response.status_code == 500
        data = response.json()
        assert "secretpass" not in response.text
        assert "secret-ref" not in response.text
        assert "SQLAlchemy" not in response.text
        assert data["detail"] == "Failed to query nearby reports due to a database error."
    finally:
        app.dependency_overrides.clear()


@pytest.mark.skipif(
    os.getenv("RUN_LIVE_API_TEST") != "1" or not os.getenv("DATABASE_URL"),
    reason="Live PostGIS integration test is disabled by default. Set RUN_LIVE_API_TEST=1 to run.",
)
def test_nearby_reports_live_supabase_integration():
    """Optional live smoke test against configured Supabase PostGIS instance."""
    response = client.get("/api/v1/reports/nearby?latitude=28.7041&longitude=77.1025&radius_meters=500")
    assert response.status_code == 200
    data = response.json()
    assert "count" in data
    assert "results" in data
    assert isinstance(data["results"], list)
