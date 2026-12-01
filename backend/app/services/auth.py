from __future__ import annotations

import logging
from typing import Any
import uuid
import jwt
from jwt import PyJWKClient
from jwt.exceptions import ExpiredSignatureError, InvalidTokenError, PyJWTError
import requests

from app.core.config import settings

logger = logging.getLogger(__name__)


class SupabaseAuthError(Exception):
    """Base exception for Supabase authentication errors."""
    pass


class InvalidCredentialsError(SupabaseAuthError):
    """Raised when authentication credentials (email/password) are invalid."""
    pass


class AuthenticationFailedError(SupabaseAuthError):
    """Raised when token validation or authentication fails."""
    pass


class SupabaseAuthService:
    """
    Service responsible for interacting with Supabase Auth:
    - Verifying Supabase JWTs locally via PyJWT (using SUPABASE_JWT_SECRET)
    - Fallback verification via Supabase /auth/v1/user endpoint
    - User sign up and user sign in against Supabase GoTrue Auth REST endpoints
    """

    def __init__(self) -> None:
        self.supabase_url = (settings.SUPABASE_URL or "").rstrip("/")
        self.jwt_secret = settings.SUPABASE_JWT_SECRET
        self.jwt_algorithm = settings.SUPABASE_JWT_ALGORITHM
        self.jwt_audience = settings.SUPABASE_JWT_AUDIENCE
        self.anon_key = settings.SUPABASE_ANON_KEY or settings.SUPABASE_SECRET_KEY
        self._jwks_client: PyJWKClient | None = None

    def _get_jwks_client(self) -> PyJWKClient | None:
        if not self.supabase_url:
            return None
        if self._jwks_client is None:
            jwks_url = f"{self.supabase_url}/auth/v1/.well-known/jwks.json"
            self._jwks_client = PyJWKClient(jwks_url, cache_keys=True, lifespan=3600)
        return self._jwks_client

    def _decode_with_key(self, token: str, key: Any, algorithms: list[str]) -> dict[str, Any]:
        try:
            return jwt.decode(
                token,
                key,
                algorithms=algorithms,
                audience=self.jwt_audience,
                options={"verify_exp": True},
            )
        except jwt.InvalidAudienceError:
            return jwt.decode(
                token,
                key,
                algorithms=algorithms,
                options={"verify_aud": False, "verify_exp": True},
            )

    def verify_jwt(self, token: str) -> dict[str, Any]:
        """
        Verifies a Supabase JWT token.
        Supports both asymmetric ES256/RS256 (via Supabase JWKS) and symmetric HS256
        (via SUPABASE_JWT_SECRET), with fallback to Supabase /auth/v1/user.

        Returns decoded payload containing at least:
        - "sub": user UUID
        - "email": user email
        - "role": token role (e.g. "authenticated")
        """
        if not token:
            raise AuthenticationFailedError("Bearer token is empty")

        try:
            unverified_header = jwt.get_unverified_header(token)
            token_alg = str(unverified_header.get("alg", self.jwt_algorithm)).upper()
        except PyJWTError:
            token_alg = self.jwt_algorithm.upper()

        # 1a. Asymmetric verification via JWKS (ES256 / RS256 used by modern Supabase projects)
        if token_alg in ("ES256", "RS256", "ES384", "RS384") and self.supabase_url:
            jwks_client = self._get_jwks_client()
            if jwks_client is not None:
                try:
                    signing_key = jwks_client.get_signing_key_from_jwt(token)
                    return self._decode_with_key(token, signing_key.key, [token_alg])
                except ExpiredSignatureError as e:
                    raise AuthenticationFailedError("Token has expired") from e
                except PyJWTError as e:
                    logger.warning("JWKS JWT verification failed (%s): %s. Attempting remote fallback.", token_alg, e)
                except Exception as e:
                    logger.warning("JWKS fetch/verification error: %s. Attempting remote fallback.", e)

        # 1b. Symmetric verification via SUPABASE_JWT_SECRET (HS256)
        if token_alg.startswith("HS") and self.jwt_secret:
            try:
                return self._decode_with_key(token, self.jwt_secret, [token_alg])
            except ExpiredSignatureError as e:
                raise AuthenticationFailedError("Token has expired") from e
            except PyJWTError as e:
                logger.warning("Local HS256 JWT verification failed: %s. Attempting remote fallback.", e)

        # 2. Remote verification against Supabase Auth API /auth/v1/user
        if self.supabase_url:
            headers = {
                "Authorization": f"Bearer {token}",
            }
            if self.anon_key:
                headers["apikey"] = self.anon_key

            try:
                resp = requests.get(
                    f"{self.supabase_url}/auth/v1/user",
                    headers=headers,
                    timeout=5.0,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    user_id = data.get("id")
                    email = data.get("email")
                    return {
                        "sub": user_id,
                        "email": email,
                        "role": data.get("role", "authenticated"),
                        "user_metadata": data.get("user_metadata", {}),
                    }
                elif resp.status_code == 401 or resp.status_code == 403:
                    raise AuthenticationFailedError(f"Invalid or expired Supabase token: {resp.text}")
                else:
                    logger.error("Supabase user API returned unexpected status %s: %s", resp.status_code, resp.text)
            except requests.RequestException as e:
                logger.error("Network error reaching Supabase Auth service: %s", e)

        raise AuthenticationFailedError("Could not validate credentials or token")

    def sign_up(self, email: str, password: str, user_metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        """
        Signs up a user with email and password using Supabase Auth endpoint.
        """
        if not self.supabase_url:
            raise SupabaseAuthError("SUPABASE_URL is not configured")

        headers = {
            "Content-Type": "application/json",
        }
        if self.anon_key:
            headers["apikey"] = self.anon_key

        payload = {
            "email": email,
            "password": password,
            "data": user_metadata or {},
        }

        try:
            resp = requests.post(
                f"{self.supabase_url}/auth/v1/signup",
                headers=headers,
                json=payload,
                timeout=5.0,
            )
            if resp.status_code in (200, 201):
                return resp.json()
            else:
                err_msg = resp.json().get("msg") or resp.json().get("error_description") or resp.text
                raise SupabaseAuthError(f"Sign up failed ({resp.status_code}): {err_msg}")
        except requests.RequestException as e:
            raise SupabaseAuthError(f"Connection error to Supabase Auth: {e}") from e

    def sign_in(self, email: str, password: str) -> dict[str, Any]:
        """
        Signs in a user with email and password via Supabase Auth token endpoint.
        Returns token response containing access_token, refresh_token, user, etc.
        """
        if not self.supabase_url:
            raise SupabaseAuthError("SUPABASE_URL is not configured")

        headers = {
            "Content-Type": "application/json",
        }
        if self.anon_key:
            headers["apikey"] = self.anon_key

        payload = {
            "email": email,
            "password": password,
        }

        try:
            resp = requests.post(
                f"{self.supabase_url}/auth/v1/token?grant_type=password",
                headers=headers,
                json=payload,
                timeout=5.0,
            )
            if resp.status_code == 200:
                return resp.json()
            elif resp.status_code in (400, 401):
                err_msg = resp.json().get("error_description") or resp.json().get("msg") or "Invalid credentials"
                raise InvalidCredentialsError(err_msg)
            else:
                raise SupabaseAuthError(f"Sign in failed ({resp.status_code}): {resp.text}")
        except requests.RequestException as e:
            raise SupabaseAuthError(f"Connection error to Supabase Auth: {e}") from e

    def admin_create_user(self, email: str, password: str, auto_confirm: bool = True) -> dict[str, Any]:
        """
        Creates a user directly via the Supabase Admin API (Service Role Key).
        Bypasses public signup email rate limits and sets email_confirm=True immediately.
        """
        service_key = settings.SUPABASE_SECRET_KEY
        if not self.supabase_url or not service_key:
            raise SupabaseAuthError("SUPABASE_SECRET_KEY is required to create users via Admin API")

        headers = {
            "apikey": service_key,
            "Authorization": f"Bearer {service_key}",
            "Content-Type": "application/json",
        }
        url = f"{self.supabase_url}/auth/v1/admin/users"
        payload = {
            "email": email,
            "password": password,
            "email_confirm": auto_confirm,
        }
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=5.0)
            if resp.status_code in (200, 201):
                return resp.json()
            else:
                err_data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
                err_msg = err_data.get("msg") or err_data.get("message") or err_data.get("error_description") or resp.text
                raise SupabaseAuthError(f"Admin user creation failed ({resp.status_code}): {err_msg}")
        except requests.RequestException as e:
            raise SupabaseAuthError(f"Connection error to Supabase Auth Admin API: {e}") from e

    def confirm_user_email(self, user_id: str | uuid.UUID) -> bool:
        """
        Auto-confirms a user's email using the Supabase Service Role Key (Admin API).
        Useful for admin provisioning and test fixtures.
        """
        service_key = settings.SUPABASE_SECRET_KEY
        if not self.supabase_url or not service_key:
            return False

        headers = {
            "apikey": service_key,
            "Authorization": f"Bearer {service_key}",
            "Content-Type": "application/json",
        }
        url = f"{self.supabase_url}/auth/v1/admin/users/{user_id}"
        try:
            resp = requests.put(url, headers=headers, json={"email_confirm": True}, timeout=5.0)
            return resp.status_code in (200, 204)
        except Exception as e:
            logger.warning("Could not auto-confirm email for user %s: %s", user_id, e)
            return False


auth_service = SupabaseAuthService()


def get_auth_service() -> SupabaseAuthService:
    return auth_service
