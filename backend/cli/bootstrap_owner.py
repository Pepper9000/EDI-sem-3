import argparse
import getpass
from pathlib import Path
import sys

from fastapi import HTTPException
from services import auth, db


def bootstrap_legacy_owner(
    username: str | None = None,
    password: str | None = None,
    email: str | None = None,
    db_path: Path | str | None = None,
    interactive: bool = True,
) -> int:
    target_db = Path(db_path).resolve() if db_path else db.get_default_db_path()
    db.init_db(target_db)

    owner = db.get_user_by_id(db.LEGACY_OWNER_ID, db_path=target_db)
    if not owner:
        print("Error: Legacy owner account (id=1) does not exist in the database.", file=sys.stderr)
        return 1

    if owner.get("hashed_password") is not None:
        print("Error: Legacy owner account has already been claimed.", file=sys.stderr)
        return 1

    # Prompt for username if not given
    if not username:
        if not interactive:
            print("Error: Username is required in non-interactive mode.", file=sys.stderr)
            return 1
        username = input("Enter username for legacy owner: ").strip()

    try:
        clean_username = auth.validate_username_policy(username)
    except HTTPException as e:
        print(f"Error: {e.detail}", file=sys.stderr)
        return 1

    # Check for collisions with other users
    existing = db.get_user_by_username(clean_username, db_path=target_db)
    if existing and existing["id"] != db.LEGACY_OWNER_ID:
        print("Error: Username is already taken by another account.", file=sys.stderr)
        return 1

    # Prompt for password if not given
    if not password:
        if not interactive:
            print("Error: Password is required in non-interactive mode.", file=sys.stderr)
            return 1
        pw1 = getpass.getpass("Enter password (at least 12 characters): ")
        pw2 = getpass.getpass("Confirm password: ")
        if pw1 != pw2:
            print("Error: Passwords do not match.", file=sys.stderr)
            return 1
        password = pw1

    try:
        auth.validate_password_policy(password)
    except HTTPException as e:
        print(f"Error: {e.detail}", file=sys.stderr)
        return 1

    hashed = auth.hash_password(password)
    success = db.update_user_credentials(
        user_id=db.LEGACY_OWNER_ID,
        username=clean_username,
        hashed_password=hashed,
        email=email,
        db_path=target_db,
    )

    if success:
        print(f"Success: Legacy owner account claimed successfully with username '{clean_username}'.")
        return 0
    else:
        print("Error: Failed to update legacy owner credentials.", file=sys.stderr)
        return 1


def main() -> None:
    parser = argparse.ArgumentParser(
        description="One-time secure bootstrap tool for DayPlan legacy owner account (id=1)."
    )
    parser.add_argument("--username", "-u", type=str, help="Username to claim for legacy owner account")
    parser.add_argument("--password", "-p", type=str, help="Password (at least 12 characters)")
    parser.add_argument("--email", "-e", type=str, default=None, help="Optional email address")
    parser.add_argument("--db-path", type=str, default=None, help="Path to SQLite database file")
    parser.add_argument("--non-interactive", action="store_true", help="Fail instead of prompting if credentials missing")

    args = parser.parse_args()
    code = bootstrap_legacy_owner(
        username=args.username,
        password=args.password,
        email=args.email,
        db_path=args.db_path,
        interactive=not args.non_interactive,
    )
    sys.exit(code)


if __name__ == "__main__":
    main()
