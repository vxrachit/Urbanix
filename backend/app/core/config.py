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
    VERSION: str = "0.1.0"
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


settings = Settings()
