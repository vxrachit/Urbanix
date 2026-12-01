from datetime import datetime
from typing import Any
import uuid
from pydantic import BaseModel, ConfigDict, Field


class UserSignUpRequest(BaseModel):
    email: str = Field(..., min_length=3, description="User email address")
    password: str = Field(..., min_length=6, description="User password (min 6 characters)")
    data: dict[str, Any] | None = Field(default=None, description="Optional user metadata")


class UserLoginRequest(BaseModel):
    email: str = Field(..., min_length=3, description="User email address")
    password: str = Field(..., min_length=1, description="User password")


class AuthUser(BaseModel):
    """
    Authenticated user model representing the caller context.
    Consolidates Supabase Auth identities with internal Urbanix RBAC records.
    """
    id: uuid.UUID
    email: str
    full_name: str | None = None
    is_authenticated: bool = True
    role: str = "authenticated"  # "authenticated" or "admin"
    is_admin: bool = False
    admin_role: str | None = None  # e.g. "admin", "superadmin", "moderator"
    permissions: list[str] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int | None = None
    refresh_token: str | None = None
    user: AuthUser | None = None


class SignUpUserSummary(BaseModel):
    id: uuid.UUID | None = None
    email: str
    full_name: str | None = None
    email_confirmed: bool = False


class SignUpResponse(BaseModel):
    status: str = "success"
    message: str = "User registered successfully"
    user: SignUpUserSummary


class AdminUserCreate(BaseModel):
    user_id: uuid.UUID
    email: str = Field(..., min_length=3, description="User email address")
    role: str = Field(default="admin", description="Admin role: 'admin' or 'superadmin'")
    permissions: list[str] | None = Field(default=None, description="Granular permissions list")


class AdminUserUpdate(BaseModel):
    role: str | None = Field(default=None, description="Admin role: 'admin' or 'superadmin'")
    is_active: bool | None = Field(default=None, description="Active status")
    permissions: list[str] | None = Field(default=None, description="Granular permissions list")


class AdminUserResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    role: str
    is_active: bool
    permissions: list[str] | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
