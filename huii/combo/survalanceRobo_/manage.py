"""CLI utilities for CampusCare administration (e.g. creating admin accounts)."""

import argparse
import getpass
import sys
from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal
from app.models import User
from app.security import generate_anon_id, hash_password, is_allowed_college_email


def create_admin(email: str, full_name: str, password: str, is_superadmin: bool) -> int:
    """Create a verified administrator account from CLI."""
    settings = get_settings()
    clean_email = email.strip().lower()
    clean_name = full_name.strip()

    if not is_allowed_college_email(clean_email):
        print(f"Error: Admin email must use an allowed domain ({settings.allowed_domains_display})", file=sys.stderr)
        return 1
    if len(clean_name) < 2:
        print("Error: Full name must be at least 2 characters.", file=sys.stderr)
        return 1
    if len(password) < 8:
        print("Error: Password must be at least 8 characters.", file=sys.stderr)
        return 1

    with SessionLocal() as db:
        existing = db.scalar(select(User).where(User.email == clean_email))
        if existing is not None:
            print("Error: A user with that email already exists.", file=sys.stderr)
            return 1

        anon_id = generate_anon_id()
        while db.scalar(select(User.id).where(User.anon_id == anon_id)) is not None:
            anon_id = generate_anon_id()

        admin = User(
            email=clean_email,
            full_name=clean_name,
            role="admin",
            affiliation="student",
            is_superadmin=is_superadmin,
            is_verified=True,
            anon_id=anon_id,
            password_hash=hash_password(password),
        )
        db.add(admin)
        db.commit()
        print(
            f"Admin created: {admin.email} (anon_id={admin.anon_id}, superadmin={admin.is_superadmin})"
        )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="CampusCare CLI management tool")
    subparsers = parser.add_subparsers(dest="command", required=True)

    admin_parser = subparsers.add_parser("create-admin", help="Create an admin account")
    admin_parser.add_argument("--email", required=True, help="College email for the admin")
    admin_parser.add_argument("--name", required=True, help="Full display name")
    admin_parser.add_argument("--password", help="Password (prompts securely if omitted)")
    admin_parser.add_argument(
        "--superadmin",
        action="store_true",
        help="Grant superadmin flag (manage accounts and device tokens)",
    )

    args = parser.parse_args()
    if args.command == "create-admin":
        password = args.password or getpass.getpass("Admin password (min 8 chars): ")
        return create_admin(args.email, args.name, password, args.superadmin)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

