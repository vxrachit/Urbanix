import time
import uuid
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient
import jwt
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import (
    get_current_admin,
    get_current_user,
    get_current_user_optional,
    security_bearer,
)
from app.core.config import settings
from app.db.base import Base
from app.db.models.admin import AdminUser
from app.db.models.pothole import Pothole
from app.db.models.report import Report
from app.db.session import get_db
from app.main import app
from app.schemas.auth import AuthUser
from app.services.auth import (
    InvalidCredentialsError,
    SupabaseAuthError,
    get_auth_service,
)

# In-memory SQLite engine for auth API integration tests
TEST_AUTH_DB_URL = "sqlite:///:memory:"
engine = create_engine(
    TEST_AUTH_DB_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

JWT_SECRET_TEST = "test-supabase-jwt-secret-for-unit-tests-12345678"


import sqlalchemy as sa

@pytest.fixture
def auth_client():
    # Setup admin_users table and minimal dummy tables for queries
    AdminUser.__table__.create(bind=engine, checkfirst=True)
    with engine.connect() as conn:
        conn.execute(sa.text("CREATE TABLE IF NOT EXISTS potholes (id VARCHAR PRIMARY KEY, merged_into_id VARCHAR, last_seen_at DATETIME, first_detected_at DATETIME, status VARCHAR, detection_count INTEGER)"))
        conn.execute(sa.text("CREATE TABLE IF NOT EXISTS reports (id VARCHAR PRIMARY KEY, pothole_id VARCHAR, user_id VARCHAR)"))
        conn.execute(sa.text("CREATE TABLE IF NOT EXISTS associations (id VARCHAR PRIMARY KEY)"))
        conn.commit()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    # Clear default autouse dependency overrides for auth tests to test genuine HTTP security
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_current_admin, None)
    app.dependency_overrides[get_db] = override_get_db

    with patch.dict(
        "os.environ",
        {
            "SUPABASE_JWT_SECRET": JWT_SECRET_TEST,
            "SUPABASE_URL": "https://test.supabase.co",
            "SUPABASE_ANON_KEY": "anon-key-test",
        },
    ):
        # Update auth_service instance credentials for test
        auth_service = get_auth_service()
        auth_service.jwt_secret = JWT_SECRET_TEST
        auth_service.supabase_url = "https://test.supabase.co"
        client = TestClient(app)
        yield client

    app.dependency_overrides.pop(get_db, None)
    with engine.connect() as conn:
        conn.execute(sa.text("DROP TABLE IF EXISTS associations"))
        conn.execute(sa.text("DROP TABLE IF EXISTS reports"))
        conn.execute(sa.text("DROP TABLE IF EXISTS potholes"))
        conn.commit()
    AdminUser.__table__.drop(bind=engine, checkfirst=True)


def create_test_token(user_id: uuid.UUID, email: str, role: str = "authenticated", exp_delta: int = 3600) -> str:
    payload = {
        "sub": str(user_id),
        "email": email,
        "role": role,
        "aud": "authenticated",
        "exp": int(time.time()) + exp_delta,
    }
    return jwt.encode(payload, JWT_SECRET_TEST, algorithm="HS256")


# ==============================================================================
# 1. PUBLIC ENDPOINTS
# ==============================================================================

def test_public_health_endpoint(auth_client: TestClient):
    resp = auth_client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_public_detector_health_endpoint(auth_client: TestClient):
    with patch("app.services.detector.PotholeDetectorService.check_health") as mock_health:
        mock_health.return_value = {
            "status": "healthy",
            "model_version": "test-v1",
            "device": "cpu",
            "inference_mode": "test",
        }
        resp = auth_client.get("/api/v1/detect/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "healthy"


# ==============================================================================
# 2. USER AUTHENTICATION & TOKEN VERIFICATION
# ==============================================================================

def test_unauthenticated_request_to_protected_me_fails(auth_client: TestClient):
    resp = auth_client.get("/api/v1/auth/me")
    assert resp.status_code == 401
    assert "Authentication required" in resp.json()["detail"]


def test_invalid_bearer_token_fails(auth_client: TestClient):
    resp = auth_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer invalid.token.value"},
    )
    assert resp.status_code == 401
    assert "Invalid or expired token" in resp.json()["detail"]


def test_expired_token_fails(auth_client: TestClient):
    user_id = uuid.uuid4()
    expired_token = create_test_token(user_id, "expired@urbanix.local", exp_delta=-100)
    resp = auth_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert resp.status_code == 401


def test_valid_user_token_accesses_me_endpoint(auth_client: TestClient):
    user_id = uuid.uuid4()
    token = create_test_token(user_id, "citizen@urbanix.local")
    resp = auth_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == str(user_id)
    assert data["email"] == "citizen@urbanix.local"
    assert data["is_admin"] is False
    assert data["role"] == "authenticated"


# ==============================================================================
# 3. RBAC: REGULAR USER BLOCKED FROM ADMIN ENDPOINTS
# ==============================================================================

def test_regular_user_blocked_from_admin_me(auth_client: TestClient):
    user_id = uuid.uuid4()
    token = create_test_token(user_id, "citizen@urbanix.local")
    resp = auth_client.get(
        "/api/v1/admin/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403
    assert "Administrative privileges required" in resp.json()["detail"]


def test_regular_user_blocked_from_admin_stats(auth_client: TestClient):
    user_id = uuid.uuid4()
    token = create_test_token(user_id, "citizen@urbanix.local")
    resp = auth_client.get(
        "/api/v1/admin/stats",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


def test_regular_user_blocked_from_associate_endpoint(auth_client: TestClient):
    user_id = uuid.uuid4()
    token = create_test_token(user_id, "citizen@urbanix.local")
    report_id = uuid.uuid4()
    resp = auth_client.post(
        f"/api/v1/reports/{report_id}/associate",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403
    assert "Administrative privileges required" in resp.json()["detail"]


# ==============================================================================
# 4. ADMIN USER RECOGNITION & PERMISSIONS
# ==============================================================================

def test_admin_user_recognized_via_admin_users_table(auth_client: TestClient):
    admin_uuid = uuid.uuid4()
    admin_email = "admin@urbanix.gov"

    # Seed admin record in admin_users table
    db = TestingSessionLocal()
    admin_record = AdminUser(
        user_id=admin_uuid,
        email=admin_email,
        role="admin",
        is_active=True,
        permissions=["manage_reports"],
    )
    db.add(admin_record)
    db.commit()
    db.close()

    token = create_test_token(admin_uuid, admin_email)
    resp = auth_client.get(
        "/api/v1/admin/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == str(admin_uuid)
    assert data["is_admin"] is True
    assert data["admin_role"] == "admin"
    assert "manage_reports" in data["permissions"]


def test_deactivated_admin_treated_as_regular_user(auth_client: TestClient):
    admin_uuid = uuid.uuid4()
    admin_email = "deactivated@urbanix.gov"

    db = TestingSessionLocal()
    admin_record = AdminUser(
        user_id=admin_uuid,
        email=admin_email,
        role="admin",
        is_active=False,  # Inactive!
    )
    db.add(admin_record)
    db.commit()
    db.close()

    token = create_test_token(admin_uuid, admin_email)
    resp = auth_client.get(
        "/api/v1/admin/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


# ==============================================================================
# 5. ADMIN CRUD & STATS ENDPOINTS
# ==============================================================================

def test_admin_stats_endpoint(auth_client: TestClient):
    admin_uuid = uuid.uuid4()
    admin_email = "superadmin@urbanix.gov"

    db = TestingSessionLocal()
    admin_record = AdminUser(
        user_id=admin_uuid,
        email=admin_email,
        role="superadmin",
        is_active=True,
    )
    db.add(admin_record)
    db.commit()
    db.close()

    token = create_test_token(admin_uuid, admin_email)
    resp = auth_client.get(
        "/api/v1/admin/stats",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "potholes" in data
    assert "reports" in data
    assert "associations" in data
    assert "admins" in data
    assert data["admins"]["active"] >= 1


def test_superadmin_can_create_update_delete_admin(auth_client: TestClient):
    superadmin_uuid = uuid.uuid4()
    superadmin_email = "boss@urbanix.gov"

    db = TestingSessionLocal()
    superadmin_record = AdminUser(
        user_id=superadmin_uuid,
        email=superadmin_email,
        role="superadmin",
        is_active=True,
    )
    db.add(superadmin_record)
    db.commit()
    db.close()

    token = create_test_token(superadmin_uuid, superadmin_email)
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Create new admin
    new_user_id = uuid.uuid4()
    create_payload = {
        "user_id": str(new_user_id),
        "email": "deputy@urbanix.gov",
        "role": "admin",
        "permissions": ["manage_reports"],
    }
    create_resp = auth_client.post("/api/v1/admin/admins", json=create_payload, headers=headers)
    assert create_resp.status_code == 201
    created_admin = create_resp.json()
    admin_id = created_admin["id"]
    assert created_admin["email"] == "deputy@urbanix.gov"
    assert created_admin["role"] == "admin"

    # 2. List admins
    list_resp = auth_client.get("/api/v1/admin/admins", headers=headers)
    assert list_resp.status_code == 200
    assert len(list_resp.json()) >= 2

    # 3. Update admin
    update_payload = {"role": "moderator", "is_active": False}
    update_resp = auth_client.patch(f"/api/v1/admin/admins/{admin_id}", json=update_payload, headers=headers)
    assert update_resp.status_code == 200
    assert update_resp.json()["role"] == "moderator"
    assert update_resp.json()["is_active"] is False

    # 4. Delete admin
    del_resp = auth_client.delete(f"/api/v1/admin/admins/{admin_id}", headers=headers)
    assert del_resp.status_code == 200
    assert "deleted successfully" in del_resp.json()["message"]


def test_regular_admin_cannot_create_another_admin(auth_client: TestClient):
    admin_uuid = uuid.uuid4()
    admin_email = "regular_admin@urbanix.gov"

    db = TestingSessionLocal()
    admin_record = AdminUser(
        user_id=admin_uuid,
        email=admin_email,
        role="admin",  # not superadmin
        is_active=True,
    )
    db.add(admin_record)
    db.commit()
    db.close()

    token = create_test_token(admin_uuid, admin_email)
    headers = {"Authorization": f"Bearer {token}"}

    create_payload = {
        "user_id": str(uuid.uuid4()),
        "email": "unauthorized@urbanix.gov",
        "role": "admin",
    }
    resp = auth_client.post("/api/v1/admin/admins", json=create_payload, headers=headers)
    assert resp.status_code == 403
    assert "requires one of the following roles: superadmin" in resp.json()["detail"]


# ==============================================================================
# 6. SIGNUP & LOGIN ROUTE MOCKS
# ==============================================================================

def test_signup_endpoint_calls_supabase(auth_client: TestClient):
    with patch("app.services.auth.SupabaseAuthService.sign_up") as mock_sign_up:
        mock_sign_up.return_value = {
            "id": str(uuid.uuid4()),
            "email": "newuser@urbanix.local",
        }
        resp = auth_client.post(
            "/api/v1/auth/signup",
            json={"email": "newuser@urbanix.local", "password": "password123"},
        )
        assert resp.status_code == 201
        assert resp.json()["status"] == "success"


def test_login_endpoint_returns_token(auth_client: TestClient):
    with patch("app.services.auth.SupabaseAuthService.sign_in") as mock_sign_in:
        mock_sign_in.return_value = {
            "access_token": "fake-jwt-token",
            "token_type": "bearer",
            "expires_in": 3600,
            "user": {"id": str(uuid.uuid4()), "email": "loginuser@urbanix.local"},
        }
        resp = auth_client.post(
            "/api/v1/auth/login",
            json={"email": "loginuser@urbanix.local", "password": "password123"},
        )
        assert resp.status_code == 200
        assert resp.json()["access_token"] == "fake-jwt-token"
        assert resp.json()["token_type"] == "bearer"
