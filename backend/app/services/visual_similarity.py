from __future__ import annotations

import io
import logging
import math
from typing import Any
from PIL import Image

from app.core.config import settings
from app.services.storage import StorageServiceError, SupabaseStorageService

logger = logging.getLogger(__name__)

# Precompute cosine factors for 32-point 1D DCT (first 8 coefficients)
# C[u][x] = cos((2x + 1) * u * pi / 64)
_COS_TABLE = [
    [math.cos((2 * x + 1) * u * math.pi / 64.0) for x in range(32)]
    for u in range(8)
]


class VisualSimilarityError(Exception):
    """Base exception for visual similarity errors."""
    pass


class VisualSimilarityService:
    """
    Computes visual similarity between pothole crop images using perceptual hashing (pHash).
    Calculates normalized Hamming similarity in [0.0, 1.0].
    Fails gracefully on missing, corrupt, or unreadable images.
    """

    def __init__(
        self,
        similarity_threshold: float | None = None,
        enabled: bool | None = None,
    ):
        self.similarity_threshold = (
            similarity_threshold
            if similarity_threshold is not None
            else settings.VISUAL_SIMILARITY_THRESHOLD
        )
        self.enabled = (
            enabled
            if enabled is not None
            else settings.VISUAL_SIMILARITY_ENABLED
        )

    def compute_phash(self, image_bytes: bytes | None) -> int | None:
        """
        Computes a 64-bit DCT-based perceptual hash from raw image bytes.
        Returns None if image cannot be parsed or is empty.
        """
        if not image_bytes:
            return None

        try:
            with Image.open(io.BytesIO(image_bytes)) as img:
                # 1. Normalize: Convert to grayscale and resize to 32x32
                gray = img.convert("L").resize((32, 32), Image.Resampling.LANCZOS)
                pixel_data = list(gray.tobytes())
                matrix = [pixel_data[i * 32 : (i + 1) * 32] for i in range(32)]

                # 2. Separable 2D DCT (first 8x8 low-frequency coefficients)
                # Step 2a: Row-wise 1D DCT (32 rows -> 8 coefficients each)
                row_dct = [
                    [
                        sum(matrix[r][x] * _COS_TABLE[u][x] for x in range(32))
                        for u in range(8)
                    ]
                    for r in range(32)
                ]

                # Step 2b: Column-wise 1D DCT (8 columns -> 8 coefficients each)
                dct_8x8 = [
                    [
                        sum(row_dct[y][u] * _COS_TABLE[v][y] for y in range(32))
                        for u in range(8)
                    ]
                    for v in range(8)
                ]

                # 3. Compute median of AC coefficients (excluding DC term at [0][0])
                ac_values = [
                    dct_8x8[v][u]
                    for v in range(8)
                    for u in range(8)
                    if not (u == 0 and v == 0)
                ]
                ac_values.sort()
                median = (ac_values[31] + ac_values[32]) / 2.0

                # 4. Construct 64-bit perceptual hash
                phash = 0
                for v in range(8):
                    for u in range(8):
                        phash = (phash << 1) | (1 if dct_8x8[v][u] > median else 0)

                return phash
        except Exception as exc:
            logger.debug(f"Failed to compute pHash from image bytes: {exc}")
            return None

    def calculate_hamming_distance(self, hash1: int, hash2: int) -> int:
        """Calculates the number of differing bits between two 64-bit hashes."""
        return bin(hash1 ^ hash2).count("1")

    def calculate_similarity_from_hashes(self, hash1: int, hash2: int) -> float:
        """
        Converts Hamming distance to a normalized similarity score in [0.0, 1.0].
        0 distance -> 1.0 (identical)
        64 distance -> 0.0 (completely inverted)
        """
        dist = self.calculate_hamming_distance(hash1, hash2)
        score = 1.0 - (dist / 64.0)
        return round(max(0.0, min(1.0, score)), 4)

    def compare_images(
        self,
        image1_bytes: bytes | None,
        image2_bytes: bytes | None,
    ) -> float | None:
        """
        Compares two raw image byte payloads and returns similarity score in [0.0, 1.0].
        Returns None if either image is missing or invalid.
        """
        if not image1_bytes or not image2_bytes:
            return None

        h1 = self.compute_phash(image1_bytes)
        h2 = self.compute_phash(image2_bytes)

        if h1 is None or h2 is None:
            return None

        return self.calculate_similarity_from_hashes(h1, h2)

    def compare_crops_from_storage(
        self,
        storage_service: SupabaseStorageService,
        crop_url1: str | None,
        crop_url2: str | None,
    ) -> float | None:
        """
        Retrieves crop images from private Supabase Storage and computes visual similarity.
        Gracefully returns None if either crop path is missing, storage retrieval fails,
        or images cannot be read.
        """
        if not self.enabled:
            return None

        if not crop_url1 or not crop_url2:
            return None

        try:
            bytes1 = storage_service.download_file(crop_url1)
        except (StorageServiceError, Exception) as exc:
            logger.debug(f"Could not retrieve crop image '{crop_url1}' from storage: {exc}")
            return None

        try:
            bytes2 = storage_service.download_file(crop_url2)
        except (StorageServiceError, Exception) as exc:
            logger.debug(f"Could not retrieve crop image '{crop_url2}' from storage: {exc}")
            return None

        return self.compare_images(bytes1, bytes2)


def get_visual_similarity_service() -> VisualSimilarityService:
    """FastAPI dependency provider for VisualSimilarityService."""
    return VisualSimilarityService()
