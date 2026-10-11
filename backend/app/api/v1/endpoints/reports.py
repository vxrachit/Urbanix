import logging

from fastapi import APIRouter, Depends, HTTPException, status
from geoalchemy2.elements import WKTElement
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.models.report import Report
from app.db.session import get_db
from app.schemas.report import ReportCreate, ReportResponse

logger = logging.getLogger(__name__)

router = APIRouter()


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
        observed_at=payload.observed_at,
        location=location_wkt,
        heading_degrees=payload.heading_degrees,
        detection_confidence=payload.detection_confidence,
        bounding_box=payload.bounding_box,
        image_url=payload.image_url,
        crop_url=payload.crop_url,
        model_version=payload.model_version,
    )

    try:
        db.add(report)
        db.commit()
        db.refresh(report)
    except SQLAlchemyError as exc:
        db.rollback()
        # Log safely without leaking raw credentials or sensitive information
        logger.exception("Database error occurred while inserting report.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create report due to a database error.",
        ) from None
    except Exception as exc:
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
