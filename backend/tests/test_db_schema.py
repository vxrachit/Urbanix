import pytest
from geoalchemy2 import Geography
from sqlalchemy import CheckConstraint, UniqueConstraint

from app.core.config import Settings
from app.db.base import Base
from app.db.models import Association, Pothole, Report


def test_base_metadata_contains_all_models():
    """Ensure all required tables are registered in the SQLAlchemy Base metadata."""
    table_names = set(Base.metadata.tables.keys())
    assert {"potholes", "reports", "associations"}.issubset(table_names)


def test_potholes_table_schema():
    """Verify potholes table structure, column types, and constraints."""
    table = Base.metadata.tables["potholes"]

    # Primary key
    assert table.c.id.primary_key
    assert table.c.id.type.__class__.__name__ == "Uuid"

    # Location PostGIS Geography POINT
    assert isinstance(table.c.location.type, Geography)
    assert table.c.location.type.geometry_type == "POINT"
    assert table.c.location.type.srid == 4326
    assert not table.c.location.nullable

    # Status & Timestamps
    assert not table.c.status.nullable
    assert table.c.status.server_default.arg == "active"
    assert table.c.created_at.type.timezone is True
    assert not table.c.created_at.nullable
    assert table.c.updated_at.type.timezone is True
    assert not table.c.updated_at.nullable

    # Indexes
    # Merge provenance
    assert "merged_into_id" in table.c
    assert table.c.merged_into_id.nullable is True

    index_names = {idx.name for idx in table.indexes}
    assert "ix_potholes_status" in index_names
    assert "ix_potholes_merged_into_id" in index_names
    assert "idx_potholes_location" in index_names

    spatial_idx = next(idx for idx in table.indexes if idx.name == "idx_potholes_location")
    assert [c.name for c in spatial_idx.columns] == ["location"]
    assert spatial_idx.dialect_options["postgresql"]["using"] == "gist"


def test_reports_table_schema():
    """Verify reports table structure, nullability, constraints, and indexes."""
    table = Base.metadata.tables["reports"]

    # Primary key & Foreign keys
    assert table.c.id.primary_key
    assert table.c.pothole_id.nullable is True
    fk = list(table.c.pothole_id.foreign_keys)[0]
    assert fk.target_fullname == "potholes.id"
    assert fk.ondelete == "SET NULL"

    # Location allows NULL (for reports submitted without immediate GPS fix)
    assert isinstance(table.c.location.type, Geography)
    assert table.c.location.type.geometry_type == "POINT"
    assert table.c.location.type.srid == 4326
    assert table.c.location.nullable is True

    # Image URLs are text paths, not binary
    assert table.c.image_url.type.python_type is str
    assert table.c.crop_url.type.python_type is str
    assert table.c.image_url.nullable is True

    # Check constraints
    check_names = {c.name for c in table.constraints if isinstance(c, CheckConstraint)}
    assert "check_report_heading_degrees" in check_names
    assert "check_report_detection_confidence" in check_names

    # Sibling detection stable identifiers
    assert "source_image_id" in table.c
    assert table.c.source_image_id.nullable is True
    assert "detection_index" in table.c
    assert table.c.detection_index.nullable is True

    # Indexes
    index_names = {idx.name for idx in table.indexes}
    assert "ix_reports_pothole_id" in index_names
    assert "ix_reports_source_image_id" in index_names
    assert "ix_reports_observed_at" in index_names
    assert "ix_reports_pothole_observed" in index_names
    assert "idx_reports_location" in index_names

    spatial_idx = next(idx for idx in table.indexes if idx.name == "idx_reports_location")
    assert [c.name for c in spatial_idx.columns] == ["location"]
    assert spatial_idx.dialect_options["postgresql"]["using"] == "gist"


def test_associations_table_schema():
    """Verify associations table structure, pairwise constraints, and ordering."""
    table = Base.metadata.tables["associations"]

    # Primary key
    assert table.c.id.primary_key

    # Foreign keys
    fks = {fk.parent.name: (fk.target_fullname, fk.ondelete) for fk in table.foreign_keys}
    assert fks["report_a_id"] == ("reports.id", "CASCADE")
    assert fks["report_b_id"] == ("reports.id", "CASCADE")

    # Check constraints (including canonical ordering to prevent self-pairing and duplicate unordered pairs)
    check_constraints = {
        c.name: str(c.sqltext) for c in table.constraints if isinstance(c, CheckConstraint)
    }
    assert "check_association_ordered_reports" in check_constraints
    assert "report_a_id < report_b_id" in check_constraints["check_association_ordered_reports"]
    assert "check_association_gps_distance_positive" in check_constraints
    assert "check_association_time_delta_positive" in check_constraints
    assert "check_association_heading_delta_degrees" in check_constraints
    assert "check_association_visual_similarity" in check_constraints

    # Unique constraint on canonical pair
    unique_constraints = [c for c in table.constraints if isinstance(c, UniqueConstraint)]
    pair_unique = any(
        {col.name for col in uq.columns} == {"report_a_id", "report_b_id"}
        for uq in unique_constraints
    )
    assert pair_unique, "UniqueConstraint on (report_a_id, report_b_id) must exist"


def test_settings_url_normalization_and_masking():
    """Test URL normalization for psycopg v3 and safe credential masking."""
    s = Settings()

    # Normalization from standard postgresql://
    s.DATABASE_URL_override = "postgresql://myuser:secretpass@db.example.com:5432/urbanix"
    # Monkey-patch property for testing
    original_db_url = Settings.DATABASE_URL
    try:
        Settings.DATABASE_URL = property(lambda self: getattr(self, "DATABASE_URL_override", None))

        assert s.sqlalchemy_database_url == "postgresql+psycopg://myuser:secretpass@db.example.com:5432/urbanix"
        masked = s.masked_database_url
        assert "secretpass" not in masked
        assert "****" in masked
        assert "myuser" in masked

        # postgres:// prefix
        s.DATABASE_URL_override = "postgres://usr:pwd@host:6543/db"
        assert s.sqlalchemy_database_url == "postgresql+psycopg://usr:pwd@host:6543/db"

        # None case
        s.DATABASE_URL_override = None
        assert s.sqlalchemy_database_url is None
        assert s.masked_database_url == "<DATABASE_URL not set>"
    finally:
        Settings.DATABASE_URL = original_db_url


def test_db_session_lazy_initialization(monkeypatch):
    """Ensure session module does not attempt to connect when imported without DATABASE_URL."""
    import app.db.session as session_mod

    # If DATABASE_URL is not set, getting engine raises RuntimeError with helpful message
    monkeypatch.setattr(Settings, "DATABASE_URL", property(lambda self: None))
    session_mod._engine = None
    session_mod._session_factory = None
    try:
        with pytest.raises(RuntimeError) as exc_info:
            session_mod.get_engine()
        assert "DATABASE_URL is not configured" in str(exc_info.value)
    finally:
        session_mod._engine = None
        session_mod._session_factory = None


def test_migration_offline_sql_contains_gist_spatial_indexes(capsys):
    """Verify that Alembic offline SQL generation explicitly includes both GiST spatial indexes."""
    from pathlib import Path
    from alembic.config import Config
    from alembic import command

    backend_dir = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend_dir / "alembic.ini"))
    command.upgrade(cfg, "head", sql=True)

    captured = capsys.readouterr().out
    assert "CREATE INDEX idx_potholes_location ON potholes USING gist (location);" in captured
    assert "CREATE INDEX idx_reports_location ON reports USING gist (location);" in captured

