from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.auth import build_auth_user, get_current_user
from app.db.session import get_db
from app.schemas.auth import (
    AuthUser,
    SignUpResponse,
    SignUpUserSummary,
    TokenResponse,
    UserLoginRequest,
    UserSignUpRequest,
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
    "/signup",
    response_model=SignUpResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Sign up a new user via Supabase Auth",
    description="Registers a new user account via Supabase Auth and returns sanitized user details.",
)
def sign_up(
    payload: UserSignUpRequest,
    auth_svc: SupabaseAuthService = Depends(get_auth_service),
) -> SignUpResponse:
    try:
        result = auth_svc.sign_up(
            email=str(payload.email),
            password=payload.password,
            user_metadata=payload.data,
        )
        raw_user = result.get("user") if isinstance(result.get("user"), dict) else result
        raw_id = raw_user.get("id") if isinstance(raw_user, dict) else None
        user_uuid: uuid.UUID | None = None
        if raw_id:
            try:
                user_uuid = uuid.UUID(str(raw_id))
            except ValueError:
                user_uuid = None

        meta = raw_user.get("user_metadata") or {} if isinstance(raw_user, dict) else {}
        full_name = meta.get("full_name") or meta.get("name")
        email_confirmed = bool(raw_user.get("email_confirmed_at") or raw_user.get("confirmed_at")) if isinstance(raw_user, dict) else False

        return SignUpResponse(
            status="success",
            message="User registered successfully",
            user=SignUpUserSummary(
                id=user_uuid,
                email=str(raw_user.get("email") or payload.email) if isinstance(raw_user, dict) else str(payload.email),
                full_name=str(full_name) if full_name else None,
                email_confirmed=email_confirmed,
            ),
        )
    except SupabaseAuthError as e:
        logger.warning("Sign up failed for %s: %s", payload.email, e)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Authenticate user and obtain JWT token",
    description="Validates user credentials against Supabase Auth and returns access token with sanitized user profile.",
)
def login(
    payload: UserLoginRequest,
    db: Session = Depends(get_db),
    auth_svc: SupabaseAuthService = Depends(get_auth_service),
) -> TokenResponse:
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

    raw_user = tokens.get("user") or {}
    user_id_raw = raw_user.get("id")
    auth_user: AuthUser | None = None
    if user_id_raw:
        try:
            user_uuid = uuid.UUID(str(user_id_raw))
            meta = raw_user.get("user_metadata") or {}
            full_name = meta.get("full_name") or meta.get("name")
            auth_user = build_auth_user(
                db=db,
                user_uuid=user_uuid,
                email=str(raw_user.get("email") or payload.email),
                full_name=str(full_name) if full_name else None,
                token_role=str(raw_user.get("role", "authenticated")),
            )
        except ValueError:
            auth_user = None

    return TokenResponse(
        access_token=tokens.get("access_token", ""),
        token_type=tokens.get("token_type", "bearer"),
        expires_in=tokens.get("expires_in"),
        refresh_token=tokens.get("refresh_token"),
        user=auth_user,
    )


@router.get(
    "/me",
    response_model=AuthUser,
    status_code=status.HTTP_200_OK,
    summary="Get current user identity and RBAC profile",
    description="Returns the authenticated user details and internal administrative privileges.",
)
def get_me(
    current_user: AuthUser = Depends(get_current_user),
) -> AuthUser:
    return current_user
