from __future__ import annotations

import logging
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    UploadFile,
    status,
)

from app.core.auth import get_current_user
from app.schemas.auth import AuthUser
from app.schemas.detection import (
    DetectUrlRequest,
    DetectionResponse,
    DetectorHealthResponse,
)
from app.services.detector import (
    DetectorAuthError,
    DetectorInvalidInputError,
    DetectorServiceError,
    DetectorUnavailableError,
    PotholeDetectorService,
    get_detector_service,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get(
    "/health",
    response_model=DetectorHealthResponse,
    status_code=status.HTTP_200_OK,
    summary="Check Ultralytics hosted model deployment status",
    description="Queries the hosted Ultralytics platform endpoint for status and region info.",
)
def check_detector_health(
    service: PotholeDetectorService = Depends(get_detector_service),
) -> DetectorHealthResponse:
    """Returns the availability and metadata of the YOLOv8s hosted model."""
    return service.check_health()


@router.post(
    "/image",
    response_model=DetectionResponse,
    status_code=status.HTTP_200_OK,
    summary="Detect potholes in an uploaded image file",
    description=(
        "Uploads an image file (JPEG, PNG, WEBP) to the hosted Ultralytics YOLOv8s "
        "inference model and returns detected pothole bounding boxes in Urbanix format."
    ),
)
async def detect_potholes_image(
    file: Annotated[UploadFile, File(description="Image file to analyze (JPEG/PNG/WEBP)")],
    conf: Annotated[
        float | None,
        Query(ge=0.01, le=1.0, description="Confidence threshold override"),
    ] = None,
    iou: Annotated[
        float | None,
        Query(ge=0.0, le=0.95, description="IoU threshold override"),
    ] = None,
    imgsz: Annotated[
        int | None,
        Query(ge=32, le=1280, description="Inference image dimension override"),
    ] = None,
    service: PotholeDetectorService = Depends(get_detector_service),
    current_user: AuthUser = Depends(get_current_user),
) -> DetectionResponse:
    """Run YOLOv8s pothole detection on an uploaded image file."""
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Filename is missing.",
        )

    content_type = file.content_type or "image/jpeg"
    if not content_type.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported content type '{content_type}'. Must be an image.",
        )

    try:
        image_bytes = await file.read()
    except Exception as exc:
        logger.error(f"Failed to read uploaded file: {exc}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Failed to read uploaded image.",
        ) from None

    if len(image_bytes) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded image file is empty.",
        )

    try:
        return service.detect_from_bytes(
            image_bytes=image_bytes,
            filename=file.filename,
            mime_type=content_type,
            conf=conf,
            iou=iou,
            imgsz=imgsz,
        )
    except DetectorAuthError as exc:
        logger.error(f"Authentication failure with Ultralytics platform: {exc}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Pothole detection service authentication error.",
        ) from None
    except DetectorInvalidInputError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from None
    except DetectorUnavailableError as exc:
        logger.error(f"Inference service unavailable: {exc}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from None
    except DetectorServiceError as exc:
        logger.exception("Pothole detection error occurred.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred during pothole detection.",
        ) from None


@router.post(
    "/url",
    response_model=DetectionResponse,
    status_code=status.HTTP_200_OK,
    summary="Detect potholes in an image from a public URL",
    description=(
        "Sends a public image URL to the hosted Ultralytics YOLOv8s inference model "
        "and returns detected pothole bounding boxes in Urbanix format."
    ),
)
def detect_potholes_url(
    payload: DetectUrlRequest,
    service: PotholeDetectorService = Depends(get_detector_service),
    current_user: AuthUser = Depends(get_current_user),
) -> DetectionResponse:
    """Run YOLOv8s pothole detection on a remote image URL."""
    try:
        return service.detect_from_url(
            image_url=payload.image_url,
            conf=payload.confidence_threshold,
            iou=payload.iou_threshold,
            imgsz=payload.image_size,
        )
    except DetectorAuthError as exc:
        logger.error(f"Authentication failure with Ultralytics platform: {exc}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Pothole detection service authentication error.",
        ) from None
    except DetectorInvalidInputError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from None
    except DetectorUnavailableError as exc:
        logger.error(f"Inference service unavailable: {exc}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from None
    except DetectorServiceError as exc:
        logger.exception("Pothole detection error occurred.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred during pothole detection.",
        ) from None
