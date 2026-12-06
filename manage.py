#!/usr/bin/env python3
"""Account setup from the terminal. No password is ever stored in the source code.

  python3 manage.py create-admin you@example.test --first-name Ada --last-name Admin
  python3 manage.py demo-accounts      (fictional parent, staff, doctor and admin logins)
  python3 manage.py reset-password someone@example.test
"""
import argparse
from pathlib import Path

import admin
from common import APIError, connect
from seed_demo import DEMO_FILENAME, ROOT, initialize_demo

# (email, first, last, role, existing demo user_id or None, role-specific fields)
DEMO_ACCOUNTS = (
    ("maria@example.test", "Maria", "Bennett", "parent", 1, {"student_ids": [101, 102, 103]}),
    ("daniel@example.test", "Daniel", "Reed", "parent", 2, {"student_ids": [201]}),
    ("casey.staff@example.test", "Casey", "Morgan", "attendance_staff", 3, {"campus_ids": [1]}),
    ("alex.admin@example.test", "Alex", "Rivera", "admin", None, {}),
    ("dr.sam@example.test", "Sam", "Okafor", "doctor", None,
     {"clinic": "Fictional Family Clinic", "license_number": "DEMO-0000"}),
)


def create_demo_accounts(db_path):
    """Create any missing demo login. Returns [(role, email, temporary password)]."""
    created = []
    with connect(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        for email, first, last, role, user_id, extra in DEMO_ACCOUNTS:
            if db.execute("SELECT 1 FROM accounts WHERE email = ? OR user_id = ?",
                          (email, user_id)).fetchone():
                continue
            payload = {"email": email, "first_name": first, "last_name": last, "role": role, **extra}
            result = admin.create_account(db, None, payload, user_id=user_id)
            created.append((role, email, result["temporary_password"]))
    return created


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", help="SQLite database path (default: data/db.sqlite3)")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-admin", help="create an administrator")
    create.add_argument("email")
    create.add_argument("--first-name", required=True)
    create.add_argument("--last-name", required=True)
    commands.add_parser("demo-accounts", help="create logins for the fictional demo people")
    reset = commands.add_parser("reset-password", help="issue a new temporary password")
    reset.add_argument("email")
    args = parser.parse_args(argv)
    db_path = Path(args.db) if args.db else ROOT / "data" / DEMO_FILENAME
    try:
        initialize_demo(db_path)
        if args.command == "demo-accounts":
            created = create_demo_accounts(db_path)
            if not created:
                print("Demo accounts already exist. Use reset-password for a new password.")
            for role, email, password in created:
                print(f"{role:17} {email:28} {password}")
        else:
            with connect(db_path) as db:
                db.execute("BEGIN IMMEDIATE")
                if args.command == "create-admin":
                    password = admin.create_account(db, None, {
                        "email": args.email, "first_name": args.first_name,
                        "last_name": args.last_name, "role": "admin"})["temporary_password"]
                else:
                    row = db.execute("SELECT user_id FROM accounts WHERE email = ?",
                                     (args.email.strip().lower(),)).fetchone()
                    if row is None:
                        raise APIError(404, "Account not found.")
                    password = admin.reset_password(db, None, row[0])["temporary_password"]
            print(f"Temporary password for {args.email}: {password}")
        print("Temporary passwords are shown once and must be changed at first sign-in.")
    except (APIError, ValueError) as exc:
        parser.exit(1, f"{getattr(exc, 'message', exc)}\n")


if __name__ == "__main__":
    main()
