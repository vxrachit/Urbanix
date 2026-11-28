from collections.abc import Generator
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    """
    Returns the SQLAlchemy Engine instance.
    Initializes lazily on first access to avoid connection side effects during import.
    """
    global _engine
    if _engine is None:
        db_url = settings.sqlalchemy_database_url
        if not db_url:
            raise RuntimeError(
                "DATABASE_URL is not configured. "
                "Please set DATABASE_URL in your environment or .env file."
            )
        _engine = create_engine(
            db_url,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=10,
        )
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Returns the session factory bound to the engine."""
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=get_engine(),
        )
    return _session_factory


def SessionLocal() -> Session:
    """Convenience callable returning a new Session instance."""
    return get_session_factory()()


def get_db() -> Generator[Session, None, None]:
    """
    FastAPI dependency that yields a database session and closes it after request completion.
    """
    session_factory = get_session_factory()
    db = session_factory()
    try:
        yield db
    finally:
        db.close()
