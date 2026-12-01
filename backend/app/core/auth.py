from __future__ import annotations

import logging
from typing import Callable
import uuid

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.admin import AdminUser
from app.db.session import get_db
from app.schemas.auth import AuthUser
from app.services.auth import (
    AuthenticationFailedError,
    SupabaseAuthService,
    get_auth_service,
)

logger = logging.getLogger(__name__)

# Standard HTTP Bearer scheme
security_bearer = HTTPBearer(auto_error=False)


def get_current_user_optional(
    auth_header: HTTPAuthorizationCredentials | None = Security(security_bearer),
    db: Session = Depends(get_db),
    auth_svc: SupabaseAuthService = Depends(get_auth_service),
) -> AuthUser | None:
    """
    Parses and verifies Bearer token if present.
    If valid, returns an AuthUser populated with Supabase Auth profile and
    database RBAC information from the admin_users table.
    Returns None if no authorization header is provided.
    """
    if not auth_header or not auth_header.credentials:
        return None

    token = auth_header.credentials
    try:
        payload = auth_svc.verify_jwt(token)
    except AuthenticationFailedError as e:
        logger.warning("Authentication failed: %s", e)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired token: {e}",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except Exception as e:
        logger.error("Unexpected error validating token: %s", e)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication failed",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id_raw = payload.get("sub") or payload.get("id")
    if not user_id_raw:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token payload missing user identifier ('sub')",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_uuid = uuid.UUID(str(user_id_raw))
    except (ValueError, AttributeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid UUID format in token 'sub'",
            headers={"WWW-Authenticate": "Bearer"},
        )

    email = str(payload.get("email") or "")
    user_meta = payload.get("user_metadata") or {}
    full_name = user_meta.get("full_name") or user_meta.get("name")

    return build_auth_user(
        db=db,
        user_uuid=user_uuid,
        email=email,
        full_name=str(full_name) if full_name else None,
        token_role=str(payload.get("role", "authenticated")),
    )


def build_auth_user(
    db: Session,
    user_uuid: uuid.UUID,
    email: str,
    full_name: str | None = None,
    token_role: str = "authenticated",
) -> AuthUser:
    """
    Resolves a verified Supabase user against the internal admin_users table
    and returns a sanitized AuthUser object.
    """
    stmt = select(AdminUser).where(AdminUser.user_id == user_uuid, AdminUser.is_active.is_(True))
    admin_record = db.execute(stmt).scalar_one_or_none()

    if admin_record:
        return AuthUser(
            id=user_uuid,
            email=email or admin_record.email,
            full_name=full_name,
            is_authenticated=True,
            role="admin",
            is_admin=True,
            admin_role=admin_record.role,
            permissions=list(admin_record.permissions) if admin_record.permissions else [],
        )

    return AuthUser(
        id=user_uuid,
        email=email,
        full_name=full_name,
        is_authenticated=True,
        role=token_role,
        is_admin=False,
        admin_role=None,
        permissions=[],
    )


def get_current_user(
    current_user: AuthUser | None = Depends(get_current_user_optional),
) -> AuthUser:
    """
    Enforces authentication.
    If AUTH_REQUIRED is True, requires a valid authenticated user.
    """
    if not settings.AUTH_REQUIRED:
        if current_user:
            return current_user
        # In non-enforced environments without auth header, provide a fallback guest user
        return AuthUser(
            id=uuid.UUID("00000000-0000-0000-0000-000000000000"),
            email="anonymous@urbanix.local",
            is_authenticated=False,
            role="anonymous",
            is_admin=False,
        )

    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return current_user


def get_current_admin(
    current_user: AuthUser = Depends(get_current_user),
) -> AuthUser:
    """
    Enforces that the current authenticated user has administrative privileges.
    Checks that the user exists and is active in the internal admin_users table.
    """
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrative privileges required to access this resource",
        )
    return current_user


def require_admin_role(*allowed_roles: str) -> Callable[[AuthUser], AuthUser]:
    """
    Enforces that the admin user has one of the specified administrative roles
    (e.g., 'superadmin' or 'admin').
    'superadmin' always has access to all roles.
    """
    def _role_checker(admin: AuthUser = Depends(get_current_admin)) -> AuthUser:
        if admin.admin_role == "superadmin":
            return admin
        if admin.admin_role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Operation requires one of the following roles: {', '.join(allowed_roles)}",
            )
        return admin

    return _role_checker


def require_permission(permission: str) -> Callable[[AuthUser], AuthUser]:
    """
    Enforces that the admin user has a specific granular permission.
    'superadmin' automatically satisfies all permissions.
    """
    def _permission_checker(admin: AuthUser = Depends(get_current_admin)) -> AuthUser:
        if admin.admin_role == "superadmin":
            return admin
        if permission not in admin.permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Operation requires permission: '{permission}'",
            )
        return admin

    return _permission_checker
