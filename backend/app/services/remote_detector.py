from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


class RemoteDetectorError(Exception):
    """Base exception for remote GPU inference tunnel errors."""
    pass


class RemoteDetectorOfflineError(RemoteDetectorError):
    """Raised when the local GPU inference tunnel is unreachable or unhealthy (maps to HTTP 503)."""
    pass


class RemoteDetectorAuthError(RemoteDetectorError):
    """Raised when the remote tunnel rejects X-API-Key authentication."""
    pass


class RemoteDetectorClient:
    """
    Async HTTP client for the offloaded Local GPU Inference Microservice
    (e.g., https://web.vxrachit.is-a.dev via Cloudflared Tunnel).
    """

    def __init__(
        self,
        infer_url: str | None = None,
        health_url: str | None = None,
        api_key: str | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        self.infer_url = (infer_url or settings.LOCAL_INFER_URL).rstrip("/")
        self.health_url = (health_url or settings.LOCAL_INFER_HEALTH_URL).rstrip("/")
        self.api_key = api_key if api_key is not None else settings.LOCAL_INFER_API_KEY
        self.timeout_seconds = (
            timeout_seconds if timeout_seconds is not None else settings.VIDEO_INFER_TIMEOUT_SECONDS
        )

    def _auth_headers(self) -> dict[str, str]:
        if self.api_key:
            return {"X-API-Key": self.api_key}
        return {}

    def _is_local_url(self, url: str) -> bool:
        return "127.0.0.1" in url or "localhost" in url

    async def check_health(self) -> dict[str, Any]:
        """
        Probes GET <tunnel>/health before starting video processing.
        Raises RemoteDetectorOfflineError if tunnel is unreachable, timed out, or unhealthy.
        """
        try:
            async with httpx.AsyncClient(
                timeout=5.0,
                trust_env=not self._is_local_url(self.health_url),
            ) as client:
                resp = await client.get(self.health_url, headers=self._auth_headers())
        except (httpx.RequestError, httpx.TimeoutException) as exc:
            logger.warning("Local GPU inference node unreachable at %s: %r", self.health_url, exc)
            raise RemoteDetectorOfflineError(
                f"Local GPU inference node offline (unreachable: {self.health_url} - {type(exc).__name__}: {exc})"
            ) from exc

        if resp.status_code != 200:
            logger.warning("Local GPU inference health check failed at %s with status %s", self.health_url, resp.status_code)
            raise RemoteDetectorOfflineError(
                f"Local GPU inference node offline (health HTTP {resp.status_code} from {self.health_url})"
            )

        try:
            data = resp.json()
        except ValueError as exc:
            raise RemoteDetectorOfflineError(
                f"Local GPU inference node returned invalid health JSON from {self.health_url}"
            ) from exc

        if data.get("status") not in ("ok", "healthy") and data.get("weights_loaded") is False:
            raise RemoteDetectorOfflineError(
                f"Local GPU inference node offline (weights not loaded at {self.health_url})"
            )

        return data

    async def infer_batch(
        self,
        frames_jpeg: list[bytes],
        conf: float | None = None,
        imgsz: int | None = None,
    ) -> dict[str, Any]:
        """
        Sends a batch of JPEG-encoded frames to POST /infer/batch via multipart/form-data.
        """
        if not frames_jpeg:
            return {"model": "urbanix_yolo11m_832", "inference_ms_total": 0.0, "results": []}

        conf_val = conf if conf is not None else settings.VIDEO_INFER_CONF
        imgsz_val = imgsz if imgsz is not None else settings.VIDEO_INFER_IMGSZ

        files = [
            ("frames", (f"frame_{i:04d}.jpg", frame_bytes, "image/jpeg"))
            for i, frame_bytes in enumerate(frames_jpeg)
        ]
        data = {
            "conf": str(conf_val),
            "imgsz": str(imgsz_val),
        }

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds,
                trust_env=not self._is_local_url(self.infer_url),
            ) as client:
                resp = await client.post(
                    self.infer_url,
                    headers=self._auth_headers(),
                    files=files,
                    data=data,
                )
        except (httpx.RequestError, httpx.TimeoutException) as exc:
            logger.error("Remote YOLO batch inference request failed at %s: %r", self.infer_url, exc)
            raise RemoteDetectorOfflineError(
                f"Local GPU inference node offline during batch inference ({self.infer_url} - {type(exc).__name__}: {exc})"
            ) from exc

        if resp.status_code in (401, 403):
            raise RemoteDetectorAuthError("Local GPU inference node rejected X-API-Key.")
        if resp.status_code == 503:
            raise RemoteDetectorOfflineError("Local GPU inference node offline")
        if resp.status_code != 200:
            raise RemoteDetectorError(
                f"Remote inference failed with HTTP {resp.status_code}: {resp.text}"
            )

        try:
            return resp.json()
        except ValueError as exc:
            raise RemoteDetectorError("Remote inference returned invalid JSON payload.") from exc


def get_remote_detector_client() -> RemoteDetectorClient:
    return RemoteDetectorClient()
