#!/usr/bin/env python3
"""Account setup from the terminal.

  python3 manage.py demo-accounts      (create or restore the shared-password demo logins)
  python3 manage.py create-admin you@example.test --first-name Ada --last-name Admin
  python3 manage.py reset-password someone@example.test
"""
import argparse
from pathlib import Path

import admin
import auth
from common import APIError, connect
from seed_demo import DEMO_FILENAME, ROOT, initialize_demo

# Published in the README on purpose: these open fictional records on this computer only.
DEMO_PASSWORD = "demo-fall-2026"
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
    """Create any missing demo login with the demo password. Returns the emails created."""
    created = []
    with connect(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        for email, first, last, role, user_id, extra in DEMO_ACCOUNTS:
            if db.execute("SELECT 1 FROM accounts WHERE email = ? OR user_id = ?",
                          (email, user_id)).fetchone():
                continue
            payload = {"email": email, "first_name": first, "last_name": last, "role": role, **extra}
            account = admin.create_account(db, None, payload, user_id=user_id)["account"]
            set_demo_password(db, account["user_id"])
            created.append(email)
    return created


def set_demo_password(db, user_id):
    """Give an account the demo password, enabled, unlocked and signed out."""
    db.execute("""UPDATE accounts SET password_hash = ?, must_change_password = 0, active = 1,
        failed_attempts = 0, locked_until = 0 WHERE user_id = ?""",
        (auth.hash_password(DEMO_PASSWORD), user_id))
    auth.revoke_sessions(db, user_id)


def restore_demo_accounts(db_path):
    """Create missing demo logins and undo password changes, lockouts and disabling."""
    create_demo_accounts(db_path)
    with connect(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        for email, *_ in DEMO_ACCOUNTS:
            row = db.execute("SELECT user_id FROM accounts WHERE email = ?", (email,)).fetchone()
            if row:
                set_demo_password(db, row[0])
                auth.audit(db, "demo_account_restored", target=row[0])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", help="SQLite database path (default: data/db.sqlite3)")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-admin", help="create an administrator")
    create.add_argument("email")
    create.add_argument("--first-name", required=True)
    create.add_argument("--last-name", required=True)
    commands.add_parser("demo-accounts", help="create or restore the demo logins")
    reset = commands.add_parser("reset-password", help="issue a new temporary password")
    reset.add_argument("email")
    args = parser.parse_args(argv)
    db_path = Path(args.db) if args.db else ROOT / "data" / DEMO_FILENAME
    try:
        initialize_demo(db_path)
        if args.command == "demo-accounts":
            restore_demo_accounts(db_path)
            for email, _, _, role, *_ in DEMO_ACCOUNTS:
                print(f"{role:17} {email}")
            print(f"Password for all demo accounts: {DEMO_PASSWORD}")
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
            print("It is shown once and must be changed at first sign-in.")
    except (APIError, ValueError) as exc:
        parser.exit(1, f"{getattr(exc, 'message', exc)}\n")


if __name__ == "__main__":
    main()
