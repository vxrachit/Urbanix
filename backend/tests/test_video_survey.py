from __future__ import annotations

import os
from pathlib import Path
import tempfile
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

import cv2
from fastapi.testclient import TestClient
import httpx
import numpy as np
import pytest

from app.db.session import get_db
from app.main import app
from app.schemas.association import ReportAssociationResponse
from app.services.remote_detector import (
    RemoteDetectorAuthError,
    RemoteDetectorClient,
    RemoteDetectorOfflineError,
)
from app.services.video_service import VideoSurveyService, compute_severity
from app.services.video_sync import (
    VideoSyncError,
    compute_frame_stride,
    interpolate_gps_for_frames,
    parse_telemetry_csv,
)

client = TestClient(app)


def _make_synthetic_mp4_bytes(num_frames: int = 10, fps: float = 10.0, width: int = 320, height: int = 240) -> bytes:
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
        tmp_path = tmp.name

    try:
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(tmp_path, fourcc, fps, (width, height))
        for i in range(num_frames):
            frame = np.full((height, width, 3), fill_value=(i * 20) % 255, dtype=np.uint8)
            writer.write(frame)
        writer.release()
        return Path(tmp_path).read_bytes()
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


# ==============================================================================
# 1. TELEMETRY & INTERPOLATION UNIT TESTS
# ==============================================================================

def test_parse_telemetry_csv_filters_outliers_and_sorts():
    csv_data = (
        "elapsed_ms,timestamp_utc_ms,latitude,longitude,accuracy_m,speed_mps\n"
        "2000,1700000002000,27.500000,77.600000,5.0,10.0\n"
        "1000,1700000001000,27.495000,77.595000,45.0,10.0\n"  # outlier > 25m
        "0,1700000000000,27.490000,77.590000,4.0,10.0\n"
    ).encode("utf-8")

    points = parse_telemetry_csv(csv_data)
    assert len(points) == 2
    assert points[0].elapsed_ms == 0.0
    assert points[1].elapsed_ms == 2000.0


def test_parse_telemetry_csv_fallback_when_all_exceed_25m():
    csv_data = (
        "elapsed_ms,timestamp_utc_ms,latitude,longitude,accuracy_m,speed_mps\n"
        "0,1700000000000,27.490000,77.590000,40.0,10.0\n"
        "1000,1700000001000,27.500000,77.600000,50.0,10.0\n"
    ).encode("utf-8")

    points = parse_telemetry_csv(csv_data)
    assert len(points) == 2


def test_parse_telemetry_csv_rejects_missing_columns():
    csv_data = b"elapsed_ms,latitude,longitude\n0,27.5,77.6\n"
    with pytest.raises(VideoSyncError, match="missing required columns"):
        parse_telemetry_csv(csv_data)


def test_compute_frame_stride_and_interpolate_gps():
    assert compute_frame_stride(native_fps=30.0, sample_fps=5.0) == 6
    assert compute_frame_stride(native_fps=10.0, sample_fps=30.0) == 1

    csv_data = (
        "elapsed_ms,timestamp_utc_ms,latitude,longitude,accuracy_m,speed_mps\n"
        "0,1700000000000,27.000000,77.000000,3.0,10.0\n"
        "1000,1700000001000,28.000000,78.000000,3.0,10.0\n"
    ).encode("utf-8")
    points = parse_telemetry_csv(csv_data)

    # At 10 FPS, frame 5 is at elapsed_ms = 500.0 -> midpoint (27.5, 77.5)
    interpolated = interpolate_gps_for_frames([0, 5, 10], native_fps=10.0, telemetry=points)
    assert len(interpolated) == 3
    assert interpolated[1].elapsed_ms == pytest.approx(500.0)
    assert interpolated[1].latitude == pytest.approx(27.5)
    assert interpolated[1].longitude == pytest.approx(77.5)
    assert interpolated[1].timestamp_utc_ms == pytest.approx(1700000000500.0)


def test_compute_severity_tiers():
    # Frame 100x100 = 10,000 area
    assert compute_severity([0, 0, 10, 10], 100, 100) == "LOW"      # 1%
    assert compute_severity([0, 0, 20, 10], 100, 100) == "MEDIUM"   # 2%
    assert compute_severity([0, 0, 30, 20], 100, 100) == "HIGH"     # 6%


# ==============================================================================
# 2. REMOTE DETECTOR CLIENT TESTS
# ==============================================================================

@pytest.mark.anyio
async def test_remote_detector_health_offline_raises():
    client_obj = RemoteDetectorClient(
        infer_url="https://web.vxrachit.is-a.dev/infer/batch",
        health_url="https://web.vxrachit.is-a.dev/health",
        api_key="secret-key",
    )
    with patch("httpx.AsyncClient.get", side_effect=httpx.ConnectError("Connection refused")):
        with pytest.raises(RemoteDetectorOfflineError, match="Local GPU inference node offline"):
            await client_obj.check_health()


@pytest.mark.anyio
async def test_remote_detector_infer_batch_sends_api_key_and_parses_response():
    client_obj = RemoteDetectorClient(
        infer_url="https://web.vxrachit.is-a.dev/infer/batch",
        health_url="https://web.vxrachit.is-a.dev/health",
        api_key="secret-key",
    )
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "model": "urbanix_yolo11m_832",
        "inference_ms_total": 42.5,
        "results": [{"frame_index": 0, "detections": []}],
    }

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=mock_resp) as mock_post:
        res = await client_obj.infer_batch([b"fake-jpg-1", b"fake-jpg-2"], conf=0.378, imgsz=832)
        assert res["model"] == "urbanix_yolo11m_832"
        assert res["inference_ms_total"] == 42.5
        call_kwargs = mock_post.call_args.kwargs
        assert call_kwargs["headers"]["X-API-Key"] == "secret-key"
        assert len(call_kwargs["files"]) == 2


# ==============================================================================
# 3. VIDEO SURVEY SERVICE & ENDPOINT INTEGRATION TESTS
# ==============================================================================

@pytest.mark.anyio
async def test_video_survey_service_end_to_end(tmp_path: Path):
    video_bytes = _make_synthetic_mp4_bytes(num_frames=6, fps=10.0)
    telemetry_bytes = (
        "elapsed_ms,timestamp_utc_ms,latitude,longitude,accuracy_m,speed_mps\n"
        "0,1700000000000,27.492000,77.673000,4.0,8.0\n"
        "1000,1700000001000,27.492500,77.673500,4.0,8.0\n"
    ).encode("utf-8")

    mock_remote = MagicMock(spec=RemoteDetectorClient)
    mock_remote.check_health = AsyncMock(return_value={"status": "ok"})
    # sample_fps=5.0 on 10 FPS video -> stride=2 -> 3 sampled frames (0, 2, 4)
    mock_remote.infer_batch = AsyncMock(
        return_value={
            "model": "urbanix_yolo11m_832",
            "inference_ms_total": 30.0,
            "results": [
                {
                    "frame_index": 0,
                    "detections": [
                        {"bbox_xyxy": [20, 20, 120, 120], "confidence": 0.85, "class_id": 0, "class_name": "pothole"}
                    ],
                },
                {
                    "frame_index": 1,
                    "detections": [
                        {"bbox_xyxy": [22, 22, 122, 122], "confidence": 0.88, "class_id": 0, "class_name": "pothole"}
                    ],
                },
                {
                    "frame_index": 2,
                    "detections": [
                        {"bbox_xyxy": [10, 10, 40, 40], "confidence": 0.72, "class_id": 0, "class_name": "pothole"}
                    ],
                },
            ],
        }
    )

    mock_db = MagicMock()
    mock_db.execute.return_value.all.return_value = []
    # Pair 1: det 1 vs det 0 -> same; det 2 vs det 0 -> different; det 2 vs det 1 -> different
    pair_returns = [
        ("same", 0.92, "high_spatial_and_visual_match", 0.95, 0.99),
        ("different", 0.25, "visual_contradiction", 0.90, 0.99),
        ("different", 0.25, "visual_contradiction", 0.90, 0.99),
    ]

    service = VideoSurveyService(
        remote_detector=mock_remote,
        storage_service=None,
        batch_size=12,
        logs_dir=tmp_path,
        local_surveys_dir=tmp_path / "local_surveys",
    )

    with patch(
        "app.services.video_service.AssociationService.evaluate_pair_evidence",
        side_effect=pair_returns,
    ):
        resp = await service.process_video_survey(
            db=mock_db,
            video_bytes=video_bytes,
            telemetry_bytes=telemetry_bytes,
            sample_fps=5.0,
        )

    assert resp.inference_node == "local_gpu_tunnel"
    assert resp.total_frames_sampled == 3
    assert resp.raw_detections == 3
    assert resp.unique_canonical_potholes == 2
    assert resp.duplicate_suppression_rate == pytest.approx(round(1.0 - 2 / 3, 4))
    assert len(resp.canonical_incidents) == 2

    # Verify annotated video, metrics CSV, and local survey frames/crops were created
    assert (tmp_path / f"annotated_{resp.survey_id}.mp4").exists()
    assert (tmp_path / "video_survey_metrics.csv").exists()
    assert (tmp_path / "local_surveys" / resp.survey_id / "frames").exists()
    assert (tmp_path / "local_surveys" / resp.survey_id / "crops").exists()


def test_video_survey_endpoint_returns_503_when_tunnel_offline():
    mock_db = MagicMock()
    app.dependency_overrides[get_db] = lambda: mock_db

    with patch(
        "app.services.remote_detector.RemoteDetectorClient.check_health",
        new_callable=AsyncMock,
        side_effect=RemoteDetectorOfflineError("Local GPU inference node offline"),
    ):
        resp = client.post(
            "/api/v1/reports/video-survey",
            files={
                "video": ("road.mp4", b"fake-mp4-bytes", "video/mp4"),
                "telemetry": (
                    "telemetry.csv",
                    b"elapsed_ms,timestamp_utc_ms,latitude,longitude,accuracy_m,speed_mps\n0,1700000000000,27.5,77.6,3.0,5.0\n",
                    "text/csv",
                ),
            },
            data={"user_id": "anonymous", "sample_fps": "5.0"},
        )

    app.dependency_overrides.pop(get_db, None)
    assert resp.status_code == 503
    assert "Local GPU inference node offline" in resp.json()["detail"]
