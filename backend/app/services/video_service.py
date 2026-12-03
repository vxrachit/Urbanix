from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
import math
import os
from pathlib import Path
import tempfile
import time
from typing import Any
import uuid

import cv2
from geoalchemy2 import Geography, Geometry
from geoalchemy2.elements import WKTElement
import numpy as np
from sqlalchemy import cast, func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.pothole import Pothole
from app.db.models.report import Report
from app.schemas.video_survey import (
    CanonicalIncidentItem,
    DetectedFrameItem,
    FrameDetectionBox,
    LatencyBreakdownMs,
    VideoSurveyResponse,
)
from app.services.association import AssociationService
from app.services.visual_similarity import VisualSimilarityService
from app.services.remote_detector import (
    RemoteDetectorClient,
    get_remote_detector_client,
)
from app.services.storage import (
    StorageConfigurationError,
    StorageServiceError,
    SupabaseStorageService,
    get_storage_service,
)
from app.services.video_sync import (
    SampledFrameGPS,
    VideoSyncError,
    compute_frame_stride,
    interpolate_gps_for_frames,
    parse_telemetry_csv,
)

logger = logging.getLogger(__name__)

_SEVERITY_RANK = {"LOW": 1, "MEDIUM": 2, "HIGH": 3}
_GLOBAL_MISSING_PATHS: set[str] = set()


class VideoSurveyError(Exception):
    """Base exception for video survey processing errors."""
    pass


def compute_severity(bbox_xyxy: list[float], frame_width: int, frame_height: int) -> str:
    """Computes pothole severity (LOW / MEDIUM / HIGH) from normalized bounding-box area ratio."""
    if len(bbox_xyxy) != 4 or frame_width <= 0 or frame_height <= 0:
        return "LOW"
    x1, y1, x2, y2 = bbox_xyxy
    box_area = max(0.0, float(x2 - x1)) * max(0.0, float(y2 - y1))
    frame_area = float(frame_width * frame_height)
    ratio = box_area / max(1.0, frame_area)
    if ratio >= 0.05:
        return "HIGH"
    if ratio >= 0.015:
        return "MEDIUM"
    return "LOW"


class _SurveyStorageProxy:
    """
    Hybrid local-disk + Supabase Storage proxy for Video Survey frames & crops:
    - Saves all video survey frames and crops locally under `local_surveys/<survey_id>/`
      (zero Supabase Storage upload latency or quota usage).
    - Reads `local_surveys/...` crops directly from RAM cache or local disk (<0.5ms).
    - Falls back to Supabase Storage only for non-local paths (e.g. single-photo `reports/...`
      stored in Supabase Storage) so video detections can still match against Android photo reports.
    """

    def __init__(
        self,
        inner: SupabaseStorageService | None,
        local_base_dir: Path | None = None,
    ) -> None:
        self._inner = inner
        self._local_base_dir = local_base_dir or Path("local_surveys")
        self._cache: dict[str, bytes] = {}
        self._missing_paths: set[str] = set()
        self._storage_available = inner is not None

    def save_local_file(self, object_path: str, data: bytes) -> str:
        """Writes frame/crop bytes to local disk and caches in RAM."""
        self._cache[object_path] = data
        try:
            # object_path is like "local_surveys/<survey_id>/crops/<id>.jpg"
            rel = object_path
            prefix = "local_surveys/"
            if rel.startswith(prefix):
                rel = rel[len(prefix):]
            target_path = self._local_base_dir / rel
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_bytes(data)
        except OSError as exc:
            logger.warning("Failed to write local survey file %s: %s", object_path, exc)
        return object_path

    def download_file(self, object_path: str) -> bytes:
        if object_path in self._cache:
            return self._cache[object_path]
        if object_path in self._missing_paths or object_path in _GLOBAL_MISSING_PATHS:
            raise StorageConfigurationError(f"Cached missing object: {object_path}")

        # 1. Local disk lookup for local_surveys/ paths (zero network I/O)
        if object_path.startswith("local_surveys/"):
            rel = object_path[len("local_surveys/"):]
            local_path = self._local_base_dir / rel
            if local_path.exists():
                data = local_path.read_bytes()
                self._cache[object_path] = data
                return data
            self._missing_paths.add(object_path)
            if len(_GLOBAL_MISSING_PATHS) < 5000:
                _GLOBAL_MISSING_PATHS.add(object_path)
            raise StorageConfigurationError(f"Local survey file not found: {local_path}")

        # 2. Supabase Storage lookup (for single-photo reports/ or legacy remote objects)
        if self._inner is not None and self._storage_available:
            try:
                data = self._inner.download_file(object_path)
                self._cache[object_path] = data
                return data
            except StorageServiceError:
                self._missing_paths.add(object_path)
                if len(_GLOBAL_MISSING_PATHS) < 5000:
                    _GLOBAL_MISSING_PATHS.add(object_path)
                raise

        self._missing_paths.add(object_path)
        if len(_GLOBAL_MISSING_PATHS) < 5000:
            _GLOBAL_MISSING_PATHS.add(object_path)
        raise StorageConfigurationError("Object not in survey cache and storage is unavailable.")


def _haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


@dataclass
class _CandidateRecord:
    report: Report
    latitude: float
    longitude: float
    phash: int | None
    pothole_id: uuid.UUID | None


@dataclass
class _IncidentAccumulator:
    pothole_id: str
    latitude: float
    longitude: float
    confidence: float
    severity: str
    observation_count: int
    first_seen_ms: int
    last_seen_ms: int
    is_new_incident: bool
    last_seen_dt: datetime
    best_confidence: float = -1.0
    best_bbox: dict[str, int] | None = None
    best_annotated_frame_url: str | None = None
    best_raw_frame_url: str | None = None
    best_crop_url: str | None = None


class VideoSurveyService:
    """
    Orchestrates synchronized Video + 1-Hz GPS Telemetry survey processing:
    1. Probes remote GPU tunnel health (503 if offline)
    2. Parses & outlier-filters telemetry.csv
    3. Samples video frames at sample_fps and linearly interpolates GPS per frame
    4. Streams batches of frames to the offloaded YOLO11m GPU worker
    5. Runs Spatial-Temporal-Visual Duplicate Association & canonical pothole clustering
    6. Saves annotated debug video & appends journal metrics CSV
    """

    def __init__(
        self,
        remote_detector: RemoteDetectorClient | None = None,
        storage_service: SupabaseStorageService | None = None,
        batch_size: int | None = None,
        logs_dir: str | Path = "logs",
        local_surveys_dir: str | Path = "local_surveys",
    ) -> None:
        self.remote_detector = remote_detector or get_remote_detector_client()
        self.storage_service = storage_service
        self.batch_size = batch_size if batch_size is not None else settings.VIDEO_INFER_BATCH_SIZE
        self.logs_dir = Path(logs_dir)
        self.local_surveys_dir = Path(local_surveys_dir)

    def _get_storage_service(self) -> SupabaseStorageService | None:
        if self.storage_service is not None:
            return self.storage_service
        try:
            return get_storage_service()
        except Exception:
            return None

    async def process_video_survey(
        self,
        db: Session,
        video_bytes: bytes,
        telemetry_bytes: bytes,
        user_id: uuid.UUID | None = None,
        sample_fps: float = 5.0,
        save_annotated_video: bool = True,
    ) -> VideoSurveyResponse:
        pipeline_t0 = time.perf_counter()
        survey_id = f"srv_{uuid.uuid4().hex[:6]}"

        if not video_bytes:
            raise VideoSurveyError("Uploaded video file is empty.")
        if sample_fps <= 0 or sample_fps > 60.0:
            raise VideoSurveyError("sample_fps must be between 0 and 60.")

        # 1. Probe local GPU inference tunnel before processing
        await self.remote_detector.check_health()

        # 2. Parse telemetry CSV
        telemetry = parse_telemetry_csv(telemetry_bytes)

        # 3. Write video bytes to temporary file for OpenCV VideoCapture
        tmp_video_path: str | None = None
        cap: cv2.VideoCapture | None = None
        writer: cv2.VideoWriter | None = None

        try:
            with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp_file:
                tmp_file.write(video_bytes)
                tmp_video_path = tmp_file.name

            cap = cv2.VideoCapture(tmp_video_path)
            if not cap.isOpened():
                raise VideoSurveyError("Failed to open uploaded .mp4 video stream.")

            native_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            if native_fps <= 0:
                native_fps = 30.0
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            frame_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            frame_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)

            stride = compute_frame_stride(native_fps=native_fps, sample_fps=sample_fps)

            # Collect sampled frame indices and raw BGR frames in streaming batches
            storage_proxy = _SurveyStorageProxy(
                self._get_storage_service(),
                local_base_dir=self.local_surveys_dir,
            )
            vis_service = VisualSimilarityService()
            assoc_service = AssociationService(
                storage_service=storage_proxy,  # type: ignore[arg-type]
                visual_similarity_service=vis_service,
            )

            # Pre-fetch existing nearby reports ONCE before the frame loop (1 SQL query total)
            candidate_pool: list[_CandidateRecord] = []
            try:
                lats = [p.latitude for p in telemetry]
                lons = [p.longitude for p in telemetry]
                center_lat = (min(lats) + max(lats)) / 2.0
                center_lon = (min(lons) + max(lons)) / 2.0
                track_radius = max(
                    _haversine_meters(center_lat, center_lon, p.latitude, p.longitude)
                    for p in telemetry
                )
                search_radius = track_radius + assoc_service.max_distance_meters + 10.0
                center_geog = cast(func.ST_SetSRID(func.ST_MakePoint(center_lon, center_lat), 4326), Geography)
                min_t = datetime.fromtimestamp(telemetry[0].timestamp_utc_ms / 1000.0, tz=timezone.utc) - timedelta(
                    seconds=assoc_service.max_time_delta_seconds
                )
                prefetch_stmt = (
                    select(
                        Report,
                        func.ST_Y(cast(Report.location, Geometry)).label("lat"),
                        func.ST_X(cast(Report.location, Geometry)).label("lon"),
                    )
                    .where(
                        Report.location.is_not(None),
                        Report.observed_at >= min_t,
                        func.ST_DWithin(Report.location, center_geog, search_radius),
                    )
                    .limit(500)
                )
                rows = db.execute(prefetch_stmt).all()
                for row_rep, r_lat, r_lon in rows:
                    if r_lat is None or r_lon is None:
                        continue
                    r_phash = None
                    if row_rep.crop_url and row_rep.crop_url.startswith("local_surveys/"):
                        try:
                            c_bytes = storage_proxy.download_file(row_rep.crop_url)
                            r_phash = vis_service.compute_phash(c_bytes)
                        except Exception:
                            r_phash = None
                    candidate_pool.append(
                        _CandidateRecord(
                            report=row_rep,
                            latitude=float(r_lat),
                            longitude=float(r_lon),
                            phash=r_phash,
                            pothole_id=row_rep.pothole_id,
                        )
                    )
                print(
                    f"[VideoSurvey {survey_id}] Pre-fetched {len(candidate_pool)} nearby historical reports in 1 query.",
                    flush=True,
                )
            except Exception as exc:
                logger.debug("Prefetch skipped or empty (%s); continuing with in-survey clustering.", exc)

            new_potholes_to_insert: list[Pothole] = []
            new_reports_to_insert: list[Report] = []
            existing_pothole_updates: dict[uuid.UUID, tuple[datetime, int]] = {}

            if save_annotated_video and frame_width > 0 and frame_height > 0:
                self.logs_dir.mkdir(parents=True, exist_ok=True)
                annotated_path = self.logs_dir / f"annotated_{survey_id}.mp4"
                fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                writer = cv2.VideoWriter(
                    str(annotated_path),
                    fourcc,
                    min(sample_fps, native_fps),
                    (frame_width, frame_height),
                )

            sampled_count = 0
            raw_detections = 0
            total_remote_yolo_ms = 0.0
            total_association_ms = 0.0
            association_count = 0
            incidents: dict[str, _IncidentAccumulator] = {}
            detected_frames: list[DetectedFrameItem] = []

            batch_frames_bgr: list[np.ndarray] = []
            batch_frames_jpeg: list[bytes] = []
            batch_frame_indices: list[int] = []

            async def _flush_batch() -> None:
                nonlocal raw_detections, total_remote_yolo_ms, total_association_ms, association_count
                if not batch_frames_jpeg:
                    return

                gps_list = interpolate_gps_for_frames(
                    frame_indices=batch_frame_indices,
                    native_fps=native_fps,
                    telemetry=telemetry,
                )

                infer_res = await self.remote_detector.infer_batch(
                    frames_jpeg=batch_frames_jpeg,
                    conf=settings.VIDEO_INFER_CONF,
                    imgsz=settings.VIDEO_INFER_IMGSZ,
                )
                total_remote_yolo_ms += float(infer_res.get("inference_ms_total", 0.0))
                frame_results = infer_res.get("results", [])

                results_by_idx = {
                    int(item.get("frame_index", i)): item.get("detections", [])
                    for i, item in enumerate(frame_results)
                }

                for local_idx, (bgr_img, jpeg_bytes, gps_info) in enumerate(
                    zip(batch_frames_bgr, batch_frames_jpeg, gps_list)
                ):
                    h, w = bgr_img.shape[:2]
                    detections = results_by_idx.get(local_idx, [])
                    # Always prepare annotated_img if we have detections (for dashboard frame snapshots) or video writer
                    annotated_img = bgr_img.copy() if (writer is not None or detections) else None
                    source_image_id = uuid.uuid4()
                    frame_filename = f"frame_{gps_info.frame_index:06d}.jpg"

                    if detections:
                        orig_path = f"local_surveys/{survey_id}/frames/{frame_filename}"
                        storage_proxy.save_local_file(orig_path, jpeg_bytes)
                        raw_frame_api_url = f"/api/v1/reports/video-survey/{survey_id}/frames/{frame_filename}"
                        ann_frame_api_url = f"/api/v1/reports/video-survey/{survey_id}/annotated-frames/{frame_filename}"
                    else:
                        orig_path = None
                        raw_frame_api_url = None
                        ann_frame_api_url = None

                    observed_dt = datetime.fromtimestamp(
                        gps_info.timestamp_utc_ms / 1000.0, tz=timezone.utc
                    )
                    used_pothole_ids_in_frame: set[uuid.UUID] = set()
                    frame_boxes: list[FrameDetectionBox] = []

                    for det_idx, det in enumerate(detections):
                        raw_detections += 1
                        bbox = [float(v) for v in det.get("bbox_xyxy", [0, 0, 0, 0])]
                        conf = float(det.get("confidence", 0.0))
                        severity = compute_severity(bbox, w, h)

                        x1 = max(0, min(w - 1, int(round(bbox[0]))))
                        y1 = max(0, min(h - 1, int(round(bbox[1]))))
                        x2 = max(x1 + 1, min(w, int(round(bbox[2]))))
                        y2 = max(y1 + 1, min(h, int(round(bbox[3]))))

                        crop_bgr = bgr_img[y1:y2, x1:x2]
                        ok, crop_buf = cv2.imencode(".jpg", crop_bgr, [cv2.IMWRITE_JPEG_QUALITY, 90])
                        crop_bytes = crop_buf.tobytes() if ok else b""

                        report_id = uuid.uuid4()
                        crop_path = f"local_surveys/{survey_id}/crops/{report_id}.jpg"
                        if crop_bytes:
                            storage_proxy.save_local_file(crop_path, crop_bytes)

                        loc = WKTElement(f"POINT({gps_info.longitude} {gps_info.latitude})", srid=4326)
                        report = Report(
                            id=report_id,
                            pothole_id=None,
                            user_id=user_id,
                            source_image_id=source_image_id,
                            detection_index=det_idx,
                            observed_at=observed_dt,
                            location=loc,
                            detection_confidence=conf,
                            bounding_box={
                                "x": x1,
                                "y": y1,
                                "width": x2 - x1,
                                "height": y2 - y1,
                            },
                            image_url=orig_path,
                            crop_url=crop_path if crop_bytes else None,
                            model_version=str(infer_res.get("model", "urbanix_yolo11m_832")),
                        )

                        # In-memory spatial-temporal-visual association (0ms DB latency)
                        assoc_t0 = time.perf_counter()
                        det_phash = vis_service.compute_phash(crop_bytes) if crop_bytes else None

                        nearby_matches: list[tuple[float, _CandidateRecord]] = []
                        for cand_rec in candidate_pool:
                            if cand_rec.report.source_image_id == source_image_id:
                                continue
                            if cand_rec.pothole_id is not None and cand_rec.pothole_id in used_pothole_ids_in_frame:
                                continue
                            dist_m = _haversine_meters(
                                gps_info.latitude, gps_info.longitude,
                                cand_rec.latitude, cand_rec.longitude,
                            )
                            if dist_m > assoc_service.max_distance_meters:
                                continue
                            time_delta_sec = abs((observed_dt - cand_rec.report.observed_at).total_seconds())
                            if time_delta_sec > assoc_service.max_time_delta_seconds:
                                continue
                            nearby_matches.append((dist_m, cand_rec))

                        nearby_matches.sort(key=lambda item: item[0])
                        nearby_matches = nearby_matches[: assoc_service.max_candidates]

                        matched_pothole_uuid: uuid.UUID | None = None
                        best_score = -1.0
                        for dist_m, cand_rec in nearby_matches:
                            time_delta_sec = abs((observed_dt - cand_rec.report.observed_at).total_seconds())
                            vis_sim: float | None = None
                            if det_phash is not None and cand_rec.phash is not None:
                                vis_sim = vis_service.calculate_similarity_from_hashes(det_phash, cand_rec.phash)

                            decision, final_score, _reason, _ds, _ts = assoc_service.evaluate_pair_evidence(
                                source_report=report,
                                candidate=cand_rec.report,
                                distance_meters=dist_m,
                                time_delta_seconds=time_delta_sec,
                                visual_similarity=vis_sim,
                                heading_delta=None,
                            )
                            if decision == "same" and cand_rec.pothole_id is not None and final_score > best_score:
                                best_score = final_score
                                matched_pothole_uuid = cand_rec.pothole_id

                        if matched_pothole_uuid is None:
                            matched_pothole_uuid = uuid.uuid4()
                            is_new = True
                            new_potholes_to_insert.append(
                                Pothole(
                                    id=matched_pothole_uuid,
                                    location=loc,
                                    status="active",
                                )
                            )
                        else:
                            is_new = False
                            if not any(np_obj.id == matched_pothole_uuid for np_obj in new_potholes_to_insert):
                                prev_dt, prev_cnt = existing_pothole_updates.get(
                                    matched_pothole_uuid, (observed_dt, 0)
                                )
                                existing_pothole_updates[matched_pothole_uuid] = (
                                    max(prev_dt, observed_dt),
                                    prev_cnt + 1,
                                )

                        used_pothole_ids_in_frame.add(matched_pothole_uuid)
                        report.pothole_id = matched_pothole_uuid
                        new_reports_to_insert.append(report)
                        candidate_pool.append(
                            _CandidateRecord(
                                report=report,
                                latitude=gps_info.latitude,
                                longitude=gps_info.longitude,
                                phash=det_phash,
                                pothole_id=matched_pothole_uuid,
                            )
                        )

                        total_association_ms += (time.perf_counter() - assoc_t0) * 1000.0
                        association_count += 1

                        pothole_key = str(matched_pothole_uuid)
                        elapsed_ms_int = int(round(gps_info.elapsed_ms))
                        bbox_dict = {
                            "x": x1,
                            "y": y1,
                            "width": x2 - x1,
                            "height": y2 - y1,
                        }
                        crop_api_url = (
                            f"/api/v1/reports/video-survey/{survey_id}/crops/{report_id}.jpg"
                            if crop_bytes
                            else None
                        )
                        frame_boxes.append(
                            FrameDetectionBox(
                                pothole_id=pothole_key,
                                confidence=round(conf, 4),
                                severity=severity,
                                bounding_box=bbox_dict,
                                crop_url=crop_api_url,
                            )
                        )

                        if pothole_key in incidents:
                            acc = incidents[pothole_key]
                            acc.observation_count += 1
                            acc.confidence = max(acc.confidence, conf)
                            if _SEVERITY_RANK.get(severity, 0) > _SEVERITY_RANK.get(acc.severity, 0):
                                acc.severity = severity
                            acc.first_seen_ms = min(acc.first_seen_ms, elapsed_ms_int)
                            acc.last_seen_ms = max(acc.last_seen_ms, elapsed_ms_int)
                            acc.last_seen_dt = max(acc.last_seen_dt, observed_dt)
                            if conf > acc.best_confidence:
                                acc.best_confidence = conf
                                acc.best_bbox = bbox_dict
                                acc.best_annotated_frame_url = ann_frame_api_url
                                acc.best_raw_frame_url = raw_frame_api_url
                                acc.best_crop_url = crop_api_url
                        else:
                            incidents[pothole_key] = _IncidentAccumulator(
                                pothole_id=pothole_key,
                                latitude=gps_info.latitude,
                                longitude=gps_info.longitude,
                                confidence=round(conf, 4),
                                severity=severity,
                                observation_count=1,
                                first_seen_ms=elapsed_ms_int,
                                last_seen_ms=elapsed_ms_int,
                                is_new_incident=is_new,
                                last_seen_dt=observed_dt,
                                best_confidence=conf,
                                best_bbox=bbox_dict,
                                best_annotated_frame_url=ann_frame_api_url,
                                best_raw_frame_url=raw_frame_api_url,
                                best_crop_url=crop_api_url,
                            )

                        if annotated_img is not None:
                            color = (0, 0, 255) if severity == "HIGH" else (0, 165, 255) if severity == "MEDIUM" else (0, 255, 0)
                            cv2.rectangle(annotated_img, (x1, y1), (x2, y2), color, 2)
                            label = f"{pothole_key[:8]} {severity} {conf:.2f}"
                            cv2.putText(
                                annotated_img,
                                label,
                                (x1, max(15, y1 - 6)),
                                cv2.FONT_HERSHEY_SIMPLEX,
                                0.5,
                                color,
                                2,
                            )

                    if detections and annotated_img is not None:
                        ok_ann, ann_buf = cv2.imencode(".jpg", annotated_img, [cv2.IMWRITE_JPEG_QUALITY, 90])
                        if ok_ann:
                            storage_proxy.save_local_file(
                                f"local_surveys/{survey_id}/annotated_frames/{frame_filename}",
                                ann_buf.tobytes(),
                            )
                        detected_frames.append(
                            DetectedFrameItem(
                                frame_index=gps_info.frame_index,
                                elapsed_ms=int(round(gps_info.elapsed_ms)),
                                latitude=gps_info.latitude,
                                longitude=gps_info.longitude,
                                detections_count=len(frame_boxes),
                                frame_url=raw_frame_api_url or "",
                                annotated_frame_url=ann_frame_api_url or "",
                                detections=frame_boxes,
                            )
                        )

                    if writer is not None and annotated_img is not None:
                        writer.write(annotated_img)

                batch_frames_bgr.clear()
                batch_frames_jpeg.clear()
                batch_frame_indices.clear()
                print(
                    f"[VideoSurvey {survey_id}] Sampled {sampled_count} frames | Raw detections: {raw_detections} | Canonical potholes: {len(incidents)}",
                    flush=True,
                )

            frame_idx = 0
            while True:
                ret, frame = cap.read()
                if not ret:
                    break
                if frame_idx % stride == 0:
                    ok, enc = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
                    if ok:
                        batch_frames_bgr.append(frame)
                        batch_frames_jpeg.append(enc.tobytes())
                        batch_frame_indices.append(frame_idx)
                        sampled_count += 1
                        if len(batch_frames_jpeg) >= self.batch_size:
                            await _flush_batch()
                frame_idx += 1

            await _flush_batch()

            # Single bulk transaction to Supabase Postgres (replaces hundreds of individual commits)
            if new_potholes_to_insert or new_reports_to_insert or existing_pothole_updates:
                for p_id, (last_dt, _inc_cnt) in existing_pothole_updates.items():
                    p_obj = db.get(Pothole, p_id)
                    if p_obj is not None and (p_obj.updated_at is None or last_dt > p_obj.updated_at):
                        p_obj.updated_at = last_dt
                if new_potholes_to_insert:
                    db.add_all(new_potholes_to_insert)
                if new_reports_to_insert:
                    db.add_all(new_reports_to_insert)
                db.commit()
                print(
                    f"[VideoSurvey {survey_id}] Persisted {len(new_potholes_to_insert)} new potholes and {len(new_reports_to_insert)} reports in 1 DB transaction.",
                    flush=True,
                )

            actual_total_frames = max(total_frames, frame_idx)
            video_duration_sec = round(actual_total_frames / native_fps, 2) if native_fps > 0 else 0.0
            unique_potholes = len(incidents)
            suppression_rate = (
                round(1.0 - (unique_potholes / max(1, raw_detections)), 4)
                if raw_detections > 0
                else 0.0
            )
            total_pipeline_sec = round(time.perf_counter() - pipeline_t0, 2)
            avg_yolo_ms = round(total_remote_yolo_ms / max(1, sampled_count), 2)
            avg_assoc_ms = round(total_association_ms / max(1, association_count), 2)

            self._append_metrics_csv(
                survey_id=survey_id,
                video_duration_sec=video_duration_sec,
                sample_fps=sample_fps,
                total_frames_sampled=sampled_count,
                raw_detections=raw_detections,
                unique_canonical_potholes=unique_potholes,
                duplicate_suppression_rate=suppression_rate,
                avg_remote_yolo_ms_per_frame=avg_yolo_ms,
                avg_association_ms=avg_assoc_ms,
                total_pipeline_sec=total_pipeline_sec,
            )

            canonical_list = [
                CanonicalIncidentItem(
                    pothole_id=acc.pothole_id,
                    latitude=acc.latitude,
                    longitude=acc.longitude,
                    confidence=round(acc.confidence, 4),
                    severity=acc.severity,
                    observation_count=acc.observation_count,
                    first_seen_ms=acc.first_seen_ms,
                    last_seen_ms=acc.last_seen_ms,
                    is_new_incident=acc.is_new_incident,
                    bounding_box=acc.best_bbox,
                    representative_frame_url=acc.best_annotated_frame_url,
                    representative_raw_frame_url=acc.best_raw_frame_url,
                    representative_crop_url=acc.best_crop_url,
                )
                for acc in incidents.values()
            ]

            return VideoSurveyResponse(
                survey_id=survey_id,
                inference_node="local_gpu_tunnel",
                video_duration_sec=video_duration_sec,
                total_frames_sampled=sampled_count,
                raw_detections=raw_detections,
                unique_canonical_potholes=unique_potholes,
                duplicate_suppression_rate=suppression_rate,
                annotated_video_url=(
                    f"/api/v1/reports/video-survey/{survey_id}/annotated-video"
                    if writer is not None
                    else None
                ),
                latency_breakdown_ms=LatencyBreakdownMs(
                    avg_remote_yolo_ms_per_frame=avg_yolo_ms,
                    avg_association_ms=avg_assoc_ms,
                    total_pipeline_sec=total_pipeline_sec,
                ),
                canonical_incidents=canonical_list,
                detected_frames=detected_frames,
            )
        finally:
            if cap is not None:
                cap.release()
            if writer is not None:
                writer.release()
            if tmp_video_path and os.path.exists(tmp_video_path):
                try:
                    os.unlink(tmp_video_path)
                except OSError:
                    pass

    def _append_metrics_csv(
        self,
        survey_id: str,
        video_duration_sec: float,
        sample_fps: float,
        total_frames_sampled: int,
        raw_detections: int,
        unique_canonical_potholes: int,
        duplicate_suppression_rate: float,
        avg_remote_yolo_ms_per_frame: float,
        avg_association_ms: float,
        total_pipeline_sec: float,
    ) -> None:
        try:
            self.logs_dir.mkdir(parents=True, exist_ok=True)
            csv_path = self.logs_dir / "video_survey_metrics.csv"
            write_header = not csv_path.exists()
            with open(csv_path, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if write_header:
                    w.writerow([
                        "survey_id",
                        "timestamp_utc",
                        "video_duration_sec",
                        "sample_fps",
                        "total_frames_sampled",
                        "raw_detections",
                        "unique_canonical_potholes",
                        "duplicate_suppression_rate",
                        "avg_remote_yolo_ms_per_frame",
                        "avg_association_ms",
                        "total_pipeline_sec",
                    ])
                w.writerow([
                    survey_id,
                    datetime.now(timezone.utc).isoformat(),
                    video_duration_sec,
                    sample_fps,
                    total_frames_sampled,
                    raw_detections,
                    unique_canonical_potholes,
                    duplicate_suppression_rate,
                    avg_remote_yolo_ms_per_frame,
                    avg_association_ms,
                    total_pipeline_sec,
                ])
        except Exception as exc:
            logger.warning("Failed to append video survey metrics CSV: %s", exc)


def get_video_survey_service() -> VideoSurveyService:
    return VideoSurveyService()
