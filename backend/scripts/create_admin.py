#!/usr/bin/env python3
"""
Urbanix Admin Account Provisioning Script.

Usage:
  # Option 1: Create user in Supabase Auth and promote to superadmin in admin_users table
  python scripts/create_admin.py --email admin@urbanix.local --password "SecretPassword123" --role superadmin

  # Option 2: Promote an existing Supabase Auth user by UUID
  python scripts/create_admin.py --email admin@urbanix.local --user-id "3fa85f64-5717-4562-b3fc-2c963f66afa6" --role superadmin
"""

from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

# Add backend directory to sys.path
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from sqlalchemy import select
from app.db.session import get_session_factory
from app.db.models.admin import AdminUser
from app.services.auth import auth_service, SupabaseAuthError


def create_or_promote_admin(
    email: str,
    password: str | None = None,
    user_id_str: str | None = None,
    role: str = "superadmin",
    permissions: list[str] | None = None,
) -> None:
    session_factory = get_session_factory()
    db = session_factory()
    user_uuid: uuid.UUID | None = None

    # Step 1: Resolve or Create Supabase Auth user
    if user_id_str:
        try:
            user_uuid = uuid.UUID(user_id_str)
        except ValueError:
            print(f"[ERROR] Provided user-id '{user_id_str}' is not a valid UUID.")
            sys.exit(1)
        print(f"[+] Using provided Supabase Auth UUID: {user_uuid}")
        print("[*] Attempting to auto-confirm email in Supabase Auth...")
        if auth_service.confirm_user_email(user_uuid):
            print("[+] Successfully confirmed user email in Supabase Auth!")
        else:
            print("[!] Could not auto-confirm via API. Please confirm in Supabase Dashboard (Auth -> Users -> Confirm user).")
    elif password:
        print(f"[*] Creating user '{email}' via Supabase Admin API (bypassing email rate limit)...")
        try:
            # Attempt direct creation with Admin API: instant confirmation, bypasses email rate limit
            admin_res = auth_service.admin_create_user(email=email, password=password, auto_confirm=True)
            raw_id = admin_res.get("id") or (admin_res.get("user") or {}).get("id")
            user_uuid = uuid.UUID(str(raw_id))
            print(f"[+] Supabase Auth identity created & auto-confirmed: {user_uuid}")
        except SupabaseAuthError as admin_err:
            print(f"[!] Supabase Admin API creation returned: {admin_err}")
            print("[*] Attempting fallback to standard signup / sign-in...")
            try:
                signup_res = auth_service.sign_up(email=email, password=password)
                raw_id = signup_res.get("id") or (signup_res.get("user") or {}).get("id")
                if not raw_id:
                    print("[!] User might already exist in Supabase Auth. Attempting sign-in to retrieve user_id...")
                    login_res = auth_service.sign_in(email=email, password=password)
                    raw_id = (login_res.get("user") or {}).get("id")
                user_uuid = uuid.UUID(str(raw_id))
                print(f"[+] Supabase Auth identity confirmed: {user_uuid}")
                auth_service.confirm_user_email(user_uuid)
            except SupabaseAuthError as e:
                print(f"[ERROR] Supabase Auth operation failed: {e}")
                print("        If the user was already created in Supabase Auth, you can get their UUID")
                print("        from Supabase Dashboard (Auth -> Users) and run with: --user-id <UUID>")
                sys.exit(1)
    else:
        print("[ERROR] You must provide either --password (to register via Supabase Auth) or --user-id (existing Supabase user UUID).")
        sys.exit(1)

    # Step 2: Insert or Update in internal admin_users table
    try:
        stmt = select(AdminUser).where(
            (AdminUser.user_id == user_uuid) | (AdminUser.email == email)
        )
        existing = db.execute(stmt).scalar_one_or_none()

        default_perms = permissions or ["manage_reports", "manage_potholes", "manage_admins", "system_stats"]

        if existing:
            print(f"[*] Admin record already exists for {email}. Updating privileges...")
            existing.role = role
            existing.is_active = True
            existing.permissions = default_perms
            db.commit()
            print(f"[SUCCESS] Admin account '{email}' updated: role='{role}', active=True")
        else:
            new_admin = AdminUser(
                user_id=user_uuid,
                email=email,
                role=role,
                is_active=True,
                permissions=default_perms,
            )
            db.add(new_admin)
            db.commit()
            print(f"[SUCCESS] Successfully created admin account in admin_users:")
            print(f"          Email:       {email}")
            print(f"          User ID:     {user_uuid}")
            print(f"          Role:        {role}")
            print(f"          Active:      True")
            print(f"          Permissions: {default_perms}")
    except Exception as e:
        db.rollback()
        print(f"[ERROR] Database error creating admin record: {e}")
        sys.exit(1)
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Create or promote an administrator in Urbanix.")
    parser.add_argument("--email", required=True, help="Administrator email address")
    parser.add_argument("--password", required=False, help="Password if registering via Supabase Auth")
    parser.add_argument("--user-id", required=False, help="Existing Supabase Auth user UUID")
    parser.add_argument("--role", default="superadmin", choices=["admin", "superadmin", "moderator"], help="Admin role")
    parser.add_argument("--permissions", nargs="*", default=None, help="Optional granular permissions")

    args = parser.parse_args()
    create_or_promote_admin(
        email=args.email,
        password=args.password,
        user_id_str=args.user_id,
        role=args.role,
        permissions=args.permissions,
    )


if __name__ == "__main__":
    main()
