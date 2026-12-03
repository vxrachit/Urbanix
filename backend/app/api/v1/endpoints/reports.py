import logging
from pathlib import Path
from typing import Annotated
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, Response
from geoalchemy2 import Geography, Geometry
from geoalchemy2.elements import WKTElement
from sqlalchemy import cast, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.auth import get_current_admin, get_current_user
from app.db.models.pothole import Pothole
from app.db.models.report import Report
from app.db.session import get_db
from app.schemas.association import ReportAssociationResponse
from app.schemas.auth import AuthUser
from app.schemas.report import (
    NearbyReportItem,
    NearbyReportsResponse,
    ReportCreate,
    ReportResponse,
    UserReportHistoryItem,
    UserReportHistoryResponse,
    extract_lon_lat,
)
from app.schemas.video_survey import VideoSurveyResponse
from app.services.remote_detector import (
    RemoteDetectorAuthError,
    RemoteDetectorError,
    RemoteDetectorOfflineError,
)
from app.services.video_service import (
    VideoSurveyError,
    VideoSurveyService,
    get_video_survey_service,
)
from app.services.video_sync import VideoSyncError
from app.services.association import (
    AssociationService,
    InvalidAssociationConfigError,
    ReportMissingLocationError,
    ReportNotFoundError,
    get_association_service,
)
from app.services.storage import (
    InvalidImageError,
    StorageConfigurationError,
    StorageUploadError,
    SupabaseStorageService,
    get_storage_service,
    validate_image_file,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get(
    "/me",
    response_model=UserReportHistoryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get report submission history for the authenticated user",
    description=(
        "Returns paginated pothole reports submitted by the currently authenticated user, "
        "ordered newest first, including the linked pothole's current status."
    ),
)
def get_my_reports(
    skip: int = Query(default=0, ge=0, description="Number of records to skip"),
    limit: int = Query(default=20, ge=1, le=100, description="Maximum number of reports to return (max 100)"),
    db: Session = Depends(get_db),
    current_user: AuthUser = Depends(get_current_user),
) -> UserReportHistoryResponse:
    """Return report submission history for the authenticated user."""
    if not current_user.is_authenticated:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required to view report history",
            headers={"WWW-Authenticate": "Bearer"},
        )

    total_stmt = select(func.count(Report.id)).where(Report.user_id == current_user.id)
    total = db.execute(total_stmt).scalar() or 0

    lat_expr = func.ST_Y(cast(Report.location, Geometry)).label("latitude")
    lon_expr = func.ST_X(cast(Report.location, Geometry)).label("longitude")

    stmt = (
        select(
            Report,
            lat_expr,
            lon_expr,
            Pothole.status.label("pothole_status"),
        )
        .outerjoin(Pothole, Report.pothole_id == Pothole.id)
        .where(Report.user_id == current_user.id)
        .order_by(Report.observed_at.desc(), Report.created_at.desc())
        .offset(skip)
        .limit(limit)
    )

    try:
        rows = db.execute(stmt).all()
    except SQLAlchemyError:
        logger.exception("Database error occurred while fetching user report history.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch report history due to a database error.",
        ) from None

    results: list[UserReportHistoryItem] = []
    for report, lat, lon, pothole_status in rows:
        if lat is None or lon is None:
            ext_lon, ext_lat = extract_lon_lat(report.location)
            lat = lat if lat is not None else ext_lat
            lon = lon if lon is not None else ext_lon

        results.append(
            UserReportHistoryItem(
                id=report.id,
                user_id=report.user_id,
                pothole_id=report.pothole_id,
                pothole_status=pothole_status,
                source_image_id=getattr(report, "source_image_id", None),
                detection_index=getattr(report, "detection_index", None),
                observed_at=report.observed_at,
                latitude=float(lat) if lat is not None else None,
                longitude=float(lon) if lon is not None else None,
                heading_degrees=report.heading_degrees,
                detection_confidence=report.detection_confidence,
                bounding_box=report.bounding_box,
                image_url=report.image_url,
                crop_url=report.crop_url,
                model_version=report.model_version,
                created_at=report.created_at,
            )
        )

    return UserReportHistoryResponse(
        total=total,
        skip=skip,
        limit=limit,
        results=results,
    )


@router.get(
    "/nearby",
    response_model=NearbyReportsResponse,
    status_code=status.HTTP_200_OK,
    summary="Find nearby pothole reports within a geographic radius",
    description=(
        "Returns candidate report matches within the requested radius (in metres) "
        "ordered by distance ascending. Candidate generation only; does not classify duplicates."
    ),
)
def get_nearby_reports(
    latitude: float = Query(
        ...,
        ge=-90.0,
        le=90.0,
        description="Search center latitude in degrees [-90, 90]",
        examples=[28.7041],
    ),
    longitude: float = Query(
        ...,
        ge=-180.0,
        le=180.0,
        description="Search center longitude in degrees [-180, 180]",
        examples=[77.1025],
    ),
    radius_meters: float = Query(
        default=50.0,
        gt=0.0,
        le=5000.0,
        description="Search radius in metres (positive, max 5000.0)",
        examples=[50.0],
    ),
    exclude_report_id: uuid.UUID | None = Query(
        default=None,
        description="Optional report UUID to exclude from candidate results",
        examples=["3fa85f64-5717-4562-b3fc-2c963f66afa6"],
    ),
    limit: int = Query(
        default=20,
        gt=0,
        le=100,
        description="Maximum number of candidate reports to return (max 100)",
        examples=[20],
    ),
    db: Session = Depends(get_db),
    current_user: AuthUser = Depends(get_current_user),
) -> NearbyReportsResponse:
    """
    Search for nearby pothole reports within a given radius using PostGIS ST_DWithin
    and return candidate matches sorted by distance in metres.
    """
    # Construct PostGIS search point: longitude first (X), latitude second (Y), SRID 4326
    point_geog = cast(
        func.ST_SetSRID(func.ST_MakePoint(longitude, latitude), 4326),
        Geography,
    )

    # PostGIS distance expression in metres on the WGS 84 spheroid
    distance_expr = func.ST_Distance(Report.location, point_geog).label("distance_meters")

    # Extract coordinates directly in PostGIS
    lat_expr = func.ST_Y(cast(Report.location, Geometry)).label("latitude")
    lon_expr = func.ST_X(cast(Report.location, Geometry)).label("longitude")

    stmt = (
        select(
            Report,
            distance_expr,
            lat_expr,
            lon_expr,
        )
        .where(Report.location.isnot(None))
        .where(func.ST_DWithin(Report.location, point_geog, radius_meters))
    )

    if exclude_report_id is not None:
        stmt = stmt.where(Report.id != exclude_report_id)

    stmt = stmt.order_by(distance_expr.asc()).limit(limit)

    try:
        rows = db.execute(stmt).all()
    except SQLAlchemyError:
        logger.exception("Database error occurred while executing nearby spatial query.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to query nearby reports due to a database error.",
        ) from None
    except Exception:
        logger.exception("Unexpected error occurred while processing nearby search.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while processing the request.",
        ) from None

    results: list[NearbyReportItem] = []
    for report, dist, lat, lon in rows:
        results.append(
            NearbyReportItem(
                id=report.id,
                pothole_id=report.pothole_id,
                source_image_id=getattr(report, "source_image_id", None),
                detection_index=getattr(report, "detection_index", None),
                observed_at=report.observed_at,
                latitude=float(lat) if lat is not None else None,
                longitude=float(lon) if lon is not None else None,
                distance_meters=round(float(dist), 2),
                heading_degrees=report.heading_degrees,
                detection_confidence=report.detection_confidence,
                bounding_box=report.bounding_box,
                image_url=report.image_url,
                crop_url=report.crop_url,
                model_version=report.model_version,
                created_at=report.created_at,
            )
        )

    return NearbyReportsResponse(count=len(results), results=results)


@router.post(
    "",
    response_model=ReportResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a pothole observation report",
    description=(
        "Records an individual pothole observation in the database. "
        "Coordinates must be supplied as WGS 84 latitude and longitude together. "
        "Physical pothole association is not performed by this endpoint."
    ),
)
def create_report(
    payload: ReportCreate,
    db: Session = Depends(get_db),
    current_user: AuthUser = Depends(get_current_user),
) -> ReportResponse:
    """Create a new pothole observation record."""
    # Convert latitude and longitude to PostGIS POINT(longitude latitude) geography
    # Note: Longitude is coordinate X and latitude is coordinate Y in PostGIS WKT.
    location_wkt = None
    if payload.latitude is not None and payload.longitude is not None:
        location_wkt = WKTElement(
            f"POINT({payload.longitude} {payload.latitude})",
            srid=4326,
            extended=False,
        )

    report = Report(
        user_id=current_user.id if current_user and current_user.is_authenticated else None,
        observed_at=payload.observed_at,
        location=location_wkt,
        heading_degrees=payload.heading_degrees,
        detection_confidence=payload.detection_confidence,
        bounding_box=payload.bounding_box,
        source_image_id=payload.source_image_id,
        detection_index=payload.detection_index,
        image_url=payload.image_url,
        crop_url=payload.crop_url,
        model_version=payload.model_version,
    )

    try:
        db.add(report)
        db.commit()
        db.refresh(report)
    except SQLAlchemyError:
        db.rollback()
        # Log safely without leaking raw credentials or sensitive information
        logger.exception("Database error occurred while inserting report.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create report due to a database error.",
        ) from None
    except Exception:
        db.rollback()
        logger.exception("Unexpected error occurred while processing report creation.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while processing the request.",
        ) from None

    return ReportResponse.from_db_model(
        report,
        latitude=payload.latitude,
        longitude=payload.longitude,
    )


@router.post(
    "/{report_id}/associate",
    response_model=ReportAssociationResponse,
    status_code=status.HTTP_200_OK,
    summary="Evaluate and associate a pothole report with nearby candidate matches",
    description=(
        "Retrieves the source report, finds nearby candidate reports within the configured "
        "time and distance windows, computes normalized distance/time association scores, "
        "and persists qualifying associations."
    ),
)
def associate_report(
    report_id: uuid.UUID,
    db: Session = Depends(get_db),
    service: AssociationService = Depends(get_association_service),
    current_admin: AuthUser = Depends(get_current_admin),
) -> ReportAssociationResponse:
    """Evaluate and persist duplicate pothole associations for a report."""
    try:
        return service.evaluate_and_associate(db=db, report_id=report_id)
    except ReportNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from None
    except ReportMissingLocationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from None
    except InvalidAssociationConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Association pipeline configuration error: {exc}",
        ) from None
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Database error occurred while evaluating report associations.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to evaluate report association due to a database error.",
        ) from None
    except Exception:
        db.rollback()
        logger.exception("Unexpected error occurred while processing report association.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while processing the request.",
        ) from None


@router.post(
    "/{report_id}/images",
    response_model=ReportResponse,
    status_code=status.HTTP_200_OK,
    summary="Upload original and cropped pothole observation images to private storage",
    description=(
        "Validates and uploads both original and cropped pothole images to the private "
        "Supabase Storage bucket 'pothole-images'. Scopes object paths to the report ID "
        "and updates the report's image_url and crop_url fields with storage paths."
    ),
)
async def upload_report_images(
    report_id: uuid.UUID,
    original_image: Annotated[UploadFile, File(description="Full original observation image (JPEG/PNG/WebP, <= 5MB)")],
    cropped_image: Annotated[UploadFile, File(description="Cropped pothole detection image (JPEG/PNG/WebP, <= 5MB)")],
    db: Session = Depends(get_db),
    storage_service: SupabaseStorageService = Depends(get_storage_service),
    current_user: AuthUser = Depends(get_current_user),
) -> ReportResponse:
    """Upload observation and cropped images for an existing report."""
    # 1. Verify report exists in database before proceeding
    report = db.get(Report, report_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Report with id '{report_id}' was not found.",
        )

    # 2. Read file contents into memory
    try:
        orig_bytes = await original_image.read()
    except Exception as exc:
        logger.error(f"Failed to read original_image: {exc}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Failed to read original_image file.",
        ) from None

    try:
        crop_bytes = await cropped_image.read()
    except Exception as exc:
        logger.error(f"Failed to read cropped_image: {exc}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Failed to read cropped_image file.",
        ) from None

    # 3. Validate image types (JPEG, PNG, WebP) and size limits (<= 5 MB) via magic bytes
    try:
        orig_mime, orig_ext = validate_image_file(orig_bytes, field_name="original_image")
        crop_mime, crop_ext = validate_image_file(crop_bytes, field_name="cropped_image")
    except InvalidImageError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from None

    # 4. Generate predictable, unique object paths scoped to report_id
    orig_path = f"reports/{report_id}/original{orig_ext}"
    crop_path = f"reports/{report_id}/cropped{crop_ext}"

    # 5. Upload files to private Supabase Storage bucket with rollback tracking
    uploaded_paths: list[str] = []
    try:
        storage_service.upload_file(
            object_path=orig_path,
            data=orig_bytes,
            content_type=orig_mime,
            upsert=True,
        )
        uploaded_paths.append(orig_path)

        storage_service.upload_file(
            object_path=crop_path,
            data=crop_bytes,
            content_type=crop_mime,
            upsert=True,
        )
        uploaded_paths.append(crop_path)
    except StorageConfigurationError as exc:
        storage_service.clean_up_files(uploaded_paths)
        logger.error(f"Storage configuration error: {exc}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Storage service is not configured properly.",
        ) from None
    except StorageUploadError as exc:
        storage_service.clean_up_files(uploaded_paths)
        logger.error(f"Storage upload error: {exc}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to upload images to storage service.",
        ) from None
    except Exception as exc:
        storage_service.clean_up_files(uploaded_paths)
        logger.exception(f"Unexpected error during image upload: {exc}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while uploading images.",
        ) from None

    # 6. Update database record with storage object paths in a safe transaction
    try:
        report.image_url = orig_path
        report.crop_url = crop_path
        db.commit()
        db.refresh(report)
    except SQLAlchemyError:
        db.rollback()
        storage_service.clean_up_files(uploaded_paths)
        logger.exception("Database error occurred while saving report image paths.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update report with image paths due to a database error.",
        ) from None
    except Exception:
        db.rollback()
        storage_service.clean_up_files(uploaded_paths)
        logger.exception("Unexpected error occurred while updating report image paths.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while saving image paths.",
        ) from None

    return ReportResponse.from_db_model(report)


@router.post(
    "/video-survey",
    response_model=VideoSurveyResponse,
    status_code=status.HTTP_200_OK,
    summary="Process synchronized road video and 1-Hz GPS telemetry survey",
    description=(
        "Accepts an .mp4 road video and 1-Hz telemetry.csv, samples frames at sample_fps, "
        "linearly interpolates GPS per frame, offloads batched YOLO11m inference to the local "
        "GPU tunnel, runs spatial-temporal-visual duplicate association, and returns canonical incidents."
    ),
)
async def submit_video_survey(
    video: Annotated[UploadFile, File(description="Road survey .mp4 video file")],
    telemetry: Annotated[UploadFile, File(description="1-Hz GPS telemetry .csv file")],
    user_id: Annotated[str, Form(description="Submitting user UUID or 'anonymous'")] = "anonymous",
    sample_fps: Annotated[float, Form(gt=0.0, le=60.0, description="Frame sampling rate in FPS")] = 5.0,
    db: Session = Depends(get_db),
    video_service: VideoSurveyService = Depends(get_video_survey_service),
    current_user: AuthUser = Depends(get_current_user),
) -> VideoSurveyResponse:
    """Process a synchronized road video + GPS telemetry survey."""
    resolved_user_id: uuid.UUID | None = None
    if user_id and user_id.lower() != "anonymous":
        try:
            resolved_user_id = uuid.UUID(user_id)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="user_id must be a valid UUID or 'anonymous'.",
            ) from None
    elif current_user and current_user.is_authenticated:
        resolved_user_id = current_user.id

    try:
        video_bytes = await video.read()
        telemetry_bytes = await telemetry.read()
    except Exception as exc:
        logger.error("Failed to read video survey uploads: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Failed to read uploaded video or telemetry file.",
        ) from None

    try:
        return await video_service.process_video_survey(
            db=db,
            video_bytes=video_bytes,
            telemetry_bytes=telemetry_bytes,
            user_id=resolved_user_id,
            sample_fps=sample_fps,
        )
    except RemoteDetectorOfflineError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from None
    except RemoteDetectorAuthError as exc:
        logger.error("Remote GPU tunnel auth error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from None
    except (VideoSyncError, VideoSurveyError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from None
    except RemoteDetectorError as exc:
        logger.error("Remote detector error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from None
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Database error occurred while processing video survey.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to process video survey due to a database error.",
        ) from None


def _resolve_safe_survey_asset(base_dir: Path, *parts: str) -> Path:
    """Safely resolves a local survey media file and prevents path traversal."""
    for part in parts:
        if not part or ".." in part or "/" in part or "\\" in part:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid asset path parameter.",
            )
    resolved_base = base_dir.resolve()
    target = (resolved_base / Path(*parts)).resolve()
    if not target.is_relative_to(resolved_base) or not target.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Survey media asset not found.",
        )
    return target


@router.get(
    "/video-survey/{survey_id}/annotated-frames/{filename}",
    summary="Serve an annotated frame JPEG with bounding boxes drawn",
)
def get_survey_annotated_frame(survey_id: str, filename: str) -> FileResponse:
    path = _resolve_safe_survey_asset(Path("local_surveys"), survey_id, "annotated_frames", filename)
    return FileResponse(path, media_type="image/jpeg")


@router.get(
    "/video-survey/{survey_id}/frames/{filename}",
    summary="Serve a raw sampled frame JPEG from a video survey",
)
def get_survey_raw_frame(survey_id: str, filename: str) -> FileResponse:
    path = _resolve_safe_survey_asset(Path("local_surveys"), survey_id, "frames", filename)
    return FileResponse(path, media_type="image/jpeg")


@router.get(
    "/video-survey/{survey_id}/crops/{filename}",
    summary="Serve a cropped pothole JPEG from a video survey",
)
def get_survey_crop(survey_id: str, filename: str) -> FileResponse:
    path = _resolve_safe_survey_asset(Path("local_surveys"), survey_id, "crops", filename)
    return FileResponse(path, media_type="image/jpeg")


@router.get(
    "/video-survey/{survey_id}/annotated-video",
    summary="Serve the full annotated .mp4 video for a survey",
)
def get_survey_annotated_video(survey_id: str) -> FileResponse:
    if not survey_id or ".." in survey_id or "/" in survey_id or "\\" in survey_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid survey_id.")
    path = _resolve_safe_survey_asset(Path("logs"), f"annotated_{survey_id}.mp4")
    return FileResponse(path, media_type="video/mp4", filename=f"annotated_{survey_id}.mp4")


@router.get(
    "/{report_id}/image",
    summary="Serve original or cropped image for a report",
)
def get_report_image(
    report_id: uuid.UUID,
    kind: str = Query(default="original", pattern="^(original|crop)$"),
    db: Session = Depends(get_db),
    storage_service: SupabaseStorageService = Depends(get_storage_service),
) -> Response:
    report = db.get(Report, report_id)
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")

    object_path = report.crop_url if kind == "crop" else report.image_url
    if not object_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not available for this report.")

    # 1. Local survey disk path
    if object_path.startswith("local_surveys/"):
        rel = object_path[len("local_surveys/"):]
        parts = [p for p in rel.split("/") if p]
        local_file = _resolve_safe_survey_asset(Path("local_surveys"), *parts)
        return FileResponse(local_file, media_type="image/jpeg")

    # 2. Supabase private storage
    try:
        img_bytes = storage_service.download_file(object_path)
    except Exception:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found in storage.") from None

    media_type = "image/png" if object_path.lower().endswith(".png") else "image/webp" if object_path.lower().endswith(".webp") else "image/jpeg"
    return Response(content=img_bytes, media_type=media_type)
