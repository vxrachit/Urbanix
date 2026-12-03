from __future__ import annotations

import logging
from typing import Any
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import get_current_admin, require_admin_role
from app.db.models.admin import AdminUser
from app.db.models.association import Association
from app.db.models.pothole import Pothole
from app.db.models.report import Report
from app.db.session import get_db
from app.schemas.auth import (
    AdminUserCreate,
    AdminUserResponse,
    AdminUserUpdate,
    AuthUser,
    TokenResponse,
    UserLoginRequest,
)
from app.services.auth import (
    InvalidCredentialsError,
    SupabaseAuthError,
    SupabaseAuthService,
    get_auth_service,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Authenticate administrator credentials",
    description="Authenticates via Supabase Auth and strictly validates that the user is an active administrator in admin_users.",
)
def admin_login(
    payload: UserLoginRequest,
    db: Session = Depends(get_db),
    auth_svc: SupabaseAuthService = Depends(get_auth_service),
) -> TokenResponse:
    # 1. Authenticate with Supabase Auth
    try:
        tokens = auth_svc.sign_in(
            email=str(payload.email),
            password=payload.password,
        )
    except InvalidCredentialsError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(e),
            headers={"WWW-Authenticate": "Bearer"},
        )
    except SupabaseAuthError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    # 2. Extract Supabase user UUID
    user_info = tokens.get("user") or {}
    user_id_raw = user_info.get("id")
    if not user_id_raw:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not extract user identity from Supabase Auth",
        )

    try:
        user_uuid = uuid.UUID(str(user_id_raw))
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Supabase user ID format",
        )

    # 3. Enforce that this user exists and is active in the internal admin_users table
    stmt = select(AdminUser).where(AdminUser.user_id == user_uuid, AdminUser.is_active.is_(True))
    admin_record = db.execute(stmt).scalar_one_or_none()

    if not admin_record:
        logger.warning("Non-admin user %s attempted admin login.", payload.email)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: this account does not have administrative privileges",
        )

    user_meta = user_info.get("user_metadata") or {}
    full_name = user_meta.get("full_name") or user_meta.get("name")
    sanitized_admin = AuthUser(
        id=user_uuid,
        email=str(user_info.get("email") or admin_record.email),
        full_name=str(full_name) if full_name else None,
        is_authenticated=True,
        role="admin",
        is_admin=True,
        admin_role=admin_record.role,
        permissions=list(admin_record.permissions) if admin_record.permissions else [],
    )

    return TokenResponse(
        access_token=tokens.get("access_token", ""),
        token_type=tokens.get("token_type", "bearer"),
        expires_in=tokens.get("expires_in"),
        refresh_token=tokens.get("refresh_token"),
        user=sanitized_admin,
    )


@router.get(
    "/me",
    response_model=AuthUser,
    status_code=status.HTTP_200_OK,
    summary="Get current administrator profile",
    description="Returns identity and role permissions of the logged-in administrator.",
)
def get_admin_me(
    current_admin: AuthUser = Depends(get_current_admin),
) -> AuthUser:
    return current_admin


@router.get(
    "/admins",
    response_model=list[AdminUserResponse],
    status_code=status.HTTP_200_OK,
    summary="List all internal admin accounts",
    description="Retrieves registered administrator accounts from the internal admin_users table.",
)
def list_admins(
    db: Session = Depends(get_db),
    current_admin: AuthUser = Depends(get_current_admin),
) -> list[AdminUserResponse]:
    stmt = select(AdminUser).order_by(AdminUser.created_at.desc())
    admins = db.execute(stmt).scalars().all()
    return [AdminUserResponse.model_validate(a) for a in admins]


@router.post(
    "/admins",
    response_model=AdminUserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new internal administrator (Superadmin only)",
    description="Maps a Supabase Auth user_id to an administrative role in the admin_users table.",
)
def create_admin(
    payload: AdminUserCreate,
    db: Session = Depends(get_db),
    current_admin: AuthUser = Depends(require_admin_role("superadmin")),
) -> AdminUserResponse:
    # Check if user_id or email already exists
    existing = db.execute(
        select(AdminUser).where(
            (AdminUser.user_id == payload.user_id) | (AdminUser.email == payload.email)
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Admin user with this user_id or email already exists",
        )

    admin = AdminUser(
        user_id=payload.user_id,
        email=str(payload.email),
        role=payload.role,
        is_active=True,
        permissions=payload.permissions or [],
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)
    return AdminUserResponse.model_validate(admin)


@router.patch(
    "/admins/{admin_id}",
    response_model=AdminUserResponse,
    status_code=status.HTTP_200_OK,
    summary="Update an existing administrator (Superadmin only)",
)
def update_admin(
    admin_id: uuid.UUID,
    payload: AdminUserUpdate,
    db: Session = Depends(get_db),
    current_admin: AuthUser = Depends(require_admin_role("superadmin")),
) -> AdminUserResponse:
    admin = db.get(AdminUser, admin_id)
    if not admin:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Admin with ID {admin_id} not found",
        )

    if payload.role is not None:
        admin.role = payload.role
    if payload.is_active is not None:
        admin.is_active = payload.is_active
    if payload.permissions is not None:
        admin.permissions = payload.permissions

    db.commit()
    db.refresh(admin)
    return AdminUserResponse.model_validate(admin)


@router.delete(
    "/admins/{admin_id}",
    status_code=status.HTTP_200_OK,
    summary="Delete an administrator (Superadmin only)",
)
def delete_admin(
    admin_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_admin: AuthUser = Depends(require_admin_role("superadmin")),
) -> dict[str, str]:
    admin = db.get(AdminUser, admin_id)
    if not admin:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Admin with ID {admin_id} not found",
        )

    db.delete(admin)
    db.commit()
    return {"message": f"Admin {admin_id} deleted successfully"}


@router.get(
    "/stats",
    status_code=status.HTTP_200_OK,
    summary="Get system-wide statistics (Admin only)",
    description="Returns aggregated metrics of reports, potholes, and duplicate associations.",
)
def get_system_stats(
    db: Session = Depends(get_db),
    current_admin: AuthUser = Depends(get_current_admin),
) -> dict[str, Any]:
    total_potholes = db.execute(select(func.count(Pothole.id))).scalar() or 0
    active_potholes = db.execute(
        select(func.count(Pothole.id)).where(Pothole.merged_into_id.is_(None))
    ).scalar() or 0
    merged_potholes = db.execute(
        select(func.count(Pothole.id)).where(Pothole.merged_into_id.is_not(None))
    ).scalar() or 0
    total_reports = db.execute(select(func.count(Report.id))).scalar() or 0
    total_associations = db.execute(select(func.count(Association.id))).scalar() or 0
    admin_count = db.execute(
        select(func.count(AdminUser.id)).where(AdminUser.is_active.is_(True))
    ).scalar() or 0

    return {
        "potholes": {
            "total": total_potholes,
            "active": active_potholes,
            "merged": merged_potholes,
        },
        "reports": {
            "total": total_reports,
        },
        "associations": {
            "total": total_associations,
        },
        "admins": {
            "active": admin_count,
        },
    }


@router.get(
    "/potholes",
    status_code=status.HTTP_200_OK,
    summary="List potholes for admin inspection (Admin only)",
)
def list_potholes(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    include_merged: bool = Query(False),
    db: Session = Depends(get_db),
    current_admin: AuthUser = Depends(get_current_admin),
) -> list[dict[str, Any]]:
    query = (
        select(
            Pothole,
            func.count(Report.id).label("report_count"),
            func.min(Report.observed_at).label("first_detected_at"),
            func.max(Report.observed_at).label("last_seen_at"),
        )
        .outerjoin(Report, Report.pothole_id == Pothole.id)
        .group_by(Pothole.id)
    )
    if not include_merged:
        query = query.where(Pothole.merged_into_id.is_(None))
    query = query.order_by(Pothole.updated_at.desc()).offset(skip).limit(limit)

    rows = db.execute(query).all()
    pothole_ids = [p.id for p, *_ in rows]

    # Fetch 1 representative report (with image) per pothole in a single query
    rep_by_pothole: dict[uuid.UUID, Report] = {}
    if pothole_ids:
        rep_stmt = (
            select(Report)
            .where(Report.pothole_id.in_(pothole_ids))
            .order_by(Report.image_url.is_(None), Report.observed_at.desc())
        )
        for rep in db.execute(rep_stmt).scalars().all():
            if rep.pothole_id and rep.pothole_id not in rep_by_pothole:
                rep_by_pothole[rep.pothole_id] = rep

    results = []
    for p, report_count, first_dt, last_dt in rows:
        cnt = int(report_count or 0)
        rep = rep_by_pothole.get(p.id)
        results.append({
            "id": str(p.id),
            "detection_count": cnt,
            "report_count": cnt,
            "first_detected_at": (first_dt or p.created_at).isoformat() if (first_dt or p.created_at) else None,
            "last_seen_at": (last_dt or p.updated_at).isoformat() if (last_dt or p.updated_at) else None,
            "status": p.status,
            "merged_into_id": str(p.merged_into_id) if p.merged_into_id else None,
            "representative_report_id": str(rep.id) if rep else None,
            "image_url": rep.image_url if rep else None,
            "crop_url": rep.crop_url if rep else None,
            "bounding_box": rep.bounding_box if rep else None,
            "detection_confidence": rep.detection_confidence if rep else None,
        })
    return results


@router.patch(
    "/potholes/{pothole_id}",
    status_code=status.HTTP_200_OK,
    summary="Update pothole operational status (Admin only)",
    description="Updates the lifecycle status of a pothole (e.g., 'active', 'verified', 'in_progress', 'repaired', 'rejected').",
)
def update_pothole_status(
    pothole_id: uuid.UUID,
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    current_admin: AuthUser = Depends(get_current_admin),
) -> dict[str, Any]:
    pothole = db.get(Pothole, pothole_id)
    if not pothole:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Pothole with ID {pothole_id} not found",
        )

    new_status = payload.get("status")
    if not new_status:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing 'status' in request body",
        )

    pothole.status = str(new_status).lower()
    db.commit()
    db.refresh(pothole)

    return {
        "id": str(pothole.id),
        "status": pothole.status,
        "updated_at": pothole.updated_at.isoformat() if pothole.updated_at else None,
        "message": f"Pothole status updated to '{pothole.status}'",
    }
