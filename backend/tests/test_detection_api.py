from unittest.mock import MagicMock, patch
import pytest
import requests
from fastapi.testclient import TestClient

from app.core.config import Settings, settings
from app.main import app
from app.services.detector import (
    DetectorAuthError,
    DetectorInvalidInputError,
    DetectorUnavailableError,
    PotholeDetectorService,
    get_detector_service,
)

client = TestClient(app)

MOCK_ULTRALYTICS_RESPONSE = {
    "images": [
        {
            "shape": [1080, 810],
            "speed": {
                "preprocess": 2.2,
                "inference": 180.5,
                "postprocess": 1.0,
            },
            "results": [
                {
                    "name": "pothole",
                    "class": 0,
                    "confidence": 0.9123,
                    "box": {
                        "x1": 120.0,
                        "y1": 200.0,
                        "x2": 260.0,
                        "y2": 310.0,
                    },
                },
                {
                    "name": "pothole",
                    "class": 0,
                    "confidence": 0.7456,
                    "box": {
                        "x1": 400.0,
                        "y1": 500.0,
                        "x2": 480.0,
                        "y2": 560.0,
                    },
                },
            ],
        }
    ],
    "metadata": {
        "imageCount": 1,
        "classNames": ["pothole"],
    },
}


# ==============================================================================
# 1. Config Tests
# ==============================================================================

def test_settings_ultralytics_config_properties():
    """Verify Ultralytics configuration getters and masking logic."""
    assert settings.ULTRALYTICS_API_KEY is not None
    assert "https://" in settings.ULTRALYTICS_API_URL
    assert settings.ULTRALYTICS_CONFIDENCE_THRESHOLD == 0.25
    assert settings.ULTRALYTICS_IOU_THRESHOLD == 0.7
    assert settings.ULTRALYTICS_IMAGE_SIZE == 640
    assert settings.ULTRALYTICS_MODEL_VERSION == "urbanix-yolov8s"

    masked = settings.masked_ultralytics_api_key
    assert "ul_7c" in masked
    assert "76d" in masked
    assert "****" in masked
    # Full secret is not exposed
    assert settings.ULTRALYTICS_API_KEY != masked

    # Validation
    settings.validate_ultralytics_config()


def test_settings_ultralytics_invalid_config():
    """Ensure invalid parameters raise ValueError in validate_ultralytics_config."""
    with patch.dict("os.environ", {"ULTRALYTICS_CONFIDENCE_THRESHOLD": "1.5"}):
        s = Settings()
        with pytest.raises(ValueError, match="ULTRALYTICS_CONFIDENCE_THRESHOLD"):
            s.validate_ultralytics_config()


# ==============================================================================
# 2. Service Unit Tests
# ==============================================================================

def test_service_detect_from_bytes_parsing():
    """Test response parsing and Urbanix bounding box coordinate calculation."""
    service = PotholeDetectorService()

    with patch("requests.post") as mock_post:
        mock_response = MagicMock()
        mock_response.ok = True
        mock_response.status_code = 200
        mock_response.json.return_value = MOCK_ULTRALYTICS_RESPONSE
        mock_post.return_value = mock_response

        dummy_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01test"
        res = service.detect_from_bytes(dummy_bytes, filename="test.jpg")

        assert res.potholes_count == 2
        assert len(res.detections) == 2
        assert res.image_shape == [1080, 810]
        assert res.speed is not None
        assert res.speed.inference_ms == 180.5

        # Check top detection
        assert res.top_detection is not None
        assert res.top_detection.confidence == 0.9123

        # First box: x1=120, y1=200, x2=260, y2=310 -> x=120, y=200, w=140, h=110
        det1 = res.detections[0]
        assert det1.bounding_box.x == 120.0
        assert det1.bounding_box.y == 200.0
        assert det1.bounding_box.width == 140.0
        assert det1.bounding_box.height == 110.0


def test_service_detect_auth_failure():
    """Test 401 response raises DetectorAuthError."""
    service = PotholeDetectorService()
    with patch("requests.post") as mock_post:
        mock_response = MagicMock()
        mock_response.ok = False
        mock_response.status_code = 401
        mock_post.return_value = mock_response

        with pytest.raises(DetectorAuthError, match="Invalid or unauthorized"):
            service.detect_from_bytes(b"dummy", filename="test.jpg")


def test_service_timeout_handling():
    """Test request timeout raises DetectorUnavailableError."""
    service = PotholeDetectorService()
    with patch("requests.post", side_effect=requests.Timeout("timed out")):
        with pytest.raises(DetectorUnavailableError, match="timed out"):
            service.detect_from_bytes(b"dummy", filename="test.jpg")


# ==============================================================================
# 3. API Endpoint Tests
# ==============================================================================

def test_detect_health_endpoint():
    """Test GET /api/v1/detect/health."""
    with patch("requests.get") as mock_get:
        mock_get.return_value.ok = True
        mock_get.return_value.status_code = 200
        mock_get.return_value.json.return_value = {
            "status": "healthy",
            "deployment": "urbanix-yolov8s",
            "model_id": "6ac4f24528e15067fb4f02f7",
            "location": "Delhi, India",
        }

        response = client.get("/api/v1/detect/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert data["deployment"] == "urbanix-yolov8s"
        assert data["location"] == "Delhi, India"


def test_detect_image_upload_success():
    """Test POST /api/v1/detect/image with file upload."""
    mock_service = MagicMock()
    mock_service.detect_from_bytes.return_value = PotholeDetectorService()._build_detection_response(
        MOCK_ULTRALYTICS_RESPONSE
    )

    app.dependency_overrides[get_detector_service] = lambda: mock_service
    try:
        files = {
            "file": ("road.jpg", b"\xff\xd8\xff\xe0fake-image-bytes", "image/jpeg")
        }
        response = client.post("/api/v1/detect/image?conf=0.3&iou=0.6", files=files)
        assert response.status_code == 200
        data = response.json()
        assert data["potholes_count"] == 2
        assert len(data["detections"]) == 2
        assert data["top_detection"]["confidence"] == 0.9123
        assert data["detections"][0]["bounding_box"]["width"] == 140.0
    finally:
        app.dependency_overrides.clear()


def test_detect_url_success():
    """Test POST /api/v1/detect/url with remote image link."""
    mock_service = MagicMock()
    mock_service.detect_from_url.return_value = PotholeDetectorService()._build_detection_response(
        MOCK_ULTRALYTICS_RESPONSE
    )

    app.dependency_overrides[get_detector_service] = lambda: mock_service
    try:
        payload = {
            "image_url": "https://example.com/road_pothole.jpg",
            "confidence_threshold": 0.35,
        }
        response = client.post("/api/v1/detect/url", json=payload)
        assert response.status_code == 200
        data = response.json()
        assert data["potholes_count"] == 2
    finally:
        app.dependency_overrides.clear()


def test_detect_image_empty_file_rejected():
    """Test uploading an empty file returns HTTP 400."""
    files = {
        "file": ("empty.jpg", b"", "image/jpeg")
    }
    response = client.post("/api/v1/detect/image", files=files)
    assert response.status_code == 400
    assert "empty" in response.json()["detail"].lower()


def test_detect_image_unsupported_content_type():
    """Test uploading a non-image file returns HTTP 400."""
    files = {
        "file": ("script.py", b"print('hello')", "text/x-python")
    }
    response = client.post("/api/v1/detect/image", files=files)
    assert response.status_code == 400
    assert "must be an image" in response.json()["detail"].lower()


def test_detect_url_invalid_scheme():
    """Test providing a non-HTTP URL returns HTTP 400."""
    payload = {
        "image_url": "ftp://invalid-server.com/image.jpg"
    }
    response = client.post("/api/v1/detect/url", json=payload)
    assert response.status_code == 400
    assert "must start with http" in response.json()["detail"].lower()


def test_detect_upstream_unavailable_returns_502():
    """Test upstream failure returns HTTP 502 Bad Gateway."""
    mock_service = MagicMock()
    mock_service.detect_from_bytes.side_effect = DetectorUnavailableError("Ultralytics server unreachable")

    app.dependency_overrides[get_detector_service] = lambda: mock_service
    try:
        files = {
            "file": ("road.jpg", b"dummy-data", "image/jpeg")
        }
        response = client.post("/api/v1/detect/image", files=files)
        assert response.status_code == 502
        assert "unreachable" in response.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()
