import os
from pathlib import Path
from urllib.parse import urlparse, urlunparse
from dotenv import load_dotenv

# Load environment variables from .env file if present
BASE_DIR = Path(__file__).resolve().parent.parent.parent
env_path = BASE_DIR / ".env"
load_dotenv(dotenv_path=env_path)


class Settings:
    PROJECT_NAME: str = "Urbanix Backend"
    VERSION: str = "0.2.0"
    API_V1_STR: str = "/api/v1"

    @property
    def DATABASE_URL(self) -> str | None:
        """Returns the raw DATABASE_URL from the environment."""
        return os.getenv("DATABASE_URL")

    @property
    def sqlalchemy_database_url(self) -> str | None:
        """
        Returns a normalized SQLAlchemy connection URL.
        Adapts standard 'postgres://' or 'postgresql://' prefixes
        to 'postgresql+psycopg://' to use psycopg v3.
        """
        url = self.DATABASE_URL
        if not url:
            return None
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://"):]
        if url.startswith("postgresql://") and not url.startswith("postgresql+"):
            return "postgresql+psycopg://" + url[len("postgresql://"):]
        return url

    @property
    def masked_database_url(self) -> str:
        """
        Returns the database URL with the password masked for safe logging.
        Never prints or returns plaintext credentials.
        """
        raw = self.sqlalchemy_database_url
        if not raw:
            return "<DATABASE_URL not set>"
        try:
            parsed = urlparse(raw)
            if parsed.password:
                netloc = f"{parsed.username}:****@{parsed.hostname}"
                if parsed.port:
                    netloc += f":{parsed.port}"
                return urlunparse(parsed._replace(netloc=netloc))
            return raw
        except Exception:
            return "<masked database url>"

    # Association Pipeline Configuration (Overhaul V2)
    @property
    def ASSOCIATION_MAX_DISTANCE_METERS(self) -> float:
        val = os.getenv("ASSOCIATION_MAX_DISTANCE_METERS", "50.0")
        try:
            return float(val)
        except ValueError:
            raise ValueError(f"Invalid float for ASSOCIATION_MAX_DISTANCE_METERS: {val}")

    @property
    def ASSOCIATION_MAX_TIME_DELTA_SECONDS(self) -> float:
        # Default lookback window: 30 days (2,592,000s) instead of restrictive 24h
        val = os.getenv("ASSOCIATION_MAX_TIME_DELTA_SECONDS", "2592000.0")
        try:
            return float(val)
        except ValueError:
            raise ValueError(f"Invalid float for ASSOCIATION_MAX_TIME_DELTA_SECONDS: {val}")

    @property
    def ASSOCIATION_MAX_CANDIDATES(self) -> int:
        val = os.getenv("ASSOCIATION_MAX_CANDIDATES", "20")
        try:
            return int(val)
        except ValueError:
            raise ValueError(f"Invalid int for ASSOCIATION_MAX_CANDIDATES: {val}")

    @property
    def ASSOCIATION_DISTANCE_WEIGHT(self) -> float:
        val = os.getenv("ASSOCIATION_DISTANCE_WEIGHT", "0.7")
        try:
            return float(val)
        except ValueError:
            raise ValueError(f"Invalid float for ASSOCIATION_DISTANCE_WEIGHT: {val}")

    @property
    def ASSOCIATION_TIME_WEIGHT(self) -> float:
        val = os.getenv("ASSOCIATION_TIME_WEIGHT", "0.3")
        try:
            return float(val)
        except ValueError:
            raise ValueError(f"Invalid float for ASSOCIATION_TIME_WEIGHT: {val}")

    @property
    def ASSOCIATION_DECISION_THRESHOLD(self) -> float:
        val = os.getenv("ASSOCIATION_DECISION_THRESHOLD", "0.75")
        try:
            return float(val)
        except ValueError:
            raise ValueError(f"Invalid float for ASSOCIATION_DECISION_THRESHOLD: {val}")

    @property
    def ASSOCIATION_SAME_THRESHOLD(self) -> float:
        val = os.getenv("ASSOCIATION_SAME_THRESHOLD", "0.75")
        try:
            return float(val)
        except ValueError:
            raise ValueError(f"Invalid float for ASSOCIATION_SAME_THRESHOLD: {val}")

    @property
    def ASSOCIATION_DIFFERENT_THRESHOLD(self) -> float:
        val = os.getenv("ASSOCIATION_DIFFERENT_THRESHOLD", "0.40")
        try:
            return float(val)
        except ValueError:
            raise ValueError(f"Invalid float for ASSOCIATION_DIFFERENT_THRESHOLD: {val}")

    @property
    def ASSOCIATION_CLUSTER_MERGE_MAX_DISTANCE(self) -> float:
        val = os.getenv("ASSOCIATION_CLUSTER_MERGE_MAX_DISTANCE", "20.0")
        try:
            return float(val)
        except ValueError:
            raise ValueError(f"Invalid float for ASSOCIATION_CLUSTER_MERGE_MAX_DISTANCE: {val}")

    @property
    def ASSOCIATION_CLASSIFIER_VERSION(self) -> str:
        return os.getenv("ASSOCIATION_CLASSIFIER_VERSION", "v2-multi-evidence")

    def validate_association_config(self) -> None:
        """Validate association pipeline configuration parameters."""
        if self.ASSOCIATION_MAX_DISTANCE_METERS <= 0:
            raise ValueError("ASSOCIATION_MAX_DISTANCE_METERS must be positive")
        if self.ASSOCIATION_MAX_TIME_DELTA_SECONDS <= 0:
            raise ValueError("ASSOCIATION_MAX_TIME_DELTA_SECONDS must be positive")
        if self.ASSOCIATION_MAX_CANDIDATES <= 0:
            raise ValueError("ASSOCIATION_MAX_CANDIDATES must be positive")
        if self.ASSOCIATION_DISTANCE_WEIGHT < 0:
            raise ValueError("ASSOCIATION_DISTANCE_WEIGHT must be non-negative")
        if self.ASSOCIATION_TIME_WEIGHT < 0:
            raise ValueError("ASSOCIATION_TIME_WEIGHT must be non-negative")
        total_weight = round(self.ASSOCIATION_DISTANCE_WEIGHT + self.ASSOCIATION_TIME_WEIGHT, 6)
        if total_weight != 1.0:
            raise ValueError(f"Association weights must sum to 1.0 (got {total_weight})")
        if not (0.0 <= self.ASSOCIATION_DECISION_THRESHOLD <= 1.0):
            raise ValueError("ASSOCIATION_DECISION_THRESHOLD must be between 0.0 and 1.0")

    # Ultralytics Platform Hosted YOLOv8s Model Configuration
    @property
    def ULTRALYTICS_API_KEY(self) -> str | None:
        return os.getenv("ULTRALYTICS_API_KEY", "ul_7cbb4107dcda8a111992f8fd51f0691829ded76d")

    @property
    def ULTRALYTICS_API_URL(self) -> str:
        return os.getenv(
            "ULTRALYTICS_API_URL",
            "https://predict-6ac4f296d0c684f16582c51f-dproatj77a-em.a.run.app/predict",
        )

    @property
    def ULTRALYTICS_CONFIDENCE_THRESHOLD(self) -> float:
        val = os.getenv("ULTRALYTICS_CONFIDENCE_THRESHOLD", "0.25")
        try:
            return float(val)
        except ValueError:
            raise ValueError(f"Invalid float for ULTRALYTICS_CONFIDENCE_THRESHOLD: {val}")

    @property
    def ULTRALYTICS_IOU_THRESHOLD(self) -> float:
        val = os.getenv("ULTRALYTICS_IOU_THRESHOLD", "0.7")
        try:
            return float(val)
        except ValueError:
            raise ValueError(f"Invalid float for ULTRALYTICS_IOU_THRESHOLD: {val}")

    @property
    def ULTRALYTICS_IMAGE_SIZE(self) -> int:
        val = os.getenv("ULTRALYTICS_IMAGE_SIZE", "640")
        try:
            return int(val)
        except ValueError:
            raise ValueError(f"Invalid int for ULTRALYTICS_IMAGE_SIZE: {val}")

    @property
    def ULTRALYTICS_MODEL_VERSION(self) -> str:
        return os.getenv("ULTRALYTICS_MODEL_VERSION", "urbanix-yolov8s")

    @property
    def masked_ultralytics_api_key(self) -> str:
        """Masks API key for safe logging (e.g. ul_7c****ed76d)."""
        key = self.ULTRALYTICS_API_KEY
        if not key:
            return "<ULTRALYTICS_API_KEY not set>"
        if len(key) <= 10:
            return "******"
        return f"{key[:5]}****{key[-5:]}"

    def validate_ultralytics_config(self) -> None:
        """Validate Ultralytics configuration parameters."""
        if not (0.01 <= self.ULTRALYTICS_CONFIDENCE_THRESHOLD <= 1.0):
            raise ValueError("ULTRALYTICS_CONFIDENCE_THRESHOLD must be between 0.01 and 1.0")
        if not (0.0 <= self.ULTRALYTICS_IOU_THRESHOLD <= 0.95):
            raise ValueError("ULTRALYTICS_IOU_THRESHOLD must be between 0.0 and 0.95")
        if not (32 <= self.ULTRALYTICS_IMAGE_SIZE <= 1280):
            raise ValueError("ULTRALYTICS_IMAGE_SIZE must be between 32 and 1280")

    # Supabase Storage Configuration
    @property
    def SUPABASE_URL(self) -> str | None:
        url = os.getenv("SUPABASE_URL")
        if url:
            return url.rstrip("/")
        return None

    @property
    def SUPABASE_SECRET_KEY(self) -> str | None:
        """Returns service secret key for storage uploads. Never exposed."""
        return os.getenv("SUPABASE_SECRET_KEY") or os.getenv("SUPABASE_SERVICE_ROLE_KEY")

    @property
    def SUPABASE_STORAGE_BUCKET(self) -> str:
        return os.getenv("SUPABASE_STORAGE_BUCKET", "pothole-images")

    @property
    def masked_supabase_secret_key(self) -> str:
        """Masks Supabase secret key for safe logging (e.g. eyJhb...1234)."""
        key = self.SUPABASE_SECRET_KEY
        if not key:
            return "<SUPABASE_SECRET_KEY not set>"
        if len(key) <= 10:
            return "******"
        return f"{key[:5]}****{key[-4:]}"

    def validate_supabase_storage_config(self) -> None:
        """Validates that Supabase Storage configuration is set."""
        if not self.SUPABASE_URL:
            raise ValueError("SUPABASE_URL must be configured")
        if not self.SUPABASE_SECRET_KEY:
            raise ValueError("SUPABASE_SECRET_KEY must be configured")
        if not self.SUPABASE_STORAGE_BUCKET:
            raise ValueError("SUPABASE_STORAGE_BUCKET must not be empty")

    # Visual Similarity V1 Configuration
    @property
    def VISUAL_SIMILARITY_THRESHOLD(self) -> float:
        val = os.getenv("VISUAL_SIMILARITY_THRESHOLD", "0.85")
        try:
            return float(val)
        except ValueError:
            raise ValueError(f"Invalid float for VISUAL_SIMILARITY_THRESHOLD: {val}")

    @property
    def VISUAL_SIMILARITY_ENABLED(self) -> bool:
        val = os.getenv("VISUAL_SIMILARITY_ENABLED", "true").lower()
        return val in ("1", "true", "yes", "on")

    # Supabase Auth & JWT Configuration
    @property
    def SUPABASE_ANON_KEY(self) -> str | None:
        return os.getenv("SUPABASE_ANON_KEY") or os.getenv("SUPABASE_KEY")

    @property
    def SUPABASE_JWT_SECRET(self) -> str | None:
        # Supabase JWT Secret from Supabase Dashboard > Settings > API > JWT Secret
        return os.getenv("SUPABASE_JWT_SECRET") or os.getenv("JWT_SECRET") or os.getenv("SUPABASE_SECRET_KEY")

    @property
    def SUPABASE_JWT_ALGORITHM(self) -> str:
        return os.getenv("SUPABASE_JWT_ALGORITHM", "HS256")

    @property
    def SUPABASE_JWT_AUDIENCE(self) -> str:
        return os.getenv("SUPABASE_JWT_AUDIENCE", "authenticated")

    @property
    def AUTH_REQUIRED(self) -> bool:
        val = os.getenv("AUTH_REQUIRED", "true").lower()
        return val in ("1", "true", "yes", "on")

    # Local GPU Tunnel & Video Survey Pipeline Configuration
    @property
    def LOCAL_INFER_URL(self) -> str:
        return os.getenv("LOCAL_INFER_URL", "https://web.vxrachit.is-a.dev/infer/batch").rstrip("/")

    @property
    def LOCAL_INFER_HEALTH_URL(self) -> str:
        explicit = os.getenv("LOCAL_INFER_HEALTH_URL")
        if explicit:
            return explicit.rstrip("/")
        infer_url = self.LOCAL_INFER_URL
        if infer_url.endswith("/infer/batch"):
            return infer_url[: -len("/infer/batch")] + "/health"
        if infer_url.endswith("/infer/frame"):
            return infer_url[: -len("/infer/frame")] + "/health"
        return infer_url + "/health"

    @property
    def LOCAL_INFER_API_KEY(self) -> str:
        return os.getenv("LOCAL_INFER_API_KEY") or os.getenv("LOCAL_INFER_SECRET", "")

    @property
    def VIDEO_INFER_BATCH_SIZE(self) -> int:
        val = os.getenv("VIDEO_INFER_BATCH_SIZE", "12")
        try:
            return max(1, int(val))
        except ValueError:
            raise ValueError(f"Invalid int for VIDEO_INFER_BATCH_SIZE: {val}")

    @property
    def VIDEO_INFER_CONF(self) -> float:
        val = os.getenv("VIDEO_INFER_CONF", "0.378")
        try:
            return float(val)
        except ValueError:
            raise ValueError(f"Invalid float for VIDEO_INFER_CONF: {val}")

    @property
    def VIDEO_INFER_IMGSZ(self) -> int:
        val = os.getenv("VIDEO_INFER_IMGSZ", "832")
        try:
            return int(val)
        except ValueError:
            raise ValueError(f"Invalid int for VIDEO_INFER_IMGSZ: {val}")

    @property
    def VIDEO_INFER_TIMEOUT_SECONDS(self) -> float:
        val = os.getenv("VIDEO_INFER_TIMEOUT_SECONDS", "30.0")
        try:
            return float(val)
        except ValueError:
            raise ValueError(f"Invalid float for VIDEO_INFER_TIMEOUT_SECONDS: {val}")


settings = Settings()
