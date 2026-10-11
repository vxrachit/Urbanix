import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from geoalchemy2 import Geography, Geometry
from geoalchemy2.elements import WKTElement
from sqlalchemy import cast, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.models.report import Report
from app.db.session import get_db
from app.schemas.report import (
    NearbyReportItem,
    NearbyReportsResponse,
    ReportCreate,
    ReportResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter()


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
