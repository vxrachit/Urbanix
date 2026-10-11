import os
import pytest
from sqlalchemy import text


@pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION_TESTS") != "1" or not os.getenv("DATABASE_URL"),
    reason="Integration tests against live database are disabled by default. Set RUN_INTEGRATION_TESTS=1 and DATABASE_URL to run.",
)
def test_live_supabase_connection():
    """
    Optional live integration test to verify connectivity and PostGIS on Supabase PostgreSQL.
    Only executes if RUN_INTEGRATION_TESTS=1 and DATABASE_URL are explicitly configured.
    """
    from app.db.session import get_engine

    engine = get_engine()
    with engine.connect() as conn:
        # Check PostgreSQL connection
        result = conn.execute(text("SELECT version();")).scalar()
        assert "PostgreSQL" in str(result)

        # Check PostGIS extension version
        postgis_ver = conn.execute(text("SELECT PostGIS_Version();")).scalar()
        assert postgis_ver is not None
