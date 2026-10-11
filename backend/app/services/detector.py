from __future__ import annotations

import logging
from typing import Any
import requests

from app.core.config import settings
from app.schemas.detection import (
    BoxXYXY,
    DetectedPothole,
    DetectionBoundingBox,
    DetectionResponse,
    DetectionSpeed,
    DetectorHealthResponse,
)

logger = logging.getLogger(__name__)


# ==============================================================================
# EXCEPTIONS
# ==============================================================================

class DetectorServiceError(Exception):
    """Base exception for pothole detection service errors."""
    pass


class DetectorAuthError(DetectorServiceError):
    """Raised when the Ultralytics API key is missing or invalid."""
    pass


class DetectorInvalidInputError(DetectorServiceError):
    """Raised when the input image is corrupt or in an unsupported format."""
    pass


class DetectorUnavailableError(DetectorServiceError):
    """Raised when the Ultralytics inference endpoint is unreachable or timing out."""
    pass


# ==============================================================================
# DETECTOR SERVICE
# ==============================================================================

class PotholeDetectorService:
    """
    Service client for running pothole detection against the Ultralytics Platform
    hosted YOLOv8s model deployment.
    """

    def __init__(
        self,
        api_key: str | None = None,
        api_url: str | None = None,
        confidence_threshold: float | None = None,
        iou_threshold: float | None = None,
        image_size: int | None = None,
        model_version: str | None = None,
        timeout: int = 120,
    ):
        self.api_key = api_key or settings.ULTRALYTICS_API_KEY
        self.api_url = api_url or settings.ULTRALYTICS_API_URL
        self.default_conf = (
            confidence_threshold
            if confidence_threshold is not None
            else settings.ULTRALYTICS_CONFIDENCE_THRESHOLD
        )
        self.default_iou = (
            iou_threshold
            if iou_threshold is not None
            else settings.ULTRALYTICS_IOU_THRESHOLD
        )
        self.default_imgsz = (
            image_size
            if image_size is not None
            else settings.ULTRALYTICS_IMAGE_SIZE
        )
        self.model_version = (
            model_version
            if model_version is not None
            else settings.ULTRALYTICS_MODEL_VERSION
        )
        self.timeout = timeout

    @property
    def base_url(self) -> str:
        """Derives root URL for health and metadata checks."""
        return self.api_url.rsplit("/predict", 1)[0] or self.api_url

    def _get_headers(self) -> dict[str, str]:
        if not self.api_key:
            raise DetectorAuthError("ULTRALYTICS_API_KEY is not configured.")
        return {
            "Authorization": f"Bearer {self.api_key}"
        }

    def check_health(self) -> DetectorHealthResponse:
        """Queries the root deployment status for health and serving region."""
        try:
            resp = requests.get(self.base_url, timeout=15)
            if resp.ok:
                data = resp.json()
                return DetectorHealthResponse(
                    status=data.get("status", "healthy"),
                    deployment=data.get("deployment", self.model_version),
                    model_id=data.get("model_id"),
                    location=data.get("location"),
                    endpoint_url=self.api_url,
                )
            return DetectorHealthResponse(
                status=f"degraded (HTTP {resp.status_code})",
                deployment=self.model_version,
                endpoint_url=self.api_url,
            )
        except Exception as exc:
            logger.warning(f"Failed to reach Ultralytics health endpoint: {exc}")
            return DetectorHealthResponse(
                status="unreachable",
                deployment=self.model_version,
                endpoint_url=self.api_url,
            )

    def detect_from_bytes(
        self,
        image_bytes: bytes,
        filename: str = "upload.jpg",
        mime_type: str = "image/jpeg",
        conf: float | None = None,
        iou: float | None = None,
        imgsz: int | None = None,
    ) -> DetectionResponse:
        """
        Runs YOLOv8s pothole detection on raw image bytes via multipart file upload.
        """
        if not image_bytes:
            raise DetectorInvalidInputError("Uploaded image is empty.")

        confidence = conf if conf is not None else self.default_conf
        iou_thresh = iou if iou is not None else self.default_iou
        img_size = imgsz if imgsz is not None else self.default_imgsz

        files = {
            "file": (filename, image_bytes, mime_type)
        }
        data = {
            "conf": str(confidence),
            "iou": str(iou_thresh),
            "imgsz": str(img_size),
        }

        try:
            response = requests.post(
                self.api_url,
                headers=self._get_headers(),
                files=files,
                data=data,
                timeout=self.timeout,
            )
        except requests.Timeout:
            logger.error("Ultralytics inference call timed out.")
            raise DetectorUnavailableError("Ultralytics model inference timed out.") from None
        except requests.RequestException as exc:
            logger.error(f"Network error connecting to Ultralytics: {exc}")
            raise DetectorUnavailableError("Unable to connect to Ultralytics inference platform.") from None

        return self._handle_response(response)

    def detect_from_url(
        self,
        image_url: str,
        conf: float | None = None,
        iou: float | None = None,
        imgsz: int | None = None,
    ) -> DetectionResponse:
        """
        Runs YOLOv8s pothole detection on a public image URL passed to the hosted platform.
        """
        if not image_url or not (image_url.startswith("http://") or image_url.startswith("https://")):
            raise DetectorInvalidInputError("Image URL must start with http:// or https://.")

        confidence = conf if conf is not None else self.default_conf
        iou_thresh = iou if iou is not None else self.default_iou
        img_size = imgsz if imgsz is not None else self.default_imgsz

        data = {
            "source": image_url,
            "conf": str(confidence),
            "iou": str(iou_thresh),
            "imgsz": str(img_size),
        }

        try:
            response = requests.post(
                self.api_url,
                headers=self._get_headers(),
                data=data,
                timeout=self.timeout,
            )
        except requests.Timeout:
            logger.error("Ultralytics inference call timed out.")
            raise DetectorUnavailableError("Ultralytics model inference timed out.") from None
        except requests.RequestException as exc:
            logger.error(f"Network error connecting to Ultralytics: {exc}")
            raise DetectorUnavailableError("Unable to connect to Ultralytics inference platform.") from None

        return self._handle_response(response)

    def _handle_response(self, response: requests.Response) -> DetectionResponse:
        """Parses and validates the raw JSON response from Ultralytics."""
        if response.status_code == 401:
            raise DetectorAuthError("Invalid or unauthorized Ultralytics API key.")
        if response.status_code == 400:
            try:
                err = response.json().get("message", "Invalid image provided.")
            except Exception:
                err = "Invalid image provided."
            raise DetectorInvalidInputError(err)
        if not response.ok:
            raise DetectorUnavailableError(
                f"Ultralytics inference returned unexpected HTTP status {response.status_code}."
            )

        try:
            raw_data = response.json()
        except Exception:
            raise DetectorServiceError("Failed to parse Ultralytics JSON response.")

        return self._build_detection_response(raw_data)

    def _build_detection_response(self, raw_data: dict[str, Any]) -> DetectionResponse:
        """Constructs an Urbanix-ready DetectionResponse from raw payload."""
        images = raw_data.get("images", [])
        detections: list[DetectedPothole] = []
        speed_obj: DetectionSpeed | None = None
        shape_list: list[int] | None = None

        if images:
            img = images[0]
            shape_list = img.get("shape")
            speed = img.get("speed")
            if speed:
                pre = speed.get("preprocess", 0.0)
                inf = speed.get("inference", 0.0)
                post = speed.get("postprocess", 0.0)
                speed_obj = DetectionSpeed(
                    preprocess_ms=round(pre, 2),
                    inference_ms=round(inf, 2),
                    postprocess_ms=round(post, 2),
                    total_ms=round(pre + inf + post, 2),
                )

            for item in img.get("results", []):
                box = item.get("box", {})
                x1 = float(box.get("x1", 0.0))
                y1 = float(box.get("y1", 0.0))
                x2 = float(box.get("x2", 0.0))
                y2 = float(box.get("y2", 0.0))

                w = max(0.0, x2 - x1)
                h = max(0.0, y2 - y1)
                conf = float(item.get("confidence", 0.0))

                detections.append(
                    DetectedPothole(
                        class_name=item.get("name", "pothole"),
                        class_id=int(item.get("class", 0)),
                        confidence=round(conf, 4),
                        bounding_box=DetectionBoundingBox(
                            x=round(x1, 1),
                            y=round(y1, 1),
                            width=round(w, 1),
                            height=round(h, 1),
                        ),
                        box_xyxy=BoxXYXY(
                            x1=round(x1, 2),
                            y1=round(y1, 2),
                            x2=round(x2, 2),
                            y2=round(y2, 2),
                        ),
                    )
                )

        top_det = max(detections, key=lambda d: d.confidence) if detections else None

        return DetectionResponse(
            potholes_count=len(detections),
            detections=detections,
            model_version=self.model_version,
            image_shape=shape_list,
            speed=speed_obj,
            top_detection=top_det,
        )


def get_detector_service() -> PotholeDetectorService:
    """FastAPI dependency provider for PotholeDetectorService."""
    return PotholeDetectorService()
