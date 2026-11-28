import uuid
import pytest

from app.core.auth import get_current_admin, get_current_user
from app.main import app
from app.schemas.auth import AuthUser

MOCK_TEST_USER = AuthUser(
    id=uuid.UUID("11111111-1111-1111-1111-111111111111"),
    email="testuser@urbanix.local",
    is_authenticated=True,
    role="authenticated",
    is_admin=False,
)

MOCK_TEST_ADMIN = AuthUser(
    id=uuid.UUID("99999999-9999-9999-9999-999999999999"),
    email="testadmin@urbanix.local",
    is_authenticated=True,
    role="admin",
    is_admin=True,
    admin_role="superadmin",
    permissions=["manage_reports", "manage_potholes", "manage_admins"],
)


@pytest.fixture(autouse=True)
def default_auth_overrides():
    """
    Automatically overrides auth dependencies for the existing test suite,
    ensuring full backward compatibility.
    Dedicated auth/RBAC tests can reset or customize dependency_overrides.
    """
    app.dependency_overrides[get_current_user] = lambda: MOCK_TEST_USER
    app.dependency_overrides[get_current_admin] = lambda: MOCK_TEST_ADMIN
    yield
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_current_admin, None)
