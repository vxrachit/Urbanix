from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.db.session import get_db
from app.schemas.auth import AuthUser
from app.schemas.pipeline import PipelineProcessResponse
from app.services.detector import (
    DetectorAuthError,
    DetectorInvalidInputError,
    DetectorUnavailableError,
)
from app.services.pipeline import (
    PipelineService,
    PipelineServiceError,
    get_pipeline_service,
)
from app.services.storage import (
    InvalidImageError,
    StorageConfigurationError,
    StorageUploadError,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post(
    "/process-image",
    response_model=PipelineProcessResponse,
    status_code=status.HTTP_200_OK,
    summary="Process road image through detection, storage, report creation, and association",
    description=(
        "Unified pipeline endpoint that accepts a road image and GPS coordinates, "
        "runs YOLO pothole detection, extracts bounding-box crops, stores images in private storage, "
        "creates report records, and executes pothole duplicate association."
    ),
)
async def process_image(
    image: Annotated[UploadFile, File(description="Uploaded road observation image (JPEG/PNG/WebP, <= 5MB)")],
    latitude: Annotated[float, Form(description="WGS 84 latitude [-90.0, 90.0]", ge=-90.0, le=90.0)],
    longitude: Annotated[float, Form(description="WGS 84 longitude [-180.0, 180.0]", ge=-180.0, le=180.0)],
    observed_at: Annotated[str | None, Form(description="Optional ISO-8601 timezone-aware observation timestamp")] = None,
    heading_degrees: Annotated[float | None, Form(description="Optional device heading [0.0, 360.0]", ge=0.0, le=360.0)] = None,
    db: Session = Depends(get_db),
    service: PipelineService = Depends(get_pipeline_service),
    current_user: AuthUser = Depends(get_current_user),
) -> PipelineProcessResponse:
    """Processes a single road image through the end-to-end detection and association pipeline."""
    # 1. Read uploaded image bytes
    try:
        image_bytes = await image.read()
    except Exception as exc:
        logger.error(f"Failed to read uploaded image: {exc}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Failed to read uploaded image file.",
        ) from None

    # 2. Parse and validate observed_at timestamp if provided
    dt_observed_at: datetime | None = None
    if observed_at:
        try:
            dt_observed_at = datetime.fromisoformat(observed_at)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="observed_at must be a valid ISO-8601 formatted timestamp string.",
            ) from None

        if dt_observed_at.tzinfo is None or dt_observed_at.tzinfo.utcoffset(dt_observed_at) is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="observed_at must be timezone-aware (e.g., ISO-8601 with UTC 'Z' or timezone offset).",
            ) from None

    # 3. Execute pipeline orchestration
    user_id = current_user.id if current_user and current_user.is_authenticated else None
    try:
        return service.process_image(
            db=db,
            image_bytes=image_bytes,
            filename=image.filename or "upload.jpg",
            latitude=latitude,
            longitude=longitude,
            observed_at=dt_observed_at,
            heading_degrees=heading_degrees,
            user_id=user_id,
        )
    except InvalidImageError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from None
    except PipelineServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from None
    except DetectorInvalidInputError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from None
    except DetectorAuthError:
        logger.exception("Ultralytics authentication failure.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Detector service authentication failed.",
        ) from None
    except DetectorUnavailableError:
        logger.exception("Ultralytics upstream service unavailable.")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Pothole detection service is temporarily unavailable.",
        ) from None
    except StorageConfigurationError:
        logger.exception("Storage configuration error.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Storage service is not configured properly.",
        ) from None
    except StorageUploadError:
        logger.exception("Storage upload error.")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to upload images to storage service.",
        ) from None
    except SQLAlchemyError:
        logger.exception("Database error occurred during pipeline execution.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to complete pipeline due to a database error.",
        ) from None
    except Exception:
        logger.exception("Unexpected error occurred during pipeline execution.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while processing the pipeline.",
        ) from None


@router.post(
    "/process-image/stream",
    summary="Process road image with live NDJSON progress events",
    description=(
        "Executes the end-to-end detection and association pipeline while streaming "
        "real-time newline-delimited JSON (NDJSON) progress events for each stage."
    ),
    response_class=StreamingResponse,
)
async def process_image_stream(
    image: Annotated[UploadFile, File(description="Uploaded road observation image (JPEG/PNG/WebP, <= 5MB)")],
    latitude: Annotated[float, Form(description="WGS 84 latitude [-90.0, 90.0]", ge=-90.0, le=90.0)],
    longitude: Annotated[float, Form(description="WGS 84 longitude [-180.0, 180.0]", ge=-180.0, le=180.0)],
    observed_at: Annotated[str | None, Form(description="Optional ISO-8601 timezone-aware observation timestamp")] = None,
    heading_degrees: Annotated[float | None, Form(description="Optional device heading [0.0, 360.0]", ge=0.0, le=360.0)] = None,
    db: Session = Depends(get_db),
    service: PipelineService = Depends(get_pipeline_service),
    current_user: AuthUser = Depends(get_current_user),
) -> StreamingResponse:
    """Streams live NDJSON events during road image processing."""
    try:
        image_bytes = await image.read()
    except Exception as exc:
        logger.error(f"Failed to read uploaded image for streaming: {exc}")

        def error_stream():
            yield json.dumps({
                "type": "error",
                "stage": "validation",
                "status": "failed",
                "message": "Failed to read uploaded image file.",
            }) + "\n"

        return StreamingResponse(
            error_stream(),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    dt_observed_at: datetime | None = None
    if observed_at:
        try:
            dt_observed_at = datetime.fromisoformat(observed_at)
        except ValueError:
            def invalid_date_stream():
                yield json.dumps({
                    "type": "error",
                    "stage": "validation",
                    "status": "failed",
                    "message": "observed_at must be a valid ISO-8601 formatted timestamp string.",
                }) + "\n"

            return StreamingResponse(
                invalid_date_stream(),
                media_type="application/x-ndjson",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )

        if dt_observed_at.tzinfo is None or dt_observed_at.tzinfo.utcoffset(dt_observed_at) is None:
            def naive_date_stream():
                yield json.dumps({
                    "type": "error",
                    "stage": "validation",
                    "status": "failed",
                    "message": "observed_at must be timezone-aware (e.g., ISO-8601 with UTC 'Z' or timezone offset).",
                }) + "\n"

            return StreamingResponse(
                naive_date_stream(),
                media_type="application/x-ndjson",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )

    user_id = current_user.id if current_user and current_user.is_authenticated else None

    def event_generator():
        try:
            for event in service.process_image_events(
                db=db,
                image_bytes=image_bytes,
                filename=image.filename or "upload.jpg",
                latitude=latitude,
                longitude=longitude,
                observed_at=dt_observed_at,
                heading_degrees=heading_degrees,
                user_id=user_id,
            ):
                yield json.dumps(event) + "\n"
        except Exception:
            logger.exception("Unexpected error in pipeline stream generator.")
            yield json.dumps({
                "type": "error",
                "stage": "pipeline",
                "status": "failed",
                "message": "An unexpected error occurred during pipeline execution.",
            }) + "\n"

    return StreamingResponse(
        event_generator(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

