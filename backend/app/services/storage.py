from __future__ import annotations

import logging
from typing import Any
import requests

from app.core.config import settings

logger = logging.getLogger(__name__)

# Maximum file size: 5 MB (5 * 1024 * 1024 bytes)
MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024


# ==============================================================================
# EXCEPTIONS
# ==============================================================================

class StorageServiceError(Exception):
    """Base exception for Supabase storage service errors."""
    pass


class InvalidImageError(StorageServiceError):
    """Raised when an uploaded file fails validation (empty, oversized, wrong format)."""
    pass


class StorageConfigurationError(StorageServiceError):
    """Raised when Supabase Storage credentials or URLs are missing."""
    pass


class StorageUploadError(StorageServiceError):
    """Raised when uploading an object to Supabase Storage fails."""
    pass


class StorageDownloadError(StorageServiceError):
    """Raised when downloading an object from Supabase Storage fails."""
    pass


# ==============================================================================
# IMAGE VALIDATION
# ==============================================================================

def validate_image_file(data: bytes, field_name: str = "image") -> tuple[str, str]:
    """
    Validates file size and magic bytes for JPEG, PNG, and WebP images.
    Does not trust client-provided filenames or Content-Type headers.

    Returns:
        tuple of (mime_type, extension) e.g. ("image/jpeg", ".jpg")

    Raises:
        InvalidImageError: If the file is empty, exceeds 5 MB, or is not JPEG/PNG/WebP.
    """
    if len(data) == 0:
        raise InvalidImageError(f"{field_name} is empty.")

    if len(data) > MAX_IMAGE_SIZE_BYTES:
        raise InvalidImageError(
            f"{field_name} exceeds the maximum allowed size of 5 MB ({len(data)} bytes)."
        )

    # Magic bytes check
    # JPEG: \xff\xd8\xff
    if len(data) >= 3 and data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", ".jpg"

    # PNG: \x89PNG\r\n\x1a\n
    if len(data) >= 8 and data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", ".png"

    # WebP: 'RIFF' at offset 0 and 'WEBP' at offset 8
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", ".webp"

    raise InvalidImageError(
        f"{field_name} has an invalid or unsupported image format. Supported formats: JPEG, PNG, WebP."
    )


# ==============================================================================
# SUPABASE STORAGE CLIENT
# ==============================================================================

class SupabaseStorageService:
    """
    Service client for interacting with private Supabase Storage buckets via REST API.
    Does not expose permanent public URLs or credentials.
    """

    def __init__(
        self,
        supabase_url: str | None = None,
        supabase_secret_key: str | None = None,
        bucket: str | None = None,
        timeout: int = 30,
    ):
        self.supabase_url = (
            supabase_url
            if supabase_url is not None
            else settings.SUPABASE_URL
        )
        self.secret_key = (
            supabase_secret_key
            if supabase_secret_key is not None
            else settings.SUPABASE_SECRET_KEY
        )
        self.bucket = (
            bucket
            if bucket is not None
            else settings.SUPABASE_STORAGE_BUCKET
        )
        self.timeout = timeout

    def _get_headers(self, content_type: str | None = None) -> dict[str, str]:
        if not self.supabase_url:
            raise StorageConfigurationError("SUPABASE_URL is not configured.")
        if not self.secret_key:
            raise StorageConfigurationError("SUPABASE_SECRET_KEY is not configured.")

        headers = {
            "Authorization": f"Bearer {self.secret_key}",
            "apikey": self.secret_key,
        }
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    def upload_file(
        self,
        object_path: str,
        data: bytes,
        content_type: str,
        upsert: bool = True,
    ) -> str:
        """
        Uploads raw image bytes to the private bucket at the given object path.
        Returns the stored object path on success.
        """
        headers = self._get_headers(content_type=content_type)
        if upsert:
            headers["x-upsert"] = "true"

        url = f"{self.supabase_url}/storage/v1/object/{self.bucket}/{object_path}"

        try:
            response = requests.post(
                url,
                headers=headers,
                data=data,
                timeout=self.timeout,
            )
        except requests.Timeout:
            logger.error(f"Timeout uploading object to Supabase Storage at {object_path}")
            raise StorageUploadError("Supabase Storage upload timed out.") from None
        except requests.RequestException as exc:
            logger.error(f"Network error uploading to Supabase Storage: {exc}")
            raise StorageUploadError("Unable to connect to Supabase Storage.") from None

        if not response.ok:
            logger.error(
                f"Supabase Storage upload error (HTTP {response.status_code}): {response.text}"
            )
            raise StorageUploadError(
                f"Supabase Storage upload failed with status {response.status_code}."
            )

        return object_path

    def download_file(self, object_path: str) -> bytes:
        """
        Retrieves raw image bytes of a private storage object from Supabase Storage.
        Does not generate or expose signed URLs.
        """
        if not object_path:
            raise StorageDownloadError("Object path cannot be empty.")

        if not self.bucket:
            raise StorageConfigurationError("SUPABASE_STORAGE_BUCKET is not configured.")

        headers = self._get_headers()
        url = f"{self.supabase_url}/storage/v1/object/{self.bucket}/{object_path}"

        try:
            response = requests.get(url, headers=headers, timeout=self.timeout)
            if not response.ok:
                # Only try /authenticated/ fallback for 401/403 auth issues, not missing objects
                body_lower = (response.text or "").lower()
                is_missing = response.status_code == 404 or "not_found" in body_lower or "object not found" in body_lower
                if not is_missing:
                    alt_url = f"{self.supabase_url}/storage/v1/object/authenticated/{self.bucket}/{object_path}"
                    alt_response = requests.get(alt_url, headers=headers, timeout=self.timeout)
                    if alt_response.ok:
                        return alt_response.content
                logger.warning(
                    f"Supabase Storage download error for '{object_path}' (HTTP {response.status_code})"
                )
                raise StorageDownloadError(
                    f"Failed to download object '{object_path}' (HTTP {response.status_code})."
                )
            return response.content
        except requests.Timeout:
            logger.error(f"Timeout downloading object '{object_path}' from Supabase Storage.")
            raise StorageDownloadError("Supabase Storage download timed out.") from None
        except requests.RequestException as exc:
            logger.error(f"Network error downloading object '{object_path}': {exc}")
            raise StorageDownloadError("Unable to connect to Supabase Storage.") from None

    def delete_file(self, object_path: str) -> bool:
        """
        Deletes a stored object from the bucket. Used for rolling back partial failures.
        Never raises exceptions to prevent masking original errors.
        """
        if not self.supabase_url or not self.secret_key:
            return False

        url = f"{self.supabase_url}/storage/v1/object/{self.bucket}/{object_path}"
        headers = self._get_headers()

        try:
            response = requests.delete(url, headers=headers, timeout=self.timeout)
            if response.ok:
                logger.info(f"Cleaned up object '{object_path}' from bucket '{self.bucket}'.")
                return True
            logger.warning(
                f"Failed to delete object '{object_path}' (HTTP {response.status_code}): {response.text}"
            )
            return False
        except Exception as exc:
            logger.warning(f"Error during cleanup of '{object_path}': {exc}")
            return False

    def clean_up_files(self, object_paths: list[str]) -> None:
        """Cleans up a list of uploaded object paths."""
        for path in object_paths:
            self.delete_file(path)


def get_storage_service() -> SupabaseStorageService:
    """FastAPI dependency provider for SupabaseStorageService."""
    return SupabaseStorageService()
