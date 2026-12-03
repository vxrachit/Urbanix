from __future__ import annotations

import csv
from dataclasses import dataclass
import io
import logging

import numpy as np

logger = logging.getLogger(__name__)

REQUIRED_TELEMETRY_COLUMNS = {
    "elapsed_ms",
    "timestamp_utc_ms",
    "latitude",
    "longitude",
    "accuracy_m",
    "speed_mps",
}


class VideoSyncError(Exception):
    """Raised when telemetry CSV or video synchronization fails validation."""
    pass


@dataclass(frozen=True)
class TelemetryPoint:
    elapsed_ms: float
    timestamp_utc_ms: float
    latitude: float
    longitude: float
    accuracy_m: float
    speed_mps: float


@dataclass(frozen=True)
class SampledFrameGPS:
    sample_index: int
    frame_index: int
    elapsed_ms: float
    timestamp_utc_ms: float
    latitude: float
    longitude: float


def compute_frame_stride(native_fps: float, sample_fps: float) -> int:
    """Computes integer frame stride: max(1, round(native_fps / sample_fps))."""
    if native_fps <= 0 or sample_fps <= 0:
        raise VideoSyncError("native_fps and sample_fps must be positive.")
    return max(1, round(native_fps / sample_fps))


def parse_telemetry_csv(csv_bytes: bytes, max_accuracy_m: float = 25.0) -> list[TelemetryPoint]:
    """
    Parses telemetry.csv sorted by elapsed_ms ascending.
    Filters GPS outliers (accuracy_m > max_accuracy_m), retaining all rows as
    fallback if every row exceeds max_accuracy_m.
    """
    if not csv_bytes:
        raise VideoSyncError("Telemetry CSV file is empty.")

    try:
        text = csv_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise VideoSyncError("Telemetry CSV must be UTF-8 encoded.") from exc

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise VideoSyncError("Telemetry CSV is missing a header row.")

    headers = {h.strip() for h in reader.fieldnames if h}
    missing = REQUIRED_TELEMETRY_COLUMNS - headers
    if missing:
        raise VideoSyncError(
            f"Telemetry CSV missing required columns: {', '.join(sorted(missing))}"
        )

    all_points: list[TelemetryPoint] = []
    for row_num, row in enumerate(reader, start=2):
        try:
            elapsed_ms = float(row["elapsed_ms"])
            timestamp_utc_ms = float(row["timestamp_utc_ms"])
            latitude = float(row["latitude"])
            longitude = float(row["longitude"])
            accuracy_m = float(row["accuracy_m"])
            speed_mps = float(row["speed_mps"])
        except (TypeError, ValueError) as exc:
            raise VideoSyncError(f"Invalid numeric telemetry value on CSV row {row_num}: {exc}") from exc

        if not (-90.0 <= latitude <= 90.0) or not (-180.0 <= longitude <= 180.0):
            raise VideoSyncError(f"Out-of-range GPS coordinates on CSV row {row_num}.")

        all_points.append(
            TelemetryPoint(
                elapsed_ms=elapsed_ms,
                timestamp_utc_ms=timestamp_utc_ms,
                latitude=latitude,
                longitude=longitude,
                accuracy_m=accuracy_m,
                speed_mps=speed_mps,
            )
        )

    if not all_points:
        raise VideoSyncError("Telemetry CSV contains no data rows.")

    all_points.sort(key=lambda p: p.elapsed_ms)

    filtered = [p for p in all_points if p.accuracy_m <= max_accuracy_m]
    if filtered:
        return filtered

    logger.warning(
        "All %d telemetry rows exceeded accuracy_m > %.1fm; retaining full dataset as fallback.",
        len(all_points),
        max_accuracy_m,
    )
    return all_points


def interpolate_gps_for_frames(
    frame_indices: list[int],
    native_fps: float,
    telemetry: list[TelemetryPoint],
) -> list[SampledFrameGPS]:
    """
    For each sampled frame index, computes frame_elapsed_ms = (frame_idx / native_fps) * 1000.0
    and linearly interpolates (latitude, longitude, timestamp_utc_ms) via numpy.interp.
    """
    if native_fps <= 0:
        raise VideoSyncError("native_fps must be positive.")
    if not telemetry:
        raise VideoSyncError("Telemetry list cannot be empty.")
    if not frame_indices:
        return []

    t_elapsed = np.array([p.elapsed_ms for p in telemetry], dtype=np.float64)
    t_utc = np.array([p.timestamp_utc_ms for p in telemetry], dtype=np.float64)
    t_lat = np.array([p.latitude for p in telemetry], dtype=np.float64)
    t_lon = np.array([p.longitude for p in telemetry], dtype=np.float64)

    frame_idx_arr = np.array(frame_indices, dtype=np.float64)
    frame_elapsed_arr = (frame_idx_arr / float(native_fps)) * 1000.0

    interp_lat = np.interp(frame_elapsed_arr, t_elapsed, t_lat)
    interp_lon = np.interp(frame_elapsed_arr, t_elapsed, t_lon)
    interp_utc = np.interp(frame_elapsed_arr, t_elapsed, t_utc)

    results: list[SampledFrameGPS] = []
    for sample_idx, (f_idx, f_el, f_utc, lat, lon) in enumerate(
        zip(frame_indices, frame_elapsed_arr, interp_utc, interp_lat, interp_lon)
    ):
        results.append(
            SampledFrameGPS(
                sample_index=sample_idx,
                frame_index=int(f_idx),
                elapsed_ms=float(f_el),
                timestamp_utc_ms=float(f_utc),
                latitude=round(float(lat), 6),
                longitude=round(float(lon), 6),
            )
        )
    return results
