"""Terminal account setup."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401  (sets the import path and a fast hash cost)
import auth
import manage
from common import connect


class ManageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = str(Path(temporary.name) / "demo.sqlite3")

    def run_command(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            manage.main(["--db", self.path, *args])
        return output.getvalue()

    def stored_hash(self, email):
        with connect(self.path) as db:
            return db.execute("SELECT password_hash FROM accounts WHERE email = ?", (email,)).fetchone()[0]

    def test_create_admin_and_reset_print_working_passwords(self):
        for command in (("create-admin", "ada@example.test", "--first-name", "Ada",
                         "--last-name", "Admin"), ("reset-password", "ada@example.test")):
            output = self.run_command(*command)
            password = output.splitlines()[0].rsplit(" ", 1)[1]
            self.assertTrue(auth.verify_password(password, self.stored_hash("ada@example.test")))

    def test_demo_accounts_use_the_published_password_and_can_be_restored(self):
        self.assertIn(manage.DEMO_PASSWORD, self.run_command("demo-accounts"))
        with connect(self.path) as db:
            db.execute("UPDATE accounts SET password_hash = 'changed', active = 0, locked_until = 9e9")
        # Startup only fills gaps; it does not undo changes made during a demo.
        self.assertEqual(manage.create_demo_accounts(self.path), [])
        self.assertEqual(self.stored_hash("maria@example.test"), "changed")
        self.run_command("demo-accounts")
        for email, *_ in manage.DEMO_ACCOUNTS:
            token = auth.login(self.path, email, manage.DEMO_PASSWORD)
            with connect(self.path) as db:
                self.assertFalse(auth.load_session(db, token)["must_change_password"])

    def test_published_password_meets_the_password_rules(self):
        for email, *_ in manage.DEMO_ACCOUNTS:
            auth.check_password_policy(manage.DEMO_PASSWORD, email)


if __name__ == "__main__":
    unittest.main()
