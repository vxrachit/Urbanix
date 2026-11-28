from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.auth import get_current_user
from app.schemas.auth import (
    AuthUser,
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
    status_code=status.HTTP_201_CREATED,
    summary="Sign up a new user via Supabase Auth",
    description="Registers a new user account via Supabase Auth and returns user confirmation details.",
)
def sign_up(
    payload: UserSignUpRequest,
    auth_svc: SupabaseAuthService = Depends(get_auth_service),
) -> dict[str, Any]:
    try:
        result = auth_svc.sign_up(
            email=str(payload.email),
            password=payload.password,
            user_metadata=payload.data,
        )
        return {
            "status": "success",
            "message": "User registered successfully",
            "data": result,
        }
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
    description="Validates user credentials against Supabase Auth and issues access and refresh tokens.",
)
def login(
    payload: UserLoginRequest,
    auth_svc: SupabaseAuthService = Depends(get_auth_service),
) -> TokenResponse:
    try:
        tokens = auth_svc.sign_in(
            email=str(payload.email),
            password=payload.password,
        )
        return TokenResponse(
            access_token=tokens.get("access_token", ""),
            token_type=tokens.get("token_type", "bearer"),
            expires_in=tokens.get("expires_in"),
            refresh_token=tokens.get("refresh_token"),
            user=tokens.get("user"),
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
