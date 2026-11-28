from datetime import datetime, timezone
import io
import json
from unittest.mock import MagicMock, patch
import uuid

from fastapi.testclient import TestClient
from geoalchemy2.elements import WKTElement
from PIL import Image
import pytest
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.models.association import Association
from app.db.models.report import Report
from app.db.session import get_db
from app.main import app
from app.schemas.association import CandidateEvaluation, ReportAssociationResponse
from app.schemas.detection import (
    BoxXYXY,
    DetectedPothole,
    DetectionBoundingBox,
    DetectionResponse,
)
from app.services.association import (
    AssociationService,
    get_association_service,
)
from app.services.detector import (
    DetectorAuthError,
    DetectorUnavailableError,
    PotholeDetectorService,
    get_detector_service,
)
from app.services.pipeline import (
    PipelineService,
    get_pipeline_service,
)
from app.services.storage import (
    StorageConfigurationError,
    StorageUploadError,
    SupabaseStorageService,
    get_storage_service,
)

client = TestClient(app)


def _create_test_image(
    fill_color: tuple[int, int, int] = (200, 100, 50),
    size: tuple[int, int] = (128, 128),
    format: str = "JPEG",
) -> bytes:
    """Creates in-memory image bytes for testing."""
    img = Image.new("RGB", size, fill_color)
    buf = io.BytesIO()
    img.save(buf, format=format)
    return buf.getvalue()


def _make_dummy_detection_response(
    count: int = 1,
    model_version: str = "yolo-v8s-urbanix",
) -> DetectionResponse:
    """Creates a mock DetectionResponse with the requested number of detections."""
    detections: list[DetectedPothole] = []
    for i in range(count):
        x1 = float(10 + i * 20)
        y1 = float(15 + i * 20)
        x2 = x1 + 30.0
        y2 = y1 + 25.0
        detections.append(
            DetectedPothole(
                class_name="pothole",
                class_id=0,
                confidence=round(0.85 + (0.04 * i), 2),
                bounding_box=DetectionBoundingBox(
                    x=x1,
                    y=y1,
                    width=30.0,
                    height=25.0,
                ),
                box_xyxy=BoxXYXY(
                    x1=x1,
                    y1=y1,
                    x2=x2,
                    y2=y2,
                ),
            )
        )
    return DetectionResponse(
        potholes_count=count,
        detections=detections,
        model_version=model_version,
    )


def _make_dummy_association_response(source_report_id: uuid.UUID) -> ReportAssociationResponse:
    """Creates a mock ReportAssociationResponse."""
    return ReportAssociationResponse(
        source_report_id=source_report_id,
        evaluated_candidates_count=1,
        qualifying_candidates_count=1,
        candidates=[
            CandidateEvaluation(
                candidate_report_id=uuid.uuid4(),
                distance_meters=3.5,
                time_delta_seconds=45.0,
                distance_score=0.93,
                time_score=0.99,
                visual_similarity=0.92,
                association_score=0.95,
                qualifies=True,
                decision="same",
                persistence_status="persisted",
                association_id=uuid.uuid4(),
            )
        ],
    )


# ==============================================================================
# 1. Pipeline Service Unit Tests
# ==============================================================================

def test_pipeline_generate_crop_valid_and_bounds_clamping():
    """Verify that crop generation correctly crops and handles out-of-bounds coordinates."""
    service = PipelineService(
        detector_service=MagicMock(),
        storage_service=MagicMock(),
        association_service=MagicMock(),
    )
    img_bytes = _create_test_image(size=(100, 100))

    # Standard valid box
    box1 = BoxXYXY(x1=10, y1=10, x2=50, y2=60)
    crop1 = service.generate_crop(img_bytes, box1, ".jpg")
    assert crop1 is not None
    with Image.open(io.BytesIO(crop1)) as c_img:
        assert c_img.size == (40, 50)

    # Coordinates exceeding image bounds clamped safely
    box2 = BoxXYXY(x1=-10, y1=-20, x2=200, y2=300)
    crop2 = service.generate_crop(img_bytes, box2, ".jpg")
    assert crop2 is not None
    with Image.open(io.BytesIO(crop2)) as c_img:
        assert c_img.size == (100, 100)


# ==============================================================================
# 2. Pipeline Endpoint Integration Tests
# ==============================================================================

def test_pipeline_process_image_success_single_detection():
    """
    Test end-to-end processing of an image with 1 detection:
    Validates inference, storage upload of original and crop, report insertion,
    and duplicate association evaluation.
    """
    valid_bytes = _create_test_image()
    mock_db = MagicMock(spec=Session)

    mock_detector = MagicMock(spec=PotholeDetectorService)
    mock_detector.detect_from_bytes.return_value = _make_dummy_detection_response(count=1)

    mock_storage = MagicMock(spec=SupabaseStorageService)
    mock_storage.upload_file.side_effect = lambda object_path, **kwargs: object_path

    mock_assoc = MagicMock(spec=AssociationService)
    mock_assoc.evaluate_and_associate.side_effect = (
        lambda db, report_id: _make_dummy_association_response(report_id)
    )

    pipeline_svc = PipelineService(
        detector_service=mock_detector,
        storage_service=mock_storage,
        association_service=mock_assoc,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_pipeline_service] = lambda: pipeline_svc

    try:
        files = {"image": ("road.jpg", valid_bytes, "image/jpeg")}
        data = {
            "latitude": "28.7041",
            "longitude": "77.1025",
            "observed_at": "2026-10-11T12:00:00Z",
            "heading_degrees": "180.0",
        }
        response = client.post("/api/v1/pipeline/process-image", files=files, data=data)
        assert response.status_code == 200
        res = response.json()

        assert res["status"] == "success"
        assert res["detections_count"] == 1
        assert res["reports_created_count"] == 1
        assert len(res["results"]) == 1
        assert res["errors"] == []

        item = res["results"][0]
        assert item["detection_index"] == 0
        assert item["confidence"] == 0.85
        assert item["report_id"] is not None
        assert "original.jpg" in item["image_url"]
        assert "cropped.jpg" in item["crop_url"]
        assert item["association"] is not None
        assert item["association"]["qualifying_candidates_count"] == 1
        assert item["error"] is None

        # Verify DB interactions
        assert mock_db.add.called
        assert mock_db.commit.called
        # Verify storage uploads: 1 original + 1 crop = 2 uploads
        assert mock_storage.upload_file.call_count == 2
    finally:
        app.dependency_overrides.clear()


def test_pipeline_process_image_multiple_detections_reuses_original_upload():
    """
    Test processing an image with multiple pothole detections:
    Verifies that the original image is uploaded ONCE, while separate crops
    and distinct reports are created for each detection.
    """
    valid_bytes = _create_test_image()
    mock_db = MagicMock(spec=Session)

    mock_detector = MagicMock(spec=PotholeDetectorService)
    mock_detector.detect_from_bytes.return_value = _make_dummy_detection_response(count=3)

    mock_storage = MagicMock(spec=SupabaseStorageService)
    mock_storage.upload_file.side_effect = lambda object_path, **kwargs: object_path

    mock_assoc = MagicMock(spec=AssociationService)
    mock_assoc.evaluate_and_associate.side_effect = (
        lambda db, report_id: _make_dummy_association_response(report_id)
    )

    pipeline_svc = PipelineService(
        detector_service=mock_detector,
        storage_service=mock_storage,
        association_service=mock_assoc,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_pipeline_service] = lambda: pipeline_svc

    try:
        files = {"image": ("road_multi.jpg", valid_bytes, "image/jpeg")}
        data = {
            "latitude": "28.7041",
            "longitude": "77.1025",
        }
        response = client.post("/api/v1/pipeline/process-image", files=files, data=data)
        assert response.status_code == 200
        res = response.json()

        assert res["status"] == "success"
        assert res["detections_count"] == 3
        assert res["reports_created_count"] == 3
        assert len(res["results"]) == 3
        assert res["errors"] == []

        # Total uploads: 1 original + 3 crops = 4 calls
        assert mock_storage.upload_file.call_count == 4

        # Check all share the same original image_url
        orig_paths = {item["image_url"] for item in res["results"]}
        assert len(orig_paths) == 1

        # Check all have unique crop paths and distinct report IDs
        crop_paths = [item["crop_url"] for item in res["results"]]
        report_ids = [item["report_id"] for item in res["results"]]
        assert len(set(crop_paths)) == 3
        assert len(set(report_ids)) == 3
    finally:
        app.dependency_overrides.clear()


def test_pipeline_process_image_no_detections_returns_cleanly():
    """
    Test zero detections:
    Must handle gracefully without creating reports or uploading storage objects.
    """
    valid_bytes = _create_test_image()
    mock_db = MagicMock(spec=Session)

    mock_detector = MagicMock(spec=PotholeDetectorService)
    mock_detector.detect_from_bytes.return_value = _make_dummy_detection_response(count=0)

    mock_storage = MagicMock(spec=SupabaseStorageService)
    mock_assoc = MagicMock(spec=AssociationService)

    pipeline_svc = PipelineService(
        detector_service=mock_detector,
        storage_service=mock_storage,
        association_service=mock_assoc,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_pipeline_service] = lambda: pipeline_svc

    try:
        files = {"image": ("empty_road.jpg", valid_bytes, "image/jpeg")}
        data = {
            "latitude": "28.7041",
            "longitude": "77.1025",
        }
        response = client.post("/api/v1/pipeline/process-image", files=files, data=data)
        assert response.status_code == 200
        res = response.json()

        assert res["status"] == "no_detections"
        assert res["detections_count"] == 0
        assert res["reports_created_count"] == 0
        assert res["results"] == []
        assert res["errors"] == []

        mock_storage.upload_file.assert_not_called()
        mock_db.add.assert_not_called()
        mock_assoc.evaluate_and_associate.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_pipeline_process_image_invalid_image_payloads():
    """Test rejection of empty, corrupted, and oversized images."""
    data = {"latitude": "28.7041", "longitude": "77.1025"}

    # Empty file
    resp1 = client.post(
        "/api/v1/pipeline/process-image",
        files={"image": ("empty.jpg", b"", "image/jpeg")},
        data=data,
    )
    assert resp1.status_code == 400
    assert "empty" in resp1.json()["detail"].lower()

    # Corrupt / invalid magic bytes
    resp2 = client.post(
        "/api/v1/pipeline/process-image",
        files={"image": ("corrupt.jpg", b"not-a-valid-image", "image/jpeg")},
        data=data,
    )
    assert resp2.status_code == 400
    assert "format" in resp2.json()["detail"].lower()

    # Oversized (> 5MB)
    oversized = b"\xff\xd8\xff" + b"0" * (5 * 1024 * 1024 + 10)
    resp3 = client.post(
        "/api/v1/pipeline/process-image",
        files={"image": ("large.jpg", oversized, "image/jpeg")},
        data=data,
    )
    assert resp3.status_code == 400
    assert "maximum allowed size" in resp3.json()["detail"].lower()


def test_pipeline_process_image_invalid_coordinates():
    """Test rejection of out-of-bounds coordinates."""
    valid_bytes = _create_test_image()

    # Latitude out of bounds (> 90.0)
    resp1 = client.post(
        "/api/v1/pipeline/process-image",
        files={"image": ("road.jpg", valid_bytes, "image/jpeg")},
        data={"latitude": "95.0", "longitude": "77.1025"},
    )
    assert resp1.status_code == 422

    # Longitude out of bounds (> 180.0)
    resp2 = client.post(
        "/api/v1/pipeline/process-image",
        files={"image": ("road.jpg", valid_bytes, "image/jpeg")},
        data={"latitude": "28.7041", "longitude": "185.0"},
    )
    assert resp2.status_code == 422


def test_pipeline_process_image_invalid_observed_at_timestamp():
    """Test rejection of naive or malformed timestamps."""
    valid_bytes = _create_test_image()

    # Naive timestamp without timezone
    resp1 = client.post(
        "/api/v1/pipeline/process-image",
        files={"image": ("road.jpg", valid_bytes, "image/jpeg")},
        data={
            "latitude": "28.7041",
            "longitude": "77.1025",
            "observed_at": "2026-10-11T12:00:00",  # missing UTC 'Z' or offset
        },
    )
    assert resp1.status_code == 400
    assert "timezone-aware" in resp1.json()["detail"].lower()

    # Malformed string
    resp2 = client.post(
        "/api/v1/pipeline/process-image",
        files={"image": ("road.jpg", valid_bytes, "image/jpeg")},
        data={
            "latitude": "28.7041",
            "longitude": "77.1025",
            "observed_at": "invalid-datetime",
        },
    )
    assert resp2.status_code == 400


def test_pipeline_process_image_detector_failure_handling():
    """Ensure detector service timeouts or errors return HTTP 502/500 cleanly."""
    valid_bytes = _create_test_image()
    mock_detector = MagicMock(spec=PotholeDetectorService)
    mock_detector.detect_from_bytes.side_effect = DetectorUnavailableError("Upstream timeout")

    pipeline_svc = PipelineService(
        detector_service=mock_detector,
        storage_service=MagicMock(),
        association_service=MagicMock(),
    )

    app.dependency_overrides[get_pipeline_service] = lambda: pipeline_svc

    try:
        response = client.post(
            "/api/v1/pipeline/process-image",
            files={"image": ("road.jpg", valid_bytes, "image/jpeg")},
            data={"latitude": "28.7041", "longitude": "77.1025"},
        )
        assert response.status_code == 502
        assert "unavailable" in response.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()


def test_pipeline_process_image_storage_original_upload_failure():
    """Ensure storage upload failure on original image returns HTTP 502."""
    valid_bytes = _create_test_image()
    mock_detector = MagicMock(spec=PotholeDetectorService)
    mock_detector.detect_from_bytes.return_value = _make_dummy_detection_response(count=1)

    mock_storage = MagicMock(spec=SupabaseStorageService)
    mock_storage.upload_file.side_effect = StorageUploadError("Storage service unavailable")

    pipeline_svc = PipelineService(
        detector_service=mock_detector,
        storage_service=mock_storage,
        association_service=MagicMock(),
    )

    app.dependency_overrides[get_pipeline_service] = lambda: pipeline_svc

    try:
        response = client.post(
            "/api/v1/pipeline/process-image",
            files={"image": ("road.jpg", valid_bytes, "image/jpeg")},
            data={"latitude": "28.7041", "longitude": "77.1025"},
        )
        assert response.status_code == 502
        assert "upload" in response.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()


def test_pipeline_process_image_partial_success_multi_detection():
    """
    Test partial success where one detection succeeds and a second fails
    (e.g., crop upload failure). Verifies that the successful report is kept,
    failure is recorded, and status is 'partial_success'.
    """
    valid_bytes = _create_test_image()
    mock_db = MagicMock(spec=Session)

    mock_detector = MagicMock(spec=PotholeDetectorService)
    mock_detector.detect_from_bytes.return_value = _make_dummy_detection_response(count=2)

    mock_storage = MagicMock(spec=SupabaseStorageService)
    # First call (original image): succeeds
    # Second call (crop 0): succeeds
    # Third call (crop 1): fails
    mock_storage.upload_file.side_effect = [
        "reports/orig.jpg",
        "reports/crop0.jpg",
        StorageUploadError("Crop upload failed"),
    ]

    mock_assoc = MagicMock(spec=AssociationService)
    mock_assoc.evaluate_and_associate.side_effect = (
        lambda db, report_id: _make_dummy_association_response(report_id)
    )

    pipeline_svc = PipelineService(
        detector_service=mock_detector,
        storage_service=mock_storage,
        association_service=mock_assoc,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_pipeline_service] = lambda: pipeline_svc

    try:
        files = {"image": ("road.jpg", valid_bytes, "image/jpeg")}
        data = {"latitude": "28.7041", "longitude": "77.1025"}
        response = client.post("/api/v1/pipeline/process-image", files=files, data=data)
        assert response.status_code == 200
        res = response.json()

        assert res["status"] == "partial_success"
        assert res["detections_count"] == 2
        assert res["reports_created_count"] == 1
        assert len(res["results"]) == 2
        assert len(res["errors"]) == 1

        # Detection 0 succeeded
        assert res["results"][0]["report_id"] is not None
        assert res["results"][0]["error"] is None

        # Detection 1 failed
        assert res["results"][1]["report_id"] is None
        assert res["results"][1]["error"] is not None
        assert "Crop upload failed" in res["results"][1]["error"]
    finally:
        app.dependency_overrides.clear()


def test_pipeline_process_image_association_failure_after_report_creation():
    """
    Test scenario where report is successfully created and committed,
    but association evaluation encounters an unexpected error.
    The report must be preserved and the item error notes the association failure.
    """
    valid_bytes = _create_test_image()
    mock_db = MagicMock(spec=Session)

    mock_detector = MagicMock(spec=PotholeDetectorService)
    mock_detector.detect_from_bytes.return_value = _make_dummy_detection_response(count=1)

    mock_storage = MagicMock(spec=SupabaseStorageService)
    mock_storage.upload_file.side_effect = lambda object_path, **kwargs: object_path

    mock_assoc = MagicMock(spec=AssociationService)
    mock_assoc.evaluate_and_associate.side_effect = RuntimeError("Spatial index error")

    pipeline_svc = PipelineService(
        detector_service=mock_detector,
        storage_service=mock_storage,
        association_service=mock_assoc,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_pipeline_service] = lambda: pipeline_svc

    try:
        files = {"image": ("road.jpg", valid_bytes, "image/jpeg")}
        data = {"latitude": "28.7041", "longitude": "77.1025"}
        response = client.post("/api/v1/pipeline/process-image", files=files, data=data)
        assert response.status_code == 200
        res = response.json()

        # Status is partial_success due to the association error
        assert res["status"] == "partial_success"
        assert res["reports_created_count"] == 1
        assert len(res["results"]) == 1

        item = res["results"][0]
        assert item["report_id"] is not None  # Report was successfully created
        assert item["association"] is None
        assert item["error"] is not None
        assert "Association failed" in item["error"]
        assert len(res["errors"]) == 1
    finally:
        app.dependency_overrides.clear()


# ==============================================================================
# 3. Dashboard and Streaming Endpoint Tests
# ==============================================================================

def test_serve_dashboard_html():
    """Verify that the dashboard HTML endpoint returns 200 with HTML content."""
    response = client.get("/dashboard")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Urbanix Live Telemetry" in response.text
    assert "/api/v1/pipeline/process-image/stream" in response.text
    assert "detectionPreviewCard" in response.text
    assert "detectionCanvas" in response.text
    assert "renderBoundingBoxes" in response.text
    assert "detectionLegend" in response.text


def test_pipeline_stream_emits_ordered_events_single_detection():
    """
    Test that the streaming endpoint emits newline-delimited JSON events
    in the correct stage execution order for a single detection,
    and includes bounding box coordinate data in the detection completed event.
    """
    valid_bytes = _create_test_image()
    mock_db = MagicMock(spec=Session)

    mock_detector = MagicMock(spec=PotholeDetectorService)
    mock_detector.detect_from_bytes.return_value = _make_dummy_detection_response(count=1)

    mock_storage = MagicMock(spec=SupabaseStorageService)
    mock_storage.upload_file.side_effect = lambda object_path, **kwargs: object_path

    mock_assoc = MagicMock(spec=AssociationService)
    mock_assoc.evaluate_and_associate.side_effect = (
        lambda db, report_id: _make_dummy_association_response(report_id)
    )

    pipeline_svc = PipelineService(
        detector_service=mock_detector,
        storage_service=mock_storage,
        association_service=mock_assoc,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_pipeline_service] = lambda: pipeline_svc

    try:
        files = {"image": ("road_stream.jpg", valid_bytes, "image/jpeg")}
        data = {"latitude": "28.7041", "longitude": "77.1025"}
        response = client.post("/api/v1/pipeline/process-image/stream", files=files, data=data)
        assert response.status_code == 200
        assert "application/x-ndjson" in response.headers["content-type"]

        lines = [line.strip() for line in response.text.strip().split("\n") if line.strip()]
        events = [json.loads(line) for line in lines]

        # Verify event ordering
        stages_seen = [e["stage"] for e in events]
        assert stages_seen[0] == "pipeline"
        assert events[0]["status"] == "started"

        assert "validation" in stages_seen
        assert "detection" in stages_seen
        assert "storage_original" in stages_seen
        assert "crop_generation" in stages_seen
        assert "crop_upload" in stages_seen
        assert "report_creation" in stages_seen
        assert "association" in stages_seen

        # Verify detection completed event contains bounding boxes
        det_events = [e for e in events if e.get("stage") == "detection" and e.get("status") == "completed"]
        assert len(det_events) == 1
        det_data = det_events[0]["data"]
        assert det_data["detections_count"] == 1
        assert len(det_data["detections"]) == 1
        d0 = det_data["detections"][0]
        assert d0["detection_index"] == 0
        assert d0["confidence"] == 0.85
        assert d0["class_name"] == "pothole"
        assert d0["bounding_box"] == {"x": 10.0, "y": 15.0, "width": 30.0, "height": 25.0}
        assert d0["box_xyxy"] == {"x1": 10.0, "y1": 15.0, "x2": 40.0, "y2": 40.0}

        # Final event
        last_event = events[-1]
        assert last_event["stage"] == "pipeline"
        assert last_event["status"] == "completed"
        final_result = last_event["data"]["result"]
        assert final_result["status"] == "success"
        assert final_result["detections_count"] == 1
        assert final_result["reports_created_count"] == 1
        assert len(final_result["results"]) == 1
    finally:
        app.dependency_overrides.clear()


def test_pipeline_stream_multi_detection_progress():
    """
    Test that the streaming endpoint emits per-detection progress events
    for multiple detected potholes.
    """
    valid_bytes = _create_test_image()
    mock_db = MagicMock(spec=Session)

    mock_detector = MagicMock(spec=PotholeDetectorService)
    mock_detector.detect_from_bytes.return_value = _make_dummy_detection_response(count=2)

    mock_storage = MagicMock(spec=SupabaseStorageService)
    mock_storage.upload_file.side_effect = lambda object_path, **kwargs: object_path

    mock_assoc = MagicMock(spec=AssociationService)
    mock_assoc.evaluate_and_associate.side_effect = (
        lambda db, report_id: _make_dummy_association_response(report_id)
    )

    pipeline_svc = PipelineService(
        detector_service=mock_detector,
        storage_service=mock_storage,
        association_service=mock_assoc,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_pipeline_service] = lambda: pipeline_svc

    try:
        files = {"image": ("road_stream.jpg", valid_bytes, "image/jpeg")}
        data = {"latitude": "28.7041", "longitude": "77.1025"}
        response = client.post("/api/v1/pipeline/process-image/stream", files=files, data=data)
        assert response.status_code == 200

        lines = [line.strip() for line in response.text.strip().split("\n") if line.strip()]
        events = [json.loads(line) for line in lines]

        # Check detection event contains 2 bounding boxes
        det_events = [e for e in events if e.get("stage") == "detection" and e.get("status") == "completed"]
        assert len(det_events) == 1
        assert det_events[0]["data"]["detections_count"] == 2
        assert len(det_events[0]["data"]["detections"]) == 2
        assert det_events[0]["data"]["detections"][0]["detection_index"] == 0
        assert det_events[0]["data"]["detections"][1]["detection_index"] == 1

        # Check crop generation events for index 0 and 1
        crop_gen_events = [e for e in events if e.get("stage") == "crop_generation" and e.get("status") == "completed"]
        assert len(crop_gen_events) == 2
        assert crop_gen_events[0]["progress"]["detection_index"] == 0
        assert crop_gen_events[1]["progress"]["detection_index"] == 1

        # Check report creation events
        rep_events = [e for e in events if e.get("stage") == "report_creation" and e.get("status") == "completed"]
        assert len(rep_events) == 2

        # Check final payload
        last_event = events[-1]
        assert last_event["stage"] == "pipeline"
        assert last_event["status"] == "completed"
        assert last_event["data"]["result"]["reports_created_count"] == 2
    finally:
        app.dependency_overrides.clear()


def test_pipeline_stream_no_detections():
    """Test that zero detections emits detection completed and finishes without storage/reports."""
    valid_bytes = _create_test_image()
    mock_db = MagicMock(spec=Session)

    mock_detector = MagicMock(spec=PotholeDetectorService)
    mock_detector.detect_from_bytes.return_value = _make_dummy_detection_response(count=0)

    mock_storage = MagicMock(spec=SupabaseStorageService)
    mock_assoc = MagicMock(spec=AssociationService)

    pipeline_svc = PipelineService(
        detector_service=mock_detector,
        storage_service=mock_storage,
        association_service=mock_assoc,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_pipeline_service] = lambda: pipeline_svc

    try:
        files = {"image": ("empty.jpg", valid_bytes, "image/jpeg")}
        data = {"latitude": "28.7041", "longitude": "77.1025"}
        response = client.post("/api/v1/pipeline/process-image/stream", files=files, data=data)
        assert response.status_code == 200

        lines = [line.strip() for line in response.text.strip().split("\n") if line.strip()]
        events = [json.loads(line) for line in lines]

        # Verify detection completed event has empty detections list
        det_events = [e for e in events if e.get("stage") == "detection" and e.get("status") == "completed"]
        assert len(det_events) == 1
        assert det_events[0]["data"]["detections_count"] == 0
        assert det_events[0]["data"]["detections"] == []

        stages = [e["stage"] for e in events]
        assert "storage_original" not in stages
        assert "crop_upload" not in stages
        assert "report_creation" not in stages

        last_event = events[-1]
        assert last_event["stage"] == "pipeline"
        assert last_event["status"] == "completed"
        assert last_event["data"]["result"]["status"] == "no_detections"
    finally:
        app.dependency_overrides.clear()


def test_pipeline_stream_bounding_box_coordinate_scaling_and_normalization():
    """
    Test that detection bounding boxes contain valid coordinates
    that can be normalized and scaled against image boundaries.
    """
    valid_bytes = _create_test_image(size=(640, 480))
    mock_db = MagicMock(spec=Session)

    mock_detector = MagicMock(spec=PotholeDetectorService)
    mock_resp = DetectionResponse(
        potholes_count=2,
        detections=[
            DetectedPothole(
                class_name="pothole",
                class_id=0,
                confidence=0.92,
                bounding_box=DetectionBoundingBox(x=64.0, y=48.0, width=128.0, height=96.0),
                box_xyxy=BoxXYXY(x1=64.0, y1=48.0, x2=192.0, y2=144.0),
            ),
            DetectedPothole(
                class_name="pothole",
                class_id=0,
                confidence=0.88,
                bounding_box=DetectionBoundingBox(x=300.0, y=200.0, width=80.0, height=60.0),
                box_xyxy=BoxXYXY(x1=300.0, y1=200.0, x2=380.0, y2=260.0),
            ),
        ],
        model_version="yolo-v8s-urbanix",
        image_shape=[480, 640],
    )
    mock_detector.detect_from_bytes.return_value = mock_resp

    mock_storage = MagicMock(spec=SupabaseStorageService)
    mock_storage.upload_file.side_effect = lambda object_path, **kwargs: object_path

    mock_assoc = MagicMock(spec=AssociationService)
    mock_assoc.evaluate_and_associate.side_effect = (
        lambda db, report_id: _make_dummy_association_response(report_id)
    )

    pipeline_svc = PipelineService(
        detector_service=mock_detector,
        storage_service=mock_storage,
        association_service=mock_assoc,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_pipeline_service] = lambda: pipeline_svc

    try:
        files = {"image": ("test_res.jpg", valid_bytes, "image/jpeg")}
        data = {"latitude": "28.7041", "longitude": "77.1025"}
        response = client.post("/api/v1/pipeline/process-image/stream", files=files, data=data)
        assert response.status_code == 200

        lines = [line.strip() for line in response.text.strip().split("\n") if line.strip()]
        events = [json.loads(line) for line in lines]

        det_events = [e for e in events if e.get("stage") == "detection" and e.get("status") == "completed"]
        assert len(det_events) == 1
        data_payload = det_events[0]["data"]
        assert data_payload["image_shape"] == [480, 640]
        assert len(data_payload["detections"]) == 2

        # Verify normalization math
        img_h, img_w = data_payload["image_shape"]
        det1 = data_payload["detections"][0]
        norm_x1 = det1["box_xyxy"]["x1"] / img_w
        norm_y1 = det1["box_xyxy"]["y1"] / img_h
        norm_x2 = det1["box_xyxy"]["x2"] / img_w
        norm_y2 = det1["box_xyxy"]["y2"] / img_h
        assert 0.0 <= norm_x1 < norm_x2 <= 1.0
        assert 0.0 <= norm_y1 < norm_y2 <= 1.0
        assert abs(norm_x1 - 0.1) < 1e-3
        assert abs(norm_y1 - 0.1) < 1e-3
    finally:
        app.dependency_overrides.clear()


def test_pipeline_stream_validation_error():
    """Test that validation error emits error event and closes cleanly."""
    files = {"image": ("bad.jpg", b"corrupt-data", "image/jpeg")}
    data = {"latitude": "28.7041", "longitude": "77.1025"}
    response = client.post("/api/v1/pipeline/process-image/stream", files=files, data=data)
    assert response.status_code == 200

    lines = [line.strip() for line in response.text.strip().split("\n") if line.strip()]
    events = [json.loads(line) for line in lines]

    error_events = [e for e in events if e.get("type") == "error"]
    assert len(error_events) >= 1
    assert error_events[0]["stage"] == "validation"
    assert "format" in error_events[0]["message"].lower()


def test_pipeline_stream_detector_failure():
    """Test that detector failure emits error event and closes cleanly."""
    valid_bytes = _create_test_image()
    mock_detector = MagicMock(spec=PotholeDetectorService)
    mock_detector.detect_from_bytes.side_effect = DetectorUnavailableError("Timeout")

    pipeline_svc = PipelineService(
        detector_service=mock_detector,
        storage_service=MagicMock(),
        association_service=MagicMock(),
    )

    app.dependency_overrides[get_pipeline_service] = lambda: pipeline_svc

    try:
        files = {"image": ("road.jpg", valid_bytes, "image/jpeg")}
        data = {"latitude": "28.7041", "longitude": "77.1025"}
        response = client.post("/api/v1/pipeline/process-image/stream", files=files, data=data)
        assert response.status_code == 200

        lines = [line.strip() for line in response.text.strip().split("\n") if line.strip()]
        events = [json.loads(line) for line in lines]

        error_events = [e for e in events if e.get("type") == "error"]
        assert len(error_events) >= 1
        assert error_events[0]["stage"] == "detection"
        assert "unavailable" in error_events[0]["message"].lower()
    finally:
        app.dependency_overrides.clear()


def test_pipeline_stream_storage_failure():
    """Test that storage upload failure emits error event and closes cleanly."""
    valid_bytes = _create_test_image()
    mock_detector = MagicMock(spec=PotholeDetectorService)
    mock_detector.detect_from_bytes.return_value = _make_dummy_detection_response(count=1)

    mock_storage = MagicMock(spec=SupabaseStorageService)
    mock_storage.upload_file.side_effect = StorageUploadError("Storage down")

    pipeline_svc = PipelineService(
        detector_service=mock_detector,
        storage_service=mock_storage,
        association_service=MagicMock(),
    )

    app.dependency_overrides[get_pipeline_service] = lambda: pipeline_svc

    try:
        files = {"image": ("road.jpg", valid_bytes, "image/jpeg")}
        data = {"latitude": "28.7041", "longitude": "77.1025"}
        response = client.post("/api/v1/pipeline/process-image/stream", files=files, data=data)
        assert response.status_code == 200

        lines = [line.strip() for line in response.text.strip().split("\n") if line.strip()]
        events = [json.loads(line) for line in lines]

        error_events = [e for e in events if e.get("type") == "error"]
        assert len(error_events) >= 1
        assert error_events[0]["stage"] == "storage_original"
        assert "storage" in error_events[0]["message"].lower()
    finally:
        app.dependency_overrides.clear()


def test_pipeline_stream_partial_success():
    """Test multi-detection streaming with partial failure on second crop."""
    valid_bytes = _create_test_image()
    mock_db = MagicMock(spec=Session)

    mock_detector = MagicMock(spec=PotholeDetectorService)
    mock_detector.detect_from_bytes.return_value = _make_dummy_detection_response(count=2)

    mock_storage = MagicMock(spec=SupabaseStorageService)
    # original succeeds, crop 0 succeeds, crop 1 fails
    mock_storage.upload_file.side_effect = [
        "reports/orig.jpg",
        "reports/crop0.jpg",
        StorageUploadError("Crop 1 upload failed"),
    ]

    mock_assoc = MagicMock(spec=AssociationService)
    mock_assoc.evaluate_and_associate.side_effect = (
        lambda db, report_id: _make_dummy_association_response(report_id)
    )

    pipeline_svc = PipelineService(
        detector_service=mock_detector,
        storage_service=mock_storage,
        association_service=mock_assoc,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_pipeline_service] = lambda: pipeline_svc

    try:
        files = {"image": ("road.jpg", valid_bytes, "image/jpeg")}
        data = {"latitude": "28.7041", "longitude": "77.1025"}
        response = client.post("/api/v1/pipeline/process-image/stream", files=files, data=data)
        assert response.status_code == 200

        lines = [line.strip() for line in response.text.strip().split("\n") if line.strip()]
        events = [json.loads(line) for line in lines]

        last_event = events[-1]
        assert last_event["stage"] == "pipeline"
        assert last_event["status"] == "completed"
        final_result = last_event["data"]["result"]
        assert final_result["status"] == "partial_success"
        assert final_result["reports_created_count"] == 1
    finally:
        app.dependency_overrides.clear()

