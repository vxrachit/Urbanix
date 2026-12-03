#!/usr/bin/env python3
"""
Offline CLI Verification & Benchmarking Script for Urbanix Video-GPS Pipeline.

Usage:
  python scripts/test_video_pipeline.py --video sample.mp4 --telemetry telemetry.csv --infer-url https://web.vxrachit.is-a.dev/infer/batch
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.db.session import get_session_factory
from app.services.remote_detector import RemoteDetectorClient
from app.services.video_service import VideoSurveyService


async def run_benchmark(
    video_path: Path,
    telemetry_path: Path,
    infer_url: str,
    api_key: str | None,
    sample_fps: float,
    batch_size: int,
) -> None:
    if not video_path.exists():
        print(f"[ERROR] Video file not found: {video_path}")
        sys.exit(1)
    if not telemetry_path.exists():
        print(f"[ERROR] Telemetry CSV not found: {telemetry_path}")
        sys.exit(1)

    video_bytes = video_path.read_bytes()
    telemetry_bytes = telemetry_path.read_bytes()

    client = RemoteDetectorClient(infer_url=infer_url, api_key=api_key)
    service = VideoSurveyService(remote_detector=client, batch_size=batch_size)

    session_factory = get_session_factory()
    db = session_factory()
    try:
        print(f"[*] Starting video-GPS benchmark against {infer_url} (sample_fps={sample_fps}, batch_size={batch_size})...")
        result = await service.process_video_survey(
            db=db,
            video_bytes=video_bytes,
            telemetry_bytes=telemetry_bytes,
            sample_fps=sample_fps,
        )
        print("\n=== Urbanix Video-GPS Survey Summary ===")
        print(json.dumps(result.model_dump(), indent=2))
        print("\n=== Journal Metrics Table Row ===")
        print(
            f"Survey={result.survey_id} | Duration={result.video_duration_sec}s | "
            f"Sampled={result.total_frames_sampled} | RawDet={result.raw_detections} | "
            f"Canonical={result.unique_canonical_potholes} | Suppression={result.duplicate_suppression_rate:.2%} | "
            f"YOLO/frame={result.latency_breakdown_ms.avg_remote_yolo_ms_per_frame}ms | "
            f"Assoc/det={result.latency_breakdown_ms.avg_association_ms}ms | "
            f"Total={result.latency_breakdown_ms.total_pipeline_sec}s"
        )
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark Urbanix Video-GPS Pipeline.")
    parser.add_argument("--video", required=True, help="Path to input .mp4 road video")
    parser.add_argument("--telemetry", required=True, help="Path to 1-Hz telemetry.csv")
    parser.add_argument(
        "--infer-url",
        default="https://web.vxrachit.is-a.dev/infer/batch",
        help="Remote GPU inference batch endpoint URL",
    )
    parser.add_argument("--api-key", default=None, help="X-API-Key for remote inference worker")
    parser.add_argument("--sample-fps", type=float, default=5.0, help="Frame sampling rate (default: 5.0)")
    parser.add_argument("--batch-size", type=int, default=12, help="Frames per HTTP batch (default: 12)")

    args = parser.parse_args()
    asyncio.run(
        run_benchmark(
            video_path=Path(args.video),
            telemetry_path=Path(args.telemetry),
            infer_url=args.infer_url,
            api_key=args.api_key,
            sample_fps=args.sample_fps,
            batch_size=args.batch_size,
        )
    )


if __name__ == "__main__":
    main()
